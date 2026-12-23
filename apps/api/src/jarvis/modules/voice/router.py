"""Voice endpoints. Audio is processed in memory and discarded; only durations and sizes are logged."""

from __future__ import annotations

import asyncio
import contextlib
import json
from typing import Annotated
from urllib.parse import urlsplit

import anyio
from fastapi import APIRouter, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from pydantic import BaseModel, Field, StringConstraints

from jarvis.core.config import Settings
from jarvis.core.deps import CurrentUser, get_rate_limiter, user_for_claims
from jarvis.core.errors import JarvisError, RateLimited
from jarvis.core.logging import get_logger
from jarvis.core.security import decode_access_token
from jarvis.db.session import Database
from jarvis.modules.voice.engines import (
    WAKE_FRAME_SAMPLES,
    WAKE_SAMPLE_RATE,
    AudioRejected,
    VoiceService,
)

router = APIRouter(prefix="/voice", tags=["voice"])
log = get_logger(__name__)

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
TRANSCRIBE_RATE = (20, 60)
SPEAK_RATE = (120, 60)
MAX_SPEAK_CHARS = 1000
AUDIO_TYPES = ("audio/webm", "audio/ogg", "audio/wav", "audio/x-wav", "audio/wave", "audio/mp4", "audio/mpeg")
WS_AUTH_TIMEOUT = 5.0
WS_MAX_FRAME = 64 * 1024
WS_MAX_SECONDS = 4 * 60 * 60  # a listening session is closed after 4 hours; the page reconnects


class EngineOut(BaseModel):
    id: str
    name: str
    installed: bool
    model_ready: bool
    ready: bool
    loaded: bool
    model: str
    detail: str | None


class VoiceStatus(BaseModel):
    engines: list[EngineOut]
    wake_sample_rate: int = WAKE_SAMPLE_RATE
    wake_frame_samples: int = WAKE_FRAME_SAMPLES
    max_upload_bytes: int = MAX_UPLOAD_BYTES
    max_speak_chars: int = MAX_SPEAK_CHARS


class TranscriptOut(BaseModel):
    text: str
    language: str | None
    duration_seconds: float


class SpeakIn(BaseModel):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] = Field(
        max_length=MAX_SPEAK_CHARS
    )


class PayloadTooLarge(JarvisError):
    status, code, title = 413, "payload-too-large", "Recording too large"


class UnsupportedMedia(JarvisError):
    status, code, title = 415, "unsupported-media-type", "Unsupported audio format"


def _service(request: Request | WebSocket) -> VoiceService:
    return request.app.state.voice  # type: ignore[no-any-return]


@router.get("/status", response_model=VoiceStatus)
async def voice_status(request: Request, _: CurrentUser) -> VoiceStatus:
    engines = [
        EngineOut(
            id=s.id,
            name=s.name,
            installed=s.installed,
            model_ready=s.model_ready,
            ready=s.ready,
            loaded=s.loaded,
            model=s.model,
            detail=s.detail,
        )
        for s in _service(request).statuses()
    ]
    return VoiceStatus(engines=engines)


@router.post("/transcribe", response_model=TranscriptOut)
async def transcribe(request: Request, user: CurrentUser) -> TranscriptOut:
    """Body: the raw recording (webm/ogg/wav/mp4), as the browser's MediaRecorder produced it."""
    ctype = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if ctype not in AUDIO_TYPES:
        raise UnsupportedMedia(f"Send audio as one of: {', '.join(AUDIO_TYPES)}.")
    limiter = get_rate_limiter(request)
    if await limiter.hit(f"voice-stt:{user.id}", TRANSCRIBE_RATE[1]) > TRANSCRIBE_RATE[0]:
        raise RateLimited("Too many recordings. Wait a minute and try again.")

    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_UPLOAD_BYTES:
            raise PayloadTooLarge(f"Recordings are limited to {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")
        chunks.append(chunk)
    audio = b"".join(chunks)
    if len(audio) < 100:
        raise AudioRejected("The recording is empty.")

    result = await _service(request).stt.transcribe(audio)
    log.info("voice_transcribed", bytes=size, seconds=result.duration_seconds, chars=len(result.text))
    return TranscriptOut(text=result.text, language=result.language, duration_seconds=result.duration_seconds)


@router.post("/speak", response_class=Response, responses={200: {"content": {"audio/wav": {}}}})
async def speak(request: Request, body: SpeakIn, user: CurrentUser) -> Response:
    limiter = get_rate_limiter(request)
    if await limiter.hit(f"voice-tts:{user.id}", SPEAK_RATE[1]) > SPEAK_RATE[0]:
        raise RateLimited("Too much speech requested. Wait a minute and try again.")
    audio = await _service(request).tts.synthesize(body.text)
    return Response(audio, media_type="audio/wav", headers={"Cache-Control": "no-store"})


def _origin_allowed(ws: WebSocket, settings: Settings) -> bool:
    """Block cross-site WebSocket hijacking: a browser page from another site cannot connect.

    Same-origin is judged against the Host header, or X-Forwarded-Host when the web app's proxy
    forwarded the request (browsers cannot set that header, so it cannot be used to spoof an origin).
    """
    origin = ws.headers.get("origin")
    if origin is None:
        return True  # non-browser clients; they still need a valid token
    if origin in settings.cors_origins:
        return True
    netloc = urlsplit(origin).netloc
    hosts = {
        ws.headers.get("host", ""),
        *(h.strip() for h in ws.headers.get("x-forwarded-host", "").split(",")),
    }
    return netloc in hosts - {""}


@router.websocket("/wake")
async def wake_socket(ws: WebSocket) -> None:
    """Wake-word listening.

    1. Client connects and, within 5 s, sends {"type": "auth", "token": "<access token>"}.
    2. Server replies {"type": "ready", "sample_rate": 16000, "frame_samples": 1280}.
    3. Client streams binary frames of 16-bit little-endian mono PCM at 16 kHz.
    4. Server sends {"type": "wake", "score": 0.93} when it hears the wake word.
    Close codes: 4401 not signed in, 4403 origin refused, 4503 wake word not available.
    """
    settings: Settings = ws.app.state.settings
    if not _origin_allowed(ws, settings):
        await ws.close(code=4403)
        return
    await ws.accept()

    try:
        first = await asyncio.wait_for(ws.receive_text(), timeout=WS_AUTH_TIMEOUT)
        token = json.loads(first).get("token", "")
    except (TimeoutError, ValueError, AttributeError, WebSocketDisconnect, KeyError, RuntimeError):
        await _close(ws, 4401, "Sign-in required")
        return
    claims = decode_access_token(str(token), settings.secret_key.get_secret_value())
    if claims is None:
        await _close(ws, 4401, "Sign-in required")
        return
    db: Database = ws.app.state.db
    try:
        async with db.sessionmaker() as session:
            user = await user_for_claims(session, claims)
    except JarvisError:
        await _close(ws, 4401, "Session has ended")
        return

    service = _service(ws)
    status = service.wake.status()
    if not status.ready:
        await _close(ws, 4503, (status.detail or "Wake word is not available")[:120])
        return
    stream = await anyio.to_thread.run_sync(service.wake.new_stream)
    log.info("voice_wake_listening", user_id=str(user.id))
    await ws.send_json(
        {"type": "ready", "sample_rate": WAKE_SAMPLE_RATE, "frame_samples": WAKE_FRAME_SAMPLES}
    )

    try:
        with anyio.move_on_after(WS_MAX_SECONDS):
            while True:
                message = await ws.receive()
                if message["type"] == "websocket.disconnect":
                    break
                data = message.get("bytes")
                if not data:
                    continue  # ignore text frames after auth
                if len(data) > WS_MAX_FRAME:
                    await _close(ws, 1009, "Frame too large")
                    break
                score = await anyio.to_thread.run_sync(stream.feed, data)
                if score is not None:
                    log.info("voice_wake_heard", score=round(score, 3))
                    await ws.send_json({"type": "wake", "score": round(score, 3)})
    except WebSocketDisconnect:
        pass
    finally:
        stream.close()
        log.info("voice_wake_stopped", user_id=str(user.id))


async def _close(ws: WebSocket, code: int, reason: str) -> None:
    with contextlib.suppress(RuntimeError):  # already closed
        await ws.close(code=code, reason=reason)

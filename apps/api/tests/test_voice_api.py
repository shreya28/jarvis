"""Voice endpoints: status, transcription, speech, the wake-word socket, and voice preferences.

Real engines are never loaded here (the model folder is empty). Behaviour is tested with the scripted
test engines; one live test in test_voice_live.py exercises the real models when they are downloaded.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from jarvis.modules.voice import router as voice_router
from jarvis.modules.voice.engines import (
    FakeSTT,
    FakeTTS,
    FakeWake,
    VoiceService,
    _Lazy,
    silent_wav,
)
from tests.conftest import STRONG_PASSWORD, _test_settings, register_owner


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def fake_voice(app: FastAPI) -> VoiceService:
    service = VoiceService(FakeSTT(), FakeTTS(), FakeWake())
    app.state.voice = service
    return service


# ------------------------------------------------------------------------------------------ status


async def test_status_requires_sign_in(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/v1/voice/status")).status_code == 401


async def test_status_reports_missing_models_honestly(client: httpx.AsyncClient) -> None:
    token = (await register_owner(client))["access_token"]
    resp = await client.get("/api/v1/voice/status", headers=bearer(token))
    assert resp.status_code == 200
    body = resp.json()
    assert [e["id"] for e in body["engines"]] == ["stt", "tts", "wake"]
    for engine in body["engines"]:
        assert engine["model_ready"] is False
        assert engine["ready"] is False
        # Without the optional [voice] packages (as in CI) the hint is to install them; otherwise to download.
        hint = "download" if engine["installed"] else 'pip install -e ".[voice]"'
        assert hint in engine["detail"]
    assert body["wake_sample_rate"] == 16000


async def test_unavailable_engine_gives_503_problem(client: httpx.AsyncClient) -> None:
    token = (await register_owner(client))["access_token"]
    resp = await client.post(
        "/api/v1/voice/transcribe",
        content=silent_wav(),
        headers={**bearer(token), "Content-Type": "audio/wav"},
    )
    assert resp.status_code == 503
    assert resp.headers["content-type"].startswith("application/problem+json")
    assert resp.json()["type"].endswith("/voice-unavailable")
    resp = await client.post("/api/v1/voice/speak", json={"text": "hello"}, headers=bearer(token))
    assert resp.status_code == 503


# ------------------------------------------------------------------------------------ transcribe


async def test_transcribe_returns_text(client: httpx.AsyncClient, fake_voice: VoiceService) -> None:
    token = (await register_owner(client))["access_token"]
    resp = await client.post(
        "/api/v1/voice/transcribe",
        content=silent_wav(),
        headers={**bearer(token), "Content-Type": "audio/webm;codecs=opus"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"text": FakeSTT.TRANSCRIPT, "language": "en", "duration_seconds": 1.0}


async def test_transcribe_rejects_bad_input(client: httpx.AsyncClient, fake_voice: VoiceService) -> None:
    token = (await register_owner(client))["access_token"]
    url = "/api/v1/voice/transcribe"
    resp = await client.post(url, content=b"x" * 500, headers={**bearer(token), "Content-Type": "text/plain"})
    assert resp.status_code == 415
    resp = await client.post(url, content=b"", headers={**bearer(token), "Content-Type": "audio/wav"})
    assert resp.status_code == 422
    assert resp.json()["type"].endswith("/audio-rejected")


async def test_transcribe_enforces_size_limit(
    client: httpx.AsyncClient, fake_voice: VoiceService, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(voice_router, "MAX_UPLOAD_BYTES", 1000)
    token = (await register_owner(client))["access_token"]
    resp = await client.post(
        "/api/v1/voice/transcribe",
        content=b"\0" * 5000,
        headers={**bearer(token), "Content-Type": "audio/wav"},
    )
    assert resp.status_code == 413


async def test_transcribe_is_rate_limited(
    client: httpx.AsyncClient, fake_voice: VoiceService, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(voice_router, "TRANSCRIBE_RATE", (2, 60))
    token = (await register_owner(client))["access_token"]
    headers = {**bearer(token), "Content-Type": "audio/wav"}
    codes = [
        (await client.post("/api/v1/voice/transcribe", content=silent_wav(), headers=headers)).status_code
        for _ in range(3)
    ]
    assert codes == [200, 200, 429]


# ----------------------------------------------------------------------------------------- speak


async def test_speak_returns_wav(client: httpx.AsyncClient, fake_voice: VoiceService) -> None:
    token = (await register_owner(client))["access_token"]
    resp = await client.post("/api/v1/voice/speak", json={"text": "  Hello there.  "}, headers=bearer(token))
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "audio/wav"
    assert resp.headers["cache-control"] == "no-store"
    assert resp.content[:4] == b"RIFF"


@pytest.mark.parametrize("text", ["", "   ", "x" * 1001])
async def test_speak_validates_text(client: httpx.AsyncClient, fake_voice: VoiceService, text: str) -> None:
    token = (await register_owner(client))["access_token"]
    resp = await client.post("/api/v1/voice/speak", json={"text": text}, headers=bearer(token))
    assert resp.status_code == 422


# ------------------------------------------------------------------------------------ preferences


async def test_voice_preferences_round_trip(client: httpx.AsyncClient) -> None:
    token = (await register_owner(client))["access_token"]
    got = (await client.get("/api/v1/settings", headers=bearer(token))).json()
    assert got["speak_replies"] == "voice"
    assert got["voice_auto_send"] is True
    assert got["wake_word_enabled"] is False
    resp = await client.patch(
        "/api/v1/settings",
        json={"speak_replies": "never", "voice_auto_send": False, "wake_word_enabled": True},
        headers=bearer(token),
    )
    assert resp.status_code == 200
    assert resp.json()["speak_replies"] == "never"
    bad = await client.patch("/api/v1/settings", json={"speak_replies": "loud"}, headers=bearer(token))
    assert bad.status_code == 422


# ------------------------------------------------------------------------------- wake-word socket


@pytest.fixture
def ws_client(migrated_db: str) -> Iterator[TestClient]:
    """A separate app driven by Starlette's TestClient, which (unlike httpx) speaks WebSocket."""
    from jarvis.main import create_app
    from tests.conftest import _truncate

    _truncate(migrated_db)
    # Explicit origins, so these tests never depend on the developer's .env.
    application = create_app(_test_settings(allow_registration=True, cors_origins=["http://127.0.0.1:3040"]))
    with TestClient(application, base_url="http://testserver", client=("127.0.0.1", 50000)) as tc:
        application.state.voice = VoiceService(FakeSTT(), FakeTTS(), FakeWake())
        tc.portal.call(application.state.redis.flushdb)  # type: ignore[union-attr]
        yield tc


def _token(tc: TestClient) -> str:
    resp = tc.post(
        "/api/v1/auth/register",
        json={"email": "owner@example.com", "display_name": "Owner", "password": STRONG_PASSWORD},
    )
    assert resp.status_code == 201, resp.text
    return str(resp.json()["access_token"])


def _close_code(tc: TestClient, first: Any, headers: dict[str, str] | None = None) -> int:
    with (
        pytest.raises(WebSocketDisconnect) as info,
        tc.websocket_connect("/api/v1/voice/wake", headers=headers or {}) as ws,
    ):
        if first is not None:
            ws.send_text(first if isinstance(first, str) else json.dumps(first))
        ws.receive_json()
    return info.value.code


def test_wake_socket_requires_a_valid_token(ws_client: TestClient) -> None:
    assert _close_code(ws_client, {"type": "auth", "token": "nope"}) == 4401
    assert _close_code(ws_client, "not json") == 4401


def test_wake_socket_times_out_without_auth(ws_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(voice_router, "WS_AUTH_TIMEOUT", 0.2)
    assert _close_code(ws_client, None) == 4401


def test_wake_socket_refuses_foreign_origin(ws_client: TestClient) -> None:
    token = _token(ws_client)
    code = _close_code(
        ws_client, {"type": "auth", "token": token}, headers={"Origin": "https://evil.example"}
    )
    assert code == 4403


def test_wake_socket_accepts_same_origin_through_the_web_proxy(ws_client: TestClient) -> None:
    ws_client.app.state.settings = _test_settings(cors_origins=[])  # type: ignore[attr-defined]
    token = _token(ws_client)
    proxied = {"Origin": "http://jarvis.local:3040", "X-Forwarded-Host": "jarvis.local:3040"}
    with ws_client.websocket_connect("/api/v1/voice/wake", headers=proxied) as ws:
        ws.send_json({"type": "auth", "token": token})
        assert ws.receive_json()["type"] == "ready"
    spoofed = {"Origin": "https://evil.example", "X-Forwarded-Host": "jarvis.local:3040"}
    assert _close_code(ws_client, {"type": "auth", "token": token}, headers=spoofed) == 4403


def test_wake_socket_rejects_revoked_session(ws_client: TestClient) -> None:
    token = _token(ws_client)
    assert ws_client.post("/api/v1/auth/logout", headers=bearer(token)).status_code in (200, 204)
    assert _close_code(ws_client, {"type": "auth", "token": token}) == 4401


def test_wake_socket_reports_missing_model(ws_client: TestClient) -> None:
    settings = _test_settings()
    ws_client.app.state.voice = VoiceService.from_settings(settings)  # type: ignore[attr-defined]
    token = _token(ws_client)
    assert _close_code(ws_client, {"type": "auth", "token": token}) == 4503


def test_wake_socket_hears_the_wake_word(ws_client: TestClient) -> None:
    token = _token(ws_client)
    with ws_client.websocket_connect("/api/v1/voice/wake", headers={"Origin": "http://127.0.0.1:3040"}) as ws:
        ws.send_json({"type": "auth", "token": token})
        ready = ws.receive_json()
        assert ready == {"type": "ready", "sample_rate": 16000, "frame_samples": 1280}
        frame = b"\0\0" * 1280
        for _ in range(13):  # just over one second of audio
            ws.send_bytes(frame)
        assert ws.receive_json() == {"type": "wake", "score": 0.99}


def test_wake_socket_closes_on_oversized_frame(ws_client: TestClient) -> None:
    token = _token(ws_client)
    with ws_client.websocket_connect("/api/v1/voice/wake") as ws:
        ws.send_json({"type": "auth", "token": token})
        ws.receive_json()
        ws.send_bytes(b"\0" * (voice_router.WS_MAX_FRAME + 2))
        with pytest.raises(WebSocketDisconnect) as info:
            ws.receive_json()
        assert info.value.code == 1009


# ------------------------------------------------------------------------------------------ units


def test_lazy_engine_unloads_after_idle() -> None:
    lazy = _Lazy(idle_seconds=0)
    calls = []
    assert lazy.get(lambda: calls.append(1) or "model") == "model"
    assert lazy.get(lambda: calls.append(1) or "model") == "model"
    assert calls == [1]
    time.sleep(0.05)  # longer than the ~15 ms monotonic clock tick on Windows
    assert lazy.unload_if_idle() is True
    assert lazy.loaded is False
    lazy.get(lambda: calls.append(1) or "model")
    assert calls == [1, 1]

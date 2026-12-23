"""Local voice engines: speech-to-text (faster-whisper), text-to-speech (Piper), wake word (openWakeWord).

Design rules:
- Everything runs on this machine. Nothing is downloaded while serving requests: models are fetched
  only by `python -m jarvis.modules.voice download`, and status says plainly when they are missing.
- Engines load on first use and unload after `voice_idle_unload_seconds` of no use (keeps memory free).
- Audio is processed in memory and never written to disk or logged.
- Heavy work runs in a worker thread so the API stays responsive.
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import io
import math
import struct
import threading
import time
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import anyio

from jarvis.core.config import Settings
from jarvis.core.errors import JarvisError
from jarvis.core.logging import get_logger

log = get_logger(__name__)

MAX_AUDIO_SECONDS = 120
WAKE_SAMPLE_RATE = 16_000
WAKE_FRAME_SAMPLES = 1280  # 80 ms at 16 kHz, what openWakeWord expects per prediction


class VoiceUnavailable(JarvisError):
    status, code, title = 503, "voice-unavailable", "Voice is not available"


class AudioRejected(JarvisError):
    status, code, title = 422, "audio-rejected", "Audio could not be used"


@dataclass(frozen=True)
class EngineStatus:
    id: str
    name: str
    installed: bool
    model_ready: bool
    loaded: bool
    model: str
    detail: str | None = None

    @property
    def ready(self) -> bool:
        return self.installed and self.model_ready


@dataclass(frozen=True)
class Transcript:
    text: str
    language: str | None
    duration_seconds: float


def _installed(module: str) -> bool:
    return importlib.util.find_spec(module) is not None


class _Lazy:
    """Holds a heavy object, loads it on demand (thread-safe) and drops it after an idle period."""

    def __init__(self, idle_seconds: int) -> None:
        self._obj: Any = None
        self._lock = threading.Lock()
        self._last_used = 0.0
        self.idle_seconds = idle_seconds

    @property
    def loaded(self) -> bool:
        return self._obj is not None

    def get(self, loader: Any) -> Any:
        with self._lock:
            if self._obj is None:
                started = time.perf_counter()
                self._obj = loader()
                log.info("voice_model_loaded", seconds=round(time.perf_counter() - started, 2))
            self._last_used = time.monotonic()
            return self._obj

    def unload_if_idle(self) -> bool:
        with self._lock:
            if self._obj is not None and time.monotonic() - self._last_used > self.idle_seconds:
                self._obj = None
                return True
        return False


# --------------------------------------------------------------------------------------------- engines


class SpeechToText(Protocol):
    def status(self) -> EngineStatus: ...
    async def transcribe(self, audio: bytes) -> Transcript: ...
    def unload_if_idle(self) -> bool: ...


class TextToSpeech(Protocol):
    def status(self) -> EngineStatus: ...
    async def synthesize(self, text: str) -> bytes: ...
    def unload_if_idle(self) -> bool: ...


class WakeStream(Protocol):
    def feed(self, pcm16: bytes) -> float | None:
        """Feed little-endian 16-bit mono 16 kHz samples. Returns a score when the wake word is heard."""
        ...

    def close(self) -> None: ...


class WakeWord(Protocol):
    def status(self) -> EngineStatus: ...
    def new_stream(self) -> WakeStream: ...
    def unload_if_idle(self) -> bool: ...


class WhisperSTT:
    def __init__(self, settings: Settings) -> None:
        self.model = settings.stt_model
        self.language = settings.stt_language or None
        self.path = settings.effective_voice_model_dir / "whisper" / self.model
        self._lazy = _Lazy(settings.voice_idle_unload_seconds)

    def status(self) -> EngineStatus:
        installed = _installed("faster_whisper")
        ready = (self.path / "model.bin").is_file()
        return EngineStatus(
            "stt",
            "Speech to text (faster-whisper)",
            installed,
            ready,
            self._lazy.loaded,
            self.model,
            None if installed and ready else _missing_detail(installed, ready),
        )

    def _load(self) -> Any:
        from faster_whisper import WhisperModel

        return WhisperModel(str(self.path), device="cpu", compute_type="int8", cpu_threads=2)

    def _run(self, audio: bytes) -> Transcript:
        model = self._lazy.get(self._load)
        try:
            segments, info = model.transcribe(
                io.BytesIO(audio),
                language=self.language,
                beam_size=1,
                vad_filter=True,
                condition_on_previous_text=False,
            )
            if info.duration > MAX_AUDIO_SECONDS:
                raise AudioRejected(f"Recording is longer than {MAX_AUDIO_SECONDS} seconds.")
            text = " ".join(s.text.strip() for s in segments).strip()
        except AudioRejected:
            raise
        except Exception as exc:  # decoding errors from PyAV and friends
            raise AudioRejected("The recording could not be decoded.") from exc
        return Transcript(text, info.language, round(info.duration, 2))

    async def transcribe(self, audio: bytes) -> Transcript:
        _require(self.status())
        return await anyio.to_thread.run_sync(self._run, audio)

    def unload_if_idle(self) -> bool:
        return self._lazy.unload_if_idle()


class PiperTTS:
    def __init__(self, settings: Settings) -> None:
        self.voice = settings.tts_voice
        self.path = settings.effective_voice_model_dir / "piper" / f"{self.voice}.onnx"
        self._lazy = _Lazy(settings.voice_idle_unload_seconds)

    def status(self) -> EngineStatus:
        installed = _installed("piper_tts")
        ready = self.path.is_file() and self.path.with_suffix(".onnx.json").is_file()
        return EngineStatus(
            "tts",
            "Text to speech (Piper)",
            installed,
            ready,
            self._lazy.loaded,
            self.voice,
            None if installed and ready else _missing_detail(installed, ready),
        )

    def _load(self) -> Any:
        from piper_tts import PiperVoice

        return PiperVoice.load(self.path)

    def _run(self, text: str) -> bytes:
        voice = self._lazy.get(self._load)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wav:
            voice.synthesize_wav(text, wav)
        return buf.getvalue()

    async def synthesize(self, text: str) -> bytes:
        _require(self.status())
        return await anyio.to_thread.run_sync(self._run, text)

    def unload_if_idle(self) -> bool:
        return self._lazy.unload_if_idle()


class OpenWakeWord:
    """Each listening session (one open browser tab) gets its own small model, freed when it closes."""

    def __init__(self, settings: Settings) -> None:
        self.word = settings.wake_word
        self.threshold = settings.wake_threshold
        self.dir = settings.effective_voice_model_dir / "openwakeword"
        self.active = 0

    def _model_file(self) -> Path | None:
        matches = sorted(self.dir.glob(f"{self.word}*.onnx"))
        return matches[-1] if matches else None

    def status(self) -> EngineStatus:
        installed = _installed("openwakeword")
        ready = (
            self._model_file() is not None
            and (self.dir / "melspectrogram.onnx").is_file()
            and (self.dir / "embedding_model.onnx").is_file()
        )
        return EngineStatus(
            "wake",
            "Wake word (openWakeWord)",
            installed,
            ready,
            self.active > 0,
            self.word,
            None if installed and ready else _missing_detail(installed, ready),
        )

    def new_stream(self) -> WakeStream:
        """Blocking (loads a model): call from a worker thread."""
        _require(self.status())
        from openwakeword.model import Model

        model = Model(
            wakeword_models=[str(self._model_file())],
            inference_framework="onnx",
            melspec_model_path=str(self.dir / "melspectrogram.onnx"),
            embedding_model_path=str(self.dir / "embedding_model.onnx"),
        )
        self.active += 1
        return _OwwStream(model, self.threshold, self)

    def unload_if_idle(self) -> bool:
        return False  # nothing is cached between sessions


class _OwwStream:
    def __init__(self, model: Any, threshold: float, owner: OpenWakeWord) -> None:
        self.model = model
        self.threshold = threshold
        self.owner = owner
        self._buf = b""
        self._cooldown_until = 0.0

    def feed(self, pcm16: bytes) -> float | None:
        """Blocking (runs inference): call from a worker thread."""
        import numpy as np

        self._buf += pcm16
        frame_bytes = WAKE_FRAME_SAMPLES * 2
        best: float | None = None
        while len(self._buf) >= frame_bytes:
            frame, self._buf = self._buf[:frame_bytes], self._buf[frame_bytes:]
            scores = self.model.predict(np.frombuffer(frame, dtype="<i2"))
            score = float(max(scores.values())) if scores else 0.0
            now = time.monotonic()
            if score >= self.threshold and now >= self._cooldown_until:
                self._cooldown_until = now + 2.0
                self.model.reset()
                best = max(best or 0.0, score)
        return best

    def close(self) -> None:
        self.owner.active = max(0, self.owner.active - 1)
        self.model = None


# ------------------------------------------------------------------------------- test-only engines


def silent_wav(seconds: float = 0.3, rate: int = 16_000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        # A quiet 440 Hz tone rather than pure silence, so players report a real duration.
        frames = b"".join(
            struct.pack("<h", int(800 * math.sin(2 * math.pi * 440 * i / rate)))
            for i in range(int(seconds * rate))
        )
        wav.writeframes(frames)
    return buf.getvalue()


class FakeSTT:
    """TEST ONLY. Returns a scripted transcript so browser tests need no model or microphone audio."""

    TRANSCRIPT = "What time is it?"

    def status(self) -> EngineStatus:
        return EngineStatus("stt", "Speech to text (scripted test engine)", True, True, True, "scripted")

    async def transcribe(self, audio: bytes) -> Transcript:
        if len(audio) < 100:
            raise AudioRejected("The recording is empty.")
        return Transcript(self.TRANSCRIPT, "en", 1.0)

    def unload_if_idle(self) -> bool:
        return False


class FakeTTS:
    """TEST ONLY. Returns a short tone instead of speech."""

    def status(self) -> EngineStatus:
        return EngineStatus("tts", "Text to speech (scripted test engine)", True, True, True, "scripted")

    async def synthesize(self, text: str) -> bytes:
        return silent_wav()

    def unload_if_idle(self) -> bool:
        return False


class _FakeWakeStream:
    def __init__(self) -> None:
        self.received = 0
        self.fired = False

    def feed(self, pcm16: bytes) -> float | None:
        self.received += len(pcm16)
        if not self.fired and self.received >= WAKE_SAMPLE_RATE * 2:  # one second of audio
            self.fired = True
            return 0.99
        return None

    def close(self) -> None:
        pass


class FakeWake:
    """TEST ONLY. "Hears" the wake word once after one second of audio."""

    def status(self) -> EngineStatus:
        return EngineStatus("wake", "Wake word (scripted test engine)", True, True, True, "scripted")

    def new_stream(self) -> WakeStream:
        return _FakeWakeStream()

    def unload_if_idle(self) -> bool:
        return False


# ---------------------------------------------------------------------------------------- service


class VoiceService:
    def __init__(self, stt: SpeechToText, tts: TextToSpeech, wake: WakeWord) -> None:
        self.stt = stt
        self.tts = tts
        self.wake = wake
        self._reaper: asyncio.Task[None] | None = None

    @classmethod
    def from_settings(cls, settings: Settings) -> VoiceService:
        if settings.voice_fake:
            return cls(FakeSTT(), FakeTTS(), FakeWake())
        return cls(WhisperSTT(settings), PiperTTS(settings), OpenWakeWord(settings))

    def statuses(self) -> list[EngineStatus]:
        return [self.stt.status(), self.tts.status(), self.wake.status()]

    def start(self) -> None:
        self._reaper = asyncio.create_task(self._reap())

    async def stop(self) -> None:
        if self._reaper:
            self._reaper.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._reaper

    async def _reap(self) -> None:
        while True:
            await asyncio.sleep(30)
            for engine in (self.stt, self.tts, self.wake):
                if engine.unload_if_idle():
                    log.info("voice_model_unloaded", engine=type(engine).__name__)


def _missing_detail(installed: bool, model_ready: bool) -> str:
    if not installed:
        return 'Not installed. Run: pip install -e ".[voice]" in apps/api'
    return "Model not downloaded. Run: python -m jarvis.modules.voice download"


def _require(status: EngineStatus) -> None:
    if not status.ready:
        raise VoiceUnavailable(f"{status.name}: {status.detail}")

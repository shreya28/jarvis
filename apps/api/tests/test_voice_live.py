"""Live check of the real local voice engines. Skipped unless the models are downloaded.

python -m jarvis.modules.voice download     # once
pytest -m live tests/test_voice_live.py
"""

from __future__ import annotations

import io
import wave

import pytest

from jarvis.core.config import get_settings
from jarvis.modules.voice.engines import VoiceService

pytestmark = pytest.mark.live

SERVICE = VoiceService.from_settings(get_settings().model_copy(update={"voice_fake": False}))
READY = all(s.ready for s in SERVICE.statuses())


@pytest.mark.skipif(not READY, reason="voice models not downloaded")
async def test_speech_round_trip_and_wake_word() -> None:
    import numpy as np

    wav = await SERVICE.tts.synthesize("Remind me to water the plants.")
    assert wav[:4] == b"RIFF"
    transcript = await SERVICE.stt.transcribe(wav)
    words = transcript.text.lower()
    assert "water" in words and "plants" in words, transcript.text

    wake_wav = await SERVICE.tts.synthesize("Hey Jarvis!")
    with wave.open(io.BytesIO(wake_wav)) as w:
        rate = w.getframerate()
        pcm = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
    idx = np.linspace(0, len(pcm) - 1, int(len(pcm) * 16000 / rate)).astype(int)
    silence = np.zeros(16000, "<i2")
    audio = np.concatenate([silence, pcm[idx].astype("<i2"), silence]).tobytes()
    stream = SERVICE.wake.new_stream()
    try:
        scores = [stream.feed(audio[i : i + 2560]) for i in range(0, len(audio), 2560)]
    finally:
        stream.close()
    assert any(scores), "wake word not detected"

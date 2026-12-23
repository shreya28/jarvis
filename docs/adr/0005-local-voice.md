# ADR 0005 — Local voice engines, loaded on demand

- **Status:** Accepted (2026-12-23, Phase 4)

## Context

JARVIS needs push-to-talk, spoken replies and a wake word. Requirements: private by default, no keys,
works offline, and runs on a modest Windows PC where free memory is often below 1 GB.

## Decision

1. **Engines (all local, CPU):** faster-whisper `base.en` (int8) for speech to text, Piper for speech,
   openWakeWord (ONNX) for "Hey JARVIS". They ship as an optional `[voice]` extra so the API installs and
   runs without them, and reports voice as "not installed" instead of failing.
2. **No downloads at request time.** Models are fetched only by `python -m jarvis.modules.voice download`
   from the projects' official releases (Hugging Face `Systran/faster-whisper-*`, `rhasspy/piper-voices`;
   GitHub `dscripka/openWakeWord`) into `data/models`, which git ignores. Status says plainly what is missing.
3. **Memory:** speech-to-text and speech models load on first use (in a worker thread) and unload after
   `JARVIS_VOICE_IDLE_UNLOAD_SECONDS` (default 300). The wake word keeps one small model per listening
   tab, freed when the tab stops listening.
4. **Transport:** push-to-talk uploads the finished recording (the browser's own WebM/Opus; PyAV decodes it),
   because a whole-utterance pass is more accurate and much simpler than streaming recognition. Spoken replies
   return WAV. Only the wake word streams: 16 kHz 16-bit PCM over a WebSocket, resampled in an AudioWorklet.
   The access token is sent as the first WebSocket message, never in the URL (URLs end up in logs).
5. **Privacy:** audio stays in memory and is never written to disk or logged (only sizes and durations).
   The browser stops the microphone tracks as soon as capture ends, and a red "Mic on" badge with one-click
   mute is shown whenever any capture is active. The wake word is off by default.
6. **Testing:** scripted engines (`JARVIS_VOICE_FAKE`) exist for automated tests only; settings validation
   refuses them unless `JARVIS_ENV=test`. A separate live test runs the real models when they are present.

## Consequences

- Works offline with no accounts. First use after idle is slow on a low-memory PC (measured on this
  machine: ~10 s to load Whisper, ~8 s for Piper; warm transcription of a 4 s clip ~10 s under heavy memory
  pressure). `tiny.en` trades accuracy for speed.
- English is the default; other languages need a multilingual Whisper model and a matching Piper voice.
- Wake-word streaming costs CPU and network on the local machine while enabled, which is why it is opt-in.
- Cloud speech services can be added later behind the same `SpeechToText` / `TextToSpeech` interfaces.

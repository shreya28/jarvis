# Phase 04 — Voice

- **Status:** ✅ Complete (2026-12-23)
- **Version:** 0.4.0
- **Design record:** [ADR 0005 — local voice engines, loaded on demand](../adr/0005-local-voice.md)

## Implemented

### Engines (`apps/api/src/jarvis/modules/voice/`)
| Engine | Library and model | Status on this machine |
|---|---|---|
| Speech to text | faster-whisper 1.2, `base.en` int8 on CPU (~141 MB) | **Working**: real round trip transcribed exactly |
| Text to speech | Piper 1.9, `en_GB-alan-medium` (~61 MB) | **Working** |
| Wake word | openWakeWord 0.6, `hey_jarvis` ONNX (~5 MB) | **Working** on synthesised speech (score 0.75, 0 false triggers on silence) |

- Optional install: `pip install -e ".[voice]"`. Without it the API still runs and says voice is not installed.
- `python -m jarvis.modules.voice status | download [--only stt|tts|wake] | remove`. Nothing is downloaded while serving.
- Models load on first use in a worker thread and unload after 5 idle minutes. Audio is never stored or logged.

### API
| Endpoint | Purpose |
|---|---|
| `GET /api/v1/voice/status` | Each engine: installed, model downloaded, loaded, and what to do if not |
| `POST /api/v1/voice/transcribe` | Raw recording (WebM/Ogg/WAV/MP4) → text. 10 MB / 120 s max, 20 per minute |
| `POST /api/v1/voice/speak` | Text (≤ 1,000 characters) → WAV. 120 per minute |
| `WS /api/v1/voice/wake` | Wake-word stream: token as first message, origin check, 64 KB frame limit, 4 h session limit |

- Settings gained `speak_replies` (voice / always / never), `voice_auto_send`, `wake_word_enabled` (off by default).
- Config: `JARVIS_STT_MODEL`, `JARVIS_TTS_VOICE` (validated name), `JARVIS_WAKE_WORD`, `JARVIS_WAKE_THRESHOLD`, `JARVIS_VOICE_IDLE_UNLOAD_SECONDS`, `JARVIS_VOICE_MODEL_DIR`.

### Web
- **Mic button** in the composer: hold to talk (release sends) or click to start and click to stop; Enter/Space work from the keyboard; Esc cancels. Accidental taps under 0.5 s explain themselves instead of sending.
- **Spoken replies** when you spoke (or always / never), with Markdown and code stripped; starting to talk, Esc, or **Stop speaking** cuts speech off (barge-in).
- **Wake word** (optional): "Hey JARVIS" opens the chat and records hands-free until you stop talking.
- **Privacy indicator:** a red "Mic on" badge in the top bar whenever the microphone is open; one click stops all capture.
- **Settings → Voice:** engine status, Test voice, read-aloud mode, auto-send, wake word, microphone choice (saved per browser).
- Visualiser: listening while recording, processing while transcribing, speaking while reading aloud.

## Tests

| Suite | Total | Passed | Failed | Notes |
|---|---|---|---|---|
| API pytest | 110 | 110 | 0 | +24: status honesty, 503/413/415/422/429, speak validation, preferences, wake socket (bad token, timeout, foreign origin, revoked session, missing model, detection, oversized frame, same origin through the web proxy), fake-engine guard, voice-name validation, idle unload, live voice round trip |
| `next build` | 1 | 1 | 0 | 12 routes |
| Web vitest | 39 | 39 | 0 | +7: speakable text, recording format choice, worklet resampler (48 k and 44.1 k → 16 k, clipping) |
| Playwright E2E (desktop + Pixel 7) | 59 | 57 | 0 | 2 skipped by design (1 earlier; wake word on phones). +10 voice tests |

Pip-audit: no known vulnerabilities (voice packages included).

**GitHub CI:** run 51292996592 on `ba768af`. All 4 jobs passed (secret scan, API, web, end-to-end). The first push (`b87c9df`) failed the API job on the origin issue described below.

The browser tests use Chromium's simulated microphone and scripted test-only voice engines. They prove the wiring (recording, upload, indicator, mute, wake socket through the Next.js proxy, spoken reply request), not recognition quality. Recognition quality is covered by the live test with the real models.

## Errors found and fixed

1. The wake-word download timed out half way; the downloader then skipped files because it checks for the `.tflite` copies, which the first version deleted. The `.tflite` files are now kept, so re-running `download` resumes correctly.
2. A very quick tap on the mic produced an empty recording and a blunt server error. Taps under 0.5 s now show a helpful message and nothing is uploaded.
3. Test settings now point voice at an empty folder, so the suite never loads real models by accident.
4. **Caught by CI:** the wake-word origin check passed locally only because the local `.env` lists the web address as an allowed origin. Behind the Next.js proxy the API sees its own address as Host, so a setup without that line would refuse the wake word. The check now also accepts `X-Forwarded-Host` (browsers cannot set it, so cross-site pages are still refused), and the tests no longer depend on `.env`.
5. A unit test slept 10 ms on a clock that ticks every ~15 ms on Windows; it now waits 50 ms.

## Known issues

- **Not tried with your real microphone yet.** Real speech recognition was verified with synthesised speech and WebM/Opus encoding on this PC; the browser flow was verified with a simulated microphone.
- **Speed on this PC:** with about 0.8 GB free memory, the first transcription after idle takes ~20 s (model load) and later ones ~10 s for a short sentence. `JARVIS_STT_MODEL=tiny.en` is faster but less accurate.
- Wake word is English "Hey JARVIS" only and is a desktop feature in this phase.
- Firefox and Safari were not tested (the automated suite uses Chromium).

## Security status

- All voice endpoints require sign-in; the WebSocket checks the token, live session and origin before listening.
- Upload, text, frame and duration limits plus per-user rate limits.
- Audio is processed in memory only. Microphone tracks are stopped when capture ends; the indicator is always visible while capturing.
- Test-only engines are refused outside `JARVIS_ENV=test`. Voice names are validated before being used in file paths.

# Changelog

All notable changes. Format based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow SemVer.

## [0.4.0] — 2026-12-23

### Added — Phase 4 (voice)
- Local voice engines behind an optional `[voice]` extra: faster-whisper speech-to-text, Piper text-to-speech, openWakeWord wake word. Models are downloaded only by `python -m jarvis.modules.voice download`, load on first use and unload when idle. See ADR 0005.
- API: `GET /voice/status`, `POST /voice/transcribe` (10 MB, 120 s, rate-limited), `POST /voice/speak` (1,000 characters, rate-limited), WebSocket `/voice/wake` (token as first message, origin check, frame and duration limits).
- Settings: read replies aloud (when I speak / always / never), send as soon as I stop talking, wake word.
- Web: mic button with hold-to-talk or click-to-toggle, Esc to cancel, spoken replies with barge-in and a Stop speaking button, hands-free recording after the wake word, Settings → Voice (engine status, test voice, microphone choice), and a red “Mic on” indicator with one-click mute.
- Scripted test-only voice engines (`JARVIS_VOICE_FAKE`, refused outside `JARVIS_ENV=test`); Chromium fake microphone in Playwright; live voice test.

### Changed
- Content Security Policy allows `blob:` media for spoken replies.

## [0.3.0] — 2026-12-23

### Added — Phase 3 (conversational engine)
- Model providers through one OpenAI-compatible streaming client: Ollama (local, working), Google Gemini, OpenRouter and xAI Grok (built; activate by adding your own key to `.env`). See ADR 0004.
- Engine with model fallback (unavailable models only, before any text streams), read-only tool calling (time, recent activity, unread notifications; max 4 rounds), token counts and honest cost (reported or owner-priced only).
- Conversations API with streamed replies (Server-Sent Events), search, rename, delete, per-conversation model, rate limit, and saving partial replies when stopped; `GET /llm/providers`, `GET /llm/usage`; migration `b8c6797cfe42`.
- Settings: default model and up to three fallbacks.
- Web: conversation workspace (streaming Markdown, visualiser states, tool and fallback indicators, tokens and cost, stop, retry, copy, rename, confirmed delete, phone layout), Settings → Models with usage, live provider status on Integrations.
- Scripted test-only model server for browser tests and CI; live Ollama test (skipped when Ollama is not running).

### Fixed
- Invalid merged settings now return 422 instead of 500.
- `scripts/e2e.ps1` no longer aborts when its output is redirected.

## [0.2.0] — 2026-12-23

### Added — Phase 2 (visual foundation)
- API: notifications (list, mark read, mark all), activity history (paged, filtered), server-side user settings, session list and per-device revoke; migration `3880a144e813`.
- Real-event notifications for owner setup and refresh-token reuse.
- `python -m jarvis.devtools reset-test-db` (test database only).
- Web: app shell with sidebar, mobile drawer, top bar, Ctrl+K command palette, JARVIS visualiser (7 states, reduced-motion still frame), command centre, activity, notifications, settings, integrations, and honest pages for conversations, agents and memory.
- Playwright + axe end-to-end suite (desktop and mobile, both themes, four widths); `scripts/e2e.ps1`; CI end-to-end job.

### Changed
- Light theme accent, success and warning colours darkened to meet WCAG AA.

## [0.1.0] — 2026-12-23

### Added — Phase 0 (foundation planning)
- Repository structure, architecture, system design, roadmap, security policy, testing strategy, contributing guide, ADRs, progress tracking.

### Added — Phase 1 (core platform)
- FastAPI modular monolith with app factory, `/api/v1` versioning, pydantic-settings configuration with production guard.
- Structured JSON logging (structlog) with request IDs and secret redaction; security headers.
- RFC 9457 problem+json error model.
- PostgreSQL 17 + pgvector, async SQLAlchemy 2, Alembic migrations (users, sessions, audit_events).
- Redis client and fail-closed login rate limiter.
- Auth: owner bootstrap, register/login/refresh/logout/logout-all/me, Argon2id, rotating refresh tokens with reuse detection, audit events.
- `/health/live`, `/health/ready` (Postgres + Redis), `/api/v1/system/info`.
- Next.js 16 web app: setup, sign-in, dashboard with live readiness, dark/light themes, accessible forms.
- Docker Compose (Postgres, Redis, optional API + web images), PowerShell setup/dev/test scripts, GitHub Actions CI.

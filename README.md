# JARVIS — Personal AI Operating System

JARVIS is a personal AI operating system: a local-first core that will understand, remember, research, build and act on the owner's behalf — with every consequential action gated by explicit approval.

> **Status (2026-12-24): Phase 5 — Long-term memory complete.** Chat with JARVIS using a local Ollama model (offline, free), by typing or by voice. It now remembers what you tell it about yourself, shows which memories each reply used, and lets you see, edit, export or erase everything on the Memory page. Gemini, OpenRouter and xAI Grok switch on when you add your own API key to `.env`. Agents and the service integrations are **planned, not built yet**. See the [roadmap](docs/DEVELOPMENT_ROADMAP.md) and [live progress](docs/progress/MASTER_PROGRESS.md).

## What works today

- **API** (FastAPI, Python 3.11): versioned `/api/v1`, owner bootstrap, Argon2id passwords, 15-minute access tokens, rotating refresh tokens with theft detection, login rate limiting, audit log, problem+json errors with request IDs, structured JSON logs, `/health/live` and `/health/ready`.
- **Database**: PostgreSQL 17 + pgvector with Alembic migrations; Redis 7.4.
- **Conversation**: streaming chat with Markdown replies, model choice per conversation, automatic fallback, read-only tools (time, activity, notifications), token and cost tracking, stop/retry, search, rename and confirmed delete.
- **Memory**: learns lasting facts from what you say (never secrets), hybrid search by meaning and keyword with local embeddings, versioned history with sources, procedures, past-conversation search, encrypted export/import, and database backups that are checked by restoring them.
- **Voice**: push-to-talk (hold or click the mic), local speech-to-text (faster-whisper), spoken replies (Piper) you can interrupt, optional wake word (openWakeWord), microphone choice, and a red “Mic on” indicator with one-click mute whenever the microphone is open.
- **Web** (Next.js 16, React 19, Tailwind 4): setup, sign-in, command centre with the animated JARVIS visualiser, activity history, notifications, settings (synced to the server), session management, Ctrl+K command palette; dark and light themes; WCAG AA checked with axe; works from 375 px phones to 1920 px screens.
- **Tests**: 139 backend tests (unit + integration against real Postgres/Redis, migration cycle/drift, a memory recall benchmark, and live checks of the local model, voice engines and backup restore), 41 frontend unit tests, 63 end-to-end browser tests (Playwright + axe, desktop and mobile, with scripted test-only model and voice engines), production build, CI on GitHub Actions.

Run the browser tests with `scripts\e2e.ps1` (it uses the separate test database; stop the dev API first).

## Quick start (Windows)

Requirements: Docker Desktop, Python 3.11 (`py -3.11`), Node.js 24, Git.

```powershell
git clone https://github.com/shreya28/jarvis.git
cd jarvis
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1   # creates .env with random secrets, starts DBs, installs deps, migrates
powershell -ExecutionPolicy Bypass -File scripts\dev.ps1     # starts API (8040) and web (3040)
```

Open http://127.0.0.1:3040 and create the owner account. Only the first account can self-register.

Run every check the CI runs:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\test-all.ps1
```

### Fully containerised (optional)

```powershell
docker compose -f infra/docker/compose.yaml --env-file .env --profile app up -d --build
```

## Using AI models

- **Local (default, free, private):** install [Ollama](https://ollama.com), then `ollama pull granite4.1:3b` (or any chat model). JARVIS finds it automatically at `OLLAMA_BASE_URL`.
- **Cloud (optional):** put your own key in `.env`: `GEMINI_API_KEY`, `OPENROUTER_API_KEY` or `XAI_API_KEY`. Restart the API. **Settings → Models** shows each provider's status and lets you pick a default and fallbacks.
- **Costs:** shown only when the provider reports them, or if you set prices in `JARVIS_MODEL_PRICES` (see `.env.example`).

## Using voice

1. Install the voice engines once: `cd apps\api` then `.venv\Scripts\pip install -e ".[voice]"`.
2. Download the models once (about 210 MB, saved in `data\models`, never committed): `.venv\Scripts\python -m jarvis.modules.voice download`.
3. Restart the API. **Settings → Voice** shows each engine as Ready, lets you test the voice, choose a microphone, and switch on the wake word.
4. In a conversation, hold the mic button while you speak (or click once to start and again to stop). Press Esc to cancel, or to stop JARVIS talking.

Everything runs on this PC; audio is processed in memory and not stored. On a PC with little free memory the first transcription takes longer while the model loads; `JARVIS_STT_MODEL=tiny.en` is faster but less accurate.

## Using memory

1. Pull the local embedding model once: `ollama pull nomic-embed-text:v1.5` (about 270 MB). Without it memory still works, with keyword search only.
2. Talk normally. When you say something lasting about yourself (“I live in Chennai”), JARVIS learns it in the background. Each reply shows **Used N memories** so you can see what it relied on.
3. The **Memory** page lists everything it knows, where each memory came from, and its full history. Add, edit, pin (always use), delete, search by meaning or keyword, search past conversations, keep step-by-step procedures, and export or import an encrypted file. **Timeline** shows what it learned and when; **Connections** shows the people, projects and places your memories mention, and clicking one lists its memories. Memories can carry a date (“when it happened”).
4. **Memory → Controls & backup** turns learning or memory use off, and erases everything after a typed confirmation.

JARVIS refuses to store passwords, PINs, OTPs, card, bank or ID numbers, even if asked.

## Backups

```powershell
powershell -ExecutionPolicy Bypass -File scripts\backup.ps1
```

Each run dumps the database to `backups\` (git-ignored), writes a checksum manifest, then proves the backup restores by loading it into a scratch database and comparing row counts. It keeps the newest 14. Set `JARVIS_BACKUP_PASSPHRASE` to encrypt backups and `JARVIS_BACKUP_COPY_DIR` (for example an external drive) for a second copy. A third, off-site copy is up to you.

To run it nightly, open Task Scheduler and create a daily task that runs `powershell.exe` with the arguments `-ExecutionPolicy Bypass -File "<repo>\scripts\backup.ps1"` (Docker Desktop must be running at that time).

## Ports (all bound to 127.0.0.1)

| Service | Port |
|---|---|
| Web | 3040 |
| API (+ `/docs` in development) | 8040 |
| PostgreSQL | 5462 |
| Redis | 6389 |

## Repository map

```
apps/api      FastAPI modular monolith (src/jarvis/{core,db,modules}), Alembic migrations, tests
apps/web      Next.js dashboard
apps/desktop  Electron shell (Phase 10, planned)
apps/mobile   Expo companion (Phase 17, planned)
workers/      background workers (planned)
infra/docker  compose file and database init
scripts/      setup / dev / test-all PowerShell scripts
docs/         architecture, system design, roadmap, testing strategy, ADRs, progress tracking
```

## Documentation

- [Architecture](docs/ARCHITECTURE.md) · [System design](docs/SYSTEM_DESIGN.md) · [Roadmap](docs/DEVELOPMENT_ROADMAP.md)
- [Testing strategy](docs/TESTING_STRATEGY.md) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md)
- [Architecture decisions](docs/adr/) · [Progress](docs/progress/MASTER_PROGRESS.md)

## Licence

Private project. [CONFIRM: licence] — no licence has been chosen yet.

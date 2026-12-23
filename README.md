# JARVIS — Personal AI Operating System

JARVIS is a personal AI operating system: a local-first core that will understand, remember, research, build and act on the owner's behalf — with every consequential action gated by explicit approval.

> **Status (2026-12-23): Phase 3 — Conversational engine complete.** You can chat with JARVIS using a local Ollama model (works offline, free). Gemini, OpenRouter and xAI Grok are built in and switch on when you add your own API key to `.env`. Voice, long-term memory, agents and the service integrations are **planned, not built yet**. See the [roadmap](docs/DEVELOPMENT_ROADMAP.md) and [live progress](docs/progress/MASTER_PROGRESS.md).

## What works today

- **API** (FastAPI, Python 3.11): versioned `/api/v1`, owner bootstrap, Argon2id passwords, 15-minute access tokens, rotating refresh tokens with theft detection, login rate limiting, audit log, problem+json errors with request IDs, structured JSON logs, `/health/live` and `/health/ready`.
- **Database**: PostgreSQL 17 + pgvector with Alembic migrations; Redis 7.4.
- **Conversation**: streaming chat with Markdown replies, model choice per conversation, automatic fallback, read-only tools (time, activity, notifications), token and cost tracking, stop/retry, search, rename and confirmed delete.
- **Web** (Next.js 16, React 19, Tailwind 4): setup, sign-in, command centre with the animated JARVIS visualiser, activity history, notifications, settings (synced to the server), session management, Ctrl+K command palette; dark and light themes; WCAG AA checked with axe; works from 375 px phones to 1920 px screens.
- **Tests**: 86 backend tests (unit + integration against real Postgres/Redis, migration cycle/drift, and a live local-model check), 32 frontend unit tests, 48 end-to-end browser tests (Playwright + axe, desktop and mobile, with a scripted test-only model server), production build, CI on GitHub Actions.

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

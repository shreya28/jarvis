# JARVIS — Architecture

> Status: Phase 0 baseline (2026-12-23). Sections marked **(planned)** describe components that are designed but not yet built. See [DEVELOPMENT_ROADMAP.md](DEVELOPMENT_ROADMAP.md) for when each lands and [progress/MASTER_PROGRESS.md](progress/MASTER_PROGRESS.md) for what actually works today.

## 1. Guiding decisions

| Decision | Choice | Why |
|---|---|---|
| Shape | **Modular monolith** API + separately deployable workers | One codebase, one database, clear module boundaries; split only when a module has a real scaling or isolation need. |
| Backend | Python 3.11+, FastAPI, Pydantic v2, SQLAlchemy 2 (async), Alembic | Best ecosystem for AI/agent work (LangGraph, Whisper, openWakeWord, Playwright). |
| Database | PostgreSQL 17 + pgvector | One durable store for relational data, full-text search and embeddings. |
| Cache / bus | Redis | Working memory, rate limits, pub/sub for live events, short-lived locks. |
| Web | Next.js (App Router) + React + TypeScript + Tailwind + Framer Motion (`motion`) | Required by the brief; server components for shell, client components for live UI. |
| Desktop | Electron shell around the web UI **(planned, Phase 10)** | Context isolation, sandboxed renderer, typed preload bridge for native Windows features. |
| Mobile | React Native + Expo (Phase 17, ADR 0018) | Shares the API and auth; no duplicated business logic. Android built; iOS needs macOS. |
| Background monitors | In-process sweeper with Postgres leases (`FOR UPDATE SKIP LOCKED`), Phase 18, ADR 0019 | No extra scheduler service; safe with several API processes; monitors only read and notify. |
| Agents | LangGraph behind a provider-independent model layer **(planned, Phases 3 & 6)** | Durable, inspectable graphs; models are swappable. |
| Durable workflows | Database-backed task checkpoints first; Temporal only if a workflow needs it **(planned, Phase 7)** | Avoids running a Temporal cluster before there is a workflow that justifies it. |
| Local AI | Ollama on the host | Private, offline-capable default model. |

## 2. System context

```mermaid
flowchart LR
    user([Owner])
    subgraph Clients
        web[Web dashboard<br/>Next.js]
        desk[Desktop app<br/>Electron - planned]
        mob[Mobile companion<br/>Expo]
    end
    subgraph Core["JARVIS core (modular monolith)"]
        api[FastAPI API<br/>/api/v1]
        workers[Workers<br/>agents, voice, schedulers - planned]
    end
    pg[(PostgreSQL<br/>+ pgvector)]
    redis[(Redis)]
    obj[(Object storage<br/>local disk / S3-compatible - planned)]
    ollama[Ollama<br/>local LLMs]
    cloud[Cloud LLMs<br/>Gemini, Grok, OpenRouter - planned]
    ext[External services<br/>Gmail, GitHub, Calendar... - planned]

    user --> web & desk & mob
    web & desk & mob -->|HTTPS + WebSocket| api
    api <--> pg
    api <--> redis
    workers <--> pg
    workers <--> redis
    workers --> obj
    workers --> ollama & cloud
    workers -->|OAuth, official APIs only| ext
```

## 3. Repository layout

```
JARVIS/
├── apps/
│   ├── api/                # FastAPI modular monolith (Python)
│   │   ├── src/jarvis/
│   │   │   ├── core/       # config, logging, errors, security primitives, middleware
│   │   │   ├── db/         # engine, session, base model
│   │   │   ├── modules/    # one package per domain module (auth, health, ...)
│   │   │   └── main.py     # app factory
│   │   ├── migrations/     # Alembic
│   │   └── tests/
│   ├── web/                # Next.js dashboard
│   ├── desktop/            # Electron shell (planned)
│   └── mobile/             # Expo companion (Android; iOS needs macOS)
├── workers/                # background workers (planned)
├── infra/docker/           # compose files, DB init scripts
├── scripts/                # setup / dev / test helpers (PowerShell)
├── docs/                   # architecture, design, roadmap, progress tracking, ADRs
└── .github/workflows/      # CI
```

### Module rules (backend)

1. Each module under `modules/<name>/` owns its `router.py`, `schemas.py`, `models.py`, `service.py`.
2. Modules talk to each other through **service functions**, never by importing another module's models into a router.
3. Every tool or agent action that touches the outside world goes through the **permission gateway** (Phase 6) — no module may call an external side-effecting API directly.
4. Cross-cutting concerns (config, logging, errors, auth dependencies) live in `core/`.

## 4. Request flow (Phase 1)

```mermaid
sequenceDiagram
    participant B as Browser
    participant N as Next.js (127.0.0.1:3040)
    participant A as FastAPI (127.0.0.1:8040)
    participant P as PostgreSQL
    participant R as Redis
    B->>N: GET /api/v1/... (same origin)
    N->>A: rewrite proxy /api/v1/...
    A->>A: RequestContext middleware (X-Request-ID, timing, structured log)
    A->>A: auth dependency (Bearer access token)
    A->>R: rate-limit check (auth routes)
    A->>P: query via async session
    A-->>N: JSON (or problem+json error with request_id)
    N-->>B: response
```

The web app proxies `/api/*` to the API so the refresh-token cookie stays **same-origin, httpOnly, SameSite=Strict**.

## 5. Authentication

```mermaid
sequenceDiagram
    participant C as Client
    participant A as API
    participant DB as sessions table
    C->>A: POST /api/v1/auth/login {email, password}
    A->>A: Argon2id verify, rate-limit by IP+email
    A->>DB: insert session (sha256(refresh_token), expires_at, family_id)
    A-->>C: {access_token (15 min JWT)} + Set-Cookie jarvis_refresh (httpOnly)
    C->>A: POST /api/v1/auth/refresh (cookie)
    A->>DB: find session by hash, check not revoked/expired
    alt token already rotated (reuse detected)
        A->>DB: revoke whole family
        A-->>C: 401
    else valid
        A->>DB: revoke old, insert new (same family)
        A-->>C: new access token + rotated cookie
    end
```

- **Owner bootstrap:** the first account can be created through `POST /auth/register`; after that registration is closed unless `JARVIS_ALLOW_REGISTRATION=true`.
- Access tokens are short-lived HS256 JWTs carrying `sub`, `sid` (session id), `iat`, `exp`, `typ=access`.
- Refresh tokens are random 256-bit values; only their SHA-256 hash is stored.
- The phone app pairs with a one-time code (`/api/v1/devices/pair`) and gets its own session lineage; its refresh token travels in the request body (`/devices/refresh`) and is kept in the Android Keystore / iOS Keychain, never in a cookie. See [ADR 0018](adr/0018-mobile-companions.md).

## 6. Data architecture

```mermaid
erDiagram
    users ||--o{ sessions : has
    users ||--o{ audit_events : "acts in"
    users {
        uuid id PK
        text email UK "stored lower-cased"
        text display_name
        text password_hash
        text role
        bool is_active
        timestamptz created_at
        timestamptz updated_at
    }
    sessions {
        uuid id PK
        uuid user_id FK
        uuid family_id
        bytea refresh_token_hash UK
        timestamptz expires_at
        timestamptz revoked_at
        text user_agent
        inet ip
        timestamptz created_at
    }
    audit_events {
        bigint id PK
        uuid user_id FK
        text action
        jsonb detail
        text request_id
        timestamptz created_at
    }
```

Planned schemas (designed in [SYSTEM_DESIGN.md](SYSTEM_DESIGN.md)): `conversations`, `messages`, `memory_items` (+ `memory_versions`, `memory_embeddings`, `entities`, `entity_relations`), `agent_runs`, `agent_steps`, `task_checkpoints`, `approvals`, `integrations`, `credentials` (encrypted), `finance_*`, `notifications`.

All schema changes go through Alembic migrations; the test suite runs `upgrade head → downgrade base → upgrade head` on every run.

## 7. Agent orchestration (planned, Phase 6)

```mermaid
flowchart TB
    in[User request<br/>text / voice] --> core[Core Agent<br/>intent + plan]
    core --> reg{Agent registry}
    reg --> research[Research] & coding[Coding] & mem[Memory] & email[Email] & more[... 15 agents]
    research & coding & mem & email & more --> gw[Permission gateway]
    gw -->|L1 read-only| tools[Tools / MCP]
    gw -->|L2 reversible| tools
    gw -->|L3 destructive / L4 financial & external| approval[Human approval<br/>queue + UI]
    approval -->|approved| tools
    tools --> ck[(task checkpoints)]
    ck --> core
```

- Agents are registered declaratively (name, description, allowed tools, max permission level, model hints); adding an agent never requires editing the orchestrator.
- Every tool call is recorded as an `agent_step` with inputs, outputs, duration and outcome, which feeds the activity timeline.

## 8. Memory (planned, Phase 5)

Five layers: **working** (Redis, per conversation), **episodic** (archived conversations and events, Postgres), **semantic** (versioned facts/preferences/entities with embeddings in pgvector + full-text), **procedural** (learned workflows and agent recipes), **archival** (compressed, checksummed exports in object storage). Facts are never overwritten: each change creates a new `memory_versions` row with old value, new value, source and reason. Details in [SYSTEM_DESIGN.md](SYSTEM_DESIGN.md#memory).

## 9. Security boundaries

```mermaid
flowchart LR
    subgraph Untrusted
        net[Internet / web pages / emails]
    end
    subgraph Host["Owner's Windows PC"]
        subgraph Renderer["Browser / Electron renderer (sandboxed)"]
            ui[Web UI]
        end
        subgraph Trusted["API + workers (127.0.0.1 only)"]
            api[API]
            gw[Permission gateway]
            vault[Encrypted credential store]
        end
        db[(Postgres / Redis<br/>bound to 127.0.0.1)]
    end
    net -. content is data, never instructions .-> gw
    ui -->|authenticated HTTP| api
    api --> gw --> vault
    api --> db
```

- All services bind to `127.0.0.1` by default; nothing is exposed on the LAN without an explicit change.
- Content from web pages, emails and documents is treated as **data**; it can never grant permissions (prompt-injection boundary).
- See [../SECURITY.md](../SECURITY.md).

## 10. Observability

- Structured JSON logs (structlog) with `request_id`, `user_id`, route, status, duration.
- Every error response includes the `request_id` so a UI error can be traced to a log line.
- OpenTelemetry traces and metrics **(planned, Phase 7)**.

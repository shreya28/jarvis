# JARVIS — System Design

Companion to [ARCHITECTURE.md](ARCHITECTURE.md). This document records the detailed design of each subsystem, including those not built yet, so later phases follow one plan. Anything not yet implemented is marked **(planned)**.

## 1. Services and ports (local development)

| Service | Bind address | Notes |
|---|---|---|
| PostgreSQL 17 + pgvector | `127.0.0.1:5462` | Docker container `jarvis-postgres`; databases `jarvis` and `jarvis_test` |
| Redis 7.4 | `127.0.0.1:6389` | Docker container `jarvis-redis`; password protected |
| API (FastAPI / uvicorn) | `127.0.0.1:8040` | `/api/v1/*`, `/health/*`, OpenAPI at `/docs` (dev only) |
| Web (Next.js) | `127.0.0.1:3040` | proxies `/api/*` and `/health/*` to the API |
| Ollama | `127.0.0.1:11434` | host install, not containerised |

Ports were chosen to avoid the other projects already running on this machine (5432, 5435, 5452, 6379, 8000, 8030, 3030, 8088...).

## 2. Configuration

- `pydantic-settings` loads `JARVIS_*` variables from the environment and the repo-root `.env`.
- Three environments: `development`, `test`, `production`.
- **Production guard:** the app refuses to start in `production` if the secret key is shorter than 32 characters, if CORS contains `*`, or if docs are enabled. Cookies are `Secure` in production.
- Secrets are never logged; the settings object masks them (`SecretStr`).

## 3. Error model

Every error is returned as RFC 9457 `application/problem+json`:

```json
{
  "type": "https://jarvis.local/problems/validation-error",
  "title": "Validation failed",
  "status": 422,
  "detail": "One or more fields are invalid.",
  "request_id": "6f1c…",
  "errors": [{"field": "email", "message": "value is not a valid email address"}]
}
```

- Domain errors subclass `JarvisError(code, status, title)`.
- Unhandled exceptions are logged with a stack trace and returned as a generic 500 (no internals leaked).

## 4. Health

| Endpoint | Meaning |
|---|---|
| `GET /health/live` | Process is up. No dependencies checked. |
| `GET /health/ready` | Postgres `SELECT 1` and Redis `PING` both succeed (each with a 2 s timeout). Returns 503 with per-check status otherwise. |
| `GET /api/v1/system/info` | Version, environment, migration revision (authenticated). |

## 5. Authentication and sessions

See [ARCHITECTURE.md §5](ARCHITECTURE.md#5-authentication). Additional rules:

- Password policy: 12–128 characters; checked against a small list of very common passwords.
- Login rate limit: 5 failures per 15 minutes per (IP, email) and 30 per 15 minutes per IP, counted in Redis; an in-process fallback is used if Redis is unavailable (fail-closed for counting, never fail-open).
- Logout revokes the current session; "log out everywhere" revokes all sessions of the user.
- Every auth event writes an `audit_events` row.

## 6. Conversational engine **(planned, Phase 3)**

```mermaid
flowchart LR
    req[Chat request] --> router[Model router]
    router -->|policy: complexity, cost, latency, privacy, context size| p1[Ollama]
    router --> p2[Gemini]
    router --> p3[OpenRouter]
    router --> p4[Grok / xAI]
    p1 & p2 & p3 & p4 --> cb{Circuit breaker<br/>+ health}
    cb -->|failure| router
    cb --> stream[SSE / WebSocket stream]
    stream --> store[(messages + token/cost ledger)]
```

- `ModelProvider` protocol: `list_models()`, `health()`, `chat(messages, tools, stream)`, `embed(texts)`.
- Each provider is only registered when its key is present; Ollama is always the local fallback.
- Token and cost tracking per message; costs come from a local, editable price table — never assumed.

## 7. Voice **(built, Phase 4 — see ADR 0005)**

- Wake word: openWakeWord (ONNX) in the API process, one small model per listening browser tab; configurable word and threshold.
- STT: faster-whisper `base.en` (int8, CPU). TTS: Piper. Both load on first use and unload when idle.
- Transport: push-to-talk uploads the finished recording (`POST /api/v1/voice/transcribe`); spoken replies are WAV (`POST /api/v1/voice/speak`); the wake word streams 16 kHz PCM over WebSocket `/api/v1/voice/wake` (token sent as the first message, never in the URL).
- Privacy: audio is processed in memory and discarded; the UI shows a persistent indicator while the microphone is open; hard mute stops capture at the source.

## 8. Memory **(planned, Phase 5)** {#memory}

| Layer | Store | Lifetime |
|---|---|---|
| Working | Redis hash per conversation | hours |
| Episodic | `conversations`, `messages`, `events` | permanent |
| Semantic | `memory_items` + `memory_versions` + `memory_embeddings` (pgvector) + `tsvector` | permanent, versioned |
| Procedural | `procedures` (named workflows, agent recipes) | permanent, versioned |
| Archival | encrypted, checksummed bundles in object storage | permanent |

- Extraction pipeline: message → extractor (LLM with structured output) → candidate facts → dedupe (embedding similarity + exact key) → contradiction check → new version or new item. Every item keeps `source_message_id`.
- Retrieval: hybrid (BM25-style `ts_rank` + vector cosine + recency + entity match), re-ranked; each result carries its source reference.
- Backups: nightly `pg_dump` + archive bundle, SHA-256 manifest, 3-2-1 (local disk, second local drive/external, off-site copy chosen by the owner). Restore is tested automatically.

## 9. Agents and permission gateway **(planned, Phase 6)**

- Registry entry: `{name, description, instructions, tools[], max_level, model_hint}`.
- Permission levels: **L1** read-only, **L2** reversible, **L3** destructive/sensitive (explicit confirmation), **L4** financial or external submission (transaction-specific confirmation, never auto-approved).
- Approvals are stored (`approvals` table) with the exact action payload hash, so an approval cannot be replayed for a different action.

## 10. Reliability **(planned, Phase 7)**

- `task_checkpoints` table: task id, step, state blob, idempotency key, attempt count, next_retry_at.
- Retries with exponential backoff and jitter; circuit breakers per provider.
- Fault-injection tests for: API crash, DB disconnect, Redis disconnect, provider outage, worker kill, interrupted long task.

## 11. Integrations **(planned, Phases 11–16)**

Only official APIs or authorised MCP servers. Where no authorised consumer API exists (e.g. Google Pay transaction history, Swiggy/Blinkit catalogues, LinkedIn job search), JARVIS ships the integration abstraction, import paths (CSV/PDF statements, manual entry) and mock-based tests, and marks live activation as **blocked** until authorised access exists. JARVIS never stores UPI PINs, banking passwords or OTPs, and never bypasses CAPTCHAs or authentication.

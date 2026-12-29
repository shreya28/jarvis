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

## 8. Memory **(built, Phase 5)** {#memory}

See [ADR 0006](adr/0006-long-term-memory.md).

| Layer | Store | Lifetime |
|---|---|---|
| Working | Redis hash `jarvis:wm:<conversation>`: memories recalled last turn, turn count | 6 hours |
| Episodic | `messages` with a GIN full-text index; `GET /memory/episodes` | permanent |
| Semantic | `memory_items` (unique kind + subject) + `memory_versions` + `memory_embeddings` (pgvector 768, HNSW) + generated `tsvector` | permanent, versioned |
| Procedural | `procedures` + `procedure_versions` (named step lists) | permanent, versioned |
| Archival | encrypted `.jmem` exports (AES-256-GCM, scrypt, SHA-256 manifest) and checked `pg_dump` backups | owner-managed |

- **Recall for a reply:** pinned memories, then hybrid search on the owner's message, then last turn's recalls (continuity), at most 8, added to the system prompt; the ids are saved on the reply (`messages.memory_refs`) and streamed as an SSE `memory` event. The model can also call the read-only `search_memory` tool.
- **Hybrid search:** full text (any meaningful word) + vector similarity relative to the best hit + recency + importance + pin. Vector-only hits count only when the best similarity reaches 0.60 and the hit is within 0.05 of it (tuned on the benchmark).
- **Learning:** after a completed reply, a background task sends only the owner's message to the chat model with a strict JSON prompt, validates the candidates, drops sensitive ones, and saves them (same kind + subject → new version). Source message and conversation are recorded.
- **Embeddings:** Ollama `nomic-embed-text:v1.5`; missing or outdated embeddings (by model and item version) are filled by `POST /memory/reindex` or the next save.
- **Knowledge graph (5.1):** `memory_entities` (unique per owner by normalised name; type person / project / place / organisation / thing) and `memory_links` (item ↔ entity + relation). `GET /memory/graph` returns owner → entity edges labelled with the stated relation and entity ↔ entity edges for co-mentions; entities with no links are pruned.
- **Time (5.1):** `memory_items.happened_on` (date) for when something happened; `created_at` and versions for when JARVIS learned it. `GET /memory/items` filters by entity, learned window and happened window; `GET /memory/timeline` merges version events and dated items, newest first.
- **Duplicates (5.1):** same kind + normalised content under a different subject returns the existing item (`outcome: "duplicate"`).
- **Backups:** `python -m jarvis.ops.backup create | verify | restore-check | list` (`scripts\backup.ps1` runs create + restore-check). Restore-check loads the dump into a scratch database and compares per-table row counts with the manifest.

## 9. Agents and permission gateway **(built, Phase 6 — see ADR 0007)** {#agents}

- **Registry** (`agents/registry.py`): `AgentSpec{name, title, description, instructions, tools[], max_level, status, note}` for 15 agents. Status says honestly whether its tools work (`live`), work partly (`limited`) or are not built (`planned`).
- **Permission levels:** **L1** read-only (always allowed), **L2** reversible (allowed when `agents_auto_reversible`, default on), **L3** destructive/sensitive (approval), **L4** financial or external submission (approval plus a typed one-off code; never auto-approved). Tools with no integration yet carry `blocked` and are refused.
- **Gateway** (`agents/gateway.py`): every agent tool call is authorised (own tools only, level ≤ agent max, not blocked, no sensitive data). `approvals` stores tool, arguments, `args_hash` (SHA-256 of canonical JSON), level, summary, status, expiry (24 h). Execution claims the row atomically (`approved → executing`), re-checks the hash, runs once, records the result. Only the owner approves, via `POST /approvals/{id}/approve|reject`.
- **Orchestrator** (`agents/orchestrator.py`, LangGraph `StateGraph`): plan (Core agent, JSON, ≤ 6 steps, dependencies on earlier steps only; keyword fallback) → dispatch ready steps in parallel (`Send`) → each step: agent instructions + goal + dependency outputs/handoffs, tools through the gateway, JSON output `{summary, result, handoff}`, 3 retries with backoff, Core agent takeover → review (QA, never the author) → summary. State is in `agent_runs`, `agent_steps`, `approvals`; a run paused for approval resumes when the owner decides.
- **API:** `GET /agents`, `POST/GET /agents/runs`, `GET /agents/runs/{id}`, `POST /agents/runs/{id}/cancel`, `GET /approvals?state=pending|all`. Runs are rate-limited (10/min, 3 active).
- **Notifications:** an approval request and a finished run each raise a notification linking to `/agents?run=<id>`.

## 10. Reliability **(built, Phase 7 — see ADR 0008)** {#reliability}

- **Checkpoints:** agent run state is committed step by step in `agent_runs`, `agent_steps`, `approvals`; resuming
  resets `running` steps to `pending` and drives the graph again. Finished runs are never driven again.
- **Leases** (`agents/durable.py`): `agent_runs.lease_owner`, `lease_expires_at` (TTL `JARVIS_AGENT_LEASE_SECONDS`,
  30 s, renewed every TTL/3), `resumed_count`, `last_resumed_at`. Claimed by conditional `UPDATE`; released on
  completion and graceful shutdown; kept on transient database/network errors so the run resumes after the outage.
- **Sweeper** (`orchestrator.recover`, at startup then every `JARVIS_AGENT_SWEEP_SECONDS`, 10 s): resumes runs whose
  lease lapsed (`FOR UPDATE SKIP LOCKED`); stops a run after `JARVIS_AGENT_MAX_RESUMES` (3) resumes; marks approvals
  stuck in `executing` for 5 min as failed ("may or may not have happened", owner notified, never re-run); settles
  decisions whose follow-up never ran (after 60 s).
- **Idempotency:** per-step hash of each L2+ tool call (repeat → "already done"); single-use approvals with an
  atomic claim; retried attempts are told what was already done.
- **Retries:** exponential backoff with equal jitter (`core/reliability.backoff_delay`).
- **Circuit breakers** (`core/reliability.py`): one per model provider; open after `JARVIS_BREAKER_FAILURES` (3)
  unavailable errors within `JARVIS_BREAKER_WINDOW_SECONDS` (60 s); half-open after `JARVIS_BREAKER_COOLDOWN_SECONDS`
  (30 s) with a single trial. An open breaker counts as unavailable, so the fallback chain moves on at once.
- **Outages:** database errors → `503 database-unavailable`, Redis errors → `503 cache-unavailable`, both with
  `Retry-After: 5`; the rate limiter counts in memory and working memory is skipped while Redis is down.
- **API:** `GET /system/reliability` (services, provider breakers, agent recovery counts, telemetry exporters),
  `POST /system/breakers/{provider}/reset`. Settings → Reliability shows them; run details say when a run was resumed.
- **OpenTelemetry** (`core/telemetry.py`): spans `HTTP …`, `agent.run`, `agent.step`, `agent.tool`, `llm.call`;
  metrics `jarvis.llm.calls`, `jarvis.llm.duration`, `jarvis.agent.steps`, `jarvis.gateway.decisions`,
  `jarvis.agent.recovery`. OTLP/HTTP export only when `OTEL_EXPORTER_OTLP_ENDPOINT` is set; `JARVIS_OTEL_CONSOLE`
  prints spans. Logs carry `trace_id`/`span_id`. Attributes never contain message text or tool arguments.
- **Fault injection** (`tests/test_faults.py`, marker `fault`): a TCP proxy cuts Postgres or Redis mid-test; a real
  API process is hard-killed mid-run and restarted.

## 10a. Collaborative workspace **(built, Phase 8 — see ADR 0009)** {#workspace}

- **Storage** (`modules/workspace`): a project is a folder `JARVIS_WORKSPACE_ROOT/<project id>` (default
  `data/workspaces`). Tables `workspace_projects`, `workspace_file_versions` (full content per version, sha256,
  operation, actor, `run_id`, `command_id`), `workspace_commands`; `agent_runs.project_id`.
- **Paths** (`paths.py`): relative only; no `..`, drive letters, `~`, dot-names, reserved Windows names or ignored
  folders (`.git`, `node_modules`, `.venv`, …); symlinks and junctions refused. Limits: 1 MiB per file, 2000 files,
  50 MiB per project.
- **Writes** (`service.py`): per-project lock; edits made outside JARVIS are recorded as `external` versions first;
  a save names `base_version`, and a mismatch raises `409 edit-conflict` carrying the current text and a line-based
  three-way merge (`merge.py`, git-style markers, CRLF/LF-insensitive). Files are written atomically (temp file +
  `os.replace`).
- **Live** (`events.py`, `WS /workspace/projects/{id}/live`): per-project subscriber queues in each process plus Redis
  pub/sub (`jarvis:ws:<project>`) between processes. Events: `file_changed`, `command_started`, `command_output`,
  `command_finished`, `presence`. Socket auth is the first message (access token), with the Origin check shared with
  voice (`core/ws.py`).
- **Commands** (`commands.py`): parsed with `shlex`, no shell; allow-list python/pytest/node/`npm test`/`npm run`,
  local git (no remotes, no `-c`/`-C`/`--exec`…), builtins ls/cat/pwd. Minimal environment (no JARVIS settings or
  keys), `GIT_CEILING_DIRECTORIES` at the workspace root, process-tree kill on timeout
  (`JARVIS_WORKSPACE_COMMAND_TIMEOUT`, 60 s), 256 KB output cap, two at a time per project. Files the command
  changed are recorded with actor `command`. **Not a sandbox.**
- **Preview:** `POST /preview-token` gives a 10-minute preview JWT (`typ: preview`); `GET /workspace/preview/{token}/…`
  serves files with a CSP sandbox (`allow-scripts allow-forms allow-modals`, `connect-src 'none'`,
  `frame-ancestors 'self'`) and `X-Frame-Options: SAMEORIGIN` for that path only.
- **Agents:** tools `list_files`, `read_file`, `search_files` (L1), `write_file`, `replace_in_file` (L2),
  `delete_file`, `run_command` (L3), offered only in runs with a project. Planner and steps get a project summary;
  QA review gets the files changed (latest version per path) and the command output as evidence.

## 10b. JARVIS Forge **(built, Phase 9 — see ADR 0010)** {#forge}

- **Model:** `forge_builds` (status, stage, spec, architecture, test command, approved plan hash, lease columns),
  `forge_milestones` (goal, roles, acceptance criteria, round, test history, checkpoint report, commit) and
  `forge_events` (the timeline). A build owns one workspace project; one live build per project, two per owner.
- **Stages:** specification → architecture → milestones → plan_review (stops; owner approves with the plan hash or
  asks for a revision) → structure (DevOps; `git init`) → per milestone implement → test → review → fix (≤ 3 rounds)
  → docs → checkpoint → … → security → done. `needs_attention` stops the build until the owner retries.
- **Roles:** nine `AgentSpec`s outside the agent registry; tools are the workspace file tools only (read, or read and
  write); every call goes through `gateway.authorize` with `auto_reversible` true only after approval, and an
  "approval" outcome counts as a refusal. Forge (actor `forge`) runs the test command and local git through the
  workspace command runner.
- **Gate:** `logic.read_test_output` parses pytest, node and Jest/Vitest summaries; `milestone_passes` needs exit 0,
  passed > 0 with no failures, and a reviewer approval covering every acceptance criterion. Checkpoint reports and
  `HANDOFF.md` are built from recorded data, never from model text.
- **Durability:** the Phase 7 lease helpers with `model=ForgeBuild`; a sweeper resumes lapsed builds (≤ 3 restarts).

## 10c. Computer use **(built, Phase 10 — see ADR 0011)** {#computer}

- **Model:** `computer_profiles` (the owner's switch, default off, and the "Computer" workspace project),
  `computer_sessions` (active/ended, ended by the owner's stop, by turning it off or after
  `JARVIS_COMPUTER_IDLE_MINUTES` idle) and `computer_actions` (tool, target, arguments with long text shortened,
  level, done/failed/refused, summary, the state afterwards, `verified`, the checks, a screenshot file name).
  Screenshots live in `JARVIS_COMPUTER_DATA_DIR/screens/<owner>` (last 300), never in the database.
- **Browser:** `BrowserManager`, one headless Chromium per owner in a fresh context (downloads off, service workers
  blocked, `--disable-gpu`), driven on its own thread with a proactor loop (the API runs a selector loop for
  psycopg). Observations number up to 80 visible interactive elements (`data-jarvis-ref`) and flag CAPTCHA and
  sign-in pages as blockers the agent must hand back.
- **Desktop (Windows):** `DesktopManager` on one UI Automation thread. `desktop_launch` starts an allow-listed app
  without a shell and adopts only a new top-level window owned by the expected process; an app that reuses an existing
  window is refused. Actions use UIA patterns (Invoke, Toggle, SelectionItem, ExpandCollapse, Value); keys need the
  owned window in the foreground and pass `policy.check_keys`.
- **Files and commands:** the computer tools wrap the Phase 8 workspace tools with the owner's Computer project, so
  versions, the timeline and the command allow-list apply unchanged.
- **Tiers:** `Tool.assess(ctx, args) -> (level, args)` runs before `gateway.authorize(..., level=)`; the effective
  level is `max(tool level, assessed)`, capped by the agent's `max_level` (Browser 4, Desktop 3). For presses the
  element's label is added as `_label`, so the approval is bound to it; at execution the element is described
  again and must match and be no riskier than `ToolContext.cleared_level`.
- **Verify:** every action observes again and `service.verify(observation, expect)` evaluates `text_present`,
  `text_absent`, `url_contains`, `title_contains`, `value_equals`, `exit_code`, `content_contains`.
- **Stop:** `POST /computer/stop` turns the switch off, ends sessions, drops the browser session at once (Chromium
  finishes closing in the background) and releases owned windows; the desktop app's tray item and Ctrl+Shift+F12
  call it through the page. A sweeper ends idle sessions every minute.
- **Desktop app:** `apps/desktop` (Electron). `contextIsolation`, `sandbox`, no `nodeIntegration`; preload exposes a
  frozen `jarvisDesktop` with `isDesktop`, `platform` and `onEmergencyStop`; navigation limited to `JARVIS_URL`;
  permission requests limited to audio for that origin.

## 10d. Gmail **(built, Phase 11 — see ADR 0012)** {#gmail}

- **Model:** `mail_accounts` (one per owner: Gmail address, granted scopes, refresh and access tokens sealed with
  AES-GCM under an HKDF key from `JARVIS_SECRET_KEY`, status connected/reconnect, last sync), `mail_oauth_states`
  (SHA-256 of the state, sealed PKCE verifier, 10-minute life), `mail_messages` (headers, snippet, labels and the
  triage: category, priority, score, reasons, deadlines, needs-reply; no bodies), `mail_drafts` (also in Gmail;
  draft/sent/discarded) and `mail_follow_ups` (open/done/replied).
- **OAuth:** `POST /mail/oauth/start` returns Google's consent URL (offline access, consent prompt, S256 challenge);
  `GET /mail/oauth/callback` checks the state (owner, single use, age), exchanges the code with the verifier, checks
  that both scopes were granted and a refresh token was given, then redirects to `/mail?gmail=<outcome>`. Expired
  access tokens are refreshed (rotated refresh tokens stored); a 401 forces one refresh and retry; `invalid_grant`
  marks the account *reconnect*.
- **Sync:** `messages.list` with `newer_than:Nd -in:chats -in:spam -in:trash`, then `format=full` only for new ids;
  the body is read for triage (`classify.triage`) and dropped. Known contacts come from the owner's sent mail. Rows
  older than the window are deleted. Replied threads lose needs-reply and close open follow-ups. Reads re-sync when
  the last sync is older than 5 minutes.
- **Reading:** search and threads go live to Gmail; quoted history is cut from thread messages; snippets have HTML
  entities decoded. Everything handed to a model is wrapped with an UNTRUSTED notice.
- **Model use:** only for summaries, thread analyses and reply drafts, with the emails given; summary citations
  outside the sources are removed; without a model the summary is a count from the triage, and drafting fails
  rather than inventing.
- **Sending:** `drafts.send` only. The owner's endpoint requires `{"confirm": true}`; the agent tool is L4 and its
  `assess` hook binds recipient and subject (and any refusal reason) into the approval; at execution they must still
  match. `send_refusal` blocks placeholders (`[CONFIRM:`), missing recipients and empty bodies everywhere.
- **Follow-ups:** a sweeper notifies due follow-ups once (link `/mail`) and purges stale OAuth states.
- **Testability:** the four Google URLs are settings that `_guard` refuses to change outside `JARVIS_ENV=test`;
  tests and E2E use `tests/fake_gmail.py`.

## 10e. GitHub **(built, Phase 12 — see ADR 0013)** {#github}

- **Auth:** the owner's own GitHub App. JARVIS signs a 9-minute RS256 JWT (iss = App ID, iat 60 s back) with the
  private key read from `JARVIS_GITHUB_PRIVATE_KEY_PATH`, finds the single installation (or uses
  `JARVIS_GITHUB_INSTALLATION_ID`) and exchanges the JWT for a 1-hour installation token, cached in memory only and
  renewed 5 minutes before expiry or after one 401. Nothing GitHub-issued is stored. One connection pool per event loop.
- **Model:** `github_reviews` (prepared reviews: head SHA, rule findings, optional model notes, body, posted URL)
  and `github_imports` (workspace project ↔ repo, branch, base commit, `path → [blob sha, mode]` of what was
  written, skipped paths, draft pull requests opened).
- **Reads (L1):** repositories, overview (git tree + languages: stack from manifests, tests, CI, docs, large and
  sensitive files, findings with reasons), file contents, commit analysis (details of the first 15 commits),
  branches with protection, check runs and statuses, Actions runs, pull requests with files and patches, issues,
  Dependabot alerts (403/404 → "not available" with the reason) plus a masked secret-pattern check over up to 60
  files.
- **Writes:** branches only under `jarvis/` for agents and never over an existing name (L2); import into a
  workspace (L2); issues, comments, close, review (posted as `COMMENT` with `commit_id`, never `APPROVE`), draft
  pull request, re-run failed jobs (L3). Merge is L3, or L4 when the base branch is protected; the tool's `assess`
  binds head SHA, base, protection and any refusal into the approval, and the merge call sends that SHA so GitHub
  refuses if new commits arrived. Refused while checks fail, while a draft, or with conflicts. The owner's endpoint
  needs `confirm` and, for a protected base, the branch name typed.
- **Prepare pull request:** diff the workspace project against the import record (added/changed/deleted); if the
  branch moved, compare `base...head` and refuse when upstream touched the same files; then blobs → tree on the
  base tree → commit with the base as parent → new ref `jarvis/<slug>-<6 hex>` → draft pull request. Skipped files
  are never touched. README drafts are written into the project with `base_version`, so a concurrent edit is merged
  or refused rather than overwritten.
- **Model use:** optional review notes on the diff and README drafts from the file list, manifests and the existing
  README, both wrapped with an UNTRUSTED notice; without a model the rule checks still run and no README is written.
- **Testability:** `JARVIS_GITHUB_API_URL` can change only when `JARVIS_ENV=test`; tests and E2E use
  `tests/fake_github.py`, which generates a throwaway key pair and verifies the JWT.

## 10f. Finance **(built, Phase 13 — see ADR 0014)** {#finance}

- **Sources:** statements the owner downloads and imports (CSV, text PDF) and entries they type. No bank, Google
  Pay or Account Aggregator connection: none is open to a personal app (ADR 0014 records the investigation).
- **Model (`fin_*`, all owned by the user, cascade on delete):** accounts (nickname and kind only), imports (file
  name, recognised format, counts, skipped lines; never the file), transactions (date, amount in **paise**,
  direction, masked narration, merchant, category with source and reason, note, source, review flag, possible
  duplicate, fingerprint unique per user), rules (merchant → category), budgets (category, optional month), alerts
  sent, recurring (manual or dismissed), goals, prepared payments.
- **Import:** base64 JSON (no multipart dependency), 5 MB and 5,000 rows. CSV: header found in the first 30 rows by
  Indian column names (Narration, Withdrawal Amt., Deposit Amt., Txn Date, Debit/Credit, Dr/Cr, Amount), day-first
  dates, `1,23,456.78`, Dr/Cr suffixes and brackets; one signed Amount column makes unsigned rows credits; a row with
  no way to tell is kept as a debit **marked for review**. PDF (pypdf, text only): lines that start with a date;
  the last amount is the balance and its change gives the direction (else narration words, flagged); continuation
  lines join the narration. Encrypted PDFs are refused without asking for the password; no text layer → refused (no
  OCR). Two steps: `dry_run` returns the preview and rolls back; the commit writes in one transaction.
- **Privacy:** runs of 6+ digits are masked to `XX` + last four, the local part of UPI IDs and emails is shortened,
  free text that mentions a PIN, OTP, password, CVV or net-banking login is refused, account nicknames with long
  numbers are refused. Erase-all deletes every `fin_*` row.
- **Duplicates:** fingerprint = SHA-256 of account, date, direction, amount, normalised narration and its occurrence
  number in the file, so overlapping statements skip what is already there while two identical payments on one day
  stay two. A statement row matching a manual entry (same amount and direction within ±2 days) is imported and
  flagged as a possible duplicate, never merged silently.
- **Categories:** the owner's merchant rules, then ordered keyword rules (Indian merchants and narration words),
  then a default, each with a reason. Changing a category with "similar" creates a rule and recategorises that
  merchant's non-owner rows. Transfers are neutral (not spending, not income); refunds reduce net spending.
- **Analytics:** month summary (income, spending, refunds, net, savings rate, categories against last month and
  budgets, top merchants, daily spend, largest, unusual = above 3× the category's 90-day median and ≥ ₹2,000,
  insights), six-month trend, CSV export (BOM, formula cells prefixed with `'`).
- **Budgets and alerts:** default budget per category plus per-month overrides. After every change the current
  month is checked: one notification per category, threshold (80%, 100%) and month (`fin_alerts` unique), a single
  100% alert when a budget is passed in one step. No background task.
- **Recurring:** debits of the last 400 days grouped by merchant; cadence from the median gap (weekly, monthly,
  quarterly, yearly), every gap within 15% of it, amounts within ±15% of the median, at least 3 payments (2 for
  yearly). Subscriptions = category Subscriptions. Dismissed and manual entries are stored.
- **Goals:** target, saved, date; months left and monthly amount needed compared with the average net savings of
  the last three months that have income.
- **Payments:** prepared only: payee, optional UPI ID (validated), amount, note → NPCI `upi://pay` link. The owner
  pays in their UPI app and marks it paid (optionally recorded as spending) or cancels. No code path moves money.
- **Agent tools:** L1 summary, transactions, budgets, recurring, goals (also in chat); L2 add transaction, set
  budget, recategorise; L3 prepare payment (approval). No delete, import or transfer tool. Tool outputs give amounts
  in paise with a note; the Finance Agent's prompt requires ₹ with Indian grouping and forbids investment advice.

## 10g. Commerce **(built, Phase 14 — see ADR 0015)** {#commerce}

- **Provider:** Swiggy's official MCP servers (`https://mcp.swiggy.com/im` Instamart, `/food` Swiggy Food),
  Streamable HTTP JSON-RPC (`initialize`, `tools/list`, `tools/call`, `Mcp-Session-Id`, JSON or SSE answers) through
  a small client on httpx (`commerce/mcp.py`; no MCP SDK). The base URL can change only when `JARVIS_ENV=test`.
  Blinkit is listed as blocked (no official API or MCP); there is no scraping path.
- **Sign-in:** OAuth 2.1 from the server's metadata: dynamic client registration as a public client, authorisation
  code + PKCE (S256), state stored hashed with a sealed verifier (10 minutes, single use), tokens sealed with
  AES-GCM (HKDF from the secret key). Access tokens are refreshed 2 minutes before expiry and once on a 401; a failed
  refresh or a 419 marks the account "reconnect". Disconnect calls Swiggy's logout and deletes the account row.
- **Schemas, not guesses:** tool input schemas are read from `tools/list` (cached 10 minutes per user and server).
  JARVIS's intent (query, address, items, order id) is mapped onto the properties the schema lists through a small
  synonym table; a required property it cannot fill refuses the call with the schema's name instead of guessing.
  Cart items are built from the schema's item properties using the product's own ids.
- **Normalisation:** results are walked for product-like objects and variants; price/MRP to paise (₹ strings,
  numbers, `{value}`), pack sizes (`2 x 500 ml` → 1,000 ml), unit price per 100 g / 100 ml / piece, rating 0–5,
  review counts (`2.1k`, `1 lakh`), availability. Missing fields stay null and are shown as "not given".
  Comparison picks lowest price, best value (unit price), best rated (≥ 20 reviews) and biggest discount among
  products not out of stock, each with a reason; the fields missing for some products are listed.
- **Local data (`commerce_*`):** account (sealed tokens, address id and label only), OAuth states, lists and items
  (an item may keep a product snapshot: name, pack, price when added, ids), orders placed through JARVIS (store,
  order id, status, total, items, who placed it). Swiggy order history is read live and not copied.
- **Cart and checkout:** the cart is replaced with the complete wanted list (≤ 40 items, quantity 1–20) and read
  back. A cart fingerprint (items, counts, prices, total) is shown with the cart; checkout re-reads the cart and
  refuses if the fingerprint differs, if it is empty or if no address is chosen. Owner checkout needs the typed
  phrase PLACE ORDER. `PENDING_PAYMENT` answers keep the order "pending payment" until `check_payment_status`
  reports success, then `confirm_order` is called. No payment details are handled.
- **Recommendations:** repeat purchases from orders and finished list items (median gap, due at ≥ 80% of it) with
  their reason, plus Swiggy's "your go-to items".
- **Agent tools:** L1 search (results carry refs `p1…`, never Swiggy ids), cart, lists, recommendations, orders,
  track (also in chat); L2 add to list; L3 prepare cart (refs resolved server-side from the agent's own latest search
  within 30 minutes and bound into the approval); L4 checkout (approval + typed code; the approval binds the cart
  fingerprint, total, items and address, and execution refuses if the cart changed). Seller text is marked
  untrusted in tool output.

## 10h. Career **(built, Phase 15 — see ADR 0016)** {#career}

- **Sources:** the public job-board APIs of Greenhouse (`boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true`),
  Lever (`api.lever.co/v0/postings/{site}?mode=json`) and Ashby (`api.ashbyhq.com/posting-api/job-board/{board}`),
  read-only, no key, through one httpx pool (15 MB cap, 500 roles per board). Board names come from a careers link or
  a checked name, appended to fixed base URLs; the base URLs can change only when `JARVIS_ENV=test`. LinkedIn's API is
  blocked (partner-only); the owner's LinkedIn data export is parsed locally (`career/linkedin.py`: five profile
  CSVs only, 5 MB each, 20 MB in all).
- **Normalisation (`career/boards.py`):** structured fields first (location, workplace type, Lever salary range,
  Ashby compensation summary, Greenhouse deadline and metadata), then rule-based extraction from the description
  (`career/analyze.py`). Unknown fields stay null. Each role stores `verification` (provider, board, API URL, time,
  "Read from X's own public … job board"); manual roles are `verified: false`.
- **Matching:** canonical skill vocabulary with synonyms; eligibility from degrees, graduation years and years of
  experience against the profile; score = skills 60 + eligibility 20 + preferences 20 with reasons. Ranking key:
  internships (preference), below minimum stipend, paid > unknown > unpaid, score, deadline.
- **Documents:** templates over the profile with `[CONFIRM: …]` gaps; `claims_check` flags hard skills not in the
  profile and experience claims above the positions' total. Agent saves that fail it are refused.
- **Workflow:** application stages with history; agents up to `review`; `approve`, `submit`, outcomes owner-only;
  `career_request_approval` (L3) binds company, title, link and verification into the approval; nothing is submitted
  or sent by JARVIS.
- **Research:** open roles on followed boards plus the Wikipedia REST summary, called only when `JARVIS_CONTACT` is
  set (it goes in the User-Agent, as Wikimedia asks).
- **Local data (`career_*`):** profile, sources, opportunities, applications, documents; erase deletes all five.

## 10i. Research and documents **(built, Phase 16 — see ADR 0017)** {#research}

- **Sources (`research/sources.py`):** OpenAlex, Crossref (search and DOI), arXiv (Atom), Brave (owner's key) and
  Wikipedia search (needs `JARVIS_CONTACT`). Fixed base URLs (changeable only with `JARVIS_ENV=test`), size caps,
  one shared client per event loop. Each result keeps provider, API URL and retrieval time.
- **Page reader:** http(s) only, host resolved and private/loopback/link-local refused before each request and at
  each redirect (≤ 4), robots.txt (401/403 = disallow all, cached an hour), 6 MB cap, HTML reduced to text with no
  scripts, PDFs read as text.
- **Service:** projects, sources (verification record), findings (quote must occur in stored text; location
  kept), comparison table, gaps (sentences sources state plus counted observations), bibliographies (`cite.py`:
  APA, IEEE, BibTeX from stored fields), reports. Model reports: labelled AI interpretation with model and date;
  `check_citations` removes numbers that point at no source and marks quotes not found in the cited source.
- **Documents (`docs.py`):** Markdown subset → blocks → DOCX (python-docx), XLSX (openpyxl, formula-like text
  stored as text), PPTX (OOXML written directly), PDF (Chromium on a worker thread with its own Proactor loop on
  Windows; JavaScript off, offline, all routes aborted), HTML (escaped), Markdown. Readers for the same formats
  with zip-bomb checks; nothing executed.
- **Tools:** 14 (`research_*`), L1/L2; `research_read_page` rises to L3 for links not from a search or source.
- **Local data (`research_*`):** projects, sources, findings, reports/documents; erase deletes all.

## 10j. Productivity and Google Calendar **(built, Phase 16 — see ADR 0017)** {#productivity}

- **Calendar (`productivity/gcal.py`):** owner's Google OAuth client, separate consent, `calendar.events` only,
  own callback, sealed tokens with refresh, revoke on disconnect. Events on the primary calendar;
  `sendUpdates=none` unless the owner asks to notify guests. Date-only values are all-day events.
- **Tasks, reminders, deadlines:** tasks (priority, due, estimate, project, source owner/agent/email, scheduled
  block, calendar event); reminders (once/daily/weekdays/weekly in the owner's time zone); deadlines merge tasks,
  reminders, mail deadlines and career deadlines.
- **Email-derived tasks:** synced Gmail messages from the last 21 days with a future deadline or needing a reply,
  not already a task; added by the owner or the L2 tool.
- **Scheduling:** free time = working hours on working days minus calendar events and already scheduled tasks,
  quarter-hour aligned; tasks by due date then priority (30 min assumed when no estimate); proposal is read-only;
  apply stores the blocks and can add calendar events without guests.
- **Briefing and weekly summary:** counted from tasks, reminders, mail, career and calendar.
- **Automations:** per-owner preferences, all off by default; the sweeper (every
  `JARVIS_PRODUCTIVITY_SWEEP_SECONDS`, first run after one interval) delivers due reminders and runs only the
  automations the owner turned on, at most once per period; output is a JARVIS notification only.
- **Tools:** 16 (`tasks_*`, `calendar_*`, `productivity_*`); L3 for guests, event changes or deletions, task deletion.

## 10k. Mobile companions **(built for Android, Phase 17 — see ADR 0018)** {#mobile}

- **App (`apps/mobile`):** one Expo SDK 58 / React Native app; CNG (`android/`, `ios/` generated by
  `expo prebuild`, not committed). No business logic: screens call existing endpoints (conversations + SSE,
  voice, notifications, memory, productivity tasks, workspace projects, agent runs, approvals).
- **Pairing (`devices/`):** `POST /devices/pairings` (owner) makes a 10-character code (31-letter alphabet,
  10 min, SHA-256 stored, one live code per owner). `POST /devices/pair` (public) checks it under `FOR UPDATE`,
  spends it, issues a normal auth session (own `family_id`) and a `Device` row bound to that family; failures
  are rate limited per address and in total, audited. `POST /devices/refresh` only accepts device lineages
  (browser cookies cannot be replayed there) and rotates via the auth service, so reuse detection ends the
  device. `DELETE /devices/{id}` revokes the family (access tokens die at once because every request checks the
  session); `POST /devices/unpair` lets the phone end itself.
- **Client:** refresh token in expo-secure-store (`WHEN_UNLOCKED_THIS_DEVICE_ONLY`), access token in memory,
  one shared client per JS runtime with a single in-flight refresh; offline never signs out, a refused refresh
  does. Server URL check: http only to loopback/10.0.2.2, else https; enforced again by Android's network
  security config and iOS ATS.
- **Notifications:** local only. Foreground poll every 30 s; optional background task (expo-background-task,
  ≥15 min, off by default) announces unseen unread items (at most 3 plus a summary). No FCM/APNs.

## 10l. Proactive intelligence **(built, Phase 18 — see ADR 0019)** {#proactive}

- **Module `proactive`:** `kinds.py` (nine kinds with config models and frequency limits), `checks.py` (one
  read-only check per kind returning items with a stable key, or `Skip(reason)`), `service.py` (preferences,
  CRUD, scheduling, delivery, sweeper), `router.py` (`/api/v1/proactive`), `tools.py` (L1 list, L3 propose).
- **Tables:** `proactive_monitors` (config, state with seen keys capped at 500, `next_run_at`, `lease_until`,
  failures), `proactive_runs` (last 30 per monitor), `proactive_prefs` (background switch, per-source grants,
  agents may propose).
- **Run:** the sweeper claims due monitors (owner's background switch on) with `FOR UPDATE SKIP LOCKED` and a
  10-minute lease → check under a 60 s timeout → new items by key → notification (≤3 separate, more as one
  summary) or page only → next run (daily kinds at local time; failures back off, one alert at 3).
- **Quiet hours:** `notify(..., deliver_after=)`; list, unread count and mark-all-read filter on
  `deliver_after <= now()`. Used by monitors and Phase 16 automations, not by owner-set reminders.
- **Boundaries:** checks call existing module services (mail, GitHub, career, finance, productivity, research
  fetcher with its private-network refusal); no check sends, writes outside its own state, or reaches a source
  the owner has not granted.

## 11. Integrations **(Phases 11–16)**

Only official APIs or authorised MCP servers. Where no authorised consumer API exists (e.g. Blinkit, LinkedIn job search), JARVIS ships the integration abstraction, import paths (CSV/PDF statements, manual entry) and mock-based tests, and marks live activation as **blocked** until authorised access exists. JARVIS never stores UPI PINs, banking passwords or OTPs, and never bypasses CAPTCHAs or authentication.

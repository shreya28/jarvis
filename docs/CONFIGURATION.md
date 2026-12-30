# Configuring JARVIS

JARVIS has two kinds of settings:

- **Environment variables** in `.env` at the repository root (git-ignored). They are read when the API starts,
  so restart the API after changing one. `.env.example` lists them with comments; `scripts\setup.ps1` creates
  `.env` with random secrets.
- **In-app settings**, stored per owner in the database and changed in the web app: theme, motion, default
  model, fallback model, agent permissions, quiet hours, proactive monitors, data access and so on (see the
  [user guide](USER_GUIDE.md)).

Never put a real key in `.env.example`, in a commit or in chat. Keys and client secrets belong only in your
local `.env` (or, for the GitHub App's `.pem`, in a file outside the repository).

## Start-up checks

The API refuses to start, with a clear message, when:

- `JARVIS_SECRET_KEY` is missing or shorter than 32 characters;
- a test-only switch (marked **test only** below) is set outside `JARVIS_ENV=test`;
- any external service address (Google, GitHub, Swiggy, job boards, research services) is changed outside
  `JARVIS_ENV=test`, so a mistyped or malicious `.env` cannot send your tokens to another host;
- in production: the key is weak, CORS allows every origin, or the API docs are switched on.

## Environment variables

Defaults are what JARVIS uses when the variable is not set. "(required)" means the API will not start without it.

### Runtime and security

| Variable | Default | Meaning |
|---|---|---|
| `JARVIS_ENV` | `development` | `development`, `test` or `production` |
| `JARVIS_LOG_LEVEL` | `INFO` | log level |
| `JARVIS_LOG_JSON` | `true` | JSON log lines (each with a request id and trace id) |
| `JARVIS_CORS_ORIGINS` | none | comma-separated origins allowed to call the API directly; the web app proxies, so this is rarely needed |
| `JARVIS_ENABLE_DOCS` | on outside production | serves `/docs` and `/openapi.json` |
| `JARVIS_SECRET_KEY` | (required) | at least 32 characters; signs access tokens and derives the key that seals stored service tokens |
| `JARVIS_ALLOW_REGISTRATION` | `false` | allow accounts after the owner's |
| `JARVIS_ACCESS_TOKEN_TTL_MINUTES` | `15` | access token lifetime |
| `JARVIS_REFRESH_TOKEN_TTL_DAYS` | `30` | sign-in lifetime |

### Database and cache

| Variable | Default | Meaning |
|---|---|---|
| `JARVIS_DATABASE_URL` | (required) | `postgresql+psycopg://jarvis:<password>@127.0.0.1:5462/jarvis` |
| `JARVIS_TEST_DATABASE_URL` | derived | the separate database the tests use (`jarvis_test`) |
| `JARVIS_REDIS_URL` | (required) | `redis://:<password>@127.0.0.1:6389/0` |
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `REDIS_PASSWORD` | — | used by Docker Compose to create the containers |

### AI models

| Variable | Default | Meaning |
|---|---|---|
| `OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | local Ollama |
| `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, `XAI_API_KEY` | empty | your own keys; each provider appears once its key is set |
| `JARVIS_DEFAULT_MODEL` | first local chat model | `provider:model`, e.g. `ollama:granite4.1:3b` |
| `JARVIS_MODEL_PRICES` | none | JSON of USD per million tokens `[input, output]` per model, for cost tracking; without it costs show as unknown |
| `JARVIS_LLM_TIMEOUT_SECONDS` | `120` | per model call |
| `JARVIS_EMBED_MODEL` | `nomic-embed-text:v1.5` | local embedding model for memory |
| `JARVIS_EMBED_TIMEOUT_SECONDS` | `20` | per embedding call |

### Voice

| Variable | Default | Meaning |
|---|---|---|
| `JARVIS_VOICE_MODEL_DIR` | `data/models` | where voice models are kept |
| `JARVIS_STT_MODEL` | `base.en` | `tiny.en`, `base.en` or `small.en` |
| `JARVIS_STT_LANGUAGE` | `en` | speech language |
| `JARVIS_TTS_VOICE` | `en_GB-alan-medium` | any Piper voice (download again after changing) |
| `JARVIS_WAKE_WORD` | `hey_jarvis` | openWakeWord model |
| `JARVIS_WAKE_THRESHOLD` | `0.5` | wake-word sensitivity |
| `JARVIS_VOICE_IDLE_UNLOAD_SECONDS` | `300` | free voice models after this idle time |

### Workspace and computer use

| Variable | Default | Meaning |
|---|---|---|
| `JARVIS_WORKSPACE_ROOT` | `data/workspaces` | where project folders live |
| `JARVIS_WORKSPACE_PYTHON` | JARVIS's own | Python used for project commands |
| `JARVIS_WORKSPACE_COMMAND_TIMEOUT` | `60` | seconds (5–300) before a command is stopped |
| `JARVIS_COMPUTER_APPS` | `notepad,calculator,paint` | apps the Desktop Agent may open |
| `JARVIS_COMPUTER_DATA_DIR` | `data/computer` | action screenshots |
| `JARVIS_COMPUTER_BROWSER_HEADED` | `false` | show the Browser Agent's window |
| `JARVIS_COMPUTER_IDLE_MINUTES` | `10` | end an idle computer-use session |

### Integrations (each needs your own account; see the user guide)

| Variable | Default | Meaning |
|---|---|---|
| `JARVIS_GOOGLE_CLIENT_ID`, `JARVIS_GOOGLE_CLIENT_SECRET` | empty | your Google OAuth client (Gmail and Calendar) |
| `JARVIS_GOOGLE_REDIRECT_URI` | `http://127.0.0.1:3040/api/v1/mail/oauth/callback` | must match the client |
| `JARVIS_GOOGLE_CALENDAR_REDIRECT_URI` | `http://127.0.0.1:3040/api/v1/productivity/calendar/oauth/callback` | must match the client |
| `JARVIS_WEB_URL` | `http://127.0.0.1:3040` | where the browser returns after a sign-in |
| `JARVIS_MAIL_SYNC_DAYS`, `JARVIS_MAIL_SYNC_MAX` | `14`, `300` | how much mail is read |
| `JARVIS_MAIL_SWEEP_SECONDS` | `60` | how often connected mail is synced |
| `JARVIS_GITHUB_APP_ID` | empty | your GitHub App's id |
| `JARVIS_GITHUB_PRIVATE_KEY_PATH` | empty | its `.pem`, kept outside the repository |
| `JARVIS_GITHUB_INSTALLATION_ID` | auto | only if the App is installed on several accounts |
| `JARVIS_SWIGGY_REDIRECT_URI` | `http://localhost:3040/api/v1/commerce/oauth/callback` | Swiggy sign-in return address |
| `JARVIS_CONTACT` | empty | your contact, sent only to Wikipedia (which asks automated clients for one); empty skips Wikipedia |
| `JARVIS_BRAVE_API_KEY` | empty | general web search |
| `JARVIS_OPENALEX_API_KEY` | empty | your own OpenAlex budget |

### Background work and reliability

| Variable | Default | Meaning |
|---|---|---|
| `JARVIS_PRODUCTIVITY_SWEEP_SECONDS` | `30` | reminder and automation checks |
| `JARVIS_PROACTIVE_SWEEP_SECONDS` | `30` | how often due monitors are looked for |
| `JARVIS_AGENT_LEASE_SECONDS` | `30` | an agent run left by a crashed worker is resumed after this |
| `JARVIS_AGENT_SWEEP_SECONDS` | `10` | how often such runs are looked for |
| `JARVIS_AGENT_MAX_RESUMES` | `3` | give up on a run interrupted more often |
| `JARVIS_BREAKER_FAILURES`, `JARVIS_BREAKER_WINDOW_SECONDS`, `JARVIS_BREAKER_COOLDOWN_SECONDS` | `3`, `60`, `30` | when a failing model provider is paused, and for how long |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | empty | send traces to your own collector; empty keeps them local |
| `JARVIS_OTEL_CONSOLE` | `false` | print spans to the API log |

### Backups (read by `scripts\backup.ps1`)

| Variable | Default | Meaning |
|---|---|---|
| `JARVIS_BACKUP_DIR` | `backups/` | where backups go |
| `JARVIS_BACKUP_PASSPHRASE` | empty | encrypt backups (losing it loses the backups) |
| `JARVIS_BACKUP_COPY_DIR` | empty | a second copy, e.g. an external drive |
| `JARVIS_DB_CONTAINER` | `jarvis-postgres` | the database container |

### Test only (refused unless `JARVIS_ENV=test`)

`JARVIS_EMBED_FAKE`, `JARVIS_VOICE_FAKE`, `JARVIS_COMPUTER_TEST_APP`, `JARVIS_COMPUTER_BROWSER_ALLOW_LOCAL`,
`JARVIS_RESEARCH_FETCH_LOOPBACK`, and the service addresses `JARVIS_GOOGLE_AUTH_URL`, `JARVIS_GOOGLE_TOKEN_URL`,
`JARVIS_GOOGLE_REVOKE_URL`, `JARVIS_GMAIL_API_URL`, `JARVIS_GOOGLE_CALENDAR_API_URL`, `JARVIS_GITHUB_API_URL`,
`JARVIS_SWIGGY_MCP_URL`, `JARVIS_GREENHOUSE_API_URL`, `JARVIS_LEVER_API_URL`, `JARVIS_ASHBY_API_URL`,
`JARVIS_WIKIPEDIA_API_URL`, `JARVIS_OPENALEX_API_URL`, `JARVIS_CROSSREF_API_URL`, `JARVIS_ARXIV_API_URL`,
`JARVIS_BRAVE_API_URL`, `JARVIS_WIKIPEDIA_SEARCH_URL`. They point JARVIS at the local stand-ins in
`apps/api/tests/` so tests never touch real services.

## In-app settings that control safety

| Where | Setting | Default |
|---|---|---|
| Agents | "Allow reversible changes without asking" (L2) | on |
| Agents | destructive actions (L3) need approval; money/external actions (L4) need approval and a typed code | always (cannot be turned off) |
| Computer | computer use | off |
| Proactive | each monitor and each data source (Mail, GitHub, Calendar, Finance, Career, Websites) | off |
| Proactive | background execution (master switch) and "agents may propose monitors" (each proposal still needs approval and arrives switched off) | on |
| Settings | quiet hours (also shown on the Proactive page) | off |
| Productivity | each automation | off |

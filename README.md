# JARVIS — Personal AI Operating System

JARVIS is a personal AI operating system: a local-first core that will understand, remember, research, build and act on the owner's behalf — with every consequential action gated by explicit approval.

> **Status (2026-12-30): v0.19.0, all 19 roadmap phases built; the final audit found no critical defects.** JARVIS is built and tested for one owner on their own Windows PC. It is not declared production-ready for anyone else: Gmail, Google Calendar, GitHub and Swiggy are complete but have run only against local stand-ins until you connect your own accounts; LinkedIn, bank connections, Blinkit and iOS are blocked; three medium security findings are documented. See the [release notes](docs/RELEASE_NOTES.md), [known limitations](docs/KNOWN_LIMITATIONS.md) and [testing report](docs/TESTING_REPORT.md).

Chat with JARVIS by typing or by voice, using a free local model or your own cloud keys. It remembers what you tell it, and you can see, edit, export or erase every memory. Fifteen specialised agents plan and carry out multi-step goals; anything destructive waits for your approval, and anything involving money or outside parties also needs a typed code. You and the agents write documents and code together in a workspace, and Forge builds software milestone by milestone with real tests. With your consent it works with Gmail, Google Calendar, GitHub, Swiggy, your bank statements, public job boards and research services, and background monitors tell you what needs attention.

## What works today

- **API** (FastAPI, Python 3.11): versioned `/api/v1`, owner bootstrap, Argon2id passwords, 15-minute access tokens, rotating refresh tokens with theft detection, login rate limiting, audit log, problem+json errors with request IDs, structured JSON logs, `/health/live` and `/health/ready`.
- **Database**: PostgreSQL 17 + pgvector with Alembic migrations; Redis 7.4.
- **Conversation**: streaming chat with Markdown replies, model choice per conversation, automatic fallback, read-only tools (time, activity, notifications), token and cost tracking, stop/retry, search, rename and confirmed delete.
- **Memory**: learns lasting facts from what you say (never secrets), hybrid search by meaning and keyword with local embeddings, versioned history with sources, procedures, past-conversation search, encrypted export/import, and database backups that are checked by restoring them.
- **Agents**: 15 specialised agents on LangGraph (Core, Research, Coding, GitHub, Email, Browser, Desktop, Memory, Finance, Commerce, Career, Document, Security, QA, Productivity). The Core Agent plans, independent steps run in parallel, results are handed on and reviewed by the QA Agent, failures are retried and taken over. Every tool call goes through one permission gateway (L1 read-only → L4 money/external); destructive actions need your approval, and money or external actions also need a typed code. Agents whose integrations are not built yet are marked “Not connected”.
- **Reliability**: agent runs survive crashes and restarts (they resume where they stopped, without repeating changes), a failing model provider is paused and the fallback used, database or Redis outages give clear "unavailable" answers and recover without a restart, and everything is traced with OpenTelemetry (kept local unless you point it at a collector). Settings → Reliability shows the state.
- **Workspace**: projects as folders on this PC with a file explorer, code editor and Markdown document editor, versioned files (who changed what, compare, restore), safe merging when two people or agents edit the same file, an allow-listed command runner (not a sandbox, and labelled so), a sandboxed web preview, live updates between windows, and agents that read, write and test code in the project, asking before running commands or deleting files.
- **Forge**: describe software; nine role agents (Architect, Frontend, Backend, Database, AI, DevOps, QA, Security, Code Reviewer) write a specification, architecture and milestones, wait for your approval, then build each milestone, run its real tests, review and fix until it passes, with a checkpoint report and a git commit per milestone. Only Python projects are verified end to end here.
- **Computer use** (off until you turn it on): the Browser Agent works in its own headless Chromium with none of your sign-ins; the Desktop Agent opens allowed apps (Notepad, Calculator, Paint) and controls only the windows it opened, through Windows UI Automation; files and commands go to a Computer project. Every action is observed again, checked and recorded with a screenshot. Submitting, deleting or running a command needs your approval, and paying or ordering also needs a typed code. JARVIS never signs in, solves CAPTCHAs or types passwords, PINs, OTPs or card numbers. **Stop now**, the desktop app's tray or Ctrl+Shift+F12 stops everything at once.
- **Gmail** (needs your own Google OAuth client): connect with Google's consent screen (read and draft permissions only); JARVIS keeps sender, subject, snippet and its own triage for the last 14 days, never email bodies. Local rules sort mail into categories and priorities, explain why, find deadlines and spot emails that need a reply or are waiting for one; summaries and thread analyses cite the emails they use; reply drafts use only facts from the thread and your words, with [CONFIRM: …] where something is missing, and are saved in your Gmail drafts. Sending needs you to press Send (or approve an agent's request with a typed code), and drafts with placeholders are refused. Follow-up reminders become notifications. Disconnect revokes access and deletes everything kept.
- **GitHub** (needs your own GitHub App): repository overview (stack, languages, tests, CI, docs and rule-based findings with reasons), commit analysis (authors, kinds, large commits, unclear messages), branches, checks and Actions runs, issues (open, comment, close), pull request reviews (rule checks on the diff plus optional model notes, posted only as a comment, never an approval), merging (refused while checks fail, the PR is a draft or has conflicts; pinned to the commit you reviewed; a protected branch needs its name typed, or an agent's L4 request approved with a code), Dependabot alerts plus a masked secret-pattern check, and import into a workspace project where you, agents or Forge change the code, write a README draft and open a **draft** pull request on a new `jarvis/` branch (refused if upstream changed the same files).
- **Finance**: import bank statements you download (CSV with Indian bank column names, or text PDFs), with a preview before anything is stored; duplicates are skipped and account, reference and phone numbers are masked; the file is not kept. Explainable categories (your rules, then keywords) that learn from your corrections; monthly summaries with last month's figures, top merchants, unusual payments and insights; budgets per category with one alert at 80% and one when exceeded; recurring payments and subscriptions detected from your history; savings goals with the monthly amount needed; cash entries; CSV export. Payments are only **prepared** as a UPI link for you to approve in your own UPI app. No bank or Google Pay connection exists for personal use, so none is used; JARVIS never asks for or stores a UPI PIN, OTP or banking password.
- **Desktop app** (`apps/desktop`, Electron): a secure window around JARVIS (isolated, sandboxed, locked to JARVIS), with a tray and the emergency stop. No installer yet.
- **Phone app** (`apps/mobile`, Expo / React Native): pair with a one-time code (no password on the phone; its token stays in the Android Keystore), chat with streamed replies, voice (tap to talk, replies read aloud), notifications while open and optional background checks, tasks, memory, projects, agent runs and approvals (with the typed code for high-impact actions), and "continue where you left off". Android APK built, unit-tested and smoke-tested on an emulator (not yet on a physical phone); **iOS not built** (needs macOS and Xcode). No remote push (needs your own Firebase/Apple accounts). See [apps/mobile/README.md](apps/mobile/README.md).
- **Voice**: push-to-talk (hold or click the mic), local speech-to-text (faster-whisper), spoken replies (Piper) you can interrupt, optional wake word (openWakeWord), microphone choice, and a red “Mic on” indicator with one-click mute whenever the microphone is open.
- **Web** (Next.js 16, React 19, Tailwind 4): setup, sign-in, command centre with the animated JARVIS visualiser, activity history, notifications, settings (synced to the server), session management, Ctrl+K command palette; dark and light themes; WCAG AA checked with axe; works from 375 px phones to 1920 px screens.
- **Career**: discovery from the public job boards (Greenhouse, Lever, Ashby) of companies you follow, each role marked with its verified source; your profile from the LinkedIn data export (only Profile, Positions, Education, Skills and Certifications are read) or typed in; rule-based job-description analysis (stipend, work mode, duration, eligibility, skills, deadline; “not given” when silent); eligibility check and an explained match score; ranking with paid internships first; company research from your boards and Wikipedia (when you set `JARVIS_CONTACT`); resume, cover letter, recruiter message and interview prep built only from your profile with `[CONFIRM: …]` gaps and a check that refuses invented skills or experience; application tracking DISCOVER → … → TRACK where approving, submitting and outcomes are yours. The Career Agent prepares and asks for your approval; it never submits or sends. LinkedIn API: blocked (partner-only).
- **Research and documents**: paper search on OpenAlex and arXiv (and Crossref by DOI), web search with your own Brave key or Wikipedia, each result marked with the service that returned it; projects with sources, full text read carefully (robots.txt respected, private addresses refused) or from your own files; findings saved only when the quote is word for word in the source; comparisons, research gaps and APA / IEEE / BibTeX bibliographies built from stored fields; summaries, literature reviews, gap analyses and reports labelled "AI interpretation" with their citations and quotes checked against the sources (or written from verified material only when no model is set up); documents written and exported as Word, PDF, Excel, PowerPoint, HTML or Markdown; analysis of PDF, DOCX, XLSX, PPTX and Markdown files.
- **Productivity**: Google Calendar with its own consent (calendar events only; guests are emailed only if you choose), tasks with priorities and due dates, reminders that repeat, deadlines from tasks, reminders, mail and career, tasks suggested from your email, a schedule that fits your tasks around your calendar (you apply it), daily briefing and weekly summary counted from your data, and background automations that stay off until you turn them on and only ever create JARVIS notifications.
- **Shopping**: Swiggy Instamart and Swiggy Food through Swiggy's official MCP servers (Swiggy Builders Club), signed in with OAuth on Swiggy's own page; JARVIS keeps only a sealed token, the chosen address's id and label, your lists and the orders placed through it. Live search with a comparison (lowest price, best value by unit price, best rated, biggest discount, each with its reason); fields Swiggy does not give stay "not given". Shopping lists with picked products, cart preparation, checkout bound to the exact cart you confirmed (typed PLACE ORDER), payment status for orders that need payment in your own app, Swiggy order history and tracking, suggestions from your own buying pattern and Swiggy's go-to items. The Commerce Agent searches and compares on its own, fills the cart only after your approval and places an order only with a typed code. Blinkit: blocked (no official API; JARVIS does not scrape).
- **Proactive**: background monitors you set up on the Proactive page: morning briefing, email, GitHub, projects (failed agent runs, approvals left waiting), deadlines, internships, budgets, task follow-ups and up to 10 websites. Each is created switched off, reads only the sources you allow (all off to start), runs as often as you choose, and only tells you (a notification, or just the Proactive page). Quiet hours hold notifications until they end; one switch pauses everything. Agents can propose a monitor, but only with your approval, and it arrives switched off.
- **Tests**: 475 backend tests (+14 live) (unit + integration against real Postgres/Redis, migration cycle/drift, a memory recall benchmark, fault injection (database/Redis cut, API killed mid-task), the workspace (merges, command runner isolation, sandboxed preview, agents writing and testing code), computer use against real Chromium and Windows UI Automation, Gmail against a local stand-in for Google, GitHub against a local stand-in for the GitHub API, finance on synthetic bank statements, shopping against a local stand-in for Swiggy's MCP servers, career against a local stand-in for public job boards, research against a local stand-in for OpenAlex, Crossref, arXiv, Brave and Wikipedia, Google Calendar against the Google stand-in, and live checks of three real public job boards, of OpenAlex and Crossref, of the local model, voice engines and backup restore), 128 frontend unit tests, desktop-shell security tests, 31 phone-app tests (Jest + React Native Testing Library) and an Android release build, 109 end-to-end browser tests (99 run per CI pass, the rest desktop-only) (Playwright + axe, desktop and mobile, with scripted test-only model and voice engines), production build, CI on GitHub Actions.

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

## Using JARVIS

The [user guide](docs/USER_GUIDE.md) covers every part: AI models, voice, memory, agents, the workspace, Forge,
computer use, Gmail, GitHub, finance, shopping, career, research and documents, productivity, proactive
monitors, reliability and backups.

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
apps/desktop  Electron desktop shell (tray, emergency stop)
apps/mobile   Expo companion app (Android; iOS needs macOS)
workers/      reserved (background work runs inside the API)
infra/docker  compose file and database init
scripts/      setup / dev / test-all PowerShell scripts
docs/         architecture, system design, roadmap, testing strategy, ADRs, progress tracking
```

## Documentation

- Start here: [Installation](docs/INSTALLATION.md) · [Configuration](docs/CONFIGURATION.md) · [User guide](docs/USER_GUIDE.md) · [Release notes](docs/RELEASE_NOTES.md) · [Known limitations](docs/KNOWN_LIMITATIONS.md)
- Reference: [API](docs/API.md) ([OpenAPI schema](docs/api/openapi.json)) · [Architecture](docs/ARCHITECTURE.md) · [System design](docs/SYSTEM_DESIGN.md) · [Architecture decisions](docs/adr/)
- Quality: [Security](SECURITY.md) · [Testing report](docs/TESTING_REPORT.md) · [Testing strategy](docs/TESTING_STRATEGY.md)
- Project: [Roadmap](docs/DEVELOPMENT_ROADMAP.md) · [Progress](docs/progress/MASTER_PROGRESS.md) · [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md)

## Licence

Private project. [CONFIRM: licence] — no licence has been chosen yet.

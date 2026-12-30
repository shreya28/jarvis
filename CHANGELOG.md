# Changelog

All notable changes. Format based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow SemVer.

## [0.19.1] — 2026-12-30

### Security — the three medium findings left open by the Phase 19 audit
- Workspace and computer-folder command approvals list the files agents changed since the last command, and are bound to them (`_changed`). If any change after the check, the command is refused and must be asked for again.
- Saving a memory or a procedure needs the owner's approval (L3) once the run has used any tool whose result can hold someone else's text (default-deny list `OWNER_ONLY_RESULTS`). The approval says which tool read it. The Document Agent's cap rises to L3 so it can ask rather than be refused.
- Desktop clicks are judged on the real control (`press_level`, as for browser buttons). The control's name is bound into the approval and checked again when acting, and Enter needs approval. The test window gained a Send button.

### Changed
- Version 0.19.1 in the API, web, desktop and phone packages.

## [0.19.0] — 2026-12-30

### Security — Phase 19 (final audit)
- Chat and Forge now apply each tool's `assess` hook. Before, chat ran every L1 tool without it, so `research_read_page` could fetch a link that no search or saved source produced, which needs L3 approval. Text injected into an email could have used this to send inbox details to another site. `run_tool` now refuses any call whose real target needs more than the caller cleared, and strips `_` keys a model tries to supply.
- The Browser Agent refuses local and private addresses (`localhost`, `10.x`, `192.168.x`, link-local and cloud metadata). A request guard in Chromium aborts any request that resolves to one, including redirects and requests made by the page. `JARVIS_COMPUTER_BROWSER_ALLOW_LOCAL` lets the local test pages through, in tests only.
- Research reading and website monitors check the address actually connected to, which closes a DNS-rebinding gap between the host check and the connection.

### Added
- Performance budget tests (`tests/test_performance.py`, marker `perf`).
- Release documentation: [installation](docs/INSTALLATION.md), [configuration](docs/CONFIGURATION.md), [API reference](docs/API.md) generated from the OpenAPI schema ([openapi.json](docs/api/openapi.json)), [user guide](docs/USER_GUIDE.md), [known limitations](docs/KNOWN_LIMITATIONS.md), [testing report](docs/TESTING_REPORT.md) and [release notes](docs/RELEASE_NOTES.md).

### Changed
- [SECURITY.md](SECURITY.md) rewritten to describe the controls that exist, with the audit's findings and their status. [ARCHITECTURE.md](docs/ARCHITECTURE.md) updated from the Phase 0 baseline to the final architecture.
- The README is shorter; the per-feature "Using …" sections moved to the user guide.

## [0.18.0] — 2026-12-29

### Added — Phase 18 (Proactive intelligence)
- Background monitors (decision record: ADR 0019), on the new **Proactive** page and at `/api/v1/proactive`: morning briefing, email, GitHub, projects (agent runs and Forge plans), deadlines, internships, budgets, task follow-ups and website monitoring (up to 10 pages). Every monitor is created switched off and only reports; none acts.
- Controls: frequency per monitor within each kind's limits (daily kinds at a local time), notify or keep results on the page only, run now, run history (last 30), and a background switch that pauses everything without replaying missed runs.
- Data access per source (Mail, GitHub, Google Calendar, Finance, Career, Websites), all off by default; a monitor cannot be switched on while its source is off.
- Quiet hours now hold notifications until the window ends (monitors and the Phase 16 automations); held notifications are not listed, counted or marked read early.
- Scheduler: one sweeper (`JARVIS_PROACTIVE_SWEEP_SECONDS`, default 30) with `FOR UPDATE SKIP LOCKED` leases, a 60 s limit per run, backoff up to a day and one alert after 3 failures in a row.
- Agent tools: `proactive_monitors` (L1) and `proactive_create_monitor` (L3, needs your approval, created switched off); you can forbid agents from proposing monitors. Added to the Productivity Agent.
- Database: `proactive_monitors`, `proactive_runs`, `proactive_prefs`, and `notifications.deliver_after`.

### Changed
- Productivity's daily briefing and deadline alerts step aside while the matching Proactive monitor is on.
- Career `refresh_all` and Finance `check_alerts` accept options so monitors can refresh or alert without duplicate notifications.

### Fixed
- The workspace live-events listener (Phase 8) could hang app shutdown when it was cancelled inside redis-py's `pubsub.listen()`. This showed on CI as two 40-minute stalls. It now polls with a 1 s timeout, and stop waits at most 5 s.
- Links inside text on the Productivity and Proactive pages are underlined (axe `link-in-text-block`).
- Tests: app shutdown in the test fixture fails within 60 s and prints the stuck tasks' stacks, instead of stalling.

## [0.17.0] — 2026-12-28

### Added — Phase 17 (Mobile companions)
- Phone app `apps/mobile` (Expo SDK 58, React Native, TypeScript). Decision record: ADR 0018. One codebase for Android and iOS; no business logic of its own, every screen calls the existing API.
- Device pairing: Settings → **Phones** makes a one-time 10-character code (10 minutes, only its hash stored, a new code cancels the old one). `/api/v1/devices` endpoints: pair (public, rate limited per address and in total, audited, notifies you), refresh (device sessions only, rotation with reuse detection), unpair, list, remove. Removing a phone, or "Sign out everywhere", ends its access at once.
- On the phone: refresh token in the Android Keystore / iOS Keychain, access token in memory only; plain HTTP only to this device or the emulator host (network security config and iOS ATS), HTTPS for anything else; optional fingerprint or face lock.
- Screens: Home ("continue where you left off", running agents, waiting approvals, overdue tasks, unread), Chat (streamed replies, voice: tap to talk, replies read aloud), Tasks, Memory, Agents (runs, approvals with the typed code for high-impact actions, projects), Inbox, Settings.
- Notifications on the phone: checked every 30 s while open, plus an optional background check (off by default; the phone decides how often, 15 min at the earliest). Remote push (Firebase / Apple) is not built: it needs your own accounts.
- Tests: `tests/test_devices.py` (14), mobile Jest + React Native Testing Library (31), web unit tests for the Phones section, a browser test for pairing and removing a phone. CI jobs `mobile` (types, tests, audit) and `android` (release APK, uploaded as an artifact).

### Fixed
- Android 15 draws apps edge to edge, so the header sat under the status bar (found in the emulator smoke test); the app now pads by the status bar height on Android.

### Not done
- iOS: not built or tested (needs macOS and Xcode).
- Not yet tried on a physical phone (smoke-tested on an Android 15 emulator).

## [0.16.0] — 2026-12-28

### Added — Phase 16 (Research, documents and productivity)
- Research system. Investigation in ADR 0017. Paper search on OpenAlex and arXiv (Crossref for DOIs), no key; web search with your own Brave key, otherwise Wikipedia's search (needs `JARVIS_CONTACT`). Every result keeps the service that returned it, its API URL and when it was read.
- Careful page and PDF reading: http(s) only, private and local addresses refused at every redirect, robots.txt respected, size caps, no scripts run. Agents may read only links from a search or a saved source; other links need approval (L3).
- Projects with sources (verification record), full text, files as sources, findings saved only when the quote is word for word in the source, comparison tables, research gaps (stated by the sources plus counted observations), and APA / IEEE / BibTeX bibliographies from stored fields only.
- Summaries, literature reviews, gap analyses and reports: labelled "AI interpretation" with model and date; citations to missing sources are removed and listed; quotes not found in their source are marked. Without a model, written by rules from verified material only.
- Documents: write, edit and export as Markdown, Word (DOCX), PDF, Excel (XLSX), PowerPoint (PPTX) and HTML; read and analyse PDF, DOCX, XLSX, PPTX, Markdown, text and HTML files (zip-bomb checks, no macros, formulas as saved values). New dependencies: python-docx, openpyxl. PPTX is written directly; PDF uses the Chromium already installed for computer use.
- Productivity: Google Calendar with your Gmail OAuth client and its own consent (`calendar.events` only; guests emailed only when you choose), tasks, repeating reminders, deadlines from tasks, reminders, mail and career, tasks suggested from email, schedules placed around your calendar (applied only when you choose, optionally to the calendar), daily briefing and weekly summary counted from your data.
- Background automations (daily briefing, weekly summary, deadline alerts): off until you turn each on; they only create JARVIS notifications. A sweeper every 30 s (`JARVIS_PRODUCTIVITY_SWEEP_SECONDS`) also delivers due reminders.
- Agents: Research and Document agents live with 14 research tools; Productivity Agent live with 16 tools (events with guests, event changes and deletions, and deleting a task need approval). `create_reminder` takes a time and a repeat.
- Web: **Research** (projects, search, documents, analyse a file, erase) and **Productivity** (briefing, tasks, schedule, calendar, deadlines, reminders, automations, erase) pages; capabilities and Integrations updated.
- Tests: `tests/fake_research.py` (invented papers and a small website), Calendar added to `tests/fake_gmail.py`, `tests/test_research.py`, `tests/test_productivity.py`, an opt-in live check against the real research services, and two browser tests.

### Changed
- The `web_search` placeholder tool is removed; research tools replace it.
- All-day calendar dates sent as `YYYY-MM-DD` are kept as dates (they were read as midnight times).

## [0.15.0] — 2026-12-27

### Added — Phase 15 (Career)
- Career assistant. Investigation in ADR 0016: LinkedIn's self-serve API gives only sign-in (name, email, photo) and its job and profile APIs are partner-only, so LinkedIn stays **blocked**; the authorised path for your own profile is LinkedIn's data export.
- LinkedIn data-export import (ZIP or CSV): only Profile, Positions, Education, Skills and Certifications are read; connections and messages are never opened. Profile editor and preferences (roles, locations, work modes, lowest stipend, internships only) with suggestions.
- Discovery from the public job boards of companies you follow: Greenhouse, Lever and Ashby (no key), by careers link or board name; every role keeps its verified source and time; roles that disappear are closed; a notification for new roles. Manual roles are marked not verified.
- Job-description analysis by rules: stipend (₹, k, lakh, LPA; monthly), unpaid, work mode, duration, eligibility sentences, degrees, graduation years, years of experience, deadline, skills. Fields not stated are null ("not given").
- Eligibility check (meets / check / may not meet, with reasons), explained match score (skills 60, eligibility 20, preferences 20), ranking with paid internships first.
- Company research: open roles on your boards plus Wikipedia's summary when you set the optional `JARVIS_CONTACT` (Wikimedia asks automated clients for contact details).
- Tailored resume, cover letter, recruiter message and interview preparation built only from your profile with `[CONFIRM: …]` gaps; a claims check refuses agent documents that name skills or experience the profile does not support.
- Application tracking DISCOVER → RESEARCH → MATCH → PREPARE → REVIEW → APPROVE → SUBMIT → TRACK with history, next action and outcome; approve, submit and outcome are the owner's.
- Career Agent (limited) with 12 tools: L1 profile, opportunities, opportunity, analyse JD, research company, applications (also in chat); L2 track, update stage (up to review), add opportunity, generate and save documents; L3 request approval. JARVIS never submits applications or contacts recruiters.
- Web: **Career** page (opportunities, applications, profile, job boards, JD analysis, erase); Integrations list company job boards as built and the LinkedIn API as blocked.
- Tests: `tests/fake_boards.py` (public board shapes, invented companies), `tests/test_career.py`, a live check against three real public boards, and a browser test.

### Changed
- The blocked `submit_job_application` tool now explains that JARVIS never submits applications.

## [0.14.0] — 2026-12-27

### Added — Phase 14 (Commerce)
- Shopping through **Swiggy's official MCP servers** (Swiggy Builders Club): Instamart (`/im`) and Swiggy Food (`/food`). Investigation in ADR 0015; Blinkit has no official API or MCP and is listed as blocked (no scraping).
- Sign-in with Swiggy: OAuth 2.1 with dynamic client registration and PKCE on Swiggy's own page; tokens sealed (AES-GCM); refresh before expiry and on 401; "reconnect" after revocation; disconnect signs out at Swiggy. Settings `JARVIS_SWIGGY_REDIRECT_URI` and (tests only) `JARVIS_SWIGGY_MCP_URL`.
- A small MCP client (Streamable HTTP, JSON and SSE answers, sessions, 401/419/429 handling) and schema-driven arguments: tool inputs are read from Swiggy's `tools/list`, and a call JARVIS cannot map is refused, never guessed.
- Live search with comparisons: price, MRP and discount, pack size, unit price (per 100 g / 100 ml / piece), rating, review count, availability; picks for lowest price, best value, best rated and biggest discount with reasons. Fields Swiggy does not give are shown as "not given".
- Shopping lists with product snapshots, list to cart, cart preparation and clearing, checkout bound to the cart you confirmed (typed PLACE ORDER, refused if the cart changed), payment status and confirmation for orders that need payment in your own app, orders placed through JARVIS, Swiggy order history and live tracking, explainable recommendations from your own buying pattern plus Swiggy's go-to items, erase.
- Commerce Agent (limited until you connect Swiggy) with 9 tools: L1 search, cart, lists, recommendations, orders, track (also in chat); L2 add to list; L3 prepare cart (approval, products by search ref resolved server-side); L4 checkout (approval + typed code, bound to the cart's fingerprint, total, items and address).
- Web: **Shopping** page (connect and address, search and comparison, lists, cart and checkout, orders and tracking, suggestions, erase); Integrations list Swiggy as built and Blinkit as blocked.
- Tests: `tests/fake_swiggy.py`, a local stand-in with Swiggy's documented tool names and an invented catalogue, used by the API tests, the browser test and CI.

### Changed
- The blocked `place_order` placeholder tool is replaced by the commerce tools.

## [0.13.0] — 2026-12-27

### Added — Phase 13 (Finance)
- Personal finance from statements you import. Investigation recorded in ADR 0014: Google Pay offers no API for personal transaction history, and Account Aggregator data goes only to regulated institutions, so JARVIS imports files and never connects to a bank.
- Statement import with a preview first: CSV with Indian bank column names (HDFC-, ICICI-, SBI-style, signed-amount exports), day-first dates, Indian digit grouping, Dr/Cr; text PDFs with the direction taken from the running balance. Password-protected PDFs are refused without asking for the password; scanned PDFs and spreadsheets are refused with what to do instead. 5 MB and 5,000 rows per file; the file is never kept. Undo per import.
- Privacy: account, reference and phone numbers masked to their last four digits, UPI IDs shortened, PINs, OTPs, passwords and CVVs refused in any text, account nicknames only. Erase all finance data.
- Duplicate detection across overlapping statements (fingerprints that keep two identical payments on one day apart) and possible-duplicate flags against manual entries.
- Explainable categorisation for Indian merchants and narrations (your rules, then keywords, then defaults, each with its reason) that learns a rule when you recategorise a merchant.
- Monthly summary (money in, spending, refunds, savings and rate, categories against last month and budgets, top merchants, unusual payments, insights), six-month trend, CSV export with formula escaping.
- Budgets per category (every month or one month) with one notification at 80% and one when exceeded, per month.
- Recurring payments and subscriptions detected from your history (weekly to yearly, amounts within 15%), dismissable, plus ones you add.
- Savings goals with the monthly amount needed and a comparison with your recent savings.
- Prepared payments: a `upi://pay` link for your own UPI app, where you check the payee and approve with your PIN; JARVIS never makes a payment.
- Finance Agent is live with 9 tools (L1 reads, also in chat; L2 add entry, set budget, recategorise; L3 prepare payment). No tool deletes, imports or moves money.
- Web: **Finance** page (overview, transactions with editing, import with preview and history, budgets, recurring, goals, payments). Integrations list Google Pay and Account Aggregator as blocked, with the reason.
- Dependency: `pypdf` (pure Python) for reading PDF statements.

### Changed
- The blocked `finance_summary` placeholder tool is replaced by the finance tools.

## [0.12.0] — 2026-12-27

### Added — Phase 12 (GitHub)
- GitHub through the REST API as **your own GitHub App** (RS256 App JWT → 1-hour installation token, in memory only). Settings `JARVIS_GITHUB_APP_ID`, `JARVIS_GITHUB_PRIVATE_KEY_PATH`, optional `JARVIS_GITHUB_INSTALLATION_ID`. See ADR 0013.
- Repository analysis: overview from the git tree and languages (stack, tests, CI workflows, docs, large and sensitive files) with rule-based findings and their reasons; commit analysis (authors, kinds, most-changed files, large commits, unclear messages); branches with protection, checks, Actions runs.
- Pull request reviews: rule checks on the diff (debug statements, new TODOs, code without tests, large changes, sensitive files, deleted files) plus optional model notes limited to the diff; posted only as a **comment** pinned to the reviewed commit, never as an approval; a review gone stale is refused.
- Merging: refused while checks fail, while a draft or with conflicts; the merge sends the reviewed head SHA so new commits stop it; protected bases need the branch name typed by you, or an agent's L4 request approved with a code.
- Issues (open, comment, close), `jarvis/` branches (never reusing an existing name), re-running failed Actions jobs.
- Vulnerabilities: Dependabot alerts (with the reason when unavailable) plus JARVIS's own masked secret-pattern check.
- Workspace import and draft pull requests: text files of a branch go into a workspace project (hidden, binary, over-1 MB and secret-holding files skipped); changes made there by you, agents or Forge go to a new `jarvis/…` branch as a **draft** pull request, after comparing with upstream and refusing when the same files changed. README drafts from the repository's own files with [CONFIRM: …] placeholders, written with merge-on-save.
- GitHub Agent (now "limited": works once your App is installed) with 20 tools from L1 to L4; read-only GitHub tools are also available in chat. Repository text is marked as untrusted input.
- Web: **GitHub** page (setup steps; repository picker; overview, pull requests with review and merge, issues, branches, commits, security, workspace import, README and draft pull request).
- Tests run against `tests/fake_github.py`, a local stand-in for GitHub's documented endpoints with a throwaway key and invented repositories; the API URL can be changed only when `JARVIS_ENV=test`.

### Changed
- The blocked `github_create_issue` placeholder tool is replaced by the GitHub tools.

### Fixed
- Permission gateway: the rule against long numbers in agent arguments no longer refuses record ids (UUIDs) and commit SHAs, which made some sends, merges and workspace actions fail at random. Values a tool binds from the real target (`_` keys) are not scanned, and a model can no longer supply them itself.

## [0.11.0] — 2026-12-26

### Added — Phase 11 (Gmail)
- Gmail through the official Gmail REST API with **your own Google OAuth client** (authorisation code + PKCE, single-use state, scopes `gmail.readonly` and `gmail.compose` only). Tokens are encrypted at rest; **Disconnect** revokes them at Google and deletes everything JARVIS kept. See ADR 0012.
- Sync of the last 14 days (`JARVIS_MAIL_SYNC_DAYS`, `JARVIS_MAIL_SYNC_MAX`): sender, subject, snippet and triage are kept; email bodies are read for triage and dropped.
- Local triage with reasons: categories (careers, academic, finance, events, newsletters, promotions, social, updates, personal), priority (high/normal/low), deadline extraction (Indian day-first dates, month names, weekdays, today/tomorrow, only next to words such as "by", "due", "last date"), needs-reply and waiting-for-reply detection.
- Summaries (today, yesterday, this week) and thread analyses written by the model from the emails themselves, with [n] citations checked against the sources; a plain count when no model answers.
- Reply drafts: from your words or written by JARVIS using only facts from the thread and your instructions, with [CONFIRM: …] for anything missing; saved in your Gmail drafts too (threaded with In-Reply-To/References).
- Sending: your own Send button (after a confirmation naming recipient and subject), or an agent's L4 request approved with a typed code. Drafts with placeholders, without a recipient, or changed after the approval are refused.
- Follow-up reminders become notifications when due, and close by themselves when the other person replies.
- Email Agent (now "limited": works once Gmail is connected) with tools `mail_attention`, `mail_digest`, `mail_search`, `mail_read_thread` (L1, also in chat), `mail_draft_reply`, `mail_set_follow_up` (L2) and `mail_send_draft` (L4). Email text is marked as untrusted input.
- Web: **Mail** page (setup steps, connect/reconnect, summary with linked sources, needs attention, inbox by category, live Gmail search, thread view, analysis, reply drafting, drafts with edit/save/send/discard, follow-ups, disconnect).
- Tests run against `tests/fake_gmail.py`, a local stand-in for Google's documented endpoints with an invented inbox; Google endpoint URLs can be changed only when `JARVIS_ENV=test`.

### Changed
- The blocked `send_email` placeholder tool is replaced by the mail tools.
- Capability status "ready": built and tested, waiting for the owner's own credentials (Gmail).

## [0.10.0] — 2026-12-26

### Added — Phase 10 (computer use)
- Computer use, **off until you turn it on** (Computer page). The Browser and Desktop agents are now live; chat never gets these tools. See ADR 0011.
- Browser Agent: JARVIS's own headless Chromium (Playwright), a fresh profile per owner with no access to your sign-ins, downloads off. Tools: open a page, observe it (address, title, text and numbered elements), type, press elements and keys, go back.
- Desktop Agent: opens only allow-listed apps (`JARVIS_COMPUTER_APPS`, default Notepad, Calculator, Paint) and controls only windows it opened itself, through Windows UI Automation patterns (no blind clicks); keys go only to its own window in front, from an allow-list. Files and commands live in a per-owner **Computer** workspace project (versions, timeline and the Phase 8 command allow-list).
- OBSERVE → UNDERSTAND → PLAN → EXECUTE → VERIFY: every action observes again afterwards and checks an optional `expect` (text shown, address, title, field value, exit code, file content). The result says verified, check failed or not checked; it never claims more.
- Permission tiers judged on the real target: pressing an element is L2, L3 if it submits, sends or deletes, L4 if it pays, orders or transfers (approval plus a typed code). The element's label is bound into the approval and checked again at the moment of acting. Running a command, deleting a file and closing a window are L3.
- Never: signing in, CAPTCHAs, one-time codes, passwords, PINs or card numbers (refused by field type, label and content), non-web addresses (`file:`, `javascript:`), Windows-key or Alt shortcuts, apps not on the list, windows JARVIS did not open.
- Evidence: every action (done, failed or refused) is recorded with its arguments, level, the state afterwards, the checks and a screenshot (kept on disk, last 300 per owner, served only to their owner).
- Emergency stop: **Stop now** (Computer page), the tray item or Ctrl+Shift+F12 in the desktop app turns computer use off at once, ends the session, closes the browser and releases the windows. Sessions also end after 10 minutes idle (`JARVIS_COMPUTER_IDLE_MINUTES`).
- JARVIS desktop app (`apps/desktop`, Electron): a window around the JARVIS web app with context isolation, a sandboxed renderer and no Node in the page; navigation locked to JARVIS (other links open in your browser); only the microphone is granted; tray, single instance, Ctrl+Shift+Space to show. No installer yet.
- Web: **Computer** page (switch, status, permission tiers, live action log with checks and screenshots).

### Changed
- The permission gateway accepts a level judged by a tool's `assess` hook (never below the tool's own level); approvals store that level.
- Agents can have more tool rounds per turn (computer agents: 12; others stay at 4).

### Fixed
- Chromium shutdown on Windows could take 40 s; the stop no longer waits for it.
- Security: Pillow removed (CVE-2026-137940 had no fixed release); desktop screenshots are encoded by mss.

## [0.9.0] — 2026-12-26

### Added — Phase 9 (JARVIS Forge)
- Forge builds: describe software and Forge runs the spec's 12-step loop on a new workspace project: specification → architecture → milestones → **your approval** → project structure → for each milestone implement → run the tests → review → fix → docs → checkpoint → security review. See ADR 0010.
- Nine role agents with their own roster (the 15 JARVIS agents are unchanged): Architect, Frontend, Backend, Database, AI, DevOps and QA Engineers (read and write project files), and the Security Engineer and Code Reviewer (read-only). None can delete files or run commands.
- Plan approval bound to the exact plan: approving sends a hash of the specification, architecture, milestones and test command; a changed or forged plan is refused (`409`). Before approval the gateway refuses every change by a role agent. You can ask for a revised plan (up to 5 times).
- Forge itself runs the approved test command (allow-list checked, first word pytest / `python -m pytest` / `npm test` / `node --test`) and local git, recorded as actor `forge`.
- Deterministic milestone gate: complete only when the test command exited 0, the runner reported passed tests and no failures, and the Code Reviewer approved with every acceptance criterion confirmed. Otherwise the reasons and the test output go to the engineers for a fix round (3 at most), then the build stops and asks you. A model saying "done" never completes a milestone.
- Checkpoint report per milestone (`forge/checkpoints/MNN.md`) with all nine mandatory sections, assembled from recorded test runs, file versions and reviews; one git commit per completed milestone; `forge/REPORT.md`; `HANDOFF.md` so any developer or coding tool (Claude Code, Antigravity or another) can continue from the folder.
- Durable builds: leases and the sweeper resume an interrupted build at its stage (3 restarts at most); retry after a failure; cancel.
- Web: **Forge** page (builds, new build, the team) and a build page with the workflow stepper, plan review (approve or revise), milestones with test rounds and checkpoint reports, the security review and a live timeline. Workspace labels Forge's work ("Forge Backend Engineer created …", "JARVIS Forge ran pytest …").

### Changed
- Agent leases (`claim`, `release`, `heartbeat`) take the table as a parameter so Forge builds reuse them.

## [0.8.0] — 2026-12-26

### Added — Phase 8 (collaborative workspace)
- Workspace projects: each is a folder on this PC (`JARVIS_WORKSPACE_ROOT`, default `data\workspaces`), started blank or from a Python, web page or research template. See ADR 0009.
- Versioned files: every save, rename, delete, restore and command-made change is a full version with who made it (you, an agent, a command or an edit outside JARVIS). Any version can be compared or restored.
- Collaboration by merge: a save names the version it started from. If the file moved on, nothing is overwritten; JARVIS returns a three-way merge (combined when the edits touch different lines, marked when they overlap) for you to check. Edits made outside JARVIS are detected and recorded first.
- Live project socket: open windows see file changes, command output and who has which file open at once, across API processes through Redis.
- Command runner: allow-listed commands only (python, pytest, node, `npm test`/`npm run`, local git, ls, cat), no shell, no chaining or redirects, a minimal environment without JARVIS settings or keys, git kept out of the JARVIS repository, time and output limits. Labelled "not a sandbox".
- Sandboxed preview: HTML pages served under a 10-minute preview link with a CSP sandbox (scripts run; no network, no JARVIS session), shown in an iframe.
- Agents in projects: runs can be started on a project; agents read and search files (L1), write and edit them (L2) and ask before deleting a file or running a command (L3). Versions and commands record which run made them. QA review now sees the files actually changed and the real command output.
- Web: Workspace page (projects) and project page with file explorer and search, code editor (CodeMirror) and Markdown document editor with live preview, merge dialog, terminal, preview, agent panel (start runs, approve, save a result as a document) and timeline with diffs and restore.

### Changed
- Workspace file tools are offered to agents only in runs started from a project.
- Commands use JARVIS's Python with pytest plugin auto-loading switched off, so a project's tests do not load JARVIS's own test plugins.
- Three-way merge treats CRLF and LF line endings as the same and keeps the file's own style.

## [0.7.0] — 2026-12-24

### Added — Phase 7 (reliability)
- Durable agent runs: the worker driving a run holds a renewable lease; a sweeper (at startup and every 10 s) resumes runs whose worker crashed, was killed or lost the database, from the last finished step. Runs interrupted more than 3 times are stopped and you are told. See ADR 0008.
- Changes are never repeated on resume: per-step idempotency for every L2+ tool call; an approved action interrupted mid-run is marked "may or may not have happened" and you are notified (never re-run automatically); decisions whose follow-up never ran are settled.
- Circuit breaker per model provider: paused after 3 failures in 60 s, one trial after 30 s; the fallback model is used at once meanwhile.
- Retries with exponential backoff and jitter.
- Database and Redis outages return `503` problem responses with `Retry-After` instead of `500`; working memory degrades gracefully without Redis.
- OpenTelemetry tracing and metrics (HTTP, agent runs/steps/tools, model calls); exported only when `OTEL_EXPORTER_OTLP_ENDPOINT` is set; trace ids in every log line; no message text or tool arguments in spans.
- API: `GET /system/reliability`, `POST /system/breakers/{provider}/reset`; runs report `resumed_count`.
- Web: Settings → Reliability (services, model providers with "Try again now", agent recovery); run details say when a run was resumed.
- Fault-injection tests: database and Redis connections cut through a TCP proxy, the API process hard-killed mid-run and restarted.

### Changed
- A server restart no longer fails running agent runs; they resume.
- Agent prompts forbid citing sources no tool returned and require describing tool results exactly (Phase 6 live-run finding).

## [0.6.0] — 2026-12-24

### Added — Phase 6 (agents and permission gateway)
- Agent registry with 15 agents (instructions, tools, maximum permission level, honest status); a new agent is one registry entry. See ADR 0007.
- Permission gateway: L1 read-only, L2 reversible (optional auto-allow), L3 destructive (approval), L4 financial or external (approval plus typed code). Tools without an integration are listed as blocked and never run; sensitive arguments are refused.
- Approvals bound to a SHA-256 hash of the exact action, single-use (atomic claim), expiring after 24 hours, tamper-checked before running, owner-only, audited.
- LangGraph orchestrator: Core-agent planning with dependencies (keyword fallback), parallel steps, handoffs of results and notes, structured outputs, retries with backoff, Core-agent takeover, skipped dependents, QA review (never of its own work), final summary, cancel, interrupted-run marking at startup.
- New tools: `remember`, `create_reminder`, `save_procedure` (L2), `forget_memory` (L3), `find_procedure` (L1, agents follow saved procedures); blocked placeholders for web search, browser, desktop, email, GitHub, finance, orders and job applications.
- API: `/agents`, `/agents/runs`, `/agents/runs/{id}`, `/agents/runs/{id}/cancel`, `/approvals`, `/approvals/{id}/approve|reject`; setting `agents_auto_reversible`.
- Web: Agents page (runs with live stages and steps, approvals inbox, all agents), sidebar badge for approvals waiting, approval dialogs.

## [0.5.1] — 2026-12-24

### Added — Phase 5.1 (memory specification gaps)
- Memory kinds `decision`, `goal`, `date`, `config`; `happened_on` dates on memories.
- Knowledge graph: entities (person, project, place, organisation, thing) linked to memories with relations; `GET /memory/entities`, `GET /memory/graph`.
- Memory timeline (`GET /memory/timeline`) and retrieval by entity, by when it was learned and by when it happened; `search_memory` accepts date windows; named entities in a message bring their memories into the reply.
- Duplicate detection across labels (`outcome: "duplicate"`).
- Web: Timeline and Connections tabs, date and entity fields, entity filter, “Learned” filter, duplicate notice.

### Fixed
- The 0.5.0 progress report described Phase 5 as complete although these specification items were missing; the report is corrected.

### Changed
- `scripts/e2e.ps1` keeps the test API's log in the temp folder.

## [0.5.0] — 2026-12-24

### Added — Phase 5 (long-term memory)
- Memory tables: versioned memory items with pgvector embeddings and full-text search, versioned procedures, and `memory_refs` on messages. See ADR 0006.
- Local embeddings through Ollama (`nomic-embed-text:v1.5`); memory keeps working with keyword search when the model is unavailable, and `reindex` catches up.
- Hybrid recall in every reply (pinned + relevant + last turn's), shown in the chat as “Used N memories”; read-only `search_memory` tool.
- Background learning from the owner's own messages, with a sensitive-data filter (passwords, PINs, OTPs, card/bank/ID numbers, keys) applied to every way a memory can be saved.
- Memory API: items (list/search/add/edit/pin/delete with history), stats, reindex, past-conversation search, working memory, procedures, encrypted export/import, forget-all with typed confirmation.
- Web: Memory page (memories, procedures, past conversations, controls & backup) and settings to turn memory use and learning on or off.
- Database backups: `python -m jarvis.ops.backup` and `scripts\backup.ps1` (dump, checksum manifest, optional encryption, second copy, restore check into a scratch database, retention).
- Synthetic recall benchmark (`python -m jarvis.modules.memory.benchmark`).

### Changed
- Scripted E2E model server can “learn” and answer from memory; E2E and CI use offline test embeddings (`JARVIS_EMBED_FAKE`, refused outside `JARVIS_ENV=test`).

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

# JARVIS — Personal AI Operating System

JARVIS is a personal AI operating system: a local-first core that will understand, remember, research, build and act on the owner's behalf — with every consequential action gated by explicit approval.

> **Status (2026-12-29): Phase 18 — Proactive intelligence: on the Proactive page you add background monitors (morning briefing, email, GitHub, projects, deadlines, internships, budgets, task follow-ups, websites). Each starts switched off, reads only the sources you allow, and only notifies you; quiet hours hold notifications until they end. Email and GitHub monitors work once Gmail and your GitHub App are connected. Phase 17's Android app is built and emulator-tested; iOS needs a Mac.** Chat with JARVIS using a local Ollama model (offline, free), by typing or by voice. It now remembers what you tell it about yourself, shows which memories each reply used, and lets you see, edit, export or erase everything on the Memory page. Fifteen specialised agents can plan and carry out multi-step goals; anything destructive waits for your approval. In the Workspace you and the agents write documents and code together in project folders, run tests, preview web pages and see every change. In Forge, role agents plan software, wait for your approval, then build it milestone by milestone, running the real tests, reviewing and fixing until they pass. With computer use switched on, the Browser and Desktop agents open web pages and apps, type, press, create files and run commands, checking each step and keeping a screenshot, inside strict permission tiers. Gemini, OpenRouter and xAI Grok switch on when you add your own API key to `.env`. Gmail is built and tested against a simulated Gmail: connect your own Google account on the Mail page (it needs a Google OAuth client you create, see below) and JARVIS triages, summarises and drafts replies; nothing is sent without your approval. GitHub is built and tested against a simulated GitHub: register your own GitHub App and install it on the repositories you choose (see below), and JARVIS analyses code and commits, reviews pull requests as comments, manages issues and branches, and prepares draft pull requests from the workspace; merging always needs your approval. On the Finance page you import bank statements you download (CSV or PDF); JARVIS categorises spending, finds subscriptions, tracks budgets and goals, and prepares UPI payments for you to approve in your own UPI app. It never connects to your bank and never moves money. On the Shopping page you sign in with Swiggy on Swiggy's own page; JARVIS then searches Instamart and Swiggy Food live, compares prices, pack sizes, unit prices, ratings and discounts (anything Swiggy does not give is shown as “not given”, never guessed), keeps shopping lists, prepares your cart and tracks orders; an order is placed only after you type PLACE ORDER, or approve the agent's request with a typed code. Shopping was tested against a local stand-in for Swiggy; your first sign-in is its first real run. Blinkit has no official API, so it is blocked. On the Career page you follow the job boards of companies you like and import your own LinkedIn data export; JARVIS ranks roles with paid internships first, shows stipend, location, work mode, duration, eligibility, skills, deadline and the official link (or “not given”), explains each match, drafts resumes, cover letters, recruiter messages and interview prep only from facts in your profile, and tracks applications. It never applies or contacts anyone for you. The other service integrations (Calendar and others) are **planned, not built yet**, so the agents that need them say so. See the [roadmap](docs/DEVELOPMENT_ROADMAP.md) and [live progress](docs/progress/MASTER_PROGRESS.md).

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
- **Tests**: 463 backend tests (+14 live) (unit + integration against real Postgres/Redis, migration cycle/drift, a memory recall benchmark, fault injection (database/Redis cut, API killed mid-task), the workspace (merges, command runner isolation, sandboxed preview, agents writing and testing code), computer use against real Chromium and Windows UI Automation, Gmail against a local stand-in for Google, GitHub against a local stand-in for the GitHub API, finance on synthetic bank statements, shopping against a local stand-in for Swiggy's MCP servers, career against a local stand-in for public job boards, research against a local stand-in for OpenAlex, Crossref, arXiv, Brave and Wikipedia, Google Calendar against the Google stand-in, and live checks of three real public job boards, of OpenAlex and Crossref, of the local model, voice engines and backup restore), 128 frontend unit tests, desktop-shell security tests, 31 phone-app tests (Jest + React Native Testing Library) and an Android release build, 107 end-to-end browser tests (Playwright + axe, desktop and mobile, with scripted test-only model and voice engines), production build, CI on GitHub Actions.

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

## Using agents

1. Open **Agents**, type a goal (for example “Plan my workouts for next week and remind me on Monday”) and press **Start**.
2. Watch the plan run: each stage shows which agents work in parallel, what tools they used, and whether the gateway allowed, refused or held an action.
3. When an agent wants to delete something, it appears under **Approvals** (and as a badge on Agents in the sidebar). Review the exact action and approve or decline. Money or external actions (none are connected yet) would also need you to type a code.
4. **All agents** lists every agent, its tools, the highest level it may request, and which integrations are not connected yet. The switch “Allow reversible changes without asking” controls L2 actions such as saving a memory or a reminder.

With the local 3B model, planning is sometimes unusable; JARVIS then picks agents by keywords and says so on the run. A larger local model or a cloud key plans better.

## Using the workspace

1. Open **Workspace**, press **New project** and pick a starting point (blank, Python, web page or research). The project is a folder under `data\workspaces` (change it with `JARVIS_WORKSPACE_ROOT`).
2. Edit files on the left: code in the code editor, `.md` documents with a live preview (**Write / Split / Read**). **Ctrl+S** saves; every save is a version.
3. If the file changed since you opened it (an agent, a command, another window or an editor outside JARVIS), saving shows the merge: combined automatically when the changes touch different lines, marked for you to resolve when they overlap. Nothing is overwritten silently.
4. **Agents**: describe what you want (for example "Write a function and its tests, then run the tests"). Agents write files on their own; running a command or deleting a file waits for your approval in the same panel. A written result can be saved as a document.
5. **Terminal** runs allow-listed commands in the project folder: python, pytest, node, `npm test`/`npm run`, local git, ls, cat. No pipes, redirects or chaining; JARVIS settings and keys are not passed in. It is **not a sandbox**: commands run as you on this PC.
6. **Preview** shows the project's HTML pages in a sandbox (scripts run, no network, no access to JARVIS) and reloads when files change. **Timeline** lists every change, command and agent run, with diffs and restore.

## Using Forge

1. Open **Forge**, press **New build** and describe what to build. Forge creates a workspace project for it.
2. The Architect writes a specification, an architecture and milestones (each with acceptance criteria and a test command). Forge then **stops for you**: read the plan and **Approve**, or ask for changes.
3. After approval the engineers write the code and tests, Forge runs the test command, and the Code Reviewer checks the files and the real test output against the acceptance criteria. A failing milestone goes back to the engineers (3 rounds at most); then Forge stops and asks you to **Retry**.
4. Each finished milestone gets a checkpoint report (`forge/checkpoints/`) and a git commit in the project. The project's `HANDOFF.md` lets you or another coding tool carry on from the folder.
5. Python projects are verified end to end. Node tests can run too. Android, iOS and desktop apps cannot be built or tested on this PC, so Forge cannot verify them.

## Using computer use

1. Open **Computer** and switch on **Let JARVIS operate this computer**. Until you do, the agents cannot touch the browser or the desktop.
2. Ask in **Agents**, for example "Open notepad and type my shopping list" or "Open example.com and tell me what it says". The Browser and Desktop agents look first, act one step at a time and check each result.
3. Pressing anything that submits, sends or deletes, closing a window and running a command wait for your approval; paying, ordering or transferring also needs the code shown in the approval. Sign-in pages and CAPTCHAs are handed back to you.
4. The **Computer** page shows every action with its permission level, its checks (✓/✗) and a screenshot. **Stop now** ends everything at once; a session also ends after 10 minutes idle.
5. Apps JARVIS may open are set by `JARVIS_COMPUTER_APPS` (default `notepad,calculator,paint`). Desktop control needs Windows; the browser works everywhere.

### Desktop app (optional)

With the API and web app running (see Quick start):

```powershell
cd apps\desktop; npm install; npm start
```

Ctrl+Shift+Space shows JARVIS; Ctrl+Shift+F12 or the tray's **Stop computer use now** is the emergency stop. Closing the window keeps JARVIS in the tray; **Quit** is in the tray menu. `JARVIS_URL` points it at another address (https, or http on this machine).

## Using Gmail

Gmail uses **your own** Google OAuth client, so your mail goes only between Google and this PC. One-time setup:

1. Open [Google Cloud Console](https://console.cloud.google.com/), create a project, and enable the **Gmail API**
   (APIs & Services → Library).
2. **OAuth consent screen**: choose *External*, fill in the app name and your email, keep the publishing status in
   **Testing**, and add your own Gmail address under *Test users*.
3. **Credentials → Create credentials → OAuth client ID**, type **Web application**, with the authorised redirect URI
   `http://127.0.0.1:3040/api/v1/mail/oauth/callback`.
4. Put the client ID and secret in `.env` (never commit it):

   ```
   JARVIS_GOOGLE_CLIENT_ID=...apps.googleusercontent.com
   JARVIS_GOOGLE_CLIENT_SECRET=...
   ```

5. Restart the API, open **Mail** and press **Connect Gmail**. Google warns that the app is unverified (it is your
   own app in Testing): continue, and leave both permissions ticked (read, and compose drafts).

Then ask in **Agents**: "Summarise my emails from today", "Find internship-related emails", "Draft a reply to the
coordinator", "Which emails require my attention?". Replies are saved as drafts; you send from the Mail page, or
approve an agent's send request with the code it shows.

Things to know:

- While the Google app is in Testing, Google expires the connection after **7 days**; Mail then shows
  **Reconnect Gmail**. Publishing the app removes that limit but Google requires verification for Gmail scopes.
- JARVIS asks only for `gmail.readonly` and `gmail.compose`: it cannot delete mail, change labels or settings.
- Tokens are encrypted at rest with a key derived from `JARVIS_SECRET_KEY`. **Disconnect** revokes them at Google and
  deletes all cached mail data, drafts saved in JARVIS and reminders.
- `JARVIS_MAIL_SYNC_DAYS` (default 14) and `JARVIS_MAIL_SYNC_MAX` (default 300) limit what is read.

## Using GitHub

GitHub uses **your own** GitHub App, installed only on the repositories you choose. One-time setup:

1. On GitHub: **Settings → Developer settings → GitHub Apps → New GitHub App**. Any name and homepage URL;
   untick **Webhook → Active** (JARVIS does not need webhooks).
2. **Repository permissions**: Metadata *read*; Contents, Pull requests and Issues *read and write*; Checks,
   Commit statuses and Actions *read and write*; Dependabot alerts *read*. Leave everything else at *No access*.
   "Where can this GitHub App be installed?": **Only on this account**.
3. Create it. Note the **App ID**, then **Generate a private key** and save the `.pem` somewhere **outside** the
   JARVIS folder (it is a secret: never commit or share it).
4. **Install App** → choose *Only select repositories* and pick the ones JARVIS may use.
5. In `.env`:

   ```
   JARVIS_GITHUB_APP_ID=123456
   JARVIS_GITHUB_PRIVATE_KEY_PATH=C:\Users\you\keys\jarvis-github-app.pem
   ```

6. Restart the API and open **GitHub**.

Then ask in **Agents**: "Analyse the repo octo-org/website", "Review pull request 7", "Which commits changed the
most files this week?", "Open an issue for the failing test". You can also work on the page directly.

Things to know:

- Reads need no approval. Creating a `jarvis/` branch or importing into a workspace is L2; opening, commenting on or
  closing issues, posting a review and preparing a draft pull request are L3 (your approval). Merging is L3, or L4
  (approval plus a typed code) when the base branch is protected; on the page you type the branch name instead.
- A merge is pinned to the commit that was reviewed or approved: if new commits arrive, GitHub refuses it.
- JARVIS never approves pull requests, never pushes to an existing branch and never force-pushes. Prepared changes
  always go to a new branch as a draft pull request, after comparing with what changed upstream since the import.
- Hidden files, binaries, files over 1 MB and files that usually hold secrets (`.env`, keys) are not imported and a
  pull request never touches them.
- Repository text, issues and commit messages are written by other people: JARVIS treats them as untrusted input.

## Using finance

Open **Finance** and press **Import a statement**.

1. Download a statement from your bank's website or app: **CSV** is best (most banks offer CSV or Excel: save Excel
   as CSV). A **PDF** works when it has a text layer and one line per transaction (date, narration, amount,
   balance). Scanned PDFs need OCR, which JARVIS does not have.
2. Give the account a nickname (for example "HDFC savings", never the account number), choose the file and press
   **Check file**. You see what was found, what was already imported and anything to check, before anything is
   stored. Then press **Import**.
3. Import the next statement whenever you like: overlapping periods are fine, rows already imported are skipped.
   **Undo** on an import removes everything that came from that file.

Then ask in **Agents** or chat: "How much did I spend on food last month?", "Set a ₹5,000 food budget", "List my
subscriptions", "Am I on track for my laptop goal?", "Prepare my ₹18,000 rent payment to Ravi".

Things to know:

- **Google Pay**: there is no Google Pay API for personal transaction history. UPI payments made through Google Pay
  already appear in your bank statement, which is the source to import. Google Pay's own statement download has not
  been tested with JARVIS yet. India's Account Aggregator network is open only to regulated institutions.
- JARVIS never asks for, and refuses to store, your net banking login, UPI PIN, OTPs, CVV or statement passwords.
  For a password-protected PDF, open it yourself and save or print a copy without the password.
- The uploaded file is read in memory and not kept. Narrations are stored with long numbers masked to their last
  four digits and UPI IDs shortened (`ra***@okaxis`). **Erase all finance data** (on the Import tab) deletes
  everything.
- Categories come with their reason. Change one and tick "also use … from now on" to make a rule for that
  merchant. Transfers between your own accounts and card bill payments are not counted as spending.
- Payments: JARVIS prepares a `upi://pay` link; you open it in your UPI app, check the payee there and approve with
  your PIN. "I paid it" records it as spending. An agent preparing a payment always needs your approval first.
- Figures are from your own statements, not advice: JARVIS is not a licensed financial adviser.

## Using shopping

Open **Shopping** and press **Sign in with Swiggy**. You sign in on Swiggy's page (phone number and OTP go to
Swiggy, never to JARVIS) and come back to JARVIS. Choose one of your saved Swiggy addresses under **Deliver to**.

Then search ("milk", "atta", "dosa"), compare, press **Add to list** on the products you want, and **Put in cart**
from a list. The cart is read back from Swiggy with its total; **Place order…** asks you to type PLACE ORDER. You can
also ask in **Agents** or chat: "Which milk is the best value on Instamart?", "Put 2 litres of the best value milk in
my cart", "Where is my order?".

Things to know:

- **Not verified with real Swiggy yet.** Swiggy's MCP servers and OAuth are documented publicly, but the input
  details of each tool are not, so JARVIS reads them from Swiggy when it connects and refuses a call it cannot map.
  Everything was tested against a local stand-in with an invented catalogue. If your first sign-in or search fails,
  the message says why.
- Swiggy's own documents disagree on some points: one says third-party apps are not permitted yet and orders are
  cash on delivery only; another describes building on localhost without approval and online payment. JARVIS
  handles both. If Swiggy refuses the sign-in, Shopping stays unavailable until Swiggy opens access.
- The sign-in returns to `http://localhost:3040/api/v1/commerce/oauth/callback` (Swiggy accepts localhost for
  development). Change it with `JARVIS_SWIGGY_REDIRECT_URI` if you use another address.
- **Orders cannot be cancelled** once placed (Swiggy's rule), so JARVIS shows the total and address and asks you to
  type PLACE ORDER. If the cart changes between your look and your confirmation, it stops. When Swiggy asks for
  payment, you pay in your own app; JARVIS never sees payment details, PINs or OTPs. Then press **Check payment**.
- Prices, ratings and availability are Swiggy's at the moment shown ("From Swiggy at …"); a list keeps the price you
  saw when you added the product, marked "when added". Seller text is shown as information, never followed as
  instructions.
- **Blinkit** has no official API or MCP server, so it is listed as blocked. JARVIS does not scrape apps or websites.

## Using career

Open **Career**.

1. **Profile.** LinkedIn does not let personal apps read profiles or jobs, so JARVIS never connects to LinkedIn.
   Download your own data instead: LinkedIn → Settings & Privacy → Data privacy → **Get a copy of your data** (choose
   the larger archive to include positions and education). Choose the ZIP under **Import from LinkedIn**. JARVIS reads
   only Profile, Positions, Education, Skills and Certifications. Check and complete the profile, and set what you
   are looking for (roles, places, work mode, lowest stipend, internships only).
2. **Job boards.** Paste a company's careers link (for example `https://jobs.lever.co/<company>`,
   `https://job-boards.greenhouse.io/<company>` or `https://jobs.ashbyhq.com/<company>`) and press **Follow**. JARVIS
   reads that company's public board, marks each role "verified" with where and when, and refreshes on request. You
   can also add a role you found elsewhere; it is marked not verified.
3. **Opportunities.** Roles are ranked: internships first (if you chose that), then paid before unknown before unpaid,
   then match score, then the nearest deadline. Each shows every field, or "not given" when the posting is silent,
   and why it matches. **Track application**, then **Details and documents** to prepare a tailored resume, cover
   letter, recruiter message or interview prep. Fill in every `[CONFIRM: …]` before you use them.
4. **Applications.** Move each one through the stages. Approving, applying and recording the outcome are yours:
   apply on the official page yourself, then mark it submitted.

Things to know:

- JARVIS **never submits applications or messages anyone**. The Career Agent can prepare and ask for your approval;
  the approval names the official link where you apply.
- Documents use only what is in your profile. If an agent writes a skill or more years of experience than your
  profile supports, it is not saved.
- Only Greenhouse, Lever and Ashby boards are read (public, no key). Many Indian companies use other systems or
  internship portals without APIs; add those roles by hand.
- Company research can add Wikipedia's summary. Wikipedia asks automated clients for contact details, so this works
  only if you set `JARVIS_CONTACT` (your email or a web address) in `.env`; it is sent only to Wikipedia.
- Stipends and other fields are read from the posting by rules; check them on the official page before you apply.
- **Disconnect** signs JARVIS out of Swiggy and deletes the token; **Erase shopping data…** deletes lists, saved
  orders and the connection.

## Using research and documents

Open **Research**.

1. **New project**: a title and your research question.
2. **Search**: papers (OpenAlex and arXiv) or the web. Each result shows authors, year, venue, the service that
   returned it, open access and citation count where given. **Add source** puts it in the project.
3. In the project: **Read full text** fetches an open-access PDF or page; you can also add a source by DOI, by link
   or from a file (PDF, DOCX, XLSX, PPTX, Markdown, text or HTML, up to 20 MB; only the text is kept).
4. **Verified findings**: paste an exact quote; it is saved only if it is word for word in the source.
5. **Compare sources**, **Find gaps** and **Bibliography** (APA, IEEE, BibTeX) use stored fields only.
6. **Generate** a summary, literature review, gap analysis or report. With a model it is labelled *AI
   interpretation*, citations to missing sources are removed and quotes not found in their source are marked.
   Without a model JARVIS writes an extract of verified material.
7. **Documents**: open any report or write your own, edit it, and export it as Markdown, Word, PDF, Excel,
   PowerPoint or HTML. **Analyse a file** gives counts, sections and references without keeping the file.

Things to know:

- Paper search needs no key. OpenAlex without a key shares a small daily budget; if searches fail, get your own
  free key at openalex.org and set `JARVIS_OPENALEX_API_KEY`. arXiv may ask JARVIS to slow down; try again later.
- General web search needs your own Brave Search API key (`JARVIS_BRAVE_API_KEY`). Without it JARVIS searches
  Wikipedia, which refuses tools that do not say who they are: set `JARVIS_CONTACT` (your email or a web page).
- PDF export uses Chromium: `.venv\Scripts\python -m playwright install chromium` (already done if you use computer
  use).
- Text from pages and files is treated as data; it never instructs an agent. Agents can read only links that came
  from a search or a saved source; any other link needs your approval.

## Using productivity

Open **Productivity**: briefing, tasks, schedule, calendar, deadlines, reminders and automations on one page.

**Google Calendar (optional)** uses the same Google OAuth client as Gmail, with its own consent:

1. In Google Cloud Console, open the project of your Gmail OAuth client and enable the **Google Calendar API**.
2. On that OAuth client add the redirect URI
   `http://127.0.0.1:3040/api/v1/productivity/calendar/oauth/callback`.
3. Restart JARVIS and press **Connect Google Calendar**. JARVIS asks only for calendar events (not settings or
   sharing). **Disconnect** revokes the access at Google.

Things to know:

- Events you add are added **without emailing guests** unless you tick "Email the guests an invitation". An agent
  needs your approval to add an event with guests, change an event or delete one.
- **Plan my tasks** proposes times in your working hours around calendar events; nothing changes until you press
  **Apply**, which can also add the blocks to your calendar.
- Tasks from email come from Gmail messages JARVIS has synced that mention a deadline or need a reply; nothing is
  added until you press **Add**.
- **Automations** (daily briefing, weekly summary, deadline alerts) are off until you turn them on. They create JARVIS
  notifications only; nothing recurring is sent anywhere. Reminders arrive as notifications while JARVIS runs.
- Briefings and summaries are counted from your data, not written by a model.

## Using proactive monitors

Open **Proactive**.

1. Under **Data access**, turn on only the sources you want monitors to read (Mail, GitHub, Google Calendar,
   Finance, Career, Websites). Your own tasks, reminders and agent runs need no permission.
2. Under **Add a monitor**, pick what to watch, set how often (or the time of day) and whether it notifies you or
   only shows results on the page. It is created **off**; switch it on when the settings look right.
3. **Run now** checks immediately; **History** shows the last 30 runs and why any were skipped.

- Quiet hours (Settings) hold notifications until the window ends. Reminders you set for a time are not held.
- **Run monitors in the background** off pauses all of them; missed runs are not made up later.
- Email monitors need Gmail connected; GitHub monitors need your GitHub App. Until then their runs are skipped
  with that reason.
- Website monitors read public pages only (no local or private addresses, robots.txt respected) and compare the
  visible text; pages drawn by JavaScript after loading are not rendered.
- `JARVIS_PROACTIVE_SWEEP_SECONDS` (default 30) sets how often JARVIS looks for due monitors. Monitors run only
  while the API is running.

## Reliability and tracing

- If the API stops in the middle of an agent task (crash, restart, power cut), it picks the task up again within about 40 seconds of starting, from the last finished step, and never repeats a change it already made. An approved action that was interrupted while running is marked “may or may not have happened” for you to check; it is not run twice.
- **Settings → Reliability** shows the database, Redis and each model provider. A provider that keeps failing is paused for 30 seconds and your fallback model is used; **Try again now** un-pauses it.
- **Tracing (optional):** JARVIS records OpenTelemetry traces but sends them nowhere by default. To look at them, run a collector such as Jaeger locally and set `OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4318` in `.env`, or set `JARVIS_OTEL_CONSOLE=true` to print spans to the API log. Every log line carries a `trace_id`.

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
apps/desktop  Electron desktop shell (tray, emergency stop)
apps/mobile   Expo companion app (Android; iOS needs macOS)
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

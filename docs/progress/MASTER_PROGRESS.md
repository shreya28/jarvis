# JARVIS — Master progress

_Last updated: 2026-12-30_

| Field | Value |
|---|---|
| Current phase | **All 19 phases complete** (v0.19.0 released for personal use; not declared production-ready for other users) |
| Current milestone | — |
| Completed phases | Phase 0 – Phase 19 (Phase 19: final audit, no critical defects open, three medium security findings documented; Phase 18: email and GitHub monitors tested only against stand-ins until Gmail and your GitHub App are connected; Phase 17: Android built and tested on an emulator, not yet on a physical phone; iOS blocked without macOS; Gmail and Google Calendar wait for your Google OAuth client and consent; GitHub waits for your GitHub App; Finance tested on synthetic statements only; Shopping waits for your Swiggy sign-in; Career's LinkedIn API is blocked; research works without accounts, general web search needs your Brave key) |
| Repository | https://github.com/shreya28/jarvis (private) · local `C:\Users\nsudh\ClaudeProjects\JARVIS` |

## Phase status

| Phase | Name | Status | Detail |
|---|---|---|---|
| 0 | Foundation planning | ✅ Complete | [PHASE_00](PHASE_00.md) |
| 1 | Core platform | ✅ Complete | [PHASE_01](PHASE_01.md) |
| 2 | Visual foundation | ✅ Complete | [PHASE_02](PHASE_02.md) |
| 3 | Conversational engine | ✅ Complete | [PHASE_03](PHASE_03.md) · cloud providers built, activate with your keys |
| 4 | Voice | ✅ Complete | [PHASE_04](PHASE_04.md) · local engines, no keys |
| 5 | Long-term memory | ✅ Complete (with 5.1) | [PHASE_05](PHASE_05.md) · local embeddings, tested backups; 5.1 added dates, knowledge graph, timeline, temporal/entity retrieval after the 0.5.0 report overstated completeness |
| 6 | Multi-agent orchestration | ✅ Complete | [PHASE_06](PHASE_06.md) · 15 agents (4 live, 4 limited, 7 planned until their integrations exist), LangGraph, L1–L4 gateway and approvals |
| 7 | Reliability | ✅ Complete | [PHASE_07](PHASE_07.md) · resumable agent runs (leases + sweeper), idempotent recovery, provider circuit breakers, 503s for outages, OpenTelemetry, fault-injection suite |
| 8 | Collaborative workspace | ✅ Complete | [PHASE_08](PHASE_08.md) · projects as folders with versions, merge-on-save collaboration, code and document editors, allow-listed command runner (not a sandbox), sandboxed preview, agents writing and testing code with approval, timeline |
| 9 | JARVIS Forge | ✅ Complete | [PHASE_09](PHASE_09.md) · nine role agents, owner-approved plan (hash-bound), real test gate + reviewer per milestone, fix rounds, checkpoint reports and git commits, HANDOFF.md; Python verified end to end, real local-model build not yet tried |
| 10 | Computer use & desktop app | ✅ Complete | [PHASE_10](PHASE_10.md) · off until the owner turns it on; Browser Agent (own headless Chromium) and Desktop Agent (allow-listed apps, own windows only, UI Automation); observe → act → verify with screenshots; L2–L4 judged on the real element; emergency stop; Electron shell (isolated, sandboxed); no vision model, no VM isolation |
| 11 | Gmail | ✅ Complete · activation blocked | [PHASE_11](PHASE_11.md) · official Gmail API with your own OAuth client (PKCE, encrypted tokens, read + compose scopes); local triage with reasons, deadlines, summaries and analyses with checked citations, drafts with [CONFIRM] placeholders, send only by your confirmation or L4 code, follow-ups; tested against a local stand-in for Google; **live demo on your inbox not done yet** |
| 12 | GitHub | ✅ Complete · activation blocked | [PHASE_12](PHASE_12.md) · your own GitHub App (JWT → in-memory installation token); repo and commit analysis with reasons, PR reviews posted only as comments, merges pinned to the reviewed SHA and L4 for protected branches, issues, `jarvis/` branches, Dependabot + secret check, workspace import → draft PR after upstream comparison; tested against a local stand-in for GitHub; **live demo on a test repo not done yet**. Also fixed a gateway bug that refused some actions at random since Phase 6 |
| 13 | Finance | ✅ Complete | [PHASE_13](PHASE_13.md) · statement import (CSV, text PDF) with preview, masking and duplicate detection; explainable categories that learn; summaries, budgets with alerts, recurring and subscriptions, goals, CSV export; prepared UPI payments only; Google Pay API and Account Aggregator blocked (none open to a personal app); **no real statement imported yet** |
| 14 | Commerce | ✅ Complete · activation waits for your Swiggy sign-in | [PHASE_14](PHASE_14.md) · Swiggy's **official MCP servers** (Instamart, Food) with OAuth 2.1 + PKCE; schema-driven calls (tool inputs read from Swiggy, never guessed); live search with comparisons and "not given" for missing fields; lists, cart, checkout bound to the confirmed cart (typed PLACE ORDER / L4 code), payment status, history, tracking, explainable suggestions; Blinkit **blocked** (no official API); tested against a local stand-in; **no real Swiggy session yet** |
| 15 | Career | ✅ Complete · LinkedIn API blocked | [PHASE_15](PHASE_15.md) · discovery from companies' public Greenhouse, Lever and Ashby boards (read live against three real boards), each role with its verified source and every field or "not given"; profile from your LinkedIn data export; JD analysis, eligibility and explained matching; ranking with paid internships first; research incl. Wikipedia with `JARVIS_CONTACT`; resume, cover letter, recruiter message and interview prep from your facts only (invented claims refused); tracker where approve, submit and outcome are yours; JARVIS never applies or contacts anyone |
| 16 | Research, documents, productivity | ✅ Complete · Calendar waits for your consent | [PHASE_16](PHASE_16.md) · paper search on OpenAlex and arXiv (OpenAlex and Crossref verified live), web search with your Brave key or Wikipedia (`JARVIS_CONTACT`); sources with attribution, word-for-word findings, comparison, gaps, APA/IEEE/BibTeX; model reports labelled AI interpretation with citations and quotes checked; DOCX/XLSX/PPTX/PDF/HTML/Markdown in and out; Google Calendar (own consent, guests emailed only by choice), tasks, reminders, deadlines, email tasks, scheduling, counted briefings; automations off until you turn them on and local only; **Calendar tested only against a stand-in** |
| 17 | Mobile companions | ✅ Android built and tested · ⛔ iOS blocked (needs macOS) | [PHASE_17](PHASE_17.md) · Expo app for Android and iOS on the shared API; pairing with a one-time code, device sessions with rotation and removal, Keystore-held token, chat with streaming, voice, local notifications, tasks, memory, projects, agent runs and approvals, continuity; release APK builds (debug-signed, 12 permissions); smoke-tested on an Android 15 emulator; no remote push |
| 18 | Proactive intelligence | ✅ Complete | [PHASE_18](PHASE_18.md) · nine monitor kinds (briefing, email, GitHub, projects, deadlines, internships, budget, task follow-ups, websites), all created switched off; per-source data access off by default; frequency, notify-or-page-only delivery, background switch, quiet hours that hold notifications; one lease-based scheduler with backoff; agents may only propose monitors (L3, created off); **email and GitHub monitors tested only against stand-ins** |
| 19 | Final audit & release | ✅ Complete | [PHASE_19](PHASE_19.md) · security audit (0 critical; 2 high and 1 medium fixed with tests; 3 medium documented), performance tests, full matrix green on CI, live checks local; installation, configuration, API, user guide, security, testing report, known limitations and release notes |

## Test totals (latest runs, 2026-12-30, Phase 19)

| Suite | Total | Passed | Failed | Skipped |
|---|---|---|---|---|
| API full suite (CI run 52701448082) | 484 | 475 | 0 | 9 (7 live, 2 Windows-only) |
| API live checks (local) | 14 | 11 | 0 | 3 (2 need `JARVIS_CONTACT`, arXiv rate limit) |
| API performance (local) | 3 | 3 | 0 | 0 |
| Web (vitest) | 128 | 128 | 0 | 0 |
| E2E (CI) | 109 | 99 | 0 | 10 |
| Desktop shell · phone app | 5 · 31 | 5 · 31 | 0 | 0 |
| Android release build | 1 | 1 | 0 | 0 |
| CI (GitHub Actions run 52701448082, commit 8052333) | 7 jobs | 7 | 0 | 0 |

Full detail: [TESTING_REPORT.md](../TESTING_REPORT.md).

### Phase 18 runs

| Suite | Total | Passed | Failed | Skipped |
|---|---|---|---|---|
| API `test_proactive.py` | 15 | 15 | 0 | 0 |
| API productivity, agents, finance, career (touched by Phase 18) | 73 | 73 | 0 | 0 |
| API tests before `test_platform_api` (local, 2026-12-30) | 307 | 307 | 0 | 0 |
| API full suite (CI) | 477 | 469 | 0 | 8 (live checks) |
| E2E (CI, full suite) | 109 | 99 | 0 | 10 (desktop-only / mobile-skipped flows); new proactive test passed |
| Web (vitest) | 128 | 128 | 0 | 0 |
| Web tsc · eslint | 2 | 2 | 0 | 0 |
| ruff · ruff format · mypy strict | 158 files | clean | 0 | 0 |
| CI (GitHub Actions run 52688675619, commit 3075c96) | 7 jobs | 7 | 0 | 0 |

Found and fixed on the way: the workspace live-events listener (Phase 8) could hang app shutdown when cancelled inside redis-py's `pubsub.listen()` (seen as a 40-minute CI stall twice); it now polls with a timeout and stop() waits at most 5 s. Test app shutdown now fails within 60 s with task stacks instead of stalling. In-text links on Productivity and Proactive are underlined (axe link-in-text-block).

### Phase 17 runs

| Suite | Total | Passed | Failed | Skipped |
|---|---|---|---|---|
| API `test_devices.py` | 14 | 14 | 0 | 0 |
| API full suite, local (split into parts) | 462 collected | 318 of the 324 run | 0 confirmed | 2 (+ ~150 not run locally) |
| ↳ notes | | | | 2 failures and 2 errors under memory pressure, all pass alone; the last ~150 tests (platform → workspace) stalled when Docker Desktop stopped responding at 0.2 GB free RAM. The full suite passed on CI (453/0). |
| Mobile (Jest + React Native Testing Library) | 31 | 31 | 0 | 0 |
| Android release build (`assembleRelease`) | 1 | 1 | 0 | 0 |
| Android emulator smoke test (pair, home, tasks, agents, chat) | 1 | 1 | 0 | 0 (found and fixed the status-bar overlap) |
| Web (vitest) | 123 | 123 | 0 | 0 |
| Web tsc · eslint · mobile tsc | 3 | 3 | 0 | 0 |
| ruff · ruff format · mypy strict | 151 files | clean | 0 | 0 |
| E2E (CI, full suite) | 107 | 98 | 0 | 9 (desktop-only / mobile-skipped flows); new devices test passed |
| API full suite (CI) | 462 | 453 | 0 | 9 (live checks) |
| CI (GitHub Actions run 52511714348) | 7 jobs | 7 | 0 | 0 (adds `mobile` and `android`; full API suite and full E2E) |

## Known defects

- Security (Phase 19 audit, medium, open): command approval does not list files an agent changed at L2 just before; injected text could be saved as a memory or procedure at L2; desktop clicks and typing are a flat L2. See [SECURITY.md](../../SECURITY.md) and [KNOWN_LIMITATIONS.md](../KNOWN_LIMITATIONS.md).

- Proactive: email and GitHub monitors tested only against stand-ins; monitors run only while the API runs; website monitoring reads visible text only (no JavaScript rendering). See [PHASE_18](PHASE_18.md).
- Mobile: tested on an Android 15 emulator only (voice, notifications, biometric lock and approvals not exercised on a device); iOS is not built (no macOS); no remote push (needs your Firebase/Apple accounts); Wi-Fi use needs HTTPS in front of the API. See [PHASE_17](PHASE_17.md).
- Research and productivity: Google Calendar tested only against a stand-in (needs your consent); arXiv not verified live (rate limit); Brave only against a stand-in; model reports' paraphrases are not checked, only citation numbers and quotes. See [PHASE_16](PHASE_16.md).

- Career: the LinkedIn API is blocked (partner-only); only Greenhouse, Lever and Ashby boards are read; extraction is rule-based. See [PHASE_15](PHASE_15.md).
- Shopping has only been tested against a local stand-in for Swiggy's MCP servers with invented tool schemas; the first real sign-in is the first real test, and Swiggy's documents disagree on whether third-party apps may connect yet. See [PHASE_14](PHASE_14.md).
- Finance has only been tested on synthetic statements; real bank layouts may need parser fixes. See [PHASE_13](PHASE_13.md).
- GitHub has only been tested against a local stand-in for the GitHub API; a live run on a test repository is pending the owner's GitHub App. See [PHASE_12](PHASE_12.md).
- Gmail has only been tested against a local stand-in for Google; a live run on the owner's inbox is pending their OAuth client. See [PHASE_11](PHASE_11.md).
- The 3B local model sometimes assigns a step to the wrong agent (Phase 11 live run: a reminder given to the Email Agent); the re-run chose correctly.
- Agents on the 3B local model can overstate tool results and cite unverified sources (Phase 6 run 2); prompt rules added, not yet re-verified. See [PHASE_06](PHASE_06.md).

## Architecture decisions

[ADR 0001](../adr/0001-modular-monolith.md) modular monolith · [ADR 0002](../adr/0002-auth-tokens.md) auth tokens · [ADR 0003](../adr/0003-python-311-runtime.md) Python 3.11 · [ADR 0004](../adr/0004-llm-providers.md) model providers · [ADR 0005](../adr/0005-local-voice.md) local voice · [ADR 0006](../adr/0006-long-term-memory.md) long-term memory · [ADR 0007](../adr/0007-agents-and-permission-gateway.md) agents and permission gateway · [ADR 0008](../adr/0008-reliability.md) reliability · [ADR 0009](../adr/0009-collaborative-workspace.md) collaborative workspace · [ADR 0010](../adr/0010-forge.md) JARVIS Forge · [ADR 0011](../adr/0011-computer-use.md) computer use · [ADR 0012](../adr/0012-gmail.md) Gmail · [ADR 0013](../adr/0013-github.md) GitHub · [ADR 0014](../adr/0014-finance.md) finance · [ADR 0015](../adr/0015-commerce.md) commerce · [ADR 0016](../adr/0016-career.md) career · [ADR 0017](../adr/0017-research-documents-productivity.md) research, documents, productivity · [ADR 0018](../adr/0018-mobile-companions.md) mobile companions · [ADR 0019](../adr/0019-background-intelligence.md) background intelligence

## Next implementation steps

1. The roadmap is complete. What remains is activation by you (below) and the open items in [KNOWN_LIMITATIONS.md](../KNOWN_LIMITATIONS.md).
1. Phone: try the APK on your own phone (`adb install`, `adb reverse tcp:8040 tcp:8040`, pair from Settings → Phones). iOS: build on a Mac with Xcode.
1. Google Calendar: add the calendar redirect URI to your Google OAuth client, enable the Calendar API, then press Connect on the Productivity page.
2. Career: import your LinkedIn data export and follow a few companies' job boards on the Career page.
3. Phase 14 live check: sign in with Swiggy on the Shopping page, choose an address and run a search (read-only first).
4. Phase 12 live check: once your GitHub App is installed on a test repository, run the overview, a review and a merge into a protected test branch.
5. Phase 11 live check: once you add your Google OAuth client, connect Gmail and run the four requests on your real inbox (read-only first).

## Waiting on you (optional, not blocking)

- **Swiggy:** open **Shopping** and press **Sign in with Swiggy** (no key needed). Search first; place an order only when you mean it, since Swiggy says orders cannot be cancelled.
- **GitHub:** register your own GitHub App and install it on a test repository (user guide → Using GitHub, about 10 minutes), set `JARVIS_GITHUB_APP_ID` and `JARVIS_GITHUB_PRIVATE_KEY_PATH` in `.env` (keep the .pem outside the JARVIS folder), restart the API and open **GitHub**.
- **Gmail:** create your Google OAuth client (user guide → Using Gmail, about 10 minutes), put the ID and secret in `.env`, restart the API, open **Mail** and press **Connect Gmail**. Until then Gmail shows "Needs your setup".

- Create the owner account at http://127.0.0.1:3040/setup, then try memory (tell JARVIS something about yourself, open Memory) and agents (Agents page: give a goal, watch the stages, approve or decline a change).
- Backups: schedule `scripts\backup.ps1` nightly in Task Scheduler (user guide → Backups) and choose an off-site location for copies. Optionally set `JARVIS_BACKUP_PASSPHRASE`.
- Forge: open **Forge**, start a small Python build, read the plan and approve it. With the 3B local model it may stop with "needs attention"; that is reported honestly.
- Workspace: open **Workspace**, create a project and ask the agents to write and test something; approve the test run when asked.
- Computer use: open **Computer**, switch it on, and ask in Agents "Open notepad and type a shopping list" (Notepad itself was not part of the automated tests; Windows 11 Store apps vary). Try **Stop now**. Optional: `cd apps\desktop; npm install; npm start` for the desktop app and its Ctrl+Shift+F12 stop.
- Voice with your real microphone: try it once in Settings → Voice and a conversation (automated tests use a simulated microphone).
- Cloud models: add `GEMINI_API_KEY`, `OPENROUTER_API_KEY` or `XAI_API_KEY` to `.env` if you want them. Local chat works without them.

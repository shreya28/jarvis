# JARVIS — Development Roadmap

Each phase ends with a **checkpoint**: all relevant tests run and pass, regression suite passes, docs and `docs/progress/` updated, and a git commit pushed. A phase is never marked complete on code generation alone. Live status is in [progress/MASTER_PROGRESS.md](progress/MASTER_PROGRESS.md).

| Phase | Name | Key deliverables | Checkpoint (acceptance) | External input needed |
|---|---|---|---|---|
| 0 | Foundation planning | Environment audit, repo structure, architecture docs, roadmap, security & testing strategy, progress tracking, git | Docs reviewed, structure in place, git initialised and pushed | — |
| 1 | Core platform | FastAPI app factory, config, structured logging, error model, health, Postgres + Alembic, Redis, auth (register/login/refresh/logout/me), API versioning, Docker dev env, Next.js shell talking to API, CI | App starts; web ↔ API works; data persists across restarts; all critical tests pass | — |
| 2 | Visual foundation | Design system tokens, app shell, command centre, conversation workspace, JARVIS visualiser (7 states), agent centre, memory, integrations, activity, settings, notifications; light/dark; a11y | Every route & control works; no console errors; responsive; reduced-motion; build passes | — |
| 3 | Conversational engine | Provider abstraction (Ollama, Gemini, OpenRouter, Grok), router, fallback, streaming, history, token & cost ledger, tool calling, model manager UI | Reliable text chat incl. fallback and failure recovery tests | API keys for cloud providers (user adds locally) |
| 4 | Voice | openWakeWord, push-to-talk, faster-whisper STT, Piper TTS, barge-in, device selection, mic privacy indicator | End-to-end voice conversation; failure tests | Microphone permission on the PC |
| 5 | Long-term memory | 5 memory layers, extraction, hybrid retrieval, versioning, encryption, backups (3-2-1), import/export, memory dashboard, synthetic benchmark | Memory survives app/DB restarts and a tested restore | Choice of off-site backup location |
| 6 | Multi-agent orchestration | LangGraph, agent registry, 15 agents, permission gateway (L1–L4), approvals, execution tracking | Demo task using ≥3 agents; permission tests | — |
| 7 | Reliability | Checkpoints, idempotency, retries, circuit breakers, OpenTelemetry, recovery | Fault-injection suite passes | — |
| 8 | Collaborative workspace | Doc editor, code editor, file explorer, terminal, preview, agent activity, timeline | Complete doc + code workflow demo | — |
| 9 | JARVIS Forge (autonomous SWE) | Spec → architecture → milestones → implement → test → review loop with role agents | A sample project built through the loop with tests | — |
| 10 | Computer use & desktop app | Electron shell, Playwright browser agent, Windows UI Automation, OBSERVE→VERIFY loop | Open apps, browse, create files, run commands, verify | OS permission prompts |
| 11 | Gmail | OAuth, search, summarise, triage, drafts (send needs approval) | Live read-only demo on owner's inbox | Google OAuth client + consent |
| 12 | GitHub | GitHub App/OAuth, repo analysis, PR review, branches, protected-branch approvals | Live demo on a test repo | GitHub App install |
| 13 | Finance | Budgets, transactions, CSV/PDF statement import, categorisation, subscriptions, reports | Import + analytics tests on synthetic statements | — (no bank credentials ever) |
| 14 | Commerce | Provider abstraction, shopping lists, comparisons, cart prep | Mock-based tests; live only via authorised API/MCP | Authorised Swiggy/Blinkit access (may stay blocked) |
| 15 | Career | Opportunity engine, JD analysis, resume tailoring, application tracker | Pipeline demo on public sources | Authorised LinkedIn access (may stay blocked) |
| 16 | Research, documents & productivity | Web/academic research, citations, DOCX/XLSX/PPTX/PDF, Calendar, tasks, briefings | Report generation + calendar demo | Google Calendar consent |
| 17 | Mobile companions | Expo app (Android build tested locally), iOS via macOS build host | Android build + tests; iOS marked blocked until built on macOS | macOS/Xcode environment for iOS |
| 18 | Proactive intelligence | Scheduled briefings, monitors, quiet hours, per-source permissions | Scheduler tests; user-configured only | — |
| 19 | Final audit & release | Full test matrix, security scan, docs set, known limitations, release notes | No critical defects open | — |

## Architectural risks

| Risk | Impact | Mitigation |
|---|---|---|
| Machine RAM (15.6 GB shared with other projects' Docker stacks; ~0.4 GB free at audit time) | Slow builds, flaky tests, Whisper/LLM models may not fit | Lean containers, host Ollama with small models, run heavy suites sequentially, stop idle stacks with the owner's OK |
| No authorised consumer APIs for Google Pay, Swiggy/Blinkit, LinkedIn jobs | Features cannot go live | Abstractions + imports + mocks; mark activation **blocked**, never scrape or use credentials |
| iOS build needs macOS/Xcode | iOS cannot be verified on Windows | Use a macOS CI runner later; never claim an iOS build passed without one |
| Prompt injection via emails/web pages driving agents | Unauthorised actions | Permission gateway, content-as-data rule, approval payload hashing, L3/L4 human confirmation |
| Long-term memory corruption or loss | Loss of years of personal data | Versioned facts, checksums, automated restore tests, 3-2-1 backups |
| Scope size (19 phases) | Half-finished features | Strict phase gates; blocked features documented, not faked |
| Python 3.14 is the default interpreter; some AI wheels lag | Install failures | Pin the API venv to Python 3.11 (installed) and the Docker image to 3.11-slim |

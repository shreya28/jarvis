# JARVIS — Master progress

_Last updated: 2026-12-26_

| Field | Value |
|---|---|
| Current phase | **Phase 12 — GitHub** (next) |
| Current milestone | — |
| Completed phases | Phase 0 – Phase 11 (Gmail activation waits for your Google OAuth client) |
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
| 12 | GitHub | ⏳ Next | needs GitHub App or fine-grained token |
| 13 | Finance | Pending | |
| 14 | Commerce | Pending | likely **blocked**: no authorised Swiggy/Blinkit consumer API |
| 15 | Career | Pending | LinkedIn automation restricted; public sources only |
| 16 | Research, documents, productivity | Pending | needs Google Calendar consent |
| 17 | Mobile companions | Pending | iOS needs macOS/Xcode |
| 18 | Proactive intelligence | Pending | |
| 19 | Final audit & release | Pending | |

## Test totals (latest full run, 2026-12-26, Phase 11)

| Suite | Total | Passed | Failed | Skipped |
|---|---|---|---|---|
| API (pytest, full run incl. 4 live tests, 26 new Gmail tests) | 319 | 316 | 2 | 1 (symlink test needs Windows Developer Mode; runs on CI) |
| ↳ the 2 failures | | | | `test_chat_tools_cannot_skip_the_gateway` expected the old chat tool list (fixed: chat now also gets the 4 read-only mail tools; `test_agents.py` 20/20); live Checkpoint 6 run: the 3B model sent the reminder step to the Email Agent and the run was still going at the deadline; re-run alone passed 1/1 (Research, Document, Productivity) |
| Web (vitest) | 88 | 88 | 0 | 0 |
| Desktop shell (node --test) | 6 | 6 | 0 | 0 (not re-run in Phase 11; no desktop changes) |
| E2E (Playwright + axe), full suite | 85 | 80 | 3 | 2 (by design) |
| ↳ the 3 failures | | | | mobile `mail.spec` matched the top bar's "Search" button (fixed: submit with Enter); desktop `app.spec` settings and light-theme contrast hit the 60 s timeout under load. Re-run of `app.spec` + `mail.spec` on both projects: 40 passed, 1 skipped |
| Web build | 1 | 1 | 0 | 0 |
| CI (GitHub Actions run 51966197365) | 5 jobs | 5 | 0 | 0 · the first Phase 11 push stalled in pytest and was cancelled; fixed by the sweeper change, see PHASE_11 |
| ruff · ruff format · mypy strict (Windows and `--platform linux`) | 103 files | clean | 0 | 0 |

## Known defects

- Gmail has only been tested against a local stand-in for Google; a live run on the owner's inbox is pending their OAuth client. See [PHASE_11](PHASE_11.md).
- The 3B local model sometimes assigns a step to the wrong agent (Phase 11 live run: a reminder given to the Email Agent); the re-run chose correctly.
- Agents on the 3B local model can overstate tool results and cite unverified sources (Phase 6 run 2); prompt rules added, not yet re-verified. See [PHASE_06](PHASE_06.md).

## Architecture decisions

[ADR 0001](../adr/0001-modular-monolith.md) modular monolith · [ADR 0002](../adr/0002-auth-tokens.md) auth tokens · [ADR 0003](../adr/0003-python-311-runtime.md) Python 3.11 · [ADR 0004](../adr/0004-llm-providers.md) model providers · [ADR 0005](../adr/0005-local-voice.md) local voice · [ADR 0006](../adr/0006-long-term-memory.md) long-term memory · [ADR 0007](../adr/0007-agents-and-permission-gateway.md) agents and permission gateway · [ADR 0008](../adr/0008-reliability.md) reliability · [ADR 0009](../adr/0009-collaborative-workspace.md) collaborative workspace · [ADR 0010](../adr/0010-forge.md) JARVIS Forge · [ADR 0011](../adr/0011-computer-use.md) computer use · [ADR 0012](../adr/0012-gmail.md) Gmail

## Next implementation steps

1. Phase 12: GitHub. The integration, mocks and tests can be built now; going live needs a GitHub App or fine-grained token from you.
2. Phase 11 live check: once you add your Google OAuth client, connect Gmail and run the four requests on your real inbox (read-only first).

## Waiting on you (optional, not blocking)

- **Gmail:** create your Google OAuth client (README → Using Gmail, about 10 minutes), put the ID and secret in `.env`, restart the API, open **Mail** and press **Connect Gmail**. Until then Gmail shows "Needs your setup".

- Create the owner account at http://127.0.0.1:3040/setup, then try memory (tell JARVIS something about yourself, open Memory) and agents (Agents page: give a goal, watch the stages, approve or decline a change).
- Backups: schedule `scripts\backup.ps1` nightly in Task Scheduler (README → Backups) and choose an off-site location for copies. Optionally set `JARVIS_BACKUP_PASSPHRASE`.
- Forge: open **Forge**, start a small Python build, read the plan and approve it. With the 3B local model it may stop with "needs attention"; that is reported honestly.
- Workspace: open **Workspace**, create a project and ask the agents to write and test something; approve the test run when asked.
- Computer use: open **Computer**, switch it on, and ask in Agents "Open notepad and type a shopping list" (Notepad itself was not part of the automated tests; Windows 11 Store apps vary). Try **Stop now**. Optional: `cd apps\desktop; npm install; npm start` for the desktop app and its Ctrl+Shift+F12 stop.
- Voice with your real microphone: try it once in Settings → Voice and a conversation (automated tests use a simulated microphone).
- Cloud models: add `GEMINI_API_KEY`, `OPENROUTER_API_KEY` or `XAI_API_KEY` to `.env` if you want them. Local chat works without them.

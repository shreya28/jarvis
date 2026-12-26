# JARVIS — Master progress

_Last updated: 2026-12-26_

| Field | Value |
|---|---|
| Current phase | **Phase 10 — Computer use & desktop app** (next) |
| Current milestone | — |
| Completed phases | Phase 0 – Phase 9 |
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
| 10 | Computer use & desktop app | ⏳ Next | |
| 11 | Gmail | Pending | needs Google OAuth client |
| 12 | GitHub | Pending | needs GitHub App |
| 13 | Finance | Pending | |
| 14 | Commerce | Pending | likely **blocked**: no authorised Swiggy/Blinkit consumer API |
| 15 | Career | Pending | LinkedIn automation restricted; public sources only |
| 16 | Research, documents, productivity | Pending | needs Google Calendar consent |
| 17 | Mobile companions | Pending | iOS needs macOS/Xcode |
| 18 | Proactive intelligence | Pending | |
| 19 | Final audit & release | Pending | |

## Test totals (latest full run, 2026-12-26)

| Suite | Total | Passed | Failed | Skipped |
|---|---|---|---|---|
| API (pytest, not live, incl. 4 fault-injection tests) | 266 | 265 | 0 | 1 (symlink test needs Windows Developer Mode; runs on CI) |
| API live: Checkpoint 6 three-agent run on the local model, re-run Phase 9 | 1 | 1 | 0 | 0 |
| API live (local model, voice, backup), re-run Phase 9 | 3 | 3 | 0 | 0 |
| Web (vitest) | 79 | 79 | 0 | 0 |
| E2E (Playwright + axe), full suite | 81 | 78 | 1 | 2 (by design); the 1 failure was load-related (PC out of RAM) and passed on re-run, see PHASE_09 |
| Web build | 1 | 1 | 0 | 0 |

## Known defects

- Agents on the 3B local model can overstate tool results and cite unverified sources (Phase 6 run 2); prompt rules added, not yet re-verified. See [PHASE_06](PHASE_06.md).

## Architecture decisions

[ADR 0001](../adr/0001-modular-monolith.md) modular monolith · [ADR 0002](../adr/0002-auth-tokens.md) auth tokens · [ADR 0003](../adr/0003-python-311-runtime.md) Python 3.11 · [ADR 0004](../adr/0004-llm-providers.md) model providers · [ADR 0005](../adr/0005-local-voice.md) local voice · [ADR 0006](../adr/0006-long-term-memory.md) long-term memory · [ADR 0007](../adr/0007-agents-and-permission-gateway.md) agents and permission gateway · [ADR 0008](../adr/0008-reliability.md) reliability · [ADR 0009](../adr/0009-collaborative-workspace.md) collaborative workspace · [ADR 0010](../adr/0010-forge.md) JARVIS Forge

## Next implementation steps

1. Phase 10: computer use and desktop app.
2. Phase 11: Gmail (needs your Google OAuth client).

## Waiting on you (optional, not blocking)

- Create the owner account at http://127.0.0.1:3040/setup, then try memory (tell JARVIS something about yourself, open Memory) and agents (Agents page: give a goal, watch the stages, approve or decline a change).
- Backups: schedule `scripts\backup.ps1` nightly in Task Scheduler (README → Backups) and choose an off-site location for copies. Optionally set `JARVIS_BACKUP_PASSPHRASE`.
- Forge: open **Forge**, start a small Python build, read the plan and approve it. With the 3B local model it may stop with "needs attention"; that is reported honestly.
- Workspace: open **Workspace**, create a project and ask the agents to write and test something; approve the test run when asked.
- Voice with your real microphone: try it once in Settings → Voice and a conversation (automated tests use a simulated microphone).
- Cloud models: add `GEMINI_API_KEY`, `OPENROUTER_API_KEY` or `XAI_API_KEY` to `.env` if you want them. Local chat works without them.

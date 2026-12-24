# JARVIS — Master progress

_Last updated: 2026-12-24_

| Field | Value |
|---|---|
| Current phase | **Phase 6 — Multi-agent orchestration** (next) |
| Current milestone | — |
| Completed phases | Phase 0, Phase 1, Phase 2, Phase 3, Phase 4, Phase 5 |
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
| 6 | Multi-agent orchestration | ⏳ Next | |
| 7 | Reliability | Pending | |
| 8 | Collaborative workspace | Pending | |
| 9 | JARVIS Forge | Pending | |
| 10 | Computer use & desktop app | Pending | |
| 11 | Gmail | Pending | needs Google OAuth client |
| 12 | GitHub | Pending | needs GitHub App |
| 13 | Finance | Pending | |
| 14 | Commerce | Pending | likely **blocked**: no authorised Swiggy/Blinkit consumer API |
| 15 | Career | Pending | LinkedIn automation restricted; public sources only |
| 16 | Research, documents, productivity | Pending | needs Google Calendar consent |
| 17 | Mobile companions | Pending | iOS needs macOS/Xcode |
| 18 | Proactive intelligence | Pending | |
| 19 | Final audit & release | Pending | |

## Test totals (latest full run, 2026-12-24)

| Suite | Total | Passed | Failed | Skipped |
|---|---|---|---|---|
| API (pytest, not live) | 146 | 146 | 0 | 0 |
| API live (local model, voice, backup), last run Phase 5 | 3 | 3 | 0 | 0 |
| Web (vitest) | 48 | 48 | 0 | 0 |
| E2E (Playwright + axe), full suite last run Phase 5 | 65 | 63 | 0 | 2 (by design) |
| E2E memory spec after 5.1 | 9 | 9 | 0 | 0 |
| Web build | 1 | 1 | 0 | 0 |

## Known defects

None open.

## Architecture decisions

[ADR 0001](../adr/0001-modular-monolith.md) modular monolith · [ADR 0002](../adr/0002-auth-tokens.md) auth tokens · [ADR 0003](../adr/0003-python-311-runtime.md) Python 3.11 · [ADR 0004](../adr/0004-llm-providers.md) model providers · [ADR 0005](../adr/0005-local-voice.md) local voice · [ADR 0006](../adr/0006-long-term-memory.md) long-term memory

## Next implementation steps

1. Phase 6: multi-agent orchestration with the L1–L4 permission gateway; agents read procedures as recipes.
2. Phase 7: reliability (checkpoints, retries, fault injection).

## Waiting on you (optional, not blocking)

- Create the owner account at http://127.0.0.1:3040/setup, then try memory: tell JARVIS something about yourself and open the Memory page.
- Backups: schedule `scripts\backup.ps1` nightly in Task Scheduler (README → Backups) and choose an off-site location for copies. Optionally set `JARVIS_BACKUP_PASSPHRASE`.
- Voice with your real microphone: try it once in Settings → Voice and a conversation (automated tests use a simulated microphone).
- Cloud models: add `GEMINI_API_KEY`, `OPENROUTER_API_KEY` or `XAI_API_KEY` to `.env` if you want them. Local chat works without them.

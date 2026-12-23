# JARVIS — Master progress

_Last updated: 2026-12-23_

| Field | Value |
|---|---|
| Current phase | **Phase 2 — Visual foundation** (next, not started) |
| Current milestone | — |
| Completed phases | Phase 0, Phase 1 |
| Repository | https://github.com/shreya28/jarvis (private) · local `C:\Users\nsudh\ClaudeProjects\JARVIS` |

## Phase status

| Phase | Name | Status | Detail |
|---|---|---|---|
| 0 | Foundation planning | ✅ Complete | [PHASE_00](PHASE_00.md) |
| 1 | Core platform | ✅ Complete | [PHASE_01](PHASE_01.md) |
| 2 | Visual foundation | ⏳ Next | [PHASE_02](PHASE_02.md) |
| 3 | Conversational engine | Pending | needs cloud API keys (optional; Ollama works without) |
| 4 | Voice | Pending | |
| 5 | Long-term memory | Pending | |
| 6 | Multi-agent orchestration | Pending | |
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

## Test totals (latest full run, 2026-12-23)

| Suite | Total | Passed | Failed | Blocked |
|---|---|---|---|---|
| API (pytest) | 45 | 45 | 0 | 0 |
| Web (vitest) | 12 | 12 | 0 | 0 |
| Web build | 1 | 1 | 0 | 0 |
| CI (GitHub Actions: API, Web, Secret scan) | 3 jobs | 3 | 0 | 0 |

## Known defects

None open.

## Architecture decisions

[ADR 0001](../adr/0001-modular-monolith.md) modular monolith · [ADR 0002](../adr/0002-auth-tokens.md) auth tokens · [ADR 0003](../adr/0003-python-311-runtime.md) Python 3.11

## Next implementation steps

1. Phase 2 design system extension and app shell.
2. JARVIS visualiser with seven states.
3. Activity, notifications and settings endpoints so every widget shows real data.
4. Playwright E2E + axe in CI.

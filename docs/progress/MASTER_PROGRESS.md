# JARVIS — Master progress

_Last updated: 2026-12-23_

| Field | Value |
|---|---|
| Current phase | **Phase 3 — Conversational engine** (next) |
| Current milestone | — |
| Completed phases | Phase 0, Phase 1, Phase 2 |
| Repository | https://github.com/shreya28/jarvis (private) · local `C:\Users\nsudh\ClaudeProjects\JARVIS` |

## Phase status

| Phase | Name | Status | Detail |
|---|---|---|---|
| 0 | Foundation planning | ✅ Complete | [PHASE_00](PHASE_00.md) |
| 1 | Core platform | ✅ Complete | [PHASE_01](PHASE_01.md) |
| 2 | Visual foundation | ✅ Complete | [PHASE_02](PHASE_02.md) |
| 3 | Conversational engine | ⏳ Next | cloud API keys optional; Ollama works without |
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

| Suite | Total | Passed | Failed | Skipped |
|---|---|---|---|---|
| API (pytest) | 53 | 53 | 0 | 0 |
| Web (vitest) | 27 | 27 | 0 | 0 |
| E2E (Playwright + axe, desktop + mobile) | 39 | 38 | 0 | 1 (by design) |
| Web build | 1 | 1 | 0 | 0 |

## Known defects

None open.

## Architecture decisions

[ADR 0001](../adr/0001-modular-monolith.md) modular monolith · [ADR 0002](../adr/0002-auth-tokens.md) auth tokens · [ADR 0003](../adr/0003-python-311-runtime.md) Python 3.11

## Next implementation steps

1. Phase 3: provider abstraction (Ollama, Gemini, OpenRouter, xAI), routing and fallback, streaming, token/cost tracking, conversation storage.
2. Conversation workspace UI wired to the orb states (listening → processing → speaking → completed/error).

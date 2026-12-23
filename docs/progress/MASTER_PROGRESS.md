# JARVIS — Master progress

_Last updated: 2026-12-23_

| Field | Value |
|---|---|
| Current phase | **Phase 5 — Long-term memory** (next) |
| Current milestone | — |
| Completed phases | Phase 0, Phase 1, Phase 2, Phase 3, Phase 4 |
| Repository | https://github.com/shreya28/jarvis (private) · local `C:\Users\nsudh\ClaudeProjects\JARVIS` |

## Phase status

| Phase | Name | Status | Detail |
|---|---|---|---|
| 0 | Foundation planning | ✅ Complete | [PHASE_00](PHASE_00.md) |
| 1 | Core platform | ✅ Complete | [PHASE_01](PHASE_01.md) |
| 2 | Visual foundation | ✅ Complete | [PHASE_02](PHASE_02.md) |
| 3 | Conversational engine | ✅ Complete | [PHASE_03](PHASE_03.md) · cloud providers built, activate with your keys |
| 4 | Voice | ✅ Complete | [PHASE_04](PHASE_04.md) · local engines, no keys |
| 5 | Long-term memory | ⏳ Next | pgvector + local embeddings |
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
| API (pytest, incl. live local model and voice) | 110 | 110 | 0 | 0 |
| Web (vitest) | 39 | 39 | 0 | 0 |
| E2E (Playwright + axe, desktop + mobile) | 59 | 57 | 0 | 2 (by design) |
| Web build | 1 | 1 | 0 | 0 |

## Known defects

None open.

## Architecture decisions

[ADR 0001](../adr/0001-modular-monolith.md) modular monolith · [ADR 0002](../adr/0002-auth-tokens.md) auth tokens · [ADR 0003](../adr/0003-python-311-runtime.md) Python 3.11 · [ADR 0004](../adr/0004-llm-providers.md) model providers · [ADR 0005](../adr/0005-local-voice.md) local voice

## Next implementation steps

1. Phase 5: long-term memory with pgvector and the local `nomic-embed-text` embedding model.
2. Phase 6: multi-agent orchestration with the L1–L4 permission gateway.

## Waiting on you (optional, not blocking)

- Voice with your real microphone: try it once in Settings → Voice and a conversation (automated tests use a simulated microphone).
- Cloud models: add `GEMINI_API_KEY`, `OPENROUTER_API_KEY` or `XAI_API_KEY` to `.env` if you want them. Local chat works without them.

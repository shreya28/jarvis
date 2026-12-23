# Phase 00 — Foundation planning

- **Status:** ✅ Complete (2026-12-23)
- **Checkpoint commit:** see `git log` — "Phase 0 + Phase 1: foundation, core platform"

## Environment audit (2026-12-23)

| Item | Finding | Decision |
|---|---|---|
| OS | Windows 11 Home 10.0.26300 | Primary target; PowerShell scripts |
| Python | 3.14.6 default, 3.11.9 installed | API pinned to 3.11 (ADR 0003) |
| Node / npm | 24.18.0 / 11.16.0 (no pnpm) | npm |
| Git / GitHub CLI | 2.53 / signed in as `shreya28` | private repo `shreya28/jarvis` |
| Docker | 29.9.2, images for pgvector pg17 and redis 7.4 already cached | reuse cached images |
| Ollama | 0.40.25 with `granite4.1:3b`, `nomic-embed-text:v1.5` | local provider for Phase 3 |
| Ports in use by other projects | 5432, 5435, 5452, 6379, 8000, 8030, 3030, 8088, 3300, 9090, 16686 | JARVIS uses 5462, 6389, 8040, 3040 |
| RAM | 15.6 GB total, ~0.4 GB free at audit (other projects' stacks running) | lean containers; run heavy suites sequentially |
| Existing code | `ClaudeProjects\JARVIS` did not exist | clean repo initialised; nothing overwritten |

## Deliverables

| Deliverable | Location |
|---|---|
| README, SECURITY, CONTRIBUTING, CHANGELOG | repo root |
| Architecture (Mermaid: context, request flow, auth, ER, agents, security boundaries) | `docs/ARCHITECTURE.md` |
| System design | `docs/SYSTEM_DESIGN.md` |
| Roadmap + architectural risks | `docs/DEVELOPMENT_ROADMAP.md` |
| Testing strategy | `docs/TESTING_STRATEGY.md` |
| ADRs 0001–0003 | `docs/adr/` |
| Progress tracking | `docs/progress/` |
| `.env.example`, `.gitignore`, `.gitattributes` | repo root |

## Acceptance

- [x] Repository structure in place
- [x] Environment configuration documented (`.env.example`; real `.env` generated locally, git-ignored)
- [x] Architecture documentation with Mermaid diagrams
- [x] Dependency compatibility checked (Python 3.11 pin; known-good Next 16.5.3 / React 19.3.1 / Tailwind 4.3.3 set)
- [x] Git initialised and pushed to GitHub

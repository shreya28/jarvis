# Contributing to JARVIS

## Workflow

1. Work phase by phase as laid out in [docs/DEVELOPMENT_ROADMAP.md](docs/DEVELOPMENT_ROADMAP.md).
2. Before starting a milestone, write its plan in `docs/progress/PHASE_NN.md`.
3. Implement → run `scripts/test-all.ps1` → fix → update docs and progress files → commit.
4. A milestone is complete only when its acceptance criteria are met **and** the full suite passes. Record real test counts; never edit results by hand.

## Conventions

- **Branches:** `main` is always green. Use `feat/<phase>-<topic>` or `fix/<topic>` for larger work.
- **Commits:** imperative subject, ≤ 72 chars, prefixed with the area — e.g. `api: add refresh-token rotation`, `web: system status panel`, `docs: phase 1 checkpoint`.
- **Python:** ruff (lint + format), mypy strict, type hints everywhere, async I/O. One module per domain under `src/jarvis/modules/<name>/` with `router.py`, `schemas.py`, `models.py`, `service.py`.
- **TypeScript:** strict mode, ESLint (next config), components in `src/components`, API calls only through `src/lib/api.ts`.
- **Database:** every schema change is an Alembic migration with a working `downgrade()`. The drift test fails if models and migrations disagree.
- **Errors:** raise a `JarvisError` subclass; never return ad-hoc error JSON.
- **Secrets:** only in `.env` (git-ignored). Add new names to `.env.example` with an empty value.
- **Dependencies:** justify each new one in the PR/commit message; prefer the standard library.
- **Tests:** synthetic data only (`example.com` addresses). Integration tests hit real Postgres/Redis, not mocks.
- **External services:** official APIs or authorised MCP servers only. If access is unavailable, build the abstraction + mocked tests and mark activation **blocked** — never fake a live integration.

## Architecture decisions

Record significant decisions as ADRs in `docs/adr/NNNN-title.md` (context, decision, consequences).

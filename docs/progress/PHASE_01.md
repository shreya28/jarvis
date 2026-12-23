# Phase 01 — Core platform

- **Status:** ✅ Complete (2026-12-23)
- **Checkpoint commit:** see `git log` — "Phase 0 + Phase 1: foundation, core platform"

## Implementation plan (as executed)

1. API app factory, configuration with environment separation and production guard.
2. Structured logging, request-context middleware, security headers, problem+json errors.
3. Async SQLAlchemy + Alembic; first migration (users, sessions, audit_events; pgvector + pg_trgm extensions).
4. Redis client + fail-closed rate limiter.
5. Auth module: status, register (owner bootstrap), login, refresh (rotation + reuse detection), logout, logout-all, me.
6. Health (`/health/live`, `/health/ready`) and `/api/v1/system/info`.
7. Next.js web app proxying the API; setup, login, dashboard with live readiness; dark/light theme.
8. Docker Compose, Dockerfiles, PowerShell scripts, GitHub Actions CI.

## Files changed

`apps/api/**` (src, migrations, tests, pyproject, Dockerfile), `apps/web/**` (app, components, lib, tests, configs, Dockerfile), `infra/docker/**`, `scripts/*.ps1`, `.github/workflows/ci.yml`, docs.

## Tests executed (2026-12-23, local, real Postgres 17 + Redis 7.4 in Docker)

| Suite | Command | Result |
|---|---|---|
| API lint | `ruff check .` / `ruff format --check .` | ✅ clean |
| API types | `mypy` (strict) | ✅ 0 issues, 28 files |
| API tests | `pytest` | ✅ **45 passed, 0 failed** (unit: security 15, config 7; integration: auth 13, platform 8; migrations 3) |
| Web lint / types | `eslint`, `tsc --noEmit` | ✅ clean |
| Web unit | `vitest run` | ✅ **12 passed, 0 failed** |
| Web build | `next build` | ✅ 4 routes |
| Python deps | `pip-audit` | ✅ no known vulnerabilities (after upgrading venv setuptools) |
| Node deps | `npm audit --omit=dev` | ✅ 0 vulnerabilities |
| API image | `docker build` + container run: `alembic current` = head, `/health/ready` 200 | ✅ |
| Web image | `docker build` + container run: `/login` 200 with CSP and frame headers | ✅ |
| CI (GitHub Actions) | API, Web, Secret scan jobs | ✅ green on run 51231874188 (first run failed: gitleaks flagged a literal test password → fixed, see #7) |
| Manual E2E (built-in browser against `next start` + API) | setup → dashboard → reload keeps session → light/dark → sign out → login | ✅ |
| Persistence | restarted API, web, Postgres and Redis containers; owner account and sign-in survived | ✅ |

## Errors discovered and resolved

| # | Error | Fix |
|---|---|---|
| 1 | Test settings override stored a plain string where `SecretStr` was expected | wrap in `SecretStr` |
| 2 | `email-validator` rejects the reserved `.test` TLD | tests use `example.com` |
| 3 | Refresh failure response lost its cookie-clearing header (exception handler builds a new response) | router returns the problem response itself and clears the cookie on it |
| 4 | Browser console showed a red 401 on every signed-out page load | `/auth/refresh` returns 204 when no cookie is present; client treats 204 as signed out |
| 5 | API container crashed computing the repo path (`parents[5]`) when installed as a package | `.env` located by walking up to the repo root, else env vars only (`JARVIS_ENV_FILE` override) |
| 6 | venv shipped setuptools 65.5 with known CVEs | upgrade in setup script, CI and local venv |
| 7 | CI secret scan flagged the literal sample password in `tests/conftest.py` | password generated per test run |

## Remaining issues / notes

- Test suite takes 10–100 s locally depending on free RAM (machine had ~0.4 GB free while other projects' stacks ran).
- E2E is manual in Phase 1; automated Playwright E2E arrives with Phase 2's UI.
- The full `--profile app` compose stack (API + web containers together) was not started as one stack; each image was smoke-tested on its own against the running database. To be exercised in Phase 2.

## Acceptance

- [x] Application starts (API + web, locally and API in Docker)
- [x] Frontend communicates with backend (via same-origin proxy)
- [x] Database persists information across restarts
- [x] All critical tests pass

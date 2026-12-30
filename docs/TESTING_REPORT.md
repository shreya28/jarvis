# Testing report (v0.19.0, Phase 19 final audit)

Date: 2026-12-30. Every number here comes from a run on that day: GitHub Actions run **52701448082** on
commit 8052333 (all 7 jobs green), plus local runs on the owner's Windows 11 PC. How the suites are built is in
[TESTING_STRATEGY.md](TESTING_STRATEGY.md).

## Summary

| Suite | Where | Passed | Failed | Skipped |
|---|---|---|---|---|
| API: unit, integration, migrations, faults, performance, security regressions | CI | 475 | 0 | 9 (7 live checks need local services; 2 Windows-only desktop tests) |
| API live checks (`-m live`) | local | 11 | 0 | 3 (2 need `JARVIS_CONTACT`; arXiv rate-limited us that day) |
| Web unit (Vitest) | CI | 128 | 0 | 0 |
| Web lint, types, production build (23 pages) | CI | pass | — | — |
| End-to-end, browser (Playwright + axe; desktop and mobile sizes) | CI | 99 | 0 | 10 (flows run on desktop size only) |
| Desktop shell security (node:test) | CI | 5 | 0 | 0 |
| Phone app (Jest + RNTL), types | CI | 31 | 0 | 0 |
| Android release APK | CI | built | — | — |
| Dependency audit | CI and local | see Security | | |
| Secret scan (gitleaks) | CI | pass | — | — |

## The spec's eight kinds of test

| Kind | Evidence |
|---|---|
| 1. Unit | pure-function tests across every module (policy rules, parsers, maths, citation checks) inside the 475; web 128; phone 31; desktop 5 |
| 2. Integration | API tests against real PostgreSQL 17 + pgvector and Redis 7.4, and against local stand-ins for Google, GitHub, Swiggy, job boards and research services |
| 3. End-to-end | 99 browser tests through the real web app, API and database, each page checked with axe (WCAG AA) |
| 4. Regression | every suite runs on every push; each defect fixed in Phases 0–19 has a test (for example the Phase 18 shutdown hang and the Phase 19 security fixes) |
| 5. Security | ruff security rules, `pip-audit`, `npm audit`, gitleaks; auth, ownership and permission-gateway tests; Phase 19 regressions (below) |
| 6. Performance | `tests/test_performance.py`, measurements below |
| 7. Recovery | `tests/test_faults.py` (database and Redis connections cut; the API process killed mid-run and restarted), `tests/test_reliability.py` (resume, leases, breakers), and a live backup restore |
| 8. Build | web production build, Android release APK, Python package install, migrations from an empty database. The Docker images for the optional all-in-Docker mode are not built in CI. |

## The audit checklist

| Check | Result | Evidence |
|---|---|---|
| All services start | yes | CI starts PostgreSQL, Redis, the API and the production web build for the browser suite and waits for `/health/live`; the API tests check `/health/ready` against the real database and Redis |
| All integrations authenticate | **against stand-ins only** | Gmail, Calendar, GitHub and Swiggy sign-in flows (OAuth with PKCE, App JWT) pass against local stand-ins. Real authentication needs the owner's accounts and consent (see [known limitations](KNOWN_LIMITATIONS.md)). Public services (three job boards, OpenAlex, Crossref) were reached live. |
| All critical user journeys work | yes | 99 browser tests: setup, sign-in, chat, voice, memory, agents and approvals, workspace, Forge, computer use, mail, GitHub, finance, shopping, career, research, productivity, proactive, phones |
| All database migrations succeed | yes | `upgrade head → downgrade base → upgrade head` and a model/migration drift check on every run |
| All automated tests pass | yes | the summary table: 0 failures |
| All application builds succeed | yes, except iOS | web, Android APK, Python package; iOS needs macOS (blocked) |
| All permissions are enforced | yes | gateway tests per level, single-use and argument-bound approvals, the typed L4 code, chat cannot skip the gateway (now including `assess`), ownership checks |
| All background workers function | yes | agent run sweeper, reminders and automations, proactive monitors (single claim under concurrency, leases, backoff), mail sync, workspace live events |
| Memory persistence works | yes | memory API tests and the recall benchmark; browser test: learn → recall → encrypted export → forget all → import |
| Backup restoration works | yes (local) | live test: dump, manifest, damage detection, encrypted backup, restore into a scratch database with matching row counts |
| Task recovery works | yes | the API process is killed mid-run and the run resumes without repeating its change |
| Provider fallback works | yes | breaker tests: a failing provider is skipped and the fallback model answers |
| No critical security vulnerabilities remain | yes | no critical findings; the two high ones were fixed and tested (below) |

## Security results

- Dependencies on 2026-12-30: Python 0 known vulnerabilities; web 0; desktop 0; phone app 3 moderate (`minimatch`
  through Expo's build-time `@expo/fingerprint`, not in the installed app; the fix needs a major Expo upgrade).
- Independent review of the API: 0 critical, 2 high (both fixed), 4 medium (1 fixed in v0.19.0, 3 fixed in v0.19.1). Details in
  [SECURITY.md](../SECURITY.md#how-this-was-checked-phase-19-audit-2026-12-30).
- New regression tests: chat cannot read an unknown page without approval and cannot supply `_` keys; only
  public addresses count as public (loopback, private, link-local, IPv4-mapped, CGNAT, multicast refused); the
  Browser Agent refuses local hosts; the connected address is re-checked in `fetch_page`.

## Performance

Measured in process (no network hop) against real PostgreSQL and Redis, 40 requests each after a warm-up, on the
owner's PC with Docker warm (2026-12-30):

| Operation | p50 | p95 |
|---|---|---|
| GET notifications | 28.8 ms | 38.7 ms |
| GET tasks | 36.5 ms | 40.7 ms |
| GET memory items | 30.7 ms | 36.4 ms |
| GET conversations | 23.7 ms | 27.4 ms |
| GET activity | 23.6 ms | 25.6 ms |
| GET proactive monitors | 35.7 ms | 45.9 ms |
| POST task | 59.4 ms | 72.2 ms |
| 20 concurrent requests | 1.73 s in total | |

The test budgets are much looser (p95 under 1.5 s for reads and 2 s for writes, the burst under 30 s), so the
tests pass on a busy laptop or CI runner and still fail on a large regression. The same run on a cold Docker,
seconds after start, measured p50 around 300 ms. A burst of 50 concurrent requests is more than the 10-connection
pool serves at once: requests queue and `/health/ready` honestly reports "degraded" while the pool is full.
Model replies are not included: their speed depends on the model (a 3-billion-parameter local model on this PC
takes seconds per reply).

## Not covered by automated tests

- Real Gmail, Calendar, GitHub and Swiggy accounts, real bank statements, cloud AI keys, the owner's microphone,
  a physical Android phone, iOS. See [known limitations](KNOWN_LIMITATIONS.md).
- Firefox and Safari.
- Load beyond one owner.

# Phase 07 — Reliability

- **Status:** ✅ Complete (2026-12-24)
- **Version:** 0.7.0
- **Design record:** [ADR 0008 — database checkpoints and leases, circuit breakers, OpenTelemetry](../adr/0008-reliability.md)

## Implemented

| Requirement (roadmap) | What was built |
|---|---|
| Checkpoints | Agent run state was already committed step by step (Phase 6); Phase 7 makes it resumable: interrupted steps return to `pending`, finished ones are kept, finished runs are never driven again. |
| Recovery | Leases on runs (`lease_owner`, `lease_expires_at`, renewed every 10 s, 30 s lifetime) and a sweeper at startup and every 10 s that resumes runs whose worker died; max 3 resumes per run, then stopped with a notification. Approved actions interrupted mid-execution are marked “may or may not have happened”, never re-run; decisions whose follow-up never ran are settled. Transient database/network errors keep the lease so the run resumes after the outage instead of failing. |
| Idempotency | Per-step hash of every L2+ tool call (a repeat returns “already done”), single-use approvals with an atomic claim, retries told what was already done. |
| Retries | Exponential backoff with equal jitter for agent attempts. |
| Circuit breakers | One per model provider (3 unavailable errors in 60 s → paused 30 s → one trial). An open breaker counts as unavailable, so the chain falls back at once. Rejections (bad key, unknown model) do not count. State and “Try again now” in Settings → Reliability. |
| Outage handling | Database errors → `503 database-unavailable`, Redis errors → `503 cache-unavailable`, both with `Retry-After`; rate limiting and working memory degrade without Redis; the pool recovers without a restart. |
| OpenTelemetry | Spans for HTTP requests, agent runs, steps, tool calls and model calls; counters (model calls, agent steps, gateway decisions, recoveries) and a latency histogram. OTLP export only when `OTEL_EXPORTER_OTLP_ENDPOINT` is set; trace/span ids in every log line; no message text or arguments in spans. |
| API / web | `GET /system/reliability`, `POST /system/breakers/{provider}/reset`, `resumed_count` on runs. Settings → Reliability; run details say when a run was resumed; capability list marks Reliability live. |

## Checkpoint 7 — the fault-injection suite passes

Real faults, not mocks (`tests/test_faults.py`, marker `fault`, runs in CI):

| Fault (spec) | Test | Result |
|---|---|---|
| API crash / worker kill / interrupted long task | `test_killed_api_resumes_the_run_after_restart_without_repeating_work`: a real `python -m jarvis` process runs a three-agent plan; it is hard-killed (TerminateProcess) after the Productivity Agent created its reminder but before the step finished; a new process starts | the run resumed (`resumed_count` 1), all three steps done, **one** reminder, lease released — passed |
| Database disconnect | `test_database_outage_is_reported_and_recovered_without_restart`: Postgres connections cut through a TCP proxy | 503 problem with Retry-After, readiness reports postgres down, liveness stays up; after restore requests succeed without restart — passed |
| Database disconnect during an agent run | `test_agent_run_survives_a_database_outage`: the database is cut while an agent finishes its step | run kept its lease, was resumed after restore and completed; reminder not duplicated — passed |
| Redis disconnect | `test_redis_outage_degrades_but_does_not_break` | sign-in, working memory (empty) and a streamed chat reply still work; readiness reports redis down; recovers after restore — passed |
| Provider outage | `test_open_breaker_skips_the_provider_and_falls_back`, `test_a_rejected_request_does_not_trip_the_breaker` (scripted provider returning 503) | after 2 outages the provider is not even called; the fallback answers — passed |

Plus in-process recovery tests (`tests/test_reliability.py`): resume without repeating a change, give up after max resumes, live leases respected by other workers, finished runs never re-driven, interrupted approved action reported not repeated, unsettled decision settled exactly once, transient vs bug errors, breaker state machine, backoff jitter, reliability endpoint and reset, spans for every layer without personal data.

## Tests

| Suite | Total | Passed | Failed | Notes |
|---|---|---|---|---|
| API pytest (not live, includes the 4 fault tests) | 181 | 181 | 0 | +18: 14 reliability, 4 fault; the Phase 6 "marked at startup" test was replaced by resume tests |
| Web vitest | 55 | 55 | 0 | +3 reliability helpers |
| Playwright E2E, full run | 75 | 71 | 2 | 2 skipped by design. The 2 failures (desktop three-agent run, desktop chat tool use) timed out while simple API requests took 4–20 s on ~0.85 GB free memory; one DB connection timed out and JARVIS answered 503 as designed. Both passed on mobile in the same run. |
| Playwright E2E, rerun of agents, chat and reliability specs | 19 | 19 | 0 | includes both earlier failures and the +2 new Reliability tests |
| `next build` | 1 | 1 | 0 | |

pip-audit: no known vulnerabilities; npm audit (production): 0 vulnerabilities. New dependencies: `opentelemetry-sdk`, `opentelemetry-exporter-otlp-proto-http`, `opentelemetry-instrumentation-fastapi` (Apache-2.0).

## Errors found and fixed

1. The breaker is process-wide, so in tests it paused the scripted provider between unrelated tests and blocked the Core takeover test (which fakes per-agent failures). Tests now start with fresh breakers and a high threshold; breaker tests set their own.
2. The working-memory endpoint returned 500 when Redis was down; it now returns an empty result.
3. Database outages surfaced as `500 internal-error`; now `503 database-unavailable` with `Retry-After`.
4. A full API run took 68 minutes while the web tests ran at the same time on ~1 GB of free memory (one Redis setup error); alone the same suite takes 4 min 40 s with no errors. Recorded as a resource limit of this PC, not a code defect.

## Known issues

- Breaker state is per API process and resets on restart (fine for one personal server).
- Recovery after a hard crash takes up to ~40 s (lease + sweep); a graceful restart resumes at once.
- An interrupted *approved* action needs you to check by hand whether it happened (deliberate: no duplicates).
- Traces are only viewable if you run a collector (e.g. Jaeger); none is bundled.
- Not covered by automated tests: Redis disconnect *during* an agent run (agents do not use Redis), a kill during the review/summary stage (no side effects, the model call is simply repeated).

## Security status

- Recovery never re-runs an approved or L2+ action; at-most-once is preferred over duplicates.
- Leases cannot be stolen while valid; sweeps use row locks.
- Breaker reset is owner-only and audited.
- Telemetry exports nothing by default; spans carry no message text, goals or tool arguments (asserted in tests).
- Outage responses reveal no internals (only the service name and Retry-After).

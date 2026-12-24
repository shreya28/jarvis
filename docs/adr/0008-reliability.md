# ADR 0008 — Reliability: database checkpoints and leases, circuit breakers, OpenTelemetry

- **Status:** Accepted (2026-12-24, Phase 7)

## Context

Phase 7 asks for checkpoints, idempotency, retries, circuit breakers, OpenTelemetry and recovery, proven by
fault injection (API crash, database and Redis disconnects, provider outage, worker kill, interrupted long
task). Until Phase 6, a server restart marked every running agent run as failed, a model provider that was
down made every turn wait for its timeout, database outages surfaced as generic 500 errors, and there was
no tracing.

Options considered for durable runs: Temporal (a separate cluster to run and back up), LangGraph's own
checkpointer (a second copy of state next to the run tables, and it does not by itself stop two workers
from driving the same run), or the run tables JARVIS already writes after every step.

## Decision

1. **The database is the checkpoint.** Plans, steps, outputs, tool calls and approvals are committed as they
   happen (Phase 6). Resuming a run means: steps that were `running` go back to `pending` (keeping their
   attempt count and recorded tool calls) and the graph is driven again; finished steps are not redone.
   No Temporal, no second state store.
2. **Leases decide who drives a run.** `agent_runs` gains `lease_owner`, `lease_expires_at`,
   `resumed_count`, `last_resumed_at`. A driver claims the lease with an atomic conditional `UPDATE`,
   renews it every third of its lifetime (default 30 s) and releases it when done or on graceful shutdown.
   A sweeper (at startup, then every 10 s) resumes runs whose lease lapsed: the worker died, was killed or
   lost the database. `SELECT … FOR UPDATE SKIP LOCKED` lets several workers sweep safely. A run resumed
   more than `JARVIS_AGENT_MAX_RESUMES` (3) times is stopped and the owner is told, so a run that crashes
   its worker cannot loop forever.
3. **Changes are never repeated.**
   - Per step: an L2+ tool call with the same arguments hash as one already made in that step returns
     "already done" instead of running again, and a retried attempt is told what was already done.
   - Approvals: execution is claimed atomically (`approved → executing`), so it runs at most once. An
     approval left `executing` by a crash may or may not have happened; after 5 minutes it is marked
     failed with that explanation and the owner is notified. It is **never re-run automatically**
     (at-most-once beats a possible duplicate email, order or deletion).
   - Decisions whose follow-up never ran (crash between the click and the follow-up) are settled by the
     sweeper.
4. **Transient failures are not bugs.** A database or network error while driving a run keeps the lease
   (so it lapses and the run resumes once things recover) instead of marking the run failed. API requests
   that hit a database or Redis outage get `503` problem responses with `Retry-After`, not `500`.
5. **Retries with jitter.** Agent attempts back off exponentially with "equal jitter" (half fixed, half
   random), so retries neither hammer nor synchronise.
6. **Circuit breaker per model provider**, in process: closed → open after 3 failures within 60 s →
   half-open after a 30 s cooldown → one trial call → closed or open. Only *unavailable* errors (network,
   timeout, 429, 5xx) count; a rejected request means the provider is up. An open breaker is reported as
   unavailable, so the existing fallback chain moves to the next model at once. The owner sees each
   provider's state in Settings → Reliability and can reset it.
7. **OpenTelemetry**, SDK 1.x: spans for HTTP requests (FastAPI instrumentation), runs, steps, model calls and
   tool calls, plus counters and a latency histogram. Exported only when `OTEL_EXPORTER_OTLP_ENDPOINT` is
   set (or to the log with `JARVIS_OTEL_CONSOLE`); otherwise nothing leaves the process. Trace and span ids
   are added to every log line. Span attributes hold names, ids, levels, counts and outcomes, never message
   text, goals or tool arguments (tested).

## Consequences

- No new infrastructure. Recovery after a crash takes up to one lease plus one sweep (≈ 40 s by default);
  a graceful restart resumes at once because leases are released on shutdown.
- Breaker state is per process and resets on restart. With several API workers each keeps its own; fine for
  a personal install, revisit (Redis-backed state) if JARVIS ever runs many workers.
- An interrupted approved action needs the owner to check by hand. This is deliberate.
- A model call that was in flight when the worker died is simply made again on resume (it has no side
  effects); tool calls are what idempotency protects.
- Fault tests cut real connections through a TCP proxy and hard-kill a real API process, so they take about
  a minute and run in CI with the rest of the suite.

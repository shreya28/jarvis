# ADR 0007 — Agents on LangGraph behind one permission gateway

- **Status:** Accepted (2026-12-24, Phase 6)

## Context

The specification asks for fifteen specialised agents orchestrated with LangGraph, with shared task context,
agent-specific instructions and tools, structured outputs, handoffs, retries, execution tracking and human
approval gates, and says agents must never bypass the central permission system. New agents must be addable
without changing the architecture. Most of the integrations those agents need (Gmail, GitHub, browser,
desktop, finance import, commerce, career) are built in later phases, and some may stay blocked.

## Decision

1. **Agents are data.** `agents/registry.py` holds an `AgentSpec` per agent: name, title, description,
   instructions, the tools it may ask for, the highest permission level it may ever request, and an honest
   `status` (`live`, `limited`, `planned`) with a note. `register()` refuses unknown tools and tools above the
   agent's level. The planner prompt, the gateway, the API and the web page all read the registry, so a new
   agent is one entry.
2. **Tools carry their level.** Every tool in `llm/tools.py` has a level: L1 read-only, L2 reversible,
   L3 destructive or sensitive, L4 financial or external submission. A tool whose integration does not
   exist yet is listed with a `blocked` reason, so agents and the owner can see it, but it never runs.
   Chat still gets only runnable L1 tools.
3. **One gateway.** Agent tool calls go through a tool runner that `gateway.authorize()`s each one:
   - deny: not one of this agent's tools, above its level, blocked, or arguments with sensitive data
     (passwords, PINs, OTPs, card or account numbers: the memory filter)
   - allow: L1; L2 when the owner allows reversible changes (a setting, on by default)
   - approval: L3 and L4, always

   `run_tool(..., cleared_level=1)` is the default, so code that does not go through the gateway cannot run
   anything above L1.
4. **Approvals are bound to the exact action.** An approval stores the tool, its arguments and a SHA-256 of
   the canonical JSON of both. Executing it is an atomic `UPDATE … WHERE status = 'approved' AND not
   expired`, so it runs at most once. The hash is checked again before running, so a stored action that
   changed after approval is refused. Approvals expire after 24 hours. L4 approvals also need a one-off
   six-character code typed back. Only the signed-in owner can approve, through the API; agents have no
   route to it. Every request, decision and execution is audited.
5. **LangGraph for orchestration, the database for state.** The graph is
   `plan → dispatch → run_step (parallel, via Send) → dispatch … → review → summarize`. The Core agent plans
   up to six steps with dependencies, which must point at earlier steps, so there are no cycles. If the plan
   is unusable, a keyword router picks agents (`plan_source = "fallback"`). Steps whose dependencies are done
   run in parallel. Each agent gets its own instructions and tools, plus the goal and the outputs and handoff
   notes of the steps it depends on (shared task context). It answers in a JSON shape
   `{summary, result, handoff}`; plain text is accepted as a fallback.
   Runs, steps and approvals live in Postgres, not in a LangGraph checkpointer, so the API and the web page
   read one source of truth, and resuming after an approval is "invoke the graph again".
6. **Failures.** Model failures are retried three times with exponential backoff. If an agent still fails,
   the Core agent takes the task over once (`handled_by`). A step that still fails is marked failed, and
   steps that depend on it are skipped with a reason; independent steps continue. The run reports what
   failed. If the server restarts, runs that were mid-flight are marked failed with an explanation. Runs
   waiting for approval survive.
7. **Nobody reviews their own work.** The QA agent reviews every finished step. The Core agent reviews the
   QA agent's own steps. A review that cannot be read is reported as unavailable, never as approved.

## Consequences

- Fifteen agents exist, but most can only explain and prepare until their integrations land. The registry,
  the API and the page say so instead of pretending.
- A 3-billion-parameter local model plans and follows the JSON shapes less reliably than a large model. The
  keyword fallback and the plain-text fallback keep runs useful, and they are recorded so it is visible.
- Durable resumption of mid-flight runs after a restart (LangGraph checkpoints) is left to Phase 7,
  reliability. Today those runs are marked as interrupted rather than silently lost.
- LangGraph (MIT) is a new dependency; `pip-audit` reports no known vulnerabilities.

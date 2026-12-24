# Phase 06 — Multi-agent orchestration and the permission gateway

- **Status:** ✅ Complete (2026-12-24)
- **Version:** 0.6.0
- **Design record:** [ADR 0007 — agents on LangGraph behind one permission gateway](../adr/0007-agents-and-permission-gateway.md)

## Implemented

### Agents (registry: `apps/api/src/jarvis/modules/agents/registry.py`)
| Agent | Status | Tools (level) | Note |
|---|---|---|---|
| Core | live | time, memory search, procedures, activity, notifications (L1) | plans, summarises, takes over failed tasks |
| Research | limited | time, memory search, procedures (L1); `web_search` blocked | model knowledge only until Phase 16 |
| Coding | limited | time (L1) | writes code as text; Forge (Phase 9) runs it; always reviewed by QA |
| GitHub | planned | `github_create_issue` (L3, blocked) | Phase 12, needs a GitHub App |
| Email | planned | `send_email` (L4, blocked) | Phase 11, needs Google consent; can draft |
| Browser | planned | `open_web_page` (L1, blocked) | Phase 10 |
| Desktop | planned | `desktop_action` (L3, blocked) | Phase 10 |
| Memory | live | memory search, procedures (L1), `remember` (L2), `forget_memory` (L3) | |
| Finance | planned | `finance_summary` (L1, blocked) | Phase 13; never moves money, no investment advice |
| Commerce | planned | `place_order` (L4, blocked) | no authorised Swiggy/Blinkit API (Phase 14) |
| Career | planned | `submit_job_application` (L4, blocked) | Phase 15; never invents qualifications |
| Document | limited | memory search, procedures (L1), `save_procedure` (L2) | DOCX/PDF in Phase 16 |
| Security | live | time, activity (L1) | cannot approve anything |
| QA | live | none | reviews other agents' work, never its own |
| Productivity | limited | memory, procedures, notifications (L1), `create_reminder` (L2) | reminders show at once; timed reminders and calendar later |

Adding an agent is one `register(AgentSpec(...))` call; tested with a temporary “Travel Agent” that appeared in the API and the planner without other changes.

### Permission gateway and approvals
- L1 read-only → allowed. L2 reversible → allowed when “Allow reversible changes without asking” is on (default), otherwise approval. L3 destructive → approval. L4 money/external → approval **plus** a typed six-character code.
- Refused: tools that are not the agent's, above its level, integrations not built (`blocked`), arguments containing passwords, PINs, OTPs, card or account numbers.
- `run_tool` defaults to L1: nothing can skip the gateway to run a change.
- Approvals store the exact action and its SHA-256 hash; single use (atomic claim), 24-hour expiry, hash re-checked before running, owner-only, audited, and raise a notification.

### Orchestration (LangGraph)
`plan → dispatch → run_step ×N in parallel → dispatch … → review → summarize`, with state in `agent_runs`, `agent_steps`, `approvals` (migration `2727711a6c5f`).
- Planning by the Core Agent (≤ 6 steps, dependencies only on earlier steps); unusable plans fall back to keyword routing, where each agent is told to do only its own part.
- Shared task context: every agent gets the goal plus the results and handoff notes of the steps it depends on.
- Structured output `{summary, result, handoff}` (plain text accepted as a fallback).
- Retries: 3 with exponential backoff; then the Core Agent takes over once; dependents of a failed step are skipped with a reason.
- **Retries never repeat a change:** an identical L2+ action already taken in the step returns “already done”, and a retry is told what the earlier attempt already did.
- Review by the QA Agent (the Core Agent reviews the QA Agent's own steps); an unreadable review is reported as unavailable, never as approved.
- Cancel; runs interrupted by a server restart are marked failed at startup (runs waiting for approval survive).
- Agents look up the owner's saved procedures (`find_procedure`) and follow them.

### API
`GET /agents` · `POST /agents/runs` (10/min, 3 active) · `GET /agents/runs` · `GET /agents/runs/{id}` · `POST /agents/runs/{id}/cancel` · `GET /approvals?state=pending|all` · `POST /approvals/{id}/approve` (`confirm` for L4) · `POST /approvals/{id}/reject` · setting `agents_auto_reversible`.

### Web
Agents page: start a run; live view grouped into stages (parallel agents side by side), each step's agent, task, result, tool calls with the gateway's decision, attempts, takeovers, review and final result; Stop. Approvals inbox with confirmation dialogs (typed code for L4). “All agents” registry with honest status and blocked tools. Sidebar badge for approvals waiting.

## Checkpoint 6 — a multi-agent task with at least three specialised agents

**Scripted (deterministic, in CI):** `test_three_agents_parallel_handoff_and_review` and the browser test “three agents plan, run in parallel, hand over and get reviewed”: Research and Memory/Productivity run in parallel (overlapping start and finish times), the Document Agent receives both results and handoff notes, tool calls pass the gateway, QA approves, the run completes.

**Live, real local model** (`tests/test_agents_live.py`, granite4.1:3b on this PC, test database), goal: *“Research the benefits of a morning walk, set a reminder to walk at 7 am tomorrow, and write a short one-week walking plan document.”*

| | Run 1 | Run 2 (after the fixes below) |
|---|---|---|
| Status | completed | **completed** (test passed) |
| Plan | **fallback** (granite's plan was unusable) → Research, Document, Productivity all in parallel | **by the model**: Research ∥ Productivity, then Document using Research's result (handoff) |
| Tool calls | `web_search` refused (not connected); `find_procedure`, `search_memory`, `get_current_time` allowed; `create_reminder` and `save_procedure` (L2) ran | `web_search` refused twice; `search_memory`, `find_procedure`, `get_current_time` allowed; `create_reminder` ran **once** |
| Retries | Productivity 2 attempts → **two reminders** (defect 1) | none |
| Review | QA approved s1–s3 | QA approved, but noted the document itself does not mention the reminder |
| Time | about 7 minutes | about 6 minutes (one 3B model, 0.7–1.5 GB free memory) |
| Result | a 7-day table and benefits | benefits table, reminder line, 7-day plan |

Both runs met the checkpoint (three specialised agents, completed, reviewed). An earlier attempt of run 2 inside the full suite timed out on the model under memory pressure and then failed to read its result because the run outlived the 15-minute test token; the test now signs in again before reading.

What that run exposed, and what was done:
1. **A retry repeated a change:** the Productivity Agent's first attempt created a reminder, then failed; the retry created a second. Fixed (idempotent actions per step + “already done” note) and covered by `test_retry_does_not_repeat_a_change`.
2. **Overclaim:** the final answer said the reminder “will appear at 7:00 AM tomorrow”. Reminders appear immediately; timed reminders don't exist yet. The tool now says so in its description and result. QA did not catch it: review by a 3B model is shallow (see known issues).
3. **Overlap in fallback plans:** every agent got the whole goal, so the Document Agent also wrote benefits and saved a procedure unasked. Fallback tasks now tell each agent to do only its own part.

What run 2 still showed (**not fixed by code; prompt rule added, not re-verified live**):
4. The answer again called the reminder “daily, set for 7:00 AM tomorrow” although the tool result says it shows immediately and cannot be scheduled.
5. The Research Agent has no web access, yet the answer cited journals and years. These citations are unverified model output. Every agent and the final summary now have an explicit rule: no sources unless a tool returned them; describe tool results exactly. A 3B model may still ignore it; treat research answers as general knowledge until Phase 16 adds real search.

## Tests

| Suite | Total | Passed | Failed | Notes |
|---|---|---|---|---|
| API pytest (not live) | 164 | 164 | 0 | +21 agent tests: registry (15 agents, extensibility, validation), gateway decisions, hash, chat cannot skip the gateway, 3-agent parallel run with handoff/context/tool routing/review, failed-agent retries and Core takeover, skipped dependents, keyword fallback, plan/output parsing, L3 approval → single execution → replay refused, reject, L4 typed code and blocked tools never run, tamper refused, expiry, ownership, cancel, interrupted runs, procedures, retry idempotency, fallback tasks |
| API live (Checkpoint 6) | 1 | 1 | 0 | run 2 above; run 1 also completed but predates the test fix |
| Web vitest | 52 | 52 | 0 | +4: stage grouping, handoff labels, levels, durations, expiry |
| Playwright E2E (desktop + Pixel 7) | 73 | 71 | 0 | 2 skipped by design. +6 agent tests (registry, three-agent run, approval) |
| `next build` | 1 | 1 | 0 | |

pip-audit: no known vulnerabilities (LangGraph 1.3.6, MIT, added).

## Errors found and fixed

1. CI failed on the Phase 5.1 push: the generated migration's imports were unsorted. Local checks had covered `src` and `tests` only; they now run over the whole API folder, as CI does.
2. The approval card's run view stopped refreshing if it reloaded after the approval ran but before the run finished; it now polls until the run ends.
3. In the light theme, a green badge inside the selected run had too little contrast (axe); the selection is now a ring, not a tinted background.
4. The three live-run defects above.
5. One full browser run failed “sign out” once; it passed in the next two runs (recorded as intermittent).

## Known issues

- **Most agents cannot act yet:** GitHub, Email, Browser, Desktop, Finance, Commerce and Career have no integrations; they are marked “Not connected” and their tools are refused. Commerce is likely to stay blocked (no authorised API).
- **Small-model honesty:** with granite 3B the final answer overstated the reminder and cited unverified sources (see run 2). Prompt rules were added; a larger model or a code-level check of claims is needed for confidence.
- **The local 3B model plans unreliably:** run 1 used the keyword fallback, run 2 planned itself. Reviews by the same small model are shallow. A larger local model or a cloud key will do better; the fallback is visible on each run.
- **Speed:** a three-agent run took about 7 minutes on this PC.
- Runs interrupted by a server restart are not resumed (marked failed); durable checkpoints are Phase 7.
- Reminders cannot be scheduled for a time yet.
- Not yet tried by you: the owner account still doesn't exist on the dev database.

## Security status

- One gateway for every agent action; chat keeps read-only tools; nothing above L1 runs without it.
- Destructive actions need the owner's explicit approval; money/external actions need approval and a typed code; none of those integrations exist yet, and blocked tools never run even if approved.
- Approvals cannot be replayed, reused after expiry, or applied to an altered action; only the owner can decide.
- Sensitive data in tool arguments is refused; every request, decision, denial and execution is audited.
- Agents never review their own work.

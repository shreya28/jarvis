"""Multi-agent orchestration with LangGraph.

    START → plan → dispatch ─┬─(ready steps, in parallel)→ run_step ─→ dispatch
                             ├─(all steps finished)──────→ review → summarize → END
                             └─(waiting for approval / cancelled)───────────────→ END

- plan: the Core agent splits the goal into up to 6 steps, each for one registered agent, with
  dependencies. If the model's plan is unusable, a keyword router picks agents instead (recorded as
  `plan_source = "fallback"`).
- dispatch: starts every step whose dependencies are done (independent steps run in parallel), skips steps
  whose dependencies failed, and stops the graph while an approval is pending.
- run_step: one agent works on its task with the shared context (the goal plus the outputs and handoff
  notes of the steps it depends on). Its tool calls go through the permission gateway. Model failures are
  retried with backoff; if the agent still fails, the Core agent takes the task over (recovery handoff).
- review: the QA agent checks the other agents' work (never its own; the Core agent reviews QA's).
- summarize: the Core agent writes the final answer.

State lives in the database (runs, steps, approvals), so a run paused for approval resumes by invoking
the graph again: `plan` sees the existing steps and `dispatch` carries on. Durable resumption after a
server restart is Phase 7; for now a restart marks in-flight runs as interrupted (runs waiting for
approval survive).
"""

from __future__ import annotations

import asyncio
import json
import operator
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from jarvis.core.config import Settings
from jarvis.core.logging import get_logger
from jarvis.db.session import Database
from jarvis.modules.agents import gateway
from jarvis.modules.agents.models import AgentRun, AgentStep, Approval
from jarvis.modules.agents.registry import REGISTRY, AgentSpec, reviewer_for
from jarvis.modules.audit import service as audit
from jarvis.modules.llm import engine
from jarvis.modules.llm.tools import ToolContext, parse_args, run_tool, tool_schemas
from jarvis.modules.notifications.models import Notification
from jarvis.modules.settings.models import UserSettings

log = get_logger(__name__)

MAX_STEPS = 6
MAX_ATTEMPTS = 3  # per agent, for model/provider failures
TERMINAL = {"done", "failed", "skipped", "cancelled"}


@dataclass
class Deps:
    settings: Settings
    db: Database
    embedder: Any = None
    client_factory: engine.ClientFactory | None = None
    retry_base_seconds: float = 1.0
    locks: dict[uuid.UUID, asyncio.Lock] = field(default_factory=dict)


# ------------------------------------------------------------------------------------ model output


class PlannedStep(BaseModel):
    id: str = Field(min_length=1, max_length=16)
    agent: str
    task: str = Field(min_length=3, max_length=1000)
    depends_on: list[str] = Field(default_factory=list)


class StepOutput(BaseModel):
    summary: str = ""
    result: str = ""
    handoff: str = ""


class Review(BaseModel):
    approved: bool
    issues: list[str] = Field(default_factory=list)
    notes: str = ""


def _json_object(raw: str) -> dict[str, Any] | None:
    match = re.search(r"\{.*\}", raw or "", re.DOTALL)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def parse_plan(raw: str) -> list[PlannedStep] | None:
    """A valid plan, or None. Dependencies must point at earlier steps (so there are no cycles)."""
    data = _json_object(raw)
    items = data.get("steps") if data else None
    if not isinstance(items, list) or not items:
        return None
    steps: list[PlannedStep] = []
    seen: set[str] = set()
    for entry in items[:MAX_STEPS]:
        try:
            step = PlannedStep.model_validate(entry)
        except ValidationError:
            return None
        step.agent = step.agent.strip().lower().removesuffix(" agent")
        if step.agent not in REGISTRY or step.id in seen or any(d not in seen for d in step.depends_on):
            return None
        seen.add(step.id)
        steps.append(step)
    return steps


def fallback_plan(goal: str) -> list[PlannedStep]:
    """Keyword routing when the model cannot plan: matching agents work on the goal side by side."""
    text = goal.lower()
    matched = [
        spec.name
        for spec in REGISTRY.values()
        if spec.name not in ("core", "qa") and any(k in text for k in spec.keywords)
    ][:3]
    agents = matched or ["core"]
    if len(agents) == 1:
        return [PlannedStep(id="s1", agent=agents[0], task=goal)]
    # Several agents share one goal: each is told to do only its own part, so they do not overlap.
    return [
        PlannedStep(
            id=f"s{i + 1}",
            agent=a,
            task=f"Do only the part of this goal that the {REGISTRY[a].title} handles: {goal}",
        )
        for i, a in enumerate(agents)
    ]


def parse_output(raw: str) -> StepOutput:
    data = _json_object(raw)
    if data is not None:
        try:
            out = StepOutput.model_validate(
                {k: str(v) for k, v in data.items() if k in StepOutput.model_fields}
            )
            if out.summary or out.result:
                return out
        except ValidationError:
            pass
    text = (raw or "").strip()
    return StepOutput(summary=text.split("\n", 1)[0][:200], result=text)


def parse_review(raw: str) -> Review | None:
    data = _json_object(raw)
    if data is None:
        return None
    try:
        return Review.model_validate(data)
    except ValidationError:
        return None


def planner_prompt() -> str:
    roster = "\n".join(
        f"- {s.name}: {s.description}" + (f" ({s.note})" if s.note else "")
        for s in REGISTRY.values()
        if s.name != "qa"
    )
    shape = (
        '{"steps": [{"id": "s1", "agent": "<name>", "task": "<what this agent must do>", "depends_on": []}]}'
    )
    return f"""You are the planner of JARVIS, a personal AI assistant.
Split the owner's goal into steps for these agents:
{roster}

Return ONLY JSON: {shape}
Rules:
- Use the fewest steps that do the job well (1 to {MAX_STEPS}). One agent per step: the best-suited one.
- depends_on lists earlier step ids whose results this step needs; steps without it run in parallel.
- Tasks are specific and self-contained. Add no review steps: every result is reviewed automatically.
- If an agent's integration is not connected, still assign it; it will say what it cannot do."""


REVIEW_PROMPT = """You are the QA Agent of JARVIS.
Review the work below, done by OTHER agents, for the owner's goal. Check: does it answer the goal,
is anything wrong, missing or claimed without support, and is anything unsafe?
Return ONLY JSON:
{"approved": true|false, "issues": ["specific problem", ...], "notes": "one or two sentences"}"""

SUMMARY_PROMPT = """You are the Core Agent of JARVIS.
Write the final answer to the owner from the agents' results below. Be concise and use Markdown.
Keep every caveat (approvals still needed, things that could not be done, review issues),
and never claim something was done if a result says it was not.
Do not add sources, citations, times or schedules that the results do not contain."""


# ------------------------------------------------------------------------------------------ helpers


async def _complete(
    deps: Deps,
    chain: list[str],
    messages: list[dict[str, Any]],
    *,
    tool_ctx: ToolContext | None = None,
    tools: list[dict[str, Any]] | None = None,
    runner: engine.ToolRunner | None = None,
) -> tuple[str | None, str | None, str | None]:
    """(text, model_ref, error) for one model turn."""
    async for ev in engine.run_turn(
        settings=deps.settings,
        messages=messages,
        model_chain=chain,
        tool_ctx=tool_ctx,
        client_factory=deps.client_factory,
        tools_override=tools,
        tool_runner=runner,
    ):
        if isinstance(ev, engine.Completed):
            return ev.text, ev.model_ref, None
        if isinstance(ev, engine.Failed):
            return None, ev.model_ref, ev.message
    return None, None, "The model returned nothing."


async def _prefs(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    row = await session.get(UserSettings, user_id)
    return dict(row.data) if row else {}


def _context_block(goal: str, deps_out: list[tuple[AgentStep, dict[str, Any]]]) -> str:
    lines = [f"The owner's overall goal: {goal}"]
    if deps_out:
        lines.append("Results handed over by earlier steps:")
        for step, out in deps_out:
            agent = REGISTRY.get(step.handled_by or step.agent)
            lines.append(
                f"- {agent.title if agent else step.agent} ({step.key}): {out.get('summary', '')}\n"
                f"  {str(out.get('result', ''))[:2000]}"
                + (f"\n  Handoff note: {out['handoff']}" if out.get("handoff") else "")
            )
    return "\n".join(lines)


# --------------------------------------------------------------------------------------------- graph


class RunState(TypedDict, total=False):
    run_id: str
    ready: list[str]
    next: str  # steps | review | stop
    finished: Annotated[list[str], operator.add]


class StepInput(TypedDict):
    run_id: str
    step_id: str


def build_graph(deps: Deps) -> Any:
    async def plan(state: RunState) -> dict[str, Any]:
        run_id = uuid.UUID(state["run_id"])
        async with deps.db.sessionmaker() as session:
            run = await session.get(AgentRun, run_id)
            if run is None:
                return {}
            existing = (await session.execute(select(AgentStep.id).where(AgentStep.run_id == run_id))).first()
            if existing is not None or run.status == "cancelled":
                return {}
            text, _, error = await _complete(
                deps,
                run.model_chain,
                [{"role": "system", "content": planner_prompt()}, {"role": "user", "content": run.goal}],
            )
            planned = parse_plan(text or "")
            run.plan_source = "model" if planned else "fallback"
            if planned is None:
                log.info("agent_plan_fallback", run_id=str(run_id), error=error)
                planned = fallback_plan(run.goal)
            for i, p in enumerate(planned):
                session.add(
                    AgentStep(
                        run_id=run_id,
                        key=p.id,
                        position=i,
                        agent=p.agent,
                        task=p.task,
                        depends_on=p.depends_on,
                    )
                )
            run.status = "running"
            run.updated_at = datetime.now(UTC)
            audit.record(
                session,
                "agents.planned",
                run.user_id,
                run_id=str(run_id),
                agents=[p.agent for p in planned],
                source=run.plan_source,
            )
            await session.commit()
        return {}

    async def dispatch(state: RunState) -> dict[str, Any]:
        run_id = uuid.UUID(state["run_id"])
        async with deps.db.sessionmaker() as session:
            run = await session.get(AgentRun, run_id)
            if run is None:
                return {"next": "stop", "ready": []}
            if run.status == "cancelled":
                return {"next": "stop", "ready": []}
            steps = list(
                (
                    await session.execute(
                        select(AgentStep).where(AgentStep.run_id == run_id).order_by(AgentStep.position)
                    )
                ).scalars()
            )
            by_key = {s.key: s for s in steps}
            changed = True
            while changed:  # a skipped step can make its own dependents skippable
                changed = False
                for s in steps:
                    if s.status == "pending" and any(
                        by_key[d].status in ("failed", "skipped", "cancelled")
                        for d in s.depends_on
                        if d in by_key
                    ):
                        s.status, s.error = "skipped", "Skipped: a step it depends on did not finish."
                        changed = True
            ready = [
                s
                for s in steps
                if s.status == "pending"
                and all(by_key[d].status == "done" for d in s.depends_on if d in by_key)
            ]
            if ready:
                run.status = "running"
                await session.commit()
                return {"next": "steps", "ready": [str(s.id) for s in ready]}
            if any(s.status == "waiting_approval" for s in steps):
                run.status = "waiting_approval"
                run.updated_at = datetime.now(UTC)
                await session.commit()
                return {"next": "stop", "ready": []}
            await session.commit()
            return {"next": "review", "ready": []}

    def route(state: RunState) -> Any:
        if state.get("next") == "steps":
            return [
                Send("run_step", {"run_id": state["run_id"], "step_id": sid})
                for sid in state.get("ready", [])
            ]
        return "review" if state.get("next") == "review" else END

    async def run_step(inp: StepInput) -> dict[str, Any]:
        await execute_step(deps, uuid.UUID(inp["run_id"]), uuid.UUID(inp["step_id"]))
        return {"finished": [inp["step_id"]]}

    async def review(state: RunState) -> dict[str, Any]:
        await review_run(deps, uuid.UUID(state["run_id"]))
        return {}

    async def summarize(state: RunState) -> dict[str, Any]:
        await summarize_run(deps, uuid.UUID(state["run_id"]))
        return {}

    g = StateGraph(RunState)
    g.add_node("plan", plan)
    g.add_node("dispatch", dispatch)
    g.add_node("run_step", run_step)  # type: ignore[arg-type]  # receives a StepInput via Send
    g.add_node("review", review)
    g.add_node("summarize", summarize)
    g.add_edge(START, "plan")
    g.add_edge("plan", "dispatch")
    g.add_conditional_edges("dispatch", route, ["run_step", "review", END])
    g.add_edge("run_step", "dispatch")
    g.add_edge("review", "summarize")
    g.add_edge("summarize", END)
    return g.compile()


# --------------------------------------------------------------------------------------------- steps


async def execute_step(deps: Deps, run_id: uuid.UUID, step_id: uuid.UUID) -> None:
    async with deps.db.sessionmaker() as session:
        run = await session.get(AgentRun, run_id)
        step = await session.get(AgentStep, step_id)
        if run is None or step is None:
            return
        if run.status == "cancelled":
            return
        step.status, step.started_at = "running", datetime.now(UTC)
        await session.commit()
        prefs = await _prefs(session, run.user_id)
        earlier = list(
            (
                await session.execute(
                    select(AgentStep).where(
                        AgentStep.run_id == run_id, AgentStep.key.in_(step.depends_on or [""])
                    )
                )
            ).scalars()
        )
        handed = [(s, s.output or {}) for s in sorted(earlier, key=lambda s: s.position)]
        context = _context_block(run.goal, handed)

        spec = REGISTRY.get(step.agent) or REGISTRY["core"]
        text, model_ref, error = await _attempts(deps, session, run, step, spec, context, step.task, prefs)
        if text is None and spec.name != "core":
            # Failed-agent recovery: hand the task to the Core agent once.
            step.handled_by = "core"
            audit.record(
                session,
                "agents.handoff",
                run.user_id,
                run_id=str(run_id),
                step=step.key,
                from_agent=spec.name,
            )
            await session.commit()
            task = f"The {spec.title} could not finish this task ({error}). Take it over: {step.task}"
            text, model_ref, error = await _attempts(
                deps, session, run, step, REGISTRY["core"], context, task, prefs
            )

        step.model_ref = model_ref
        step.finished_at = datetime.now(UTC)
        if text is None:
            step.status, step.error = "failed", error or "The agent failed."
        else:
            step.output = parse_output(text).model_dump()
            pending = (
                await session.execute(
                    select(Approval.id).where(Approval.step_id == step.id, Approval.status == "pending")
                )
            ).first()
            step.status = "waiting_approval" if pending else "done"
        await session.commit()
        log.info(
            "agent_step_finished",
            run_id=str(run_id),
            step=step.key,
            agent=step.handled_by or step.agent,
            status=step.status,
        )


async def _attempts(
    deps: Deps,
    session: AsyncSession,
    run: AgentRun,
    step: AgentStep,
    spec: AgentSpec,
    context: str,
    task: str,
    prefs: dict[str, Any],
) -> tuple[str | None, str | None, str | None]:
    """Run one agent with retries (exponential backoff) on model failures."""
    error: str | None = None
    model_ref: str | None = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        step.attempts += 1
        await session.commit()
        ctx = ToolContext(
            session=session,
            user_id=run.user_id,
            timezone=str(prefs.get("timezone") or "Asia/Kolkata"),
            embedder=deps.embedder,
            actor=spec.name,
        )
        runner = _gateway_runner(
            session, run, step, spec, ctx, auto_reversible=bool(prefs.get("agents_auto_reversible", True))
        )
        done_before = [
            f"{c['tool']}({json.dumps(c['arguments'], ensure_ascii=False)[:200]})"
            for c in step.tool_calls
            if c.get("level", 1) >= 2 and (c.get("ok") or c.get("decision") == "approval")
        ]
        attempt_task = task
        if done_before:  # a retry must not repeat changes an earlier attempt already made
            attempt_task = (
                f"{task}\n\nAlready done in an earlier attempt (do NOT do these again): "
                + "; ".join(done_before)
            )
        text, model_ref, error = await _complete(
            deps,
            run.model_chain,
            [
                {"role": "system", "content": f"{spec.prompt()}\n\n{context}"},
                {"role": "user", "content": attempt_task},
            ],
            tool_ctx=ctx,
            tools=tool_schemas(list(spec.tools)),
            runner=runner,
        )
        if text is not None:
            return text, model_ref, None
        log.warning("agent_attempt_failed", step=step.key, agent=spec.name, attempt=attempt, error=error)
        if attempt < MAX_ATTEMPTS:
            await asyncio.sleep(deps.retry_base_seconds * 2 ** (attempt - 1))
    return None, model_ref, error


def _gateway_runner(
    session: AsyncSession,
    run: AgentRun,
    step: AgentStep,
    spec: AgentSpec,
    ctx: ToolContext,
    *,
    auto_reversible: bool,
) -> engine.ToolRunner:
    async def runner(call_id: str, name: str, raw_args: str) -> tuple[bool, dict[str, Any]]:
        try:
            args = parse_args(raw_args)
        except (json.JSONDecodeError, ValueError) as exc:
            return False, {"error": f"Invalid arguments: {exc}"}
        decision = gateway.authorize(spec, name, args, auto_reversible=auto_reversible)
        digest = gateway.args_hash(name, args)
        if decision.outcome != "deny" and decision.level >= 2:
            # Idempotency: the same change requested again in this step (e.g. by a retry) is not repeated.
            for prev in step.tool_calls:
                if prev.get("hash") == digest and (prev.get("ok") or prev.get("decision") == "approval"):
                    return True, {
                        "already_done": True,
                        "note": "This exact action was already taken in this step.",
                    }
        record: dict[str, Any] = {
            "hash": digest,
            "agent": spec.name,
            "tool": name,
            "arguments": args,
            "level": decision.level,
            "decision": decision.outcome,
            "reason": decision.reason,
        }
        if decision.outcome == "deny":
            ok, result = False, {"error": decision.reason}
            audit.record(
                session, "gateway.denied", run.user_id, run_id=str(run.id), agent=spec.name, tool=name
            )
        elif decision.outcome == "approval":
            approval = await gateway.request_approval(
                session,
                user_id=run.user_id,
                agent=spec.name,
                tool=name,
                args=args,
                run_id=run.id,
                step_id=step.id,
            )
            record["approval_id"] = str(approval.id)
            session.add(
                Notification(
                    user_id=run.user_id,
                    level="warning",
                    title="An agent needs your approval",
                    body=approval.summary,
                    source="agents",
                    link=f"/agents?run={run.id}",
                )
            )
            ok, result = (
                True,
                {
                    "status": "waiting_for_owner_approval",
                    "message": "The owner must approve this first. Do not retry; tell the owner it awaits "
                    "their approval.",
                },
            )
        else:
            ok, result = await run_tool(ctx, name, raw_args, cleared_level=decision.level)
        record["ok"] = ok and "error" not in result
        step.tool_calls = [*step.tool_calls, record]
        await session.commit()
        return ok, result

    return runner


# --------------------------------------------------------------------------------------- review/sum


async def _steps(session: AsyncSession, run_id: uuid.UUID) -> list[AgentStep]:
    return list(
        (
            await session.execute(
                select(AgentStep).where(AgentStep.run_id == run_id).order_by(AgentStep.position)
            )
        ).scalars()
    )


def _work_text(steps: list[AgentStep]) -> str:
    parts = []
    for s in steps:
        who = REGISTRY.get(s.handled_by or s.agent)
        out = s.output or {}
        body = out.get("result") or s.error or ""
        parts.append(
            f"## {who.title if who else s.agent} ({s.key}, {s.status})\nTask: {s.task}\n{str(body)[:3000]}"
        )
    return "\n\n".join(parts)


async def review_run(deps: Deps, run_id: uuid.UUID) -> None:
    async with deps.db.sessionmaker() as session:
        run = await session.get(AgentRun, run_id)
        if run is None:
            return
        steps = await _steps(session, run_id)
        done = [s for s in steps if s.status == "done"]
        reviews: dict[str, Any] = {}
        for reviewer in sorted({reviewer_for(s.handled_by or s.agent) for s in done}):
            work = [s for s in done if reviewer_for(s.handled_by or s.agent) == reviewer]
            if any((s.handled_by or s.agent) == reviewer for s in work):  # nobody reviews their own work
                raise RuntimeError("An agent was about to review its own work.")
            text, _, error = await _complete(
                deps,
                run.model_chain,
                [
                    {"role": "system", "content": REVIEW_PROMPT},
                    {"role": "user", "content": f"Goal: {run.goal}\n\n{_work_text(work)}"},
                ],
            )
            verdict = parse_review(text or "")
            reviews[reviewer] = (
                verdict.model_dump() | {"steps": [s.key for s in work]}
                if verdict
                # A failed review is reported as unavailable, never as approved.
                else {
                    "approved": None,
                    "issues": [],
                    "notes": f"Review unavailable: {error or 'unreadable verdict'}",
                    "steps": [s.key for s in work],
                }
            )
        run.review = reviews or None
        await session.commit()


async def summarize_run(deps: Deps, run_id: uuid.UUID) -> None:
    async with deps.db.sessionmaker() as session:
        run = await session.get(AgentRun, run_id)
        if run is None:
            return
        if run.status == "cancelled":
            return
        steps = await _steps(session, run_id)
        failed = [s for s in steps if s.status in ("failed", "skipped")]
        review_note = json.dumps(run.review or {}, ensure_ascii=False)[:2000]
        text, _, _ = await _complete(
            deps,
            run.model_chain,
            [
                {"role": "system", "content": SUMMARY_PROMPT},
                {
                    "role": "user",
                    "content": f"Goal: {run.goal}\n\n{_work_text(steps)}\n\nReview: {review_note}",
                },
            ],
        )
        if text is None:  # still give the owner the results
            text = "\n\n".join(
                f"**{s.key}** ({s.status}): {(s.output or {}).get('summary') or s.error or ''}" for s in steps
            )
        run.result = text.strip()
        run.status = "failed" if steps and len(failed) == len(steps) else "completed"
        run.error = "; ".join(f"{s.key} {s.status}: {s.error}" for s in failed) if failed else None
        run.finished_at = run.updated_at = datetime.now(UTC)
        audit.record(session, "agents.finished", run.user_id, run_id=str(run_id), status=run.status)
        session.add(
            Notification(
                user_id=run.user_id,
                level="success" if run.status == "completed" else "error",
                title="Agents finished" if run.status == "completed" else "Agents could not finish",
                body=run.goal[:200],
                source="agents",
                link=f"/agents?run={run.id}",
            )
        )
        await session.commit()


# ---------------------------------------------------------------------------------------- lifecycle


async def drive(deps: Deps, run_id: uuid.UUID) -> None:
    """Run (or continue) a run's graph. One driver per run at a time."""
    lock = deps.locks.setdefault(run_id, asyncio.Lock())
    async with lock:
        try:
            await build_graph(deps).ainvoke({"run_id": str(run_id), "finished": []}, {"recursion_limit": 80})
        except Exception as exc:  # never leave a run silently "running"
            log.exception("agent_run_crashed", run_id=str(run_id))
            async with deps.db.sessionmaker() as session:
                await session.execute(
                    update(AgentRun)
                    .where(AgentRun.id == run_id, AgentRun.status.in_(("planning", "running")))
                    .values(
                        status="failed",
                        error=f"Internal error: {type(exc).__name__}",
                        finished_at=datetime.now(UTC),
                    )
                )
                await session.commit()


async def settle_approval(deps: Deps, approval_id: uuid.UUID) -> None:
    """After the owner decides: run the approved action (exactly once) and finish the step if nothing else
    is pending, then continue the run."""
    async with deps.db.sessionmaker() as session:
        approval = await session.get(Approval, approval_id)
        if approval is None or approval.step_id is None or approval.run_id is None:
            return
        run_id = approval.run_id
        user_id = approval.user_id
        prefs = await _prefs(session, user_id)
        ctx = ToolContext(
            session=session,
            user_id=user_id,
            timezone=str(prefs.get("timezone") or "Asia/Kolkata"),
            embedder=deps.embedder,
            actor=approval.agent,
        )
        if approval.status == "approved":
            ok, result = await gateway.execute_approved(session, approval_id, ctx)
            line = (
                f"Approved and done: {approval.summary}."
                if ok
                else f"Approved, but it failed: {result.get('error')}"
            )
        else:
            line = f"You declined: {approval.summary}."
        step = await session.get(AgentStep, approval.step_id)
        if step is None:
            return
        out = dict(step.output or {})
        out["result"] = f"{out.get('result', '')}\n\n{line}".strip()
        step.output = out
        still_pending = (
            await session.execute(
                select(Approval.id).where(Approval.step_id == step.id, Approval.status == "pending")
            )
        ).first()
        if still_pending is None and step.status == "waiting_approval":
            step.status = "done"
        await session.commit()
    await drive(deps, run_id)


async def mark_interrupted(db: Database) -> int:
    """At startup: runs that were mid-flight when the server stopped cannot continue yet (Phase 7)."""
    async with db.sessionmaker() as session:
        now = datetime.now(UTC)
        await session.execute(
            update(AgentStep)
            .where(AgentStep.status == "running")
            .values(status="failed", error="Interrupted by a server restart.", finished_at=now)
        )
        result = await session.execute(
            update(AgentRun)
            .where(AgentRun.status.in_(("planning", "running")))
            .values(
                status="failed", error="Interrupted by a server restart. Start it again.", finished_at=now
            )
        )
        await session.commit()
        return int(getattr(result, "rowcount", 0) or 0)


def spawn(app_state: Any, coro_factory: Callable[[], Any]) -> None:
    task = asyncio.create_task(coro_factory())
    app_state.background_tasks.add(task)
    task.add_done_callback(app_state.background_tasks.discard)
    task.add_done_callback(_log_failure)


def _log_failure(task: asyncio.Task[Any]) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.error("agent_task_failed", error=repr(task.exception()))

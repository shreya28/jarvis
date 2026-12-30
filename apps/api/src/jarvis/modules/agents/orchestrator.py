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
import contextlib
import json
import operator
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from jarvis.core import telemetry
from jarvis.core.config import Settings
from jarvis.core.logging import get_logger
from jarvis.core.reliability import backoff_delay
from jarvis.db.session import Database
from jarvis.modules.agents import durable, gateway
from jarvis.modules.agents.models import AgentRun, AgentStep, Approval
from jarvis.modules.agents.registry import REGISTRY, AgentSpec, reviewer_for
from jarvis.modules.audit import service as audit
from jarvis.modules.llm import engine
from jarvis.modules.llm.tools import TOOLS, ToolContext, parse_args, run_tool, tool_schemas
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
    max_rounds: int = engine.MAX_TOOL_ROUNDS,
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
        max_rounds=max_rounds,
    ):
        if isinstance(ev, engine.Completed):
            return ev.text, ev.model_ref, None
        if isinstance(ev, engine.Failed):
            return None, ev.model_ref, ev.message
    return None, None, "The model returned nothing."


complete = _complete  # public name for other engines (JARVIS Forge) that run agents the same way


async def _prefs(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    row = await session.get(UserSettings, user_id)
    return dict(row.data) if row else {}


def runner_config(settings: Settings) -> Any:
    from jarvis.modules.workspace.commands import RunnerConfig

    return RunnerConfig(
        root=settings.effective_workspace_root,
        python=settings.workspace_python,
        timeout=settings.workspace_command_timeout,
    )


async def _project_context(deps: Deps, session: AsyncSession, project_id: uuid.UUID) -> str:
    from jarvis.modules.workspace.models import WorkspaceProject
    from jarvis.modules.workspace.service import project_summary

    project = await session.get(WorkspaceProject, project_id)
    if project is None:
        return "The workspace project this run was started from no longer exists."
    return (
        project_summary(deps.settings.effective_workspace_root, project)
        + "\nUse the workspace tools (list_files, read_file, write_file…) to work on these files."
    )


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
            goal_text = run.goal
            if run.project_id is not None:
                goal_text += "\n\n" + await _project_context(deps, session, run.project_id)
            text, _, error = await _complete(
                deps,
                run.model_chain,
                [{"role": "system", "content": planner_prompt()}, {"role": "user", "content": goal_text}],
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
            if run.status in ("cancelled", "completed", "failed"):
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
    with telemetry.tracer().start_as_current_span(
        "agent.step", attributes={"agent.run_id": str(run_id), "agent.step_id": str(step_id)}
    ) as span:
        status = await _execute_step(deps, run_id, step_id)
        span.set_attribute("agent.step_status", status or "skipped")
        telemetry.count("jarvis.agent.steps", "Agent steps by final status", status=status or "skipped")


async def _execute_step(deps: Deps, run_id: uuid.UUID, step_id: uuid.UUID) -> str | None:
    async with deps.db.sessionmaker() as session:
        run = await session.get(AgentRun, run_id)
        step = await session.get(AgentStep, step_id)
        if run is None or step is None:
            return None
        if run.status == "cancelled":
            return None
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
        if run.project_id is not None:
            context += "\n\n" + await _project_context(deps, session, run.project_id)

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
        return step.status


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
            project_id=run.project_id,
            run_id=run.id,
            workspace=runner_config(deps.settings),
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
            tools=tool_schemas(list(spec.tools), in_project=run.project_id is not None),
            runner=runner,
            max_rounds=spec.max_tool_rounds,
        )
        if text is not None:
            return text, model_ref, None
        log.warning("agent_attempt_failed", step=step.key, agent=spec.name, attempt=attempt, error=error)
        if attempt < MAX_ATTEMPTS:
            await asyncio.sleep(backoff_delay(attempt, deps.retry_base_seconds))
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
        # Keys starting with "_" are bound by a tool's `assess` hook from the real target (a commit SHA, a
        # button's label, a draft's recipient). A model may not supply them itself.
        if any(k.startswith("_") for k in args):
            args = {k: v for k, v in args.items() if not k.startswith("_")}
            raw_args = json.dumps(args)
        assessed: int | None = None
        tool = TOOLS.get(name)
        if tool is not None and tool.assess is not None and name in spec.tools and tool.blocked is None:
            # Judge the real target (e.g. what a button says) before deciding; bind it into the arguments.
            try:
                assessed, args = await tool.assess(ctx, args)
                raw_args = json.dumps(args)
            except Exception as exc:
                log.warning("tool_assess_failed", tool=name, error=type(exc).__name__)
        decision = gateway.authorize(spec, name, args, auto_reversible=auto_reversible, level=assessed)
        telemetry.count(
            "jarvis.gateway.decisions",
            "Permission gateway decisions",
            agent=spec.name,
            tool=name,
            level=decision.level,
            decision=decision.outcome,
        )
        trace_span = telemetry.tracer().start_span(
            "agent.tool",
            attributes={
                "agent.name": spec.name,
                "tool.name": name,
                "tool.level": decision.level,
                "gateway.decision": decision.outcome,
            },
        )
        try:
            return await _run_authorized(name, raw_args, args, decision, assessed is not None)
        finally:
            trace_span.end()

    async def _run_authorized(
        name: str, raw_args: str, args: dict[str, Any], decision: gateway.Decision, assessed: bool
    ) -> tuple[bool, dict[str, Any]]:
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
                level=decision.level,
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
            ok, result = await run_tool(ctx, name, raw_args, cleared_level=decision.level, assessed=assessed)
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


async def _workspace_evidence(session: AsyncSession, run: AgentRun) -> str:
    """For runs in a project: the files the agents actually changed and the real command output, so QA
    checks the work itself rather than the agents' description of it."""
    if run.project_id is None:
        return ""
    from jarvis.modules.workspace.models import CommandRun, FileVersion

    versions = list(
        (
            await session.execute(
                select(FileVersion)
                .where(FileVersion.run_id == run.id)
                .order_by(FileVersion.created_at.desc())
            )
        ).scalars()
    )
    latest: dict[str, Any] = {}
    for v in versions:
        latest.setdefault(v.path, v)
    commands = list(
        (
            await session.execute(
                select(CommandRun).where(CommandRun.run_id == run.id).order_by(CommandRun.created_at)
            )
        ).scalars()
    )
    if not latest and not commands:
        return "\n\nEvidence from the workspace: no files were changed and no commands were run."
    parts = ["\n\nEvidence from the workspace (the real files and command output, not the agents' claims):"]
    budget = 12_000
    for path, v in sorted(latest.items()):
        body = "(deleted)" if v.deleted else v.content[:3000]
        parts.append(f"### File {path} (v{v.version}, by {v.actor})\n```\n{body}\n```")
        budget -= len(body)
        if budget <= 0:
            parts.append("(more files changed; not shown)")
            break
    for c in commands:
        parts.append(
            f"### Command `{c.command}`: {c.status} (exit {c.exit_code})\n```\n{c.output[-2000:]}\n```"
        )
    return "\n".join(parts)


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
                    {
                        "role": "user",
                        "content": f"Goal: {run.goal}\n\n{_work_text(work)}"
                        + await _workspace_evidence(session, run),
                    },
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
    """Run (or continue) a run's graph. One driver per run at a time: a lock in this process and a lease
    in the database across processes."""
    lock = deps.locks.setdefault(run_id, asyncio.Lock())
    async with lock:
        ttl = deps.settings.agent_lease_seconds
        try:
            if not await durable.claim(deps.db, run_id, ttl):
                log.info("agent_run_leased_elsewhere", run_id=str(run_id))
                return
        except Exception as exc:
            if durable.is_transient(exc):  # database down: the sweeper retries once it is back
                log.warning("agent_run_claim_failed", run_id=str(run_id), error_type=type(exc).__name__)
                return
            raise
        beat = asyncio.create_task(durable.heartbeat(deps.db, run_id, ttl))
        release = True
        try:
            with telemetry.tracer().start_as_current_span(
                "agent.run", attributes={"agent.run_id": str(run_id)}
            ):
                await build_graph(deps).ainvoke(
                    {"run_id": str(run_id), "finished": []}, {"recursion_limit": 80}
                )
        except asyncio.CancelledError:
            raise  # shutting down: the lease is released below, so the next start resumes the run at once
        except Exception as exc:
            if durable.is_transient(exc):
                # Not a bug: the database or network failed mid-run. Keep the lease so it lapses on its own
                # and the sweeper resumes the run from its last committed step once things recover.
                release = False
                log.warning("agent_run_paused", run_id=str(run_id), error_type=type(exc).__name__)
            else:  # never leave a run silently "running"
                log.exception("agent_run_crashed", run_id=str(run_id))
                with contextlib.suppress(Exception):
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
        finally:
            beat.cancel()
            if release:
                with contextlib.suppress(Exception):
                    await durable.release(deps.db, run_id)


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
        owning_run = await session.get(AgentRun, run_id)
        ctx = ToolContext(
            session=session,
            user_id=user_id,
            timezone=str(prefs.get("timezone") or "Asia/Kolkata"),
            embedder=deps.embedder,
            actor=approval.agent,
            project_id=owning_run.project_id if owning_run else None,
            run_id=run_id,
            workspace=runner_config(deps.settings),
        )
        if approval.status == "approved":
            ok, result = await gateway.execute_approved(session, approval_id, ctx)
            line = (
                f"Approved and done: {approval.summary}."
                if ok
                else f"Approved, but it failed: {result.get('error')}"
            )
        elif approval.status == "failed":
            line = f"Approved, but it did not finish: {(approval.result or {}).get('error', 'it failed')}"
        elif approval.status == "expired":
            line = f"Not done: the approval request expired ({approval.summary})."
        elif approval.status in ("rejected", "cancelled"):
            line = f"You declined: {approval.summary}."
        else:  # still pending, executing or already settled: nothing to do here
            return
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


EXECUTING_STALE = timedelta(minutes=5)
SETTLE_STALE = timedelta(seconds=60)


async def recover(app_state: Any, deps: Deps) -> dict[str, int]:
    """One recovery sweep. Safe to run at any time and from several workers at once.

    - Runs whose lease lapsed (their worker died) are resumed from the last committed step; a run that keeps
      getting interrupted is stopped after `agent_max_resumes` tries instead of looping forever.
    - An approved action whose execution was interrupted may or may not have happened: it is marked failed
      and the owner is told; it is never run a second time automatically.
    - Decisions whose follow-up never ran (crash between the decision and the follow-up) are settled.
    """
    now = datetime.now(UTC)
    ttl = timedelta(seconds=deps.settings.agent_lease_seconds)
    counts = {"resumed": 0, "given_up": 0, "approvals_failed": 0, "approvals_settled": 0}
    to_drive: list[uuid.UUID] = []
    to_settle: list[uuid.UUID] = []
    async with deps.db.sessionmaker() as session:
        runs = list(
            (
                await session.execute(
                    select(AgentRun)
                    .where(
                        AgentRun.status.in_(("planning", "running")),
                        or_(
                            AgentRun.lease_expires_at < now,
                            and_(AgentRun.lease_owner.is_(None), AgentRun.updated_at < now - ttl),
                        ),
                    )
                    .order_by(AgentRun.created_at)
                    .limit(20)
                    .with_for_update(skip_locked=True)
                )
            ).scalars()
        )
        for run in runs:
            lock = deps.locks.get(run.id)
            if lock is not None and lock.locked():
                continue  # this process is still driving it
            unfinished = update(AgentStep).where(AgentStep.run_id == run.id, AgentStep.status == "running")
            if run.resumed_count >= deps.settings.agent_max_resumes:
                await session.execute(
                    unfinished.values(status="failed", error="Interrupted too often.", finished_at=now)
                )
                run.status = "failed"
                run.error = f"Stopped after {run.resumed_count} interruptions. Start it again when ready."
                run.finished_at = run.updated_at = now
                run.lease_owner, run.lease_expires_at = None, None
                audit.record(session, "agents.gave_up", run.user_id, run_id=str(run.id))
                session.add(
                    Notification(
                        user_id=run.user_id,
                        level="error",
                        title="Agents could not finish",
                        body="The run was interrupted too often and has been stopped.",
                        source="agents",
                        link=f"/agents?run={run.id}",
                    )
                )
                counts["given_up"] += 1
                continue
            # Steps that were mid-flight start again; their recorded tool calls stay, so changes already
            # made are not repeated (see the gateway runner).
            await session.execute(unfinished.values(status="pending"))
            run.resumed_count += 1
            run.last_resumed_at = run.updated_at = now
            run.lease_owner, run.lease_expires_at = None, None
            audit.record(session, "agents.resumed", run.user_id, run_id=str(run.id), times=run.resumed_count)
            to_drive.append(run.id)
            counts["resumed"] += 1

        stale_exec = list(
            (
                await session.execute(
                    select(Approval)
                    .where(Approval.status == "executing", Approval.decided_at < now - EXECUTING_STALE)
                    .with_for_update(skip_locked=True)
                )
            ).scalars()
        )
        for approval in stale_exec:
            approval.status = "failed"
            approval.result = {
                "error": "It was interrupted while running, so it may or may not have happened. "
                "Check before trying again."
            }
            approval.executed_at = now
            audit.record(
                session,
                "approval.interrupted",
                approval.user_id,
                approval_id=str(approval.id),
                tool=approval.tool,
            )
            session.add(
                Notification(
                    user_id=approval.user_id,
                    level="warning",
                    title="An approved action was interrupted",
                    body=f"{approval.summary}: it may or may not have happened. Please check.",
                    source="agents",
                    link=f"/agents?run={approval.run_id}" if approval.run_id else "/agents",
                )
            )
            to_settle.append(approval.id)
            counts["approvals_failed"] += 1

        unsettled = (
            await session.execute(
                select(Approval.id)
                .join(AgentStep, AgentStep.id == Approval.step_id)
                .where(
                    Approval.decided_at < now - SETTLE_STALE,
                    or_(
                        Approval.status == "approved",
                        and_(
                            Approval.status.in_(("rejected", "expired", "failed")),
                            AgentStep.status == "waiting_approval",
                        ),
                    ),
                )
                .limit(20)
            )
        ).scalars()
        for approval_id in unsettled:
            if approval_id not in to_settle:
                to_settle.append(approval_id)
                counts["approvals_settled"] += 1
        await session.commit()

    for run_id in to_drive:
        spawn(app_state, lambda rid=run_id: drive(deps, rid))  # type: ignore[misc]
    for approval_id in to_settle:
        spawn(app_state, lambda aid=approval_id: settle_approval(deps, aid))  # type: ignore[misc]
    if any(counts.values()):
        log.warning("agent_recovery", **counts)
        for key, value in counts.items():
            if value:
                telemetry.count(
                    "jarvis.agent.recovery", "Agent runs and approvals recovered", value, kind=key
                )
    return counts


async def sweeper(app_state: Any, make_deps: Callable[[], Deps]) -> None:
    """Background loop: a sweep at startup, then every `agent_sweep_seconds`."""
    while True:
        deps = make_deps()
        try:
            await recover(app_state, deps)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # e.g. the database is down: try again next round
            log.warning("agent_sweep_failed", error_type=type(exc).__name__)
        await asyncio.sleep(deps.settings.agent_sweep_seconds)


def deps_from_state(state: Any) -> Deps:
    if not hasattr(state, "agent_locks"):
        state.agent_locks = {}
    return Deps(
        settings=state.settings,
        db=state.db,
        embedder=state.embedder,
        client_factory=getattr(state, "llm_client_factory", None),
        retry_base_seconds=float(getattr(state, "agent_retry_base", 1.0)),
        locks=state.agent_locks,
    )


def spawn(app_state: Any, coro_factory: Callable[[], Any]) -> None:
    task = asyncio.create_task(coro_factory())
    app_state.background_tasks.add(task)
    task.add_done_callback(app_state.background_tasks.discard)
    task.add_done_callback(_log_failure)


def _log_failure(task: asyncio.Task[Any]) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.error("agent_task_failed", error=repr(task.exception()))

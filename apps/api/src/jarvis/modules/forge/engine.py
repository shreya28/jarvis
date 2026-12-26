"""The Forge build loop (ADR 0010).

    specification → architecture → milestones → plan_review (owner) → structure
        → for each milestone: implement → test → review ─┬─ passed → docs → checkpoint → next milestone
                                         ↑               └─ not yet → fix ─┘ (up to MAX_FIX_ROUNDS)
        → security → done

Each call to `_advance` performs one stage and commits, so a build that crashes resumes at its current
stage. Role agents call tools through the permission gateway; Forge itself runs the approved test command
and local git. A milestone is done only when the real tests pass and the Code Reviewer confirms every
acceptance criterion; the checkpoint report is assembled from recorded facts.
"""

from __future__ import annotations

import asyncio
import json
import re
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from jarvis.core.logging import get_logger
from jarvis.core.reliability import backoff_delay
from jarvis.modules.agents import durable, gateway
from jarvis.modules.agents.orchestrator import MAX_ATTEMPTS, Deps, complete, runner_config, spawn
from jarvis.modules.agents.registry import AgentSpec
from jarvis.modules.audit import service as audit
from jarvis.modules.forge import logic
from jarvis.modules.forge.models import ACTIVE_STATUSES, ForgeBuild, ForgeEvent, ForgeMilestone
from jarvis.modules.forge.roles import ROLES
from jarvis.modules.llm.tools import ToolContext, parse_args, run_tool, tool_schemas
from jarvis.modules.notifications.models import Notification
from jarvis.modules.workspace import commands, events
from jarvis.modules.workspace import service as ws
from jarvis.modules.workspace.models import FileVersion, WorkspaceProject

log = get_logger(__name__)

PLANNING_STAGES = ("specification", "architecture", "milestones")
MAX_RESUMES = 3
READ_TOOLS = ["list_files", "read_file", "search_files"]
_SAFE_MESSAGE = re.compile(r"[^A-Za-z0-9 .,:()_+/-]")


class TurnFailed(Exception):
    pass


# ------------------------------------------------------------------------------------------- helpers


def _milestone_dicts(milestones: list[ForgeMilestone]) -> list[dict[str, Any]]:
    return [
        {"title": m.title, "goal": m.goal, "roles": list(m.roles), "acceptance": list(m.acceptance)}
        for m in sorted(milestones, key=lambda m: m.position)
    ]


async def milestones_of(session: AsyncSession, build_id: uuid.UUID) -> list[ForgeMilestone]:
    rows = await session.execute(
        select(ForgeMilestone).where(ForgeMilestone.build_id == build_id).order_by(ForgeMilestone.position)
    )
    return list(rows.scalars())


async def current_plan_hash(session: AsyncSession, build: ForgeBuild) -> str:
    return logic.plan_hash(
        build.spec,
        build.architecture,
        _milestone_dicts(await milestones_of(session, build.id)),
        build.test_command,
    )


async def _event(
    session: AsyncSession,
    build: ForgeBuild,
    kind: str,
    title: str,
    *,
    role: str | None = None,
    milestone: int | None = None,
    detail: dict[str, Any] | None = None,
    command_id: uuid.UUID | None = None,
) -> None:
    session.add(
        ForgeEvent(
            build_id=build.id,
            kind=kind,
            stage=build.stage,
            role=role,
            milestone=milestone,
            title=title[:300],
            detail=detail or {},
            command_id=command_id,
        )
    )
    build.updated_at = datetime.now(UTC)
    await session.commit()
    await events.emit(
        build.project_id, "forge_event", build_id=str(build.id), event_kind=kind, title=title[:300]
    )


def _notify(session: AsyncSession, build: ForgeBuild, level: str, title: str, body: str) -> None:
    session.add(
        Notification(
            user_id=build.user_id,
            level=level,
            title=title,
            body=body[:500],
            source="forge",
            link=f"/forge/{build.id}",
        )
    )


async def _project(session: AsyncSession, build: ForgeBuild) -> WorkspaceProject:
    project = await session.get(WorkspaceProject, build.project_id)
    if project is None:
        raise TurnFailed("The build's workspace project no longer exists.")
    return project


async def _write(
    session: AsyncSession, deps: Deps, project: WorkspaceProject, path: str, content: str, actor: str
) -> None:
    await ws.write_file(session, deps.settings.effective_workspace_root, project, path, content, actor=actor)
    await session.commit()


def _build_context(build: ForgeBuild, milestones: list[ForgeMilestone] | None = None) -> str:
    parts = [f"Build: {build.title}", f"Requirements from the owner:\n{build.requirements}"]
    if build.spec:
        parts.append(f"Specification (docs/SPEC.md), excerpt:\n{build.spec[:3000]}")
    if build.architecture:
        parts.append(f"Architecture (docs/ARCHITECTURE.md), excerpt:\n{build.architecture[:3000]}")
    if milestones:
        parts.append("Milestones:\n" + "\n".join(f"{m.position}. {m.title} [{m.status}]" for m in milestones))
    if build.test_command:
        parts.append(f"Test command (Forge runs it): {build.test_command}")
    return "\n\n".join(parts)


async def _cancelled(session: AsyncSession, build: ForgeBuild) -> bool:
    """The owner may cancel while a stage runs; never overwrite that with a later status."""
    await session.refresh(build, ["status"])
    return build.status == "cancelled"


async def _turn(
    deps: Deps,
    session: AsyncSession,
    build: ForgeBuild,
    role_name: str,
    task: str,
    *,
    milestone: int | None = None,
    writes: bool = True,
) -> logic.StepOutput:
    """One role agent working on one task. Tool calls go through the permission gateway; before the owner
    approved the plan nothing reversible is auto-allowed, so planning stages are read-only."""
    spec: AgentSpec = ROLES[role_name]
    if await _cancelled(session, build):
        raise TurnFailed("cancelled")
    project = await _project(session, build)
    milestones = await milestones_of(session, build.id)
    context = (
        ws.project_summary(deps.settings.effective_workspace_root, project)
        + "\n\n"
        + _build_context(build, milestones)
    )
    allowed = list(spec.tools) if writes else [t for t in spec.tools if t in READ_TOOLS]
    plan_approved = build.approved_hash is not None
    calls: list[dict[str, Any]] = []

    ctx = ToolContext(
        session=session,
        user_id=build.user_id,
        timezone="Asia/Kolkata",
        embedder=deps.embedder,
        actor=spec.name,
        project_id=build.project_id,
        run_id=None,
        workspace=runner_config(deps.settings),
    )

    async def runner(call_id: str, name: str, raw_args: str) -> tuple[bool, dict[str, Any]]:
        try:
            args = parse_args(raw_args)
        except (json.JSONDecodeError, ValueError) as exc:
            return False, {"error": f"Invalid arguments: {exc}"}
        decision = (
            gateway.Decision("deny", 0, f"'{name}' is not available in this stage.")
            if name not in allowed
            else gateway.authorize(spec, name, args, auto_reversible=plan_approved)
        )
        record: dict[str, Any] = {
            "tool": name,
            "arguments": {
                k: (v if k != "content" else f"<{len(str(v))} characters>") for k, v in args.items()
            },
            "level": decision.level,
            "decision": decision.outcome,
        }
        if decision.outcome == "allow":
            ok, result = await run_tool(ctx, name, raw_args, cleared_level=decision.level)
        else:
            # Forge never parks a role agent on an approval: the plan approval is the only grant.
            reason = (
                decision.reason
                if decision.outcome == "deny"
                else "Changes are only allowed after the owner approves the plan."
            )
            ok, result = False, {"error": reason}
            audit.record(
                session,
                "gateway.denied",
                build.user_id,
                forge_build=str(build.id),
                agent=spec.name,
                tool=name,
            )
        record["ok"] = ok and "error" not in result
        if not record["ok"]:
            record["error"] = str(result.get("error", ""))[:300]
        calls.append(record)
        await session.commit()
        return ok, result

    error: str | None = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        text, model_ref, error = await complete(
            deps,
            build.model_chain,
            [
                {"role": "system", "content": f"{spec.prompt()}\n\n{context}"},
                {"role": "user", "content": task},
            ],
            tool_ctx=ctx,
            tools=tool_schemas(allowed, in_project=True),
            runner=runner,
        )
        if text is not None:
            out = logic.parse_output(text)
            await _event(
                session,
                build,
                "turn",
                f"{spec.title.removeprefix('Forge ')}: {out.summary or 'finished'}",
                role=role_name,
                milestone=milestone,
                detail={
                    "summary": out.summary,
                    "result": out.result[:6000],
                    "tool_calls": calls,
                    "model": model_ref,
                    "attempts": attempt,
                },
            )
            return out
        log.warning("forge_turn_failed", build=str(build.id), role=role_name, attempt=attempt, error=error)
        if attempt < MAX_ATTEMPTS:
            await asyncio.sleep(backoff_delay(attempt, deps.retry_base_seconds))
    raise TurnFailed(f"The {spec.title} could not finish: {error or 'the model failed'}")


async def _command(
    session: AsyncSession, deps: Deps, build: ForgeBuild, command: str
) -> tuple[Any, logic.TestOutcome]:
    project = await _project(session, build)
    config = runner_config(deps.settings)
    row, plan = await commands.create(session, project, command, config, actor="forge")
    await session.commit()
    if plan is not None:
        row = await commands.execute(session, project, row, plan, config)
    else:
        await session.commit()
    return row, logic.read_test_output(row.status, row.exit_code, row.output or "")


async def _git(session: AsyncSession, deps: Deps, build: ForgeBuild, command: str) -> str | None:
    """Run a local git command; None when git is unavailable (then checkpoints are recorded without
    commits, and the report says so)."""
    if build.git_available is False:
        return None
    row, _ = await _command(session, deps, build, command)
    if row.status != "succeeded":
        text = (row.output or "").lower()
        if command.startswith("git init") or "could not start" in text or "not found" in text:
            build.git_available = False
            await session.commit()
        return None
    if build.git_available is None:
        build.git_available = True
        await session.commit()
    return str(row.output or "")


async def _checkpoint_commit(
    session: AsyncSession, deps: Deps, build: ForgeBuild, message: str
) -> str | None:
    if await _git(session, deps, build, "git add -A") is None:
        return None
    clean = _SAFE_MESSAGE.sub("", message)[:120] or "Forge checkpoint"
    out = await _git(session, deps, build, f'git commit -q --allow-empty -m "{clean}"')
    if out is None:
        return None
    log_out = await _git(session, deps, build, "git log -1 --pretty=oneline")
    found = re.search(r"\b[0-9a-f]{40}\b", log_out or "")
    return found.group(0) if found else None


# ---------------------------------------------------------------------------------------------- stages


def _stage_header(build: ForgeBuild, extra: str = "") -> str:
    return f"Forge stage: {build.stage}{extra}."


async def _stage_specification(deps: Deps, session: AsyncSession, build: ForgeBuild) -> bool:
    feedback = (
        f"\nThe owner asked for these changes to the previous plan:\n{build.plan_feedback}\n"
        if build.plan_feedback
        else ""
    )
    out = await _turn(
        deps,
        session,
        build,
        "architect",
        _stage_header(build) + f"\nRequirements:\n{build.requirements}\n{feedback}\n"
        "Write the specification in Markdown with these sections: Purpose, Users, Functional requirements, "
        "Non-functional requirements, Out of scope, Acceptance criteria. Do not write files in this stage; "
        "return the specification as the result.",
        writes=False,
    )
    build.spec = out.result.strip() or out.summary
    await _write(
        session, deps, await _project(session, build), "docs/SPEC.md", build.spec + "\n", "forge-architect"
    )
    build.stage = "architecture"
    await session.commit()
    return True


async def _stage_architecture(deps: Deps, session: AsyncSession, build: ForgeBuild) -> bool:
    out = await _turn(
        deps,
        session,
        build,
        "architect",
        _stage_header(build)
        + "\nDesign the architecture for the specification: components and their responsibilities, the "
        "file and folder layout, data model, key decisions and how it will be tested. Prefer the simplest "
        "design. Do not write files in this stage; return the architecture in Markdown as the result.",
        writes=False,
    )
    build.architecture = out.result.strip() or out.summary
    await _write(
        session,
        deps,
        await _project(session, build),
        "docs/ARCHITECTURE.md",
        build.architecture + "\n",
        "forge-architect",
    )
    build.stage = "milestones"
    await session.commit()
    return True


MILESTONE_FORMAT = (
    'Reply with ONLY this JSON: {"milestones": [{"title": "...", "goal": "...", "roles": ["backend", "qa"], '
    '"acceptance": ["testable criterion", "..."]}], "test_command": "pytest -q"}\n'
    f"Use 1 to {logic.MAX_MILESTONES} small milestones, each independently testable. Roles come from: "
    + ", ".join(r for r in ROLES if r not in ("architect", "security", "reviewer"))
    + ". The QA role is always added to write tests. The test command must start with pytest, "
    "python -m pytest, "
    "npm test or node --test."
)


async def _stage_milestones(deps: Deps, session: AsyncSession, build: ForgeBuild) -> bool:
    config = runner_config(deps.settings)

    def validate(command: str) -> None:
        commands.parse(command, config)

    plan: logic.Plan | None = None
    error: str | None = None
    for _ in range(2):
        task = _stage_header(build) + "\nSplit the work into milestones.\n" + MILESTONE_FORMAT
        if error:
            task += f"\nYour previous reply was not usable ({error}). Fix it."
        out = await _turn(deps, session, build, "architect", task, writes=False)
        plan, error = logic.parse_plan(out.result, validate)
        if plan is not None:
            break
    source = "model"
    if plan is None:
        plan, source = logic.fallback_plan(build.requirements), "fallback"
        await _event(
            session,
            build,
            "note",
            f"The Architect's plan was unusable ({error}); a one-milestone plan is proposed instead.",
        )
    await session.execute(delete(ForgeMilestone).where(ForgeMilestone.build_id == build.id))
    for i, m in enumerate(plan.milestones, start=1):
        session.add(
            ForgeMilestone(
                build_id=build.id,
                position=i,
                title=m.title,
                goal=m.goal,
                roles=m.roles,
                acceptance=m.acceptance,
            )
        )
    if await _cancelled(session, build):
        return False
    build.test_command = plan.test_command
    build.plan_source = source
    build.stage = "plan_review"
    build.status = "awaiting_approval"
    _notify(
        session,
        build,
        "warning",
        "Forge plan ready for your approval",
        f"{build.title}: {len(plan.milestones)} milestones; tests run with `{plan.test_command}`.",
    )
    await session.commit()
    await _event(
        session,
        build,
        "approval",
        f"Plan ready: {len(plan.milestones)} milestones. Waiting for your approval.",
        detail={"plan_source": source, "test_command": plan.test_command},
    )
    return False


async def _stage_structure(deps: Deps, session: AsyncSession, build: ForgeBuild) -> bool:
    await _turn(
        deps,
        session,
        build,
        "devops",
        _stage_header(build)
        + "\nCreate the project skeleton for this plan: folders, a dependency list (requirements.txt or "
        "package.json), a .gitignore and an empty tests/ package if the tests need one. Do not implement "
        "features and do not write tests yet.",
    )
    project = await _project(session, build)
    if not (ws.base_dir(deps.settings.effective_workspace_root, project) / ".git").exists():
        await _git(session, deps, build, "git init -q")
    commit = await _checkpoint_commit(session, deps, build, "Forge: project structure")
    await _event(
        session,
        build,
        "checkpoint",
        "Project structure created"
        + (f" (commit {commit[:8]})" if commit else " (no git available: not committed)"),
        detail={"commit": commit},
    )
    build.stage, build.current_milestone = "implement", 1
    await session.commit()
    return True


async def _current(session: AsyncSession, build: ForgeBuild) -> ForgeMilestone:
    m = await session.scalar(
        select(ForgeMilestone).where(
            ForgeMilestone.build_id == build.id, ForgeMilestone.position == build.current_milestone
        )
    )
    if m is None:
        raise TurnFailed(f"Milestone {build.current_milestone} is missing.")
    return m


def _milestone_brief(m: ForgeMilestone, total: int) -> str:
    criteria = "\n".join(f"- {a}" for a in m.acceptance)
    return f"Milestone {m.position} of {total}: {m.title}\nGoal: {m.goal}\nAcceptance criteria:\n{criteria}"


async def _stage_work(deps: Deps, session: AsyncSession, build: ForgeBuild, *, fixing: bool) -> bool:
    m = await _current(session, build)
    total = len(await milestones_of(session, build.id))
    if m.status == "pending":
        # Database time, so "files changed since the milestone started" compares like with like.
        m.status, m.started_at = "in_progress", await session.scalar(select(func.now()))
        await session.commit()
    reasons: list[str] = []
    output_tail = ""
    if fixing and m.history:
        reasons = list(m.history[-1].get("reasons") or [])
        output_tail = str(m.history[-1].get("output_tail") or "")
    for role_name in m.roles:
        if role_name in m.done_roles:
            continue
        spec = ROLES[role_name]
        if fixing:
            part = (
                "The milestone is not done yet. Fix these problems (change only what is needed):\n"
                + "\n".join(f"- {r}" for r in reasons)
                + (f"\n\nEnd of the test output:\n{output_tail}" if output_tail else "")
            )
        elif role_name == "qa":
            part = "Write automated tests that check every acceptance criterion of this milestone."
        else:
            part = f"Implement your part of this milestone as the {spec.title.removeprefix('Forge ')}."
        await _turn(
            deps,
            session,
            build,
            role_name,
            _stage_header(build, f" (round {m.round})") + "\n" + _milestone_brief(m, total) + "\n\n" + part,
            milestone=m.position,
        )
        m.done_roles = [*m.done_roles, role_name]
        await session.commit()
    m.done_roles = []
    build.stage = "test"
    await session.commit()
    return True


async def _stage_test(deps: Deps, session: AsyncSession, build: ForgeBuild) -> bool:
    m = await _current(session, build)
    row, outcome = await _command(session, deps, build, build.test_command or "")
    entry = {
        "round": m.round,
        "command": row.command,
        "command_id": str(row.id),
        "status": row.status,
        "exit_code": row.exit_code,
        "outcome": outcome.describe(),
        "tests_ok": outcome.ok,
        "output_tail": (row.output or "")[-3000:],
    }
    m.history = [*m.history, entry]
    build.stage = "review"
    await session.commit()
    await _event(
        session,
        build,
        "test",
        f"Tests {'passed' if outcome.ok else 'did not pass'}: {outcome.describe()}",
        milestone=m.position,
        detail={k: v for k, v in entry.items() if k != "output_tail"},
        command_id=row.id,
    )
    return True


async def _milestone_files(session: AsyncSession, build: ForgeBuild, m: ForgeMilestone) -> list[FileVersion]:
    rows = await session.execute(
        select(FileVersion)
        .where(
            FileVersion.project_id == build.project_id,
            FileVersion.created_at >= (m.started_at or build.created_at),
        )
        .order_by(FileVersion.created_at)
    )
    latest: dict[str, FileVersion] = {}
    for v in rows.scalars():
        if v.path.startswith("forge/") or v.path == "HANDOFF.md":
            continue
        latest[v.path] = v
    return list(latest.values())


async def _stage_review(deps: Deps, session: AsyncSession, build: ForgeBuild) -> bool:
    m = await _current(session, build)
    total = len(await milestones_of(session, build.id))
    last = m.history[-1] if m.history else {}
    files = await _milestone_files(session, build, m)
    shown, budget = [], 16000
    for v in files:
        if v.deleted:
            shown.append(f"--- {v.path} (deleted)")
            continue
        body = v.content[: min(4000, budget)]
        budget -= len(body)
        shown.append(f"--- {v.path}\n{body}")
        if budget <= 0:
            shown.append("(more files not shown; read them with read_file)")
            break
    task = (
        _stage_header(build, f" (round {m.round})")
        + "\n"
        + _milestone_brief(m, total)
        + f"\n\nReal test run by Forge: `{last.get('command')}` → {last.get('status')}"
        + f" ({last.get('outcome')})"
        + f"\nEnd of the test output:\n{last.get('output_tail', '')}"
        + "\n\nFiles changed in this milestone:\n"
        + ("\n".join(shown) or "(none)")
        + '\n\nReply with ONLY this JSON: {"approved": true or false, "criteria": [{"criterion": "<exact '
        'text>", "met": true or false, "evidence": "file or test that shows it"}], "issues": ["problem to '
        'fix"], "notes": "short"}. Approve only if the tests passed and every criterion is met.'
    )
    out = await _turn(deps, session, build, "reviewer", task, milestone=m.position, writes=False)
    review = logic.parse_review(out.result)
    passes, reasons = logic.milestone_passes(
        bool(last.get("tests_ok")), str(last.get("outcome") or "no test run"), review, list(m.acceptance)
    )
    history = list(m.history)
    if history:
        history[-1] = {**history[-1], "review": review.model_dump() if review else None, "reasons": reasons}
    m.history = history
    await session.commit()
    await _event(
        session,
        build,
        "review",
        "Code Reviewer: "
        + ("approved" if review and review.approved else "changes needed")
        + ("" if passes else f" — {len(reasons)} problem(s) to fix"),
        role="reviewer",
        milestone=m.position,
        detail={"review": review.model_dump() if review else None, "reasons": reasons, "passes": passes},
    )
    if passes:
        build.stage = "docs"
    elif m.round < logic.MAX_FIX_ROUNDS:
        m.round += 1
        build.stage = "fix"
    elif await _cancelled(session, build):
        return False
    else:
        m.status, m.finished_at = "failed", datetime.now(UTC)
        m.report = await _report(session, build, m, "failed")
        project = await _project(session, build)
        await _write(
            session,
            deps,
            project,
            f"forge/checkpoints/M{m.position:02d}.md",
            logic.checkpoint_markdown(m.report),
            "forge",
        )
        build.status = "needs_attention"
        build.error = f"Milestone {m.position} ({m.title}) failed after {logic.MAX_FIX_ROUNDS} fix rounds."
        _notify(session, build, "error", "Forge build needs your attention", build.error)
        await session.commit()
        await _event(session, build, "error", build.error, milestone=m.position, detail={"reasons": reasons})
        return False
    await session.commit()
    return True


async def _stage_docs(deps: Deps, session: AsyncSession, build: ForgeBuild) -> bool:
    m = await _current(session, build)
    await _turn(
        deps,
        session,
        build,
        "architect",
        _stage_header(build)
        + f"\nMilestone {m.position} ({m.title}) passed its tests and review. Update README.md so it "
        f"describes what the project does now, how to install it, run it and test it "
        f"(`{build.test_command}`). Describe "
        "only what exists in the files.",
        milestone=m.position,
    )
    build.stage = "checkpoint"
    await session.commit()
    return True


async def _report(session: AsyncSession, build: ForgeBuild, m: ForgeMilestone, status: str) -> dict[str, Any]:
    files = await _milestone_files(session, build, m)
    tests = [
        {"round": h["round"], "command": h["command"], "status": h["status"], "outcome": h["outcome"]}
        for h in m.history
    ]
    found: list[str] = []
    for h in m.history[:-1] if status == "done" else m.history:
        found.extend(f"Round {h['round']}: {r}" for r in (h.get("reasons") or []))
    last = m.history[-1] if m.history else {}
    review = last.get("review") or {}
    remaining = [] if status == "done" else list(last.get("reasons") or [])
    if status == "done" and review.get("notes"):
        remaining.append(f"Reviewer note: {review['notes']}")
    criteria = review.get("criteria") or [
        {"criterion": a, "met": False, "evidence": ""} for a in m.acceptance
    ]
    return {
        "position": m.position,
        "title": m.title,
        "status": "Complete" if status == "done" else "Failed — not complete",
        "plan": f"{m.goal}\n\nRoles: {', '.join(m.roles)}. "
        f"Fix rounds used: {m.round} of {logic.MAX_FIX_ROUNDS}.",
        "files": [{"path": v.path, "operation": v.operation, "actor": v.actor} for v in files],
        "tests": tests,
        "final_result": f"`{last.get('command')}` → {last.get('status')} ({last.get('outcome')})"
        if last
        else "No test run.",
        "errors_found": found,
        "errors_resolved": found if status == "done" else [],
        "remaining": remaining,
        "acceptance": criteria,
    }


async def _handoff(session: AsyncSession, deps: Deps, build: ForgeBuild) -> None:
    ms = await milestones_of(session, build.id)
    text = logic.handoff_markdown(
        build.title,
        build.requirements,
        build.test_command,
        [
            {
                "position": m.position,
                "title": m.title,
                "status": m.status,
                "remaining": (m.report or {}).get("remaining") or [],
            }
            for m in ms
        ],
        build.status,
    )
    await _write(session, deps, await _project(session, build), "HANDOFF.md", text, "forge")


async def _stage_checkpoint(deps: Deps, session: AsyncSession, build: ForgeBuild) -> bool:
    m = await _current(session, build)
    m.report = await _report(session, build, m, "done")
    project = await _project(session, build)
    await _write(
        session,
        deps,
        project,
        f"forge/checkpoints/M{m.position:02d}.md",
        logic.checkpoint_markdown(m.report),
        "forge",
    )
    m.status, m.finished_at = "done", datetime.now(UTC)
    await session.commit()
    await _handoff(session, deps, build)
    m.commit = await _checkpoint_commit(session, deps, build, f"Forge checkpoint M{m.position}: {m.title}")
    total = len(await milestones_of(session, build.id))
    build.stage = "implement" if m.position < total else "security"
    if m.position < total:
        build.current_milestone = m.position + 1
    await session.commit()
    await _event(
        session,
        build,
        "checkpoint",
        f"Milestone {m.position} complete: {m.title}" + (f" (commit {m.commit[:8]})" if m.commit else ""),
        milestone=m.position,
        detail={"commit": m.commit, "report": f"forge/checkpoints/M{m.position:02d}.md"},
    )
    return True


async def _stage_security(deps: Deps, session: AsyncSession, build: ForgeBuild) -> bool:
    out = await _turn(
        deps,
        session,
        build,
        "security",
        _stage_header(build)
        + '\nReview the whole project for security problems. Reply with ONLY this JSON: {"findings": '
        '[{"severity": "high|medium|low", "file": "path", "issue": "what and why"}], "summary": "short"}. '
        "An empty list is fine when you find nothing.",
        writes=False,
    )
    obj = logic.json_object(out.result) or logic.json_object(out.summary) or {}
    findings = [f for f in obj.get("findings", []) if isinstance(f, dict)][:30]
    build.security = {"findings": findings, "summary": str(obj.get("summary") or out.summary)[:1000]}
    ms = await milestones_of(session, build.id)
    lines = [
        f"# Forge report: {build.title}",
        "",
        "| # | Milestone | Status | Commit |",
        "|---|---|---|---|",
        *[f"| {m.position} | {m.title} | {m.status} | {(m.commit or '—')[:8]} |" for m in ms],
        "",
        "## Security review (Security Engineer, a model review: verify before relying on it)",
        "",
        build.security["summary"] or "",
        "",
        *(
            [f"- **{f.get('severity', '?')}** `{f.get('file', '')}`: {f.get('issue', '')}" for f in findings]
            or ["No findings reported."]
        ),
        "",
    ]
    await _write(session, deps, await _project(session, build), "forge/REPORT.md", "\n".join(lines), "forge")
    if await _cancelled(session, build):
        return False
    build.status, build.stage, build.finished_at = "completed", "done", datetime.now(UTC)
    high = sum(1 for f in findings if str(f.get("severity", "")).lower() == "high")
    build.summary = (
        f"{len(ms)} milestone(s) built and tested; security review: {len(findings)} finding(s)"
        + (f", {high} high" if high else "")
        + "."
    )
    await _handoff(session, deps, build)
    await _checkpoint_commit(session, deps, build, "Forge: final report")
    _notify(session, build, "info", "Forge build finished", f"{build.title}: {build.summary}")
    await session.commit()
    await _event(session, build, "stage", "Build complete: " + build.summary, detail=build.security)
    return False


STAGE_HANDLERS: dict[str, Callable[[Deps, AsyncSession, ForgeBuild], Any]] = {
    "specification": _stage_specification,
    "architecture": _stage_architecture,
    "milestones": _stage_milestones,
    "structure": _stage_structure,
    "implement": lambda d, s, b: _stage_work(d, s, b, fixing=False),
    "fix": lambda d, s, b: _stage_work(d, s, b, fixing=True),
    "test": _stage_test,
    "review": _stage_review,
    "docs": _stage_docs,
    "checkpoint": _stage_checkpoint,
    "security": _stage_security,
}


# ---------------------------------------------------------------------------------------------- driver


async def _advance(deps: Deps, build_id: uuid.UUID) -> bool:
    async with deps.db.sessionmaker() as session:
        build = await session.get(ForgeBuild, build_id)
        if build is None or build.status not in ACTIVE_STATUSES:
            return False
        handler = STAGE_HANDLERS.get(build.stage)
        if handler is None:
            return False
        stage = build.stage
        try:
            return bool(await handler(deps, session, build))
        except TurnFailed as exc:
            await session.rollback()
            build = await session.get(ForgeBuild, build_id)
            if build is None or build.status == "cancelled":
                return False
            build.status, build.error = "needs_attention", str(exc)[:1000]
            _notify(session, build, "error", "Forge build needs your attention", build.error)
            await session.commit()
            await _event(session, build, "error", build.error, detail={"stage": stage})
            return False


async def drive(deps: Deps, build_id: uuid.UUID) -> None:
    lock = deps.locks.setdefault(build_id, asyncio.Lock())
    if lock.locked():
        return
    async with lock:
        ttl = deps.settings.agent_lease_seconds
        if not await durable.claim(deps.db, build_id, ttl, model=ForgeBuild):
            return
        beat = asyncio.create_task(durable.heartbeat(deps.db, build_id, ttl, model=ForgeBuild))
        transient = False
        try:
            while await _advance(deps, build_id):
                pass
        except Exception as exc:
            if durable.is_transient(exc):
                transient = True  # keep the lease; the sweeper resumes once it lapses
                log.warning("forge_transient_failure", build=str(build_id), error_type=type(exc).__name__)
            else:
                log.error("forge_build_crashed", build=str(build_id), error=repr(exc))
                async with deps.db.sessionmaker() as session:
                    build = await session.get(ForgeBuild, build_id)
                    if build is not None and build.status in ACTIVE_STATUSES:
                        build.status = "needs_attention"
                        build.error = (
                            f"Forge stopped on an internal error ({type(exc).__name__}). Retry to continue."
                        )
                        await session.commit()
        finally:
            beat.cancel()
            if not transient:
                await durable.release(deps.db, build_id, model=ForgeBuild)


async def recover(app_state: Any, deps: Deps) -> int:
    """Resume active builds whose worker went away (lease lapsed). Returns how many were resumed."""
    now = datetime.now(UTC)
    async with deps.db.sessionmaker() as session:
        rows = list(
            (
                await session.execute(
                    select(ForgeBuild).where(
                        ForgeBuild.status.in_(ACTIVE_STATUSES),
                        or_(ForgeBuild.lease_expires_at.is_(None), ForgeBuild.lease_expires_at < now),
                    )
                )
            ).scalars()
        )
        resumed = 0
        for build in rows:
            lock = deps.locks.get(build.id)
            if lock is not None and lock.locked():
                continue
            if build.lease_owner is not None:  # it was being driven and its worker died
                build.resumed_count += 1
                if build.resumed_count > MAX_RESUMES:
                    build.status = "needs_attention"
                    build.error = f"Stopped after {MAX_RESUMES} restarts in a row. Retry to continue."
                    build.lease_owner = build.lease_expires_at = None
                    await session.commit()
                    continue
                build.lease_owner = build.lease_expires_at = None
                await session.commit()
                await _event(
                    session, build, "note", f"Resumed at stage '{build.stage}' after an interruption."
                )
            build_id = build.id
            spawn(app_state, lambda bid=build_id: drive(deps, bid))  # type: ignore[misc]
            resumed += 1
        return resumed


async def sweeper(app_state: Any, make_deps: Callable[[], Deps]) -> None:
    while True:
        deps = make_deps()
        try:
            await recover(app_state, deps)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("forge_sweep_failed", error_type=type(exc).__name__)
        await asyncio.sleep(deps.settings.agent_sweep_seconds)

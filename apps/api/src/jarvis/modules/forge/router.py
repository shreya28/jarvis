"""JARVIS Forge API: start a build, approve or revise its plan, follow its timeline, retry or cancel."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Request, status
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from jarvis.core.deps import CurrentUser, SessionDep, SettingsDep, get_rate_limiter
from jarvis.core.errors import Conflict, NotFound, RateLimited
from jarvis.modules.agents.orchestrator import deps_from_state, spawn
from jarvis.modules.agents.router import _chain as model_chain
from jarvis.modules.audit import service as audit
from jarvis.modules.forge import engine, logic
from jarvis.modules.forge.models import ACTIVE_STATUSES, ForgeBuild, ForgeEvent, ForgeMilestone
from jarvis.modules.forge.roles import ROLES
from jarvis.modules.llm.tools import TOOLS
from jarvis.modules.settings.models import UserSettings
from jarvis.modules.settings.router import SettingsData
from jarvis.modules.workspace import service as ws

router = APIRouter(prefix="/forge", tags=["forge"])

MAX_ACTIVE_BUILDS = 2
MAX_REVISIONS = 5
BUILD_RATE = (6, 60)  # builds per minute


class BuildCreate(BaseModel):
    requirements: str = Field(min_length=10, max_length=8000)
    title: str | None = Field(default=None, max_length=120)
    project_id: uuid.UUID | None = None
    model_ref: str | None = Field(default=None, max_length=160)


class Approve(BaseModel):
    plan_hash: str = Field(min_length=64, max_length=64)


class Revise(BaseModel):
    feedback: str = Field(min_length=3, max_length=4000)


class RoleOut(BaseModel):
    name: str
    title: str
    description: str
    tools: list[dict[str, Any]]
    writes: bool


class MilestoneOut(BaseModel):
    position: int
    title: str
    goal: str
    roles: list[str]
    acceptance: list[str]
    status: str
    round: int
    history: list[dict[str, Any]]
    report: dict[str, Any] | None
    commit: str | None
    started_at: datetime | None
    finished_at: datetime | None


class EventOut(BaseModel):
    id: uuid.UUID
    kind: str
    stage: str
    role: str | None
    milestone: int | None
    title: str
    detail: dict[str, Any]
    command_id: uuid.UUID | None
    created_at: datetime


class BuildOut(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    title: str
    requirements: str
    status: str
    stage: str
    test_command: str | None
    plan_source: str | None
    current_milestone: int
    milestones_total: int
    milestones_done: int
    error: str | None
    summary: str | None
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None
    resumed_count: int


class BuildDetail(BuildOut):
    spec: str | None
    architecture: str | None
    plan_feedback: str | None
    revisions: int
    approved_at: datetime | None
    plan_hash: str | None  # present while the plan waits for approval: echo it back to approve
    git_available: bool | None
    security: dict[str, Any] | None
    milestones: list[MilestoneOut]
    events: list[EventOut]


def _out(build: ForgeBuild, milestones: list[ForgeMilestone]) -> dict[str, Any]:
    return {
        "id": build.id,
        "project_id": build.project_id,
        "title": build.title,
        "requirements": build.requirements,
        "status": build.status,
        "stage": build.stage,
        "test_command": build.test_command,
        "plan_source": build.plan_source,
        "current_milestone": build.current_milestone,
        "milestones_total": len(milestones),
        "milestones_done": sum(1 for m in milestones if m.status == "done"),
        "error": build.error,
        "summary": build.summary,
        "created_at": build.created_at,
        "updated_at": build.updated_at,
        "finished_at": build.finished_at,
        "resumed_count": build.resumed_count,
    }


async def _owned(session: SessionDep, user_id: uuid.UUID, build_id: uuid.UUID) -> ForgeBuild:
    build = await session.get(ForgeBuild, build_id)
    if build is None or build.user_id != user_id:
        raise NotFound("No such Forge build.")
    return build


async def _detail(session: SessionDep, build: ForgeBuild) -> dict[str, Any]:
    milestones = await engine.milestones_of(session, build.id)
    rows = await session.execute(
        select(ForgeEvent)
        .where(ForgeEvent.build_id == build.id)
        .order_by(ForgeEvent.created_at.desc())
        .limit(300)
    )
    events = list(reversed(list(rows.scalars())))
    return {
        **_out(build, milestones),
        "spec": build.spec,
        "architecture": build.architecture,
        "plan_feedback": build.plan_feedback,
        "revisions": build.revisions,
        "approved_at": build.approved_at,
        "plan_hash": await engine.current_plan_hash(session, build)
        if build.status == "awaiting_approval"
        else None,
        "git_available": build.git_available,
        "security": build.security,
        "milestones": [MilestoneOut.model_validate(m, from_attributes=True) for m in milestones],
        "events": [EventOut.model_validate(e, from_attributes=True) for e in events],
    }


def _start(request: Request, build_id: uuid.UUID) -> None:
    deps = deps_from_state(request.app.state)
    spawn(request.app.state, lambda: engine.drive(deps, build_id))


# -------------------------------------------------------------------------------------------- routes


@router.get("/roles", response_model=list[RoleOut])
async def list_roles(user: CurrentUser) -> list[RoleOut]:
    return [
        RoleOut(
            name=name,
            title=spec.title.removeprefix("Forge "),
            description=spec.description,
            tools=[{"name": t, "level": TOOLS[t].level} for t in spec.tools],
            writes=spec.max_level >= 2,
        )
        for name, spec in ROLES.items()
    ]


@router.post("/builds", response_model=BuildOut, status_code=status.HTTP_202_ACCEPTED)
async def create_build(
    body: BuildCreate, request: Request, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> dict[str, Any]:
    limiter = get_rate_limiter(request)
    if await limiter.hit(f"forge:{user.id}", BUILD_RATE[1]) > BUILD_RATE[0]:
        raise RateLimited("Too many builds started. Wait a minute and try again.")
    active = await session.scalar(
        select(func.count())
        .select_from(ForgeBuild)
        .where(ForgeBuild.user_id == user.id, ForgeBuild.status.in_(ACTIVE_STATUSES))
    )
    if (active or 0) >= MAX_ACTIVE_BUILDS:
        raise RateLimited(f"{MAX_ACTIVE_BUILDS} Forge builds are already working. Wait for one to finish.")
    requirements = body.requirements.strip()
    title = (body.title or "").strip() or requirements.splitlines()[0][:80].strip(" .#")
    root = settings.effective_workspace_root
    if body.project_id is not None:
        project = await ws.get_project(session, user.id, body.project_id)
        busy = await session.scalar(
            select(func.count())
            .select_from(ForgeBuild)
            .where(
                ForgeBuild.project_id == project.id,
                ForgeBuild.status.in_((*ACTIVE_STATUSES, "awaiting_approval", "needs_attention")),
            )
        )
        if busy:
            raise Conflict("This project already has a Forge build in progress.")
    else:
        project = await ws.create_project(session, root, user.id, title, "Built with JARVIS Forge.", "blank")
    row = await session.get(UserSettings, user.id)
    prefs = SettingsData.model_validate(row.data if row else {})
    build = ForgeBuild(
        user_id=user.id,
        project_id=project.id,
        title=title,
        requirements=requirements,
        status="planning",
        stage="specification",
        model_chain=await model_chain(settings, prefs, body.model_ref),
    )
    session.add(build)
    await session.flush()
    audit.record(session, "forge.started", user.id, build_id=str(build.id), project_id=str(project.id))
    await session.commit()
    await session.refresh(build)
    _start(request, build.id)
    return _out(build, [])


@router.get("/builds", response_model=list[BuildOut])
async def list_builds(user: CurrentUser, session: SessionDep) -> list[dict[str, Any]]:
    rows = await session.execute(
        select(ForgeBuild)
        .where(ForgeBuild.user_id == user.id)
        .order_by(ForgeBuild.created_at.desc())
        .limit(50)
    )
    builds = list(rows.scalars())
    out = []
    for b in builds:
        out.append(_out(b, await engine.milestones_of(session, b.id)))
    return out


@router.get("/builds/{build_id}", response_model=BuildDetail)
async def get_build(build_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await _detail(session, await _owned(session, user.id, build_id))


@router.post("/builds/{build_id}/approve", response_model=BuildDetail)
async def approve_plan(
    build_id: uuid.UUID, body: Approve, request: Request, user: CurrentUser, session: SessionDep
) -> dict[str, Any]:
    build = await _owned(session, user.id, build_id)
    if build.status != "awaiting_approval":
        raise Conflict("This build is not waiting for a plan approval.")
    current = await engine.current_plan_hash(session, build)
    if body.plan_hash != current:
        raise Conflict("The plan changed since you saw it. Review it again before approving.")
    build.approved_hash, build.approved_at = current, datetime.now(UTC)
    build.status, build.stage = "building", "structure"
    audit.record(
        session,
        "forge.plan_approved",
        user.id,
        build_id=str(build.id),
        plan_hash=current,
        test_command=build.test_command,
    )
    await session.commit()
    session.add(
        ForgeEvent(
            build_id=build.id,
            kind="approval",
            stage="plan_review",
            title="You approved the plan. Forge may edit files in this project and run "
            f"`{build.test_command}`.",
            detail={"plan_hash": current},
        )
    )
    await session.commit()
    _start(request, build.id)
    return await _detail(session, build)


@router.post("/builds/{build_id}/revise", response_model=BuildDetail)
async def revise_plan(
    build_id: uuid.UUID, body: Revise, request: Request, user: CurrentUser, session: SessionDep
) -> dict[str, Any]:
    build = await _owned(session, user.id, build_id)
    if build.status != "awaiting_approval":
        raise Conflict("This build is not waiting for a plan approval.")
    if build.revisions >= MAX_REVISIONS:
        raise Conflict(
            f"The plan was revised {MAX_REVISIONS} times. Start a new build with clearer requirements."
        )
    build.plan_feedback = body.feedback.strip()
    build.revisions += 1
    build.status, build.stage = "planning", "specification"
    audit.record(session, "forge.plan_revised", user.id, build_id=str(build.id))
    session.add(
        ForgeEvent(
            build_id=build.id,
            kind="approval",
            stage="plan_review",
            title="You asked for a revised plan.",
            detail={"feedback": build.plan_feedback},
        )
    )
    await session.commit()
    _start(request, build.id)
    return await _detail(session, build)


@router.post("/builds/{build_id}/retry", response_model=BuildDetail)
async def retry_build(
    build_id: uuid.UUID, request: Request, user: CurrentUser, session: SessionDep
) -> dict[str, Any]:
    build = await _owned(session, user.id, build_id)
    if build.status != "needs_attention":
        raise Conflict("Only a build that needs attention can be retried.")
    if build.stage in engine.PLANNING_STAGES:
        build.status = "planning"
    else:
        build.status = "building"
        failed = await session.scalar(
            select(ForgeMilestone).where(
                ForgeMilestone.build_id == build.id,
                ForgeMilestone.position == build.current_milestone,
                ForgeMilestone.status == "failed",
            )
        )
        if failed is not None:  # a new cycle of fix rounds for the failed milestone
            failed.status, failed.finished_at, failed.round, failed.done_roles = "in_progress", None, 1, []
            build.stage = "fix"
    build.error = None
    build.resumed_count = 0
    audit.record(session, "forge.retried", user.id, build_id=str(build.id), stage=build.stage)
    await session.commit()
    _start(request, build.id)
    return await _detail(session, build)


@router.post("/builds/{build_id}/cancel", response_model=BuildDetail)
async def cancel_build(build_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    build = await _owned(session, user.id, build_id)
    if build.status in ("completed", "failed", "cancelled"):
        raise Conflict("This build has already finished.")
    build.status, build.finished_at = "cancelled", datetime.now(UTC)
    audit.record(session, "forge.cancelled", user.id, build_id=str(build.id))
    session.add(
        ForgeEvent(
            build_id=build.id,
            kind="stage",
            stage=build.stage,
            title="You cancelled the build. Files already written stay in the project.",
        )
    )
    await session.commit()
    return await _detail(session, build)


@router.get("/builds/{build_id}/handoff", response_class=PlainTextResponse)
async def handoff(build_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> PlainTextResponse:
    """The same brief Forge keeps as HANDOFF.md in the project, for external coding tools."""
    build = await _owned(session, user.id, build_id)
    milestones = await engine.milestones_of(session, build.id)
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
            for m in milestones
        ],
        build.status,
    )
    return PlainTextResponse(text, media_type="text/markdown; charset=utf-8")

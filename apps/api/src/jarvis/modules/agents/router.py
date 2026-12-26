"""Agents API: the registry, runs, and the owner's approvals inbox.

Only the signed-in owner can approve or reject: there is no agent-facing route to these endpoints.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

import httpx
from fastapi import APIRouter, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, update

from jarvis.core.config import Settings
from jarvis.core.deps import CurrentUser, SessionDep, SettingsDep, get_rate_limiter
from jarvis.core.errors import NotFound, RateLimited
from jarvis.modules.agents import gateway, orchestrator
from jarvis.modules.agents.models import AgentRun, AgentStep, Approval
from jarvis.modules.agents.registry import REGISTRY
from jarvis.modules.audit import service as audit
from jarvis.modules.llm.router import cached_ollama_chat_models as ollama_chat_models
from jarvis.modules.llm.tools import TOOLS
from jarvis.modules.settings.models import UserSettings
from jarvis.modules.settings.router import MODEL_REF, SettingsData

router = APIRouter(tags=["agents"])

RUN_RATE = (10, 60)  # runs per minute
MAX_ACTIVE_RUNS = 3


# ------------------------------------------------------------------------------------------ schemas


class ToolOut(BaseModel):
    name: str
    description: str
    level: int
    available: bool
    blocked: str | None


class AgentOut(BaseModel):
    name: str
    title: str
    description: str
    status: str
    note: str
    max_level: int
    tools: list[ToolOut]


class RunCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    goal: str = Field(min_length=3, max_length=2000)
    model_ref: str | None = Field(default=None, max_length=160, pattern=MODEL_REF)
    project_id: uuid.UUID | None = None  # start the run in a workspace project (Phase 8)


class StepOut(BaseModel):
    id: uuid.UUID
    key: str
    agent: str
    handled_by: str | None
    task: str
    depends_on: list[str]
    status: str
    attempts: int
    output: dict[str, Any] | None
    tool_calls: list[dict[str, Any]]
    model_ref: str | None
    error: str | None
    started_at: datetime | None
    finished_at: datetime | None


class ApprovalOut(BaseModel):
    id: uuid.UUID
    run_id: uuid.UUID | None
    step_id: uuid.UUID | None
    agent: str
    tool: str
    arguments: dict[str, Any]
    level: int
    summary: str
    needs_code: bool
    confirm_code: str | None  # shown to the owner only, so it can be typed back
    status: str
    result: dict[str, Any] | None
    created_at: datetime
    expires_at: datetime
    decided_at: datetime | None


class RunOut(BaseModel):
    id: uuid.UUID
    goal: str
    status: str
    plan_source: str | None
    result: str | None
    review: dict[str, Any] | None
    error: str | None
    created_at: datetime
    finished_at: datetime | None
    agents: list[str]
    resumed_count: int = 0
    last_resumed_at: datetime | None = None
    project_id: uuid.UUID | None = None


class RunDetail(RunOut):
    steps: list[StepOut]
    approvals: list[ApprovalOut]


class RunList(BaseModel):
    items: list[RunOut]


class ApprovalList(BaseModel):
    items: list[ApprovalOut]
    pending: int


class Decide(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: str | None = Field(default=None, max_length=12)


# ------------------------------------------------------------------------------------------ helpers


def _deps(request: Request) -> orchestrator.Deps:
    return orchestrator.deps_from_state(request.app.state)


async def _chain(settings: Settings, prefs: SettingsData, requested: str | None) -> list[str]:
    chain: list[str] = []
    for ref in (requested, prefs.default_model, settings.default_model, *prefs.fallback_models):
        if ref and ref not in chain:
            chain.append(ref)
    if not any(r.startswith("ollama:") for r in chain):
        try:
            local = await ollama_chat_models(settings)
        except httpx.HTTPError:
            local = []
        if local:
            chain.append(f"ollama:{local[0]}")
    return chain


def _approval_out(a: Approval) -> ApprovalOut:
    return ApprovalOut(
        id=a.id,
        run_id=a.run_id,
        step_id=a.step_id,
        agent=a.agent,
        tool=a.tool,
        arguments=a.arguments,
        level=a.level,
        summary=a.summary,
        needs_code=a.confirm_code is not None,
        confirm_code=a.confirm_code if a.status == "pending" else None,
        status=a.status,
        result=a.result,
        created_at=a.created_at,
        expires_at=a.expires_at,
        decided_at=a.decided_at,
    )


def _run_out(run: AgentRun, agents: list[str]) -> dict[str, Any]:
    return {
        "id": run.id,
        "goal": run.goal,
        "status": run.status,
        "plan_source": run.plan_source,
        "result": run.result,
        "review": run.review,
        "error": run.error,
        "created_at": run.created_at,
        "finished_at": run.finished_at,
        "agents": agents,
        "resumed_count": run.resumed_count,
        "last_resumed_at": run.last_resumed_at,
        "project_id": run.project_id,
    }


async def _owned_run(session: SessionDep, user_id: uuid.UUID, run_id: uuid.UUID) -> AgentRun:
    run = await session.get(AgentRun, run_id)
    if run is None or run.user_id != user_id:
        raise NotFound("No such agent run.")
    return run


# ------------------------------------------------------------------------------------------- routes


@router.get("/agents", response_model=list[AgentOut])
async def list_agents(user: CurrentUser) -> list[AgentOut]:
    out = []
    for spec in REGISTRY.values():
        tools = [
            ToolOut(
                name=t,
                description=TOOLS[t].description,
                level=TOOLS[t].level,
                available=TOOLS[t].blocked is None,
                blocked=TOOLS[t].blocked,
            )
            for t in spec.tools
        ]
        out.append(
            AgentOut(
                name=spec.name,
                title=spec.title,
                description=spec.description,
                status=spec.status,
                note=spec.note,
                max_level=spec.max_level,
                tools=tools,
            )
        )
    return out


@router.post("/agents/runs", response_model=RunOut, status_code=status.HTTP_202_ACCEPTED)
async def start_run(
    body: RunCreate, request: Request, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> dict[str, Any]:
    limiter = get_rate_limiter(request)
    if await limiter.hit(f"agents:{user.id}", RUN_RATE[1]) > RUN_RATE[0]:
        raise RateLimited("Too many agent runs. Wait a minute and try again.")
    active = await session.scalar(
        select(func.count())
        .select_from(AgentRun)
        .where(AgentRun.user_id == user.id, AgentRun.status.in_(("planning", "running")))
    )
    if (active or 0) >= MAX_ACTIVE_RUNS:
        raise RateLimited(f"{MAX_ACTIVE_RUNS} agent runs are already working. Wait for one to finish.")
    row = await session.get(UserSettings, user.id)
    prefs = SettingsData.model_validate(row.data if row else {})
    if body.project_id is not None:
        from jarvis.modules.workspace.service import get_project

        await get_project(session, user.id, body.project_id)
    chain = await _chain(settings, prefs, body.model_ref)
    run = AgentRun(
        user_id=user.id,
        goal=body.goal.strip(),
        status="planning",
        model_chain=chain,
        project_id=body.project_id,
    )
    session.add(run)
    await session.flush()
    audit.record(session, "agents.started", user.id, run_id=str(run.id))
    await session.commit()
    await session.refresh(run)
    deps = _deps(request)
    run_id = run.id
    orchestrator.spawn(request.app.state, lambda: orchestrator.drive(deps, run_id))
    return _run_out(run, [])


@router.get("/agents/runs", response_model=RunList)
async def list_runs(
    user: CurrentUser,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    project_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    owned = AgentRun.user_id == user.id
    where = owned if project_id is None else owned & (AgentRun.project_id == project_id)
    runs = list(
        (
            await session.execute(
                select(AgentRun).where(where).order_by(AgentRun.created_at.desc()).limit(limit)
            )
        ).scalars()
    )
    agents: dict[uuid.UUID, list[str]] = {r.id: [] for r in runs}
    if runs:
        rows = await session.execute(
            select(AgentStep.run_id, AgentStep.agent, AgentStep.handled_by)
            .where(AgentStep.run_id.in_(agents.keys()))
            .order_by(AgentStep.position)
        )
        for run_id, agent, handled_by in rows:
            for name in (agent, handled_by):
                if name and name not in agents[run_id]:
                    agents[run_id].append(name)
    return {"items": [_run_out(r, agents[r.id]) for r in runs]}


@router.get("/agents/runs/{run_id}", response_model=RunDetail)
async def get_run(run_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    run = await _owned_run(session, user.id, run_id)
    await gateway.expire_stale(session, user.id)
    await session.commit()
    steps = list(
        (
            await session.execute(
                select(AgentStep).where(AgentStep.run_id == run_id).order_by(AgentStep.position)
            )
        ).scalars()
    )
    approvals = list(
        (
            await session.execute(
                select(Approval).where(Approval.run_id == run_id).order_by(Approval.created_at)
            )
        ).scalars()
    )
    names: list[str] = []
    for s in steps:
        for name in (s.agent, s.handled_by):
            if name and name not in names:
                names.append(name)
    return _run_out(run, names) | {
        "steps": [StepOut.model_validate(s, from_attributes=True) for s in steps],
        "approvals": [_approval_out(a) for a in approvals],
    }


@router.post("/agents/runs/{run_id}/cancel", response_model=RunOut)
async def cancel_run(run_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    run = await _owned_run(session, user.id, run_id)
    if run.status in ("completed", "failed", "cancelled"):
        return _run_out(run, [])
    now = datetime.now(UTC)
    run.status, run.finished_at, run.updated_at = "cancelled", now, now
    await session.execute(
        update(AgentStep)
        .where(AgentStep.run_id == run_id, AgentStep.status.in_(("pending", "running", "waiting_approval")))
        .values(status="cancelled", finished_at=now)
    )
    await session.execute(
        update(Approval)
        .where(Approval.run_id == run_id, Approval.status == "pending")
        .values(status="cancelled", decided_at=now)
    )
    audit.record(session, "agents.cancelled", user.id, run_id=str(run_id))
    await session.commit()
    await session.refresh(run)
    return _run_out(run, [])


@router.get("/approvals", response_model=ApprovalList)
async def list_approvals(
    user: CurrentUser,
    session: SessionDep,
    state: Literal["pending", "all"] = "pending",
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> dict[str, Any]:
    await gateway.expire_stale(session, user.id)
    await session.commit()
    stmt = select(Approval).where(Approval.user_id == user.id)
    if state == "pending":
        stmt = stmt.where(Approval.status == "pending")
    items = list((await session.execute(stmt.order_by(Approval.created_at.desc()).limit(limit))).scalars())
    pending = await session.scalar(
        select(func.count())
        .select_from(Approval)
        .where(Approval.user_id == user.id, Approval.status == "pending")
    )
    return {"items": [_approval_out(a) for a in items], "pending": pending or 0}


async def _decide(
    request: Request,
    session: SessionDep,
    user_id: uuid.UUID,
    approval_id: uuid.UUID,
    approve: bool,
    confirm: str | None,
) -> ApprovalOut:
    approval = await session.get(Approval, approval_id)
    if approval is None or approval.user_id != user_id:
        raise NotFound("No such approval request.")
    await gateway.decide(session, approval, approve=approve, confirm=confirm)
    await session.commit()
    await session.refresh(approval)
    deps = _deps(request)
    orchestrator.spawn(request.app.state, lambda: orchestrator.settle_approval(deps, approval_id))
    return _approval_out(approval)


@router.post("/approvals/{approval_id}/approve", response_model=ApprovalOut)
async def approve(
    approval_id: uuid.UUID, body: Decide, request: Request, user: CurrentUser, session: SessionDep
) -> ApprovalOut:
    return await _decide(request, session, user.id, approval_id, True, body.confirm)


@router.post("/approvals/{approval_id}/reject", response_model=ApprovalOut)
async def reject(
    approval_id: uuid.UUID, request: Request, user: CurrentUser, session: SessionDep
) -> ApprovalOut:
    return await _decide(request, session, user.id, approval_id, False, None)

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Request
from opentelemetry import trace
from pydantic import BaseModel
from sqlalchemy import func, select, text

from jarvis.core import telemetry
from jarvis.core.config import __version__
from jarvis.core.deps import CurrentUser, SessionDep, SettingsDep
from jarvis.core.errors import NotFound
from jarvis.core.reliability import breakers
from jarvis.modules.agents import durable
from jarvis.modules.agents.models import AgentRun
from jarvis.modules.audit import service as audit
from jarvis.modules.audit.models import AuditEvent
from jarvis.modules.health import router as health
from jarvis.modules.llm.providers import provider_specs

router = APIRouter(prefix="/system", tags=["system"])


class SystemInfoOut(BaseModel):
    version: str
    environment: str
    migration_revision: str | None


@router.get("/info", response_model=SystemInfoOut)
async def info(_: CurrentUser, session: SessionDep, settings: SettingsDep) -> SystemInfoOut:
    revision = (await session.execute(text("SELECT version_num FROM alembic_version"))).scalar_one_or_none()
    return SystemInfoOut(version=__version__, environment=settings.env.value, migration_revision=revision)


# ---------------------------------------------------------------------------------- reliability (Phase 7)


class ServiceOut(BaseModel):
    name: str
    status: str
    latency_ms: float | None = None
    error: str | None = None


class BreakerOut(BaseModel):
    name: str
    label: str
    configured: bool
    state: str
    recent_failures: int
    threshold: int
    retry_in_seconds: float
    last_error: str | None
    times_opened: int
    total_failures: int
    total_successes: int


class AgentHealthOut(BaseModel):
    active_runs: int
    waiting_approval: int
    resumed_24h: int
    gave_up_24h: int
    interrupted_actions_24h: int
    lease_seconds: int
    sweep_seconds: float
    max_resumes: int
    worker: str


class ReliabilityOut(BaseModel):
    status: str
    services: list[ServiceOut]
    providers: list[BreakerOut]
    agents: AgentHealthOut
    telemetry_exporters: list[str]
    trace_id: str | None


@router.get("/reliability", response_model=ReliabilityOut)
async def reliability(
    request: Request, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> ReliabilityOut:
    services = await asyncio.gather(
        health._check("postgres", health._db(request)), health._check("redis", health._redis(request))
    )
    registry = breakers(settings)
    specs = provider_specs(settings)
    rows: list[BreakerOut] = []
    for name, spec in specs.items():
        snap = registry.get(name).snapshot()
        rows.append(BreakerOut(**snap, label=spec.name, configured=spec.configured))
    since = datetime.now(UTC) - timedelta(hours=24)

    async def events(action: str) -> int:
        return int(
            (
                await session.execute(
                    select(func.count(AuditEvent.id)).where(
                        AuditEvent.user_id == user.id,
                        AuditEvent.action == action,
                        AuditEvent.created_at >= since,
                    )
                )
            ).scalar_one()
        )

    async def runs(*statuses: str) -> int:
        return int(
            (
                await session.execute(
                    select(func.count(AgentRun.id)).where(
                        AgentRun.user_id == user.id, AgentRun.status.in_(statuses)
                    )
                )
            ).scalar_one()
        )

    agents = AgentHealthOut(
        active_runs=await runs("planning", "running"),
        waiting_approval=await runs("waiting_approval"),
        resumed_24h=await events("agents.resumed"),
        gave_up_24h=await events("agents.gave_up"),
        interrupted_actions_24h=await events("approval.interrupted"),
        lease_seconds=settings.agent_lease_seconds,
        sweep_seconds=settings.agent_sweep_seconds,
        max_resumes=settings.agent_max_resumes,
        worker=durable.WORKER_ID,
    )
    down = [s for s in services if s["status"] != "ok"]
    paused = [b for b in rows if b.configured and b.state != "closed"]
    ctx = trace.get_current_span().get_span_context()
    return ReliabilityOut(
        status="degraded" if down or paused else "ok",
        services=[ServiceOut(**s) for s in services],
        providers=rows,
        agents=agents,
        telemetry_exporters=telemetry.exporters(),
        trace_id=format(ctx.trace_id, "032x") if ctx.is_valid else None,
    )


@router.post("/breakers/{name}/reset", response_model=BreakerOut)
async def reset_breaker(
    name: str, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> BreakerOut:
    """Let JARVIS try a paused provider again right away (e.g. after you restarted Ollama)."""
    specs = provider_specs(settings)
    if name not in specs:
        raise NotFound("Unknown provider.")
    breaker = breakers(settings).get(name)
    breaker.reset()
    audit.record(session, "system.breaker_reset", user.id, provider=name)
    await session.commit()
    spec = specs[name]
    return BreakerOut(**breaker.snapshot(), label=spec.name, configured=spec.configured)

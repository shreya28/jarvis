"""Background intelligence endpoints (ADR 0019). Owner only; monitors are created switched off."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, status
from pydantic import BaseModel, ConfigDict, Field

from jarvis.core.deps import CurrentUser, SessionDep, SettingsDep
from jarvis.modules.proactive import service

router = APIRouter(prefix="/proactive", tags=["proactive"])


class PrefsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    background: bool | None = None
    sources: dict[str, bool] | None = None
    agents_may_propose: bool | None = None


class MonitorIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal[
        "briefing",
        "email",
        "github",
        "projects",
        "deadlines",
        "internships",
        "budget",
        "followups",
        "website",
    ]
    name: str | None = Field(default=None, max_length=80)
    every_minutes: int | None = Field(default=None, ge=1, le=10080)
    delivery: Literal["notify", "feed"] = "notify"
    config: dict[str, Any] = Field(default_factory=dict)


class MonitorPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, max_length=80)
    enabled: bool | None = None
    every_minutes: int | None = Field(default=None, ge=1, le=10080)
    delivery: Literal["notify", "feed"] | None = None
    config: dict[str, Any] | None = None


@router.get("/overview")
async def overview(user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await service.overview(session, user.id)


@router.get("/kinds")
async def kinds(user: CurrentUser) -> list[dict[str, Any]]:
    return service.kinds_out()


@router.get("/prefs")
async def get_prefs(user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return (await service.prefs(session, user.id)).model_dump()


@router.patch("/prefs")
async def patch_prefs(body: PrefsPatch, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return (await service.save_prefs(session, user.id, body.model_dump(exclude_unset=True))).model_dump()


@router.get("/monitors")
async def list_monitors(user: CurrentUser, session: SessionDep) -> list[dict[str, Any]]:
    return await service.monitors(session, user.id)


@router.post("/monitors", status_code=status.HTTP_201_CREATED)
async def create_monitor(body: MonitorIn, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await service.create(
        session,
        user.id,
        kind=body.kind,
        name=body.name,
        every_minutes=body.every_minutes,
        delivery=body.delivery,
        config=body.config,
    )


@router.patch("/monitors/{monitor_id}")
async def patch_monitor(
    monitor_id: str, body: MonitorPatch, user: CurrentUser, session: SessionDep
) -> dict[str, Any]:
    return await service.update_monitor(session, user.id, monitor_id, body.model_dump(exclude_unset=True))


@router.delete("/monitors/{monitor_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_monitor(monitor_id: str, user: CurrentUser, session: SessionDep) -> None:
    await service.remove(session, user.id, monitor_id)


@router.post("/monitors/{monitor_id}/run")
async def run_monitor(
    monitor_id: str, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> dict[str, Any]:
    return await service.run_now(session, settings, user.id, monitor_id)


@router.get("/monitors/{monitor_id}/runs")
async def monitor_runs(monitor_id: str, user: CurrentUser, session: SessionDep) -> list[dict[str, Any]]:
    return await service.runs(session, user.id, monitor_id)


@router.get("/feed")
async def feed(user: CurrentUser, session: SessionDep) -> list[dict[str, Any]]:
    return await service.feed(session, user.id)

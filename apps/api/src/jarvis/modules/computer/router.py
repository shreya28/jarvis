"""Computer use API (ADR 0011): the owner's switch, the emergency stop, status and the action log."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import select

from jarvis.core.deps import CurrentUser, SessionDep
from jarvis.core.errors import NotFound
from jarvis.modules.computer import desktop, policy
from jarvis.modules.computer import service as svc
from jarvis.modules.computer.models import ComputerAction, ComputerSession
from jarvis.modules.notifications.models import Notification

router = APIRouter(prefix="/computer", tags=["computer"])


class SessionOut(BaseModel):
    id: uuid.UUID
    status: str
    started_at: datetime
    last_action_at: datetime
    ended_at: datetime | None
    end_reason: str | None
    actions: int


class StatusOut(BaseModel):
    enabled: bool
    session: SessionOut | None
    browser_open: bool
    windows: list[dict[str, Any]]
    desktop_available: bool
    desktop_note: str
    apps: list[dict[str, str]]
    project_id: uuid.UUID | None
    idle_minutes: int


class SettingsIn(BaseModel):
    enabled: bool


class ActionOut(BaseModel):
    id: uuid.UUID
    session_id: uuid.UUID | None
    run_id: uuid.UUID | None
    actor: str
    tool: str
    target: str
    arguments: dict[str, Any]
    level: int
    status: str
    summary: str
    observation: dict[str, Any] | None
    verified: bool | None
    verification: dict[str, Any] | None
    screenshot: bool
    error: str | None
    created_at: datetime


async def _status(session: SessionDep, user: CurrentUser) -> StatusOut:
    prof = await svc.profile(session, user.id)
    current = await session.scalar(
        select(ComputerSession)
        .where(ComputerSession.user_id == user.id)
        .order_by(ComputerSession.started_at.desc())
        .limit(1)
    )
    st = svc.state()
    ok, note = desktop.available()
    known = {**policy.APPS, **st.extra_apps}
    return StatusOut(
        enabled=prof.enabled,
        session=SessionOut.model_validate(current, from_attributes=True) if current else None,
        browser_open=st.browser.is_open(user.id),
        windows=st.desktop.owned(user.id),
        desktop_available=ok,
        desktop_note=note,
        apps=[{"key": k, "title": known[k].title} for k in st.apps if k in known],
        project_id=prof.project_id,
        idle_minutes=st.settings.computer_idle_minutes,
    )


@router.get("/status", response_model=StatusOut)
async def get_status(session: SessionDep, user: CurrentUser) -> StatusOut:
    out = await _status(session, user)
    await session.commit()
    return out


@router.put("/settings", response_model=StatusOut)
async def put_settings(body: SettingsIn, session: SessionDep, user: CurrentUser) -> StatusOut:
    await svc.set_enabled(
        session,
        user.id,
        body.enabled,
        reason="turned on by the owner" if body.enabled else "turned off by the owner",
    )
    return await get_status(session, user)


@router.post("/stop", response_model=StatusOut)
async def stop(session: SessionDep, user: CurrentUser) -> StatusOut:
    """Emergency stop: computer use off at once; browser closed, JARVIS's windows released."""
    await svc.set_enabled(session, user.id, False, reason="stopped by the owner")
    session.add(
        Notification(
            user_id=user.id,
            level="warning",
            title="Computer use stopped",
            body="JARVIS stopped controlling the browser and desktop. Turn it on again in Settings when "
            "you want.",
            source="computer",
            link="/computer",
        )
    )
    await session.commit()
    return await get_status(session, user)


@router.get("/actions", response_model=list[ActionOut])
async def actions(session: SessionDep, user: CurrentUser, limit: int = 100) -> list[ActionOut]:
    rows = (
        await session.execute(
            select(ComputerAction)
            .where(ComputerAction.user_id == user.id)
            .order_by(ComputerAction.created_at.desc())
            .limit(max(1, min(limit, 300)))
        )
    ).scalars()
    return [ActionOut.model_validate({**_fields(r), "screenshot": r.screenshot is not None}) for r in rows]


def _fields(r: ComputerAction) -> dict[str, Any]:
    return {c: getattr(r, c) for c in ActionOut.model_fields if c != "screenshot"}


@router.get("/actions/{action_id}/screenshot")
async def screenshot(action_id: uuid.UUID, session: SessionDep, user: CurrentUser) -> FileResponse:
    row = await session.get(ComputerAction, action_id)
    if row is None or row.user_id != user.id or not row.screenshot:
        raise NotFound("No screenshot for that action.")
    path = svc.screenshot_path(user.id, row.screenshot)
    if path is None:
        raise NotFound("That screenshot is no longer kept.")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "private, no-store"})

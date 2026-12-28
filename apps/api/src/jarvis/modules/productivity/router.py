"""Productivity API (ADR 0017): calendar, tasks, reminders, briefings, deadlines, scheduling and
automations."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Query, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from jarvis.core.deps import CurrentUser, SessionDep, SettingsDep
from jarvis.modules.productivity import service as svc

router = APIRouter(prefix="/productivity", tags=["productivity"])


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EventIn(_Body):
    summary: str = Field(min_length=1, max_length=300)
    start: datetime | date
    end: datetime | date
    description: str = Field(default="", max_length=8000)
    location: str = Field(default="", max_length=300)
    attendees: list[str] = Field(default_factory=list, max_length=50)
    notify_guests: bool = False

    @field_validator("start", "end", mode="before")
    @classmethod
    def _date_only_means_all_day(cls, v: Any) -> Any:
        # Pydantic would read "2027-01-14" as midnight; a bare date is an all-day event.
        if isinstance(v, str) and len(v) == 10:
            return date.fromisoformat(v)
        return v


class EventPatch(_Body):
    summary: str | None = Field(default=None, max_length=300)
    start: datetime | None = None
    end: datetime | None = None
    description: str | None = Field(default=None, max_length=8000)
    location: str | None = Field(default=None, max_length=300)


class EventDelete(_Body):
    confirm: Literal[True]


class TaskIn(_Body):
    title: str = Field(min_length=1, max_length=300)
    notes: str = Field(default="", max_length=10000)
    priority: Literal["low", "normal", "high"] = "normal"
    due_on: date | None = None
    estimate_minutes: int | None = Field(default=None, ge=5, le=960)
    project: str | None = Field(default=None, max_length=120)


class TaskPatch(_Body):
    title: str | None = Field(default=None, max_length=300)
    notes: str | None = Field(default=None, max_length=10000)
    status: Literal["open", "doing", "done"] | None = None
    priority: Literal["low", "normal", "high"] | None = None
    due_on: date | None = None
    estimate_minutes: int | None = Field(default=None, ge=5, le=960)
    project: str | None = Field(default=None, max_length=120)
    clear_schedule: bool = False


class FromEmailIn(_Body):
    gmail_id: str = Field(min_length=1, max_length=64)
    title: str | None = Field(default=None, max_length=300)


class ReminderIn(_Body):
    title: str = Field(min_length=1, max_length=300)
    remind_at: datetime
    body: str = Field(default="", max_length=2000)
    repeat: Literal["none", "daily", "weekdays", "weekly"] = "none"
    task_id: uuid.UUID | None = None


class ReminderPatch(_Body):
    title: str | None = Field(default=None, max_length=300)
    remind_at: datetime | None = None
    body: str | None = Field(default=None, max_length=2000)
    repeat: Literal["none", "daily", "weekdays", "weekly"] | None = None
    status: Literal["active", "done", "cancelled"] | None = None


class Block(_Body):
    task_id: uuid.UUID
    start: datetime
    end: datetime


class ApplyIn(_Body):
    items: list[Block] = Field(min_length=1, max_length=60)
    add_to_calendar: bool = False


_HM = r"^([01]?\d|2[0-3]):[0-5]\d$"


class PrefsIn(_Body):
    work_start: str | None = Field(default=None, pattern=_HM)
    work_end: str | None = Field(default=None, pattern=_HM)
    work_days: list[int] | None = Field(default=None, max_length=7)
    daily_briefing: bool | None = None
    briefing_time: str | None = Field(default=None, pattern=_HM)
    weekly_summary: bool | None = None
    weekly_day: int | None = Field(default=None, ge=0, le=6)
    weekly_time: str | None = Field(default=None, pattern=_HM)
    deadline_alerts: bool | None = None
    deadline_days: int | None = Field(default=None, ge=1, le=14)


class EraseIn(_Body):
    confirm: Literal["ERASE PRODUCTIVITY DATA"]


@router.get("/overview")
async def overview(user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.overview(session, user.id)


# ---- calendar


@router.get("/calendar/status")
async def calendar_status(user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.calendar_status(session, user.id)


@router.post("/calendar/connect")
async def calendar_connect(user: CurrentUser, session: SessionDep) -> dict[str, str]:
    return {"url": await svc.start_connect(session, user.id)}


@router.get("/calendar/oauth/callback", include_in_schema=False)
async def calendar_callback(
    session: SessionDep,
    settings: SettingsDep,
    state: str = Query(default="", max_length=200),
    code: str | None = Query(default=None, max_length=2000),
    error: str | None = Query(default=None, max_length=200),
) -> RedirectResponse:
    """Google sends the browser here. The single-use state identifies the owner; no session cookie is used."""
    _user, outcome = await svc.finish_connect(session, state=state, code=code, error=error)
    return RedirectResponse(
        f"{settings.web_url.rstrip('/')}/productivity?calendar={outcome}", status_code=303
    )


@router.delete("/calendar/account")
async def calendar_disconnect(user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.disconnect(session, user.id)


@router.get("/calendar/events")
async def list_events(
    user: CurrentUser,
    session: SessionDep,
    start: datetime | None = None,
    end: datetime | None = None,
    q: str | None = Query(default=None, max_length=200),
) -> list[dict[str, Any]]:
    tz = svc.zone(await svc.user_timezone(session, user.id))
    s = start or datetime.now(tz).replace(hour=0, minute=0, second=0, microsecond=0)
    if s.tzinfo is None:
        s = s.replace(tzinfo=tz)
    e = end or s + timedelta(days=7)
    if e.tzinfo is None:
        e = e.replace(tzinfo=tz)
    return await svc.events(session, user.id, s, e, q)


@router.post("/calendar/events", status_code=201)
async def create_event(body: EventIn, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.create_event(
        session,
        user.id,
        summary=body.summary,
        start=body.start,
        end=body.end,
        description=body.description,
        location=body.location,
        attendees=body.attendees,
        notify_guests=body.notify_guests,
    )


@router.patch("/calendar/events/{event_id}")
async def update_event(
    event_id: str, body: EventPatch, user: CurrentUser, session: SessionDep
) -> dict[str, Any]:
    return await svc.update_event(session, user.id, event_id[:200], body.model_dump(exclude_none=True))


@router.post("/calendar/events/{event_id}/delete")
async def delete_event(event_id: str, body: EventDelete, user: CurrentUser, session: SessionDep) -> Response:
    del body
    await svc.delete_event(session, user.id, event_id[:200])
    return Response(status_code=204)


# ---- tasks


@router.get("/tasks")
async def list_tasks(
    user: CurrentUser,
    session: SessionDep,
    status: Literal["open", "doing", "done"] | None = None,
    project: str | None = Query(default=None, max_length=120),
) -> list[dict[str, Any]]:
    return await svc.tasks(session, user.id, status, project)


@router.post("/tasks", status_code=201)
async def create_task(body: TaskIn, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.create_task(session, user.id, body.model_dump())


@router.patch("/tasks/{task_id}")
async def update_task(
    task_id: str, body: TaskPatch, user: CurrentUser, session: SessionDep
) -> dict[str, Any]:
    return await svc.update_task(session, user.id, task_id, body.model_dump(exclude_unset=True))


@router.delete("/tasks/{task_id}")
async def delete_task(task_id: str, user: CurrentUser, session: SessionDep) -> Response:
    await svc.delete_task(session, user.id, task_id)
    return Response(status_code=204)


@router.get("/tasks/from-email")
async def email_suggestions(user: CurrentUser, session: SessionDep) -> list[dict[str, Any]]:
    return await svc.email_suggestions(session, user.id)


@router.post("/tasks/from-email", status_code=201)
async def task_from_email(body: FromEmailIn, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.task_from_email(session, user.id, body.gmail_id, body.title)


# ---- reminders


@router.get("/reminders")
async def list_reminders(
    user: CurrentUser, session: SessionDep, include_done: bool = False
) -> list[dict[str, Any]]:
    return await svc.reminders(session, user.id, include_done)


@router.post("/reminders", status_code=201)
async def create_reminder(body: ReminderIn, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.create_reminder(
        session,
        user.id,
        title=body.title,
        remind_at=body.remind_at,
        body=body.body,
        repeat=body.repeat,
        task_id=str(body.task_id) if body.task_id else None,
    )


@router.patch("/reminders/{reminder_id}")
async def update_reminder(
    reminder_id: str, body: ReminderPatch, user: CurrentUser, session: SessionDep
) -> dict[str, Any]:
    return await svc.update_reminder(session, user.id, reminder_id, body.model_dump(exclude_none=True))


@router.delete("/reminders/{reminder_id}")
async def delete_reminder(reminder_id: str, user: CurrentUser, session: SessionDep) -> Response:
    await svc.delete_reminder(session, user.id, reminder_id)
    return Response(status_code=204)


# ---- briefings, deadlines, scheduling


@router.get("/briefing")
async def briefing(user: CurrentUser, session: SessionDep, day: date | None = None) -> dict[str, Any]:
    return await svc.briefing(session, user.id, day)


@router.get("/weekly")
async def weekly(user: CurrentUser, session: SessionDep, end: date | None = None) -> dict[str, Any]:
    return await svc.weekly(session, user.id, end)


@router.get("/deadlines")
async def deadlines(
    user: CurrentUser, session: SessionDep, days: int = Query(default=14, ge=1, le=90)
) -> dict[str, Any]:
    return await svc.deadlines(session, user.id, days)


@router.post("/schedule/propose")
async def propose(
    user: CurrentUser, session: SessionDep, days: int = Query(default=5, ge=1, le=14)
) -> dict[str, Any]:
    return await svc.propose_schedule(session, user.id, days)


@router.post("/schedule/apply")
async def apply(body: ApplyIn, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.apply_schedule(
        session, user.id, [b.model_dump() for b in body.items], add_to_calendar=body.add_to_calendar
    )


@router.get("/preferences")
async def get_prefs(user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.prefs(session, user.id)


@router.put("/preferences")
async def put_prefs(body: PrefsIn, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.save_prefs(session, user.id, body.model_dump(exclude_none=True))


@router.post("/erase")
async def erase(body: EraseIn, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    del body
    return await svc.erase(session, user.id)

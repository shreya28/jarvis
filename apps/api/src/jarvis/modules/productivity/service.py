"""Productivity (ADR 0017): Google Calendar, tasks, reminders, briefings, weekly summaries, deadlines, tasks
from email, scheduling and the background automations the owner turns on.

Rules:
- Every background automation is off until the owner turns it on, and what it does is local: a notification
  in JARVIS. Nothing recurring writes to an outside service; the scheduled briefing only reads the calendar.
- Calendar events with guests, event changes and deletions are the owner's own actions or need approval.
- Briefings and summaries are counted from stored data and the calendar, not written by a model.
"""

from __future__ import annotations

import asyncio
import re
import uuid
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from jarvis.core.config import Settings
from jarvis.core.errors import JarvisError, NotFound
from jarvis.core.logging import get_logger
from jarvis.modules.audit import service as audit
from jarvis.modules.mail.gmail import (
    GmailError,
    ReconnectNeeded,
    new_state,
    new_verifier,
    seal,
    state_hash,
    unseal,
)
from jarvis.modules.notifications.service import delivered, hold_until, notify
from jarvis.modules.productivity.gcal import SCOPES, CalendarClient, event_path
from jarvis.modules.productivity.models import (
    CalendarAccount,
    CalendarOAuthState,
    ProductivityPrefs,
    Reminder,
    Task,
)

log = get_logger(__name__)
STATE_TTL = timedelta(minutes=10)
MAX_TASKS = 2000
MAX_REMINDERS = 500
REPEATS = ("none", "daily", "weekdays", "weekly")
DEFAULT_PREFS: dict[str, Any] = {
    "work_start": "09:00",
    "work_end": "18:00",
    "work_days": [0, 1, 2, 3, 4],
    "daily_briefing": False,
    "briefing_time": "08:00",
    "weekly_summary": False,
    "weekly_day": 6,
    "weekly_time": "18:00",
    "deadline_alerts": False,
    "deadline_days": 3,
}
NOT_CONFIGURED = (
    "Google Calendar uses the Google OAuth client you set up for Gmail: set JARVIS_GOOGLE_CLIENT_ID and "
    "JARVIS_GOOGLE_CLIENT_SECRET in .env, add the calendar redirect URI to that client (docs/USER_GUIDE.md → "
    "Using productivity), "
    "restart JARVIS, then connect on the Productivity page."
)
_SETTINGS: list[Settings] = []


class ProductivityRefused(JarvisError):
    status, code, title = 422, "productivity-refused", "Not done"


class CalendarNotConfigured(JarvisError):
    status, code, title = 409, "calendar-not-configured", "Google Calendar is not set up"


class CalendarNotConnected(JarvisError):
    status, code, title = 409, "calendar-not-connected", "Google Calendar is not connected"


class CalendarReconnect(JarvisError):
    status, code, title = 409, "calendar-reconnect", "Reconnect Google Calendar"


class CalendarFailed(JarvisError):
    status, code, title = 502, "calendar-error", "Google Calendar error"


def configure(settings: Settings) -> None:
    _SETTINGS[:] = [settings]


def settings() -> Settings:
    if not _SETTINGS:
        from jarvis.core.config import get_settings

        return get_settings()
    return _SETTINGS[0]


def _client(s: Settings) -> CalendarClient:
    return CalendarClient(s)


def _now() -> datetime:
    return datetime.now(UTC)


def zone(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name or "Asia/Kolkata")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("Asia/Kolkata")


async def user_timezone(session: AsyncSession, user_id: uuid.UUID) -> str:
    from jarvis.modules.settings.models import UserSettings

    row = await session.get(UserSettings, user_id)
    return str((row.data if row else {}).get("timezone") or "Asia/Kolkata")


def _uuid(value: uuid.UUID | str, what: str) -> uuid.UUID:
    try:
        return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))
    except ValueError as exc:
        raise NotFound(f"{what} not found.") from exc


def _hm(value: str, fallback: str) -> time:
    m = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", str(value or ""))
    if not m:
        m = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", fallback)
    if m is None:
        return time(9, 0)
    return time(int(m.group(1)), int(m.group(2)))


# ============================================================================================ calendar


async def calendar_account(session: AsyncSession, user_id: uuid.UUID) -> CalendarAccount | None:
    return await session.get(CalendarAccount, user_id)


async def calendar_status(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    s = settings()
    acc = await calendar_account(session, user_id)
    return {
        "configured": s.gmail_configured,
        "connected": acc is not None and acc.status == "connected",
        "needs_reconnect": acc is not None and acc.status == "reconnect",
        "email": acc.email if acc else None,
        "calendar_timezone": acc.calendar_timezone if acc else None,
        "connected_at": acc.connected_at.isoformat() if acc and acc.connected_at else None,
        "last_error": acc.last_error if acc else None,
        "scope": SCOPES[0],
        "redirect_uri": s.google_calendar_redirect_uri,
        "setup_note": None if s.gmail_configured else NOT_CONFIGURED,
    }


async def start_connect(session: AsyncSession, user_id: uuid.UUID) -> str:
    s = settings()
    if not s.gmail_configured:
        raise CalendarNotConfigured(NOT_CONFIGURED)
    await session.execute(
        delete(CalendarOAuthState).where(CalendarOAuthState.created_at < _now() - STATE_TTL)
    )
    await session.execute(delete(CalendarOAuthState).where(CalendarOAuthState.user_id == user_id))
    state, verifier = new_state(), new_verifier()
    session.add(CalendarOAuthState(state_hash=state_hash(state), user_id=user_id, verifier=seal(s, verifier)))
    await session.commit()
    return _client(s).auth_url(state, verifier)


async def finish_connect(
    session: AsyncSession, *, state: str, code: str | None, error: str | None
) -> tuple[uuid.UUID | None, str]:
    s = settings()
    row = await session.get(CalendarOAuthState, state_hash(state)) if state else None
    if row is None:
        return None, "expired"
    user_id, verifier, created = row.user_id, unseal(s, row.verifier), row.created_at
    await session.delete(row)
    await session.commit()
    if _now() - created > STATE_TTL:
        return user_id, "expired"
    if error or not code:
        return user_id, "denied"
    gc = _client(s)
    try:
        tokens = await gc.exchange_code(code, verifier)
    except GmailError:
        return user_id, "failed"
    if not set(SCOPES) <= set(tokens.scope.split()):
        await gc.revoke(tokens.access_token)
        return user_id, "scopes"
    if not tokens.refresh_token:
        return user_id, "no-refresh"
    try:
        cal = await gc.api("GET", "", tokens.access_token)
    except GmailError:
        return user_id, "failed"
    acc = await calendar_account(session, user_id)
    if acc is None:
        acc = CalendarAccount(user_id=user_id, refresh_token=b"")
        session.add(acc)
    acc.email = str(cal.get("id") or "")[:320].lower()
    acc.calendar_timezone = str(cal.get("timeZone") or "")[:60] or None
    acc.scopes = tokens.scope
    acc.refresh_token = seal(s, tokens.refresh_token)
    acc.access_token = seal(s, tokens.access_token)
    acc.access_expires_at = _now() + timedelta(seconds=tokens.expires_in)
    acc.status, acc.last_error, acc.connected_at = "connected", None, _now()
    audit.record(session, "calendar.connected", user_id)
    await session.commit()
    return user_id, "connected"


async def _connected(session: AsyncSession, user_id: uuid.UUID) -> CalendarAccount:
    if not settings().gmail_configured:
        raise CalendarNotConfigured(NOT_CONFIGURED)
    acc = await calendar_account(session, user_id)
    if acc is None:
        raise CalendarNotConnected("Google Calendar is not connected. Connect it on the Productivity page.")
    if acc.status != "connected":
        raise CalendarReconnect(
            "Google no longer accepts JARVIS's calendar access. Reconnect on the Productivity page."
        )
    return acc


async def _access(session: AsyncSession, acc: CalendarAccount, *, force: bool = False) -> str:
    s = settings()
    if (
        not force
        and acc.access_token
        and acc.access_expires_at
        and acc.access_expires_at > _now() + timedelta(seconds=60)
    ):
        return unseal(s, acc.access_token)
    try:
        tokens = await _client(s).refresh(unseal(s, acc.refresh_token))
    except ReconnectNeeded as exc:
        acc.status, acc.last_error = "reconnect", "Google no longer accepts JARVIS's calendar access."
        await session.commit()
        raise CalendarReconnect(acc.last_error) from exc
    except GmailError as exc:
        raise CalendarFailed(str(exc)) from exc
    acc.access_token = seal(s, tokens.access_token)
    acc.access_expires_at = _now() + timedelta(seconds=tokens.expires_in)
    if tokens.refresh_token:
        acc.refresh_token = seal(s, tokens.refresh_token)
    await session.commit()
    return tokens.access_token


async def _api(
    session: AsyncSession, user_id: uuid.UUID, method: str, path: str, **kw: Any
) -> dict[str, Any]:
    acc = await _connected(session, user_id)
    gc = _client(settings())
    try:
        return await gc.api(method, path, await _access(session, acc), **kw)
    except GmailError as exc:
        if exc.status == 404:
            raise NotFound(str(exc)) from exc
        if exc.status != 401:
            raise CalendarFailed(str(exc)) from exc
    try:
        return await gc.api(method, path, await _access(session, acc, force=True), **kw)
    except GmailError as exc:
        if exc.status == 404:
            raise NotFound(str(exc)) from exc
        raise CalendarFailed(str(exc)) from exc


async def disconnect(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    acc = await calendar_account(session, user_id)
    revoked = False
    if acc is not None:
        try:
            revoked = await _client(settings()).revoke(unseal(settings(), acc.refresh_token))
        except Exception:  # a damaged token must not stop disconnecting
            revoked = False
        await session.delete(acc)
        audit.record(session, "calendar.disconnected", user_id, revoked=revoked)
        await session.commit()
    return {"disconnected": acc is not None, "revoked_at_google": revoked}


def _when(v: dict[str, Any] | None) -> tuple[str | None, bool]:
    if not v:
        return None, False
    if v.get("dateTime"):
        return str(v["dateTime"]), False
    return (str(v["date"]) if v.get("date") else None), True


def event_out(e: dict[str, Any]) -> dict[str, Any]:
    start, all_day = _when(e.get("start"))
    end, _ = _when(e.get("end"))
    return {
        "id": e.get("id"),
        "summary": str(e.get("summary") or "(no title)")[:300],
        "start": start,
        "end": end,
        "all_day": all_day,
        "location": (str(e["location"])[:300] if e.get("location") else None),
        "description": str(e.get("description") or "")[:2000],
        "attendees": len(e.get("attendees") or []),
        "status": e.get("status"),
        "html_link": e.get("htmlLink"),
        "created_by_jarvis": ((e.get("extendedProperties") or {}).get("private") or {}).get("jarvis") == "1",
    }


def _rfc(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


async def events(
    session: AsyncSession, user_id: uuid.UUID, start: datetime, end: datetime, query: str | None = None
) -> list[dict[str, Any]]:
    if end <= start or end - start > timedelta(days=93):
        raise ProductivityRefused("Choose a range of up to three months.")
    params: dict[str, Any] = {
        "timeMin": _rfc(start),
        "timeMax": _rfc(end),
        "singleEvents": "true",
        "orderBy": "startTime",
        "maxResults": 250,
    }
    if query:
        params["q"] = query[:200]
    body = await _api(session, user_id, "GET", "events", params=params)
    return [event_out(e) for e in body.get("items") or [] if e.get("status") != "cancelled"]


def _event_body(
    summary: str,
    start: datetime | date,
    end: datetime | date,
    tz: str,
    description: str = "",
    location: str = "",
    attendees: list[str] | None = None,
) -> dict[str, Any]:
    summary = " ".join(summary.split())[:300]
    if not summary:
        raise ProductivityRefused("An event needs a title.")
    if isinstance(start, datetime) != isinstance(end, datetime):
        raise ProductivityRefused("Give both times, or both dates for an all-day event.")
    if end <= start:
        raise ProductivityRefused("The event must end after it starts.")
    body: dict[str, Any] = {
        "summary": summary,
        "description": description[:8000],
        "extendedProperties": {"private": {"jarvis": "1"}},
    }
    if location:
        body["location"] = location[:300]
    if isinstance(start, datetime) and isinstance(end, datetime):
        if end - start > timedelta(days=14):
            raise ProductivityRefused("Events can be at most 14 days long.")
        body["start"] = {"dateTime": start.isoformat(), "timeZone": tz}
        body["end"] = {"dateTime": end.isoformat(), "timeZone": tz}
    else:
        body["start"], body["end"] = {"date": start.isoformat()}, {"date": end.isoformat()}
    clean = []
    for a in attendees or []:
        a = a.strip().lower()
        if not re.fullmatch(r"[^@\s]{1,64}@[^@\s]{1,190}\.[a-z]{2,24}", a):
            raise ProductivityRefused(f"“{a[:60]}” is not an email address.")
        clean.append({"email": a})
    if len(clean) > 50:
        raise ProductivityRefused("At most 50 guests.")
    if clean:
        body["attendees"] = clean
    return body


async def create_event(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    summary: str,
    start: datetime | date,
    end: datetime | date,
    description: str = "",
    location: str = "",
    attendees: list[str] | None = None,
    notify_guests: bool = False,
    actor: str = "owner",
) -> dict[str, Any]:
    tz = await user_timezone(session, user_id)
    body = _event_body(summary, start, end, tz, description, location, attendees)
    params = {"sendUpdates": "all" if (notify_guests and body.get("attendees")) else "none"}
    out = await _api(session, user_id, "POST", "events", params=params, json=body)
    audit.record(
        session,
        "calendar.event_created",
        user_id,
        actor=actor,
        guests=len(body.get("attendees") or []),
        notified=params["sendUpdates"] == "all",
    )
    await session.commit()
    return event_out(out)


async def update_event(
    session: AsyncSession, user_id: uuid.UUID, event_id: str, changes: dict[str, Any], *, actor: str = "owner"
) -> dict[str, Any]:
    current = await _api(session, user_id, "GET", event_path(event_id))
    patch: dict[str, Any] = {}
    tz = await user_timezone(session, user_id)
    if changes.get("summary") is not None:
        s = " ".join(str(changes["summary"]).split())[:300]
        if not s:
            raise ProductivityRefused("An event needs a title.")
        patch["summary"] = s
    if changes.get("description") is not None:
        patch["description"] = str(changes["description"])[:8000]
    if changes.get("location") is not None:
        patch["location"] = str(changes["location"])[:300]
    if changes.get("start") is not None or changes.get("end") is not None:
        cs, _ = _when(current.get("start"))
        ce, _ = _when(current.get("end"))
        start = changes.get("start") or (datetime.fromisoformat(cs) if cs and "T" in cs else None)
        end = changes.get("end") or (datetime.fromisoformat(ce) if ce and "T" in ce else None)
        if not isinstance(start, datetime) or not isinstance(end, datetime):
            raise ProductivityRefused("Give both the new start and end times.")
        if end <= start:
            raise ProductivityRefused("The event must end after it starts.")
        patch["start"] = {"dateTime": start.isoformat(), "timeZone": tz}
        patch["end"] = {"dateTime": end.isoformat(), "timeZone": tz}
    if not patch:
        raise ProductivityRefused("Nothing to change.")
    out = await _api(
        session, user_id, "PATCH", event_path(event_id), params={"sendUpdates": "none"}, json=patch
    )
    audit.record(session, "calendar.event_updated", user_id, actor=actor, fields=sorted(patch))
    await session.commit()
    return event_out(out)


async def delete_event(
    session: AsyncSession, user_id: uuid.UUID, event_id: str, *, actor: str = "owner"
) -> None:
    await _api(session, user_id, "DELETE", event_path(event_id), params={"sendUpdates": "none"})
    await session.execute(
        update(Task)
        .where(Task.user_id == user_id, Task.calendar_event_id == event_id)
        .values(calendar_event_id=None)
    )
    audit.record(session, "calendar.event_deleted", user_id, actor=actor)
    await session.commit()


async def get_event(session: AsyncSession, user_id: uuid.UUID, event_id: str) -> dict[str, Any]:
    return event_out(await _api(session, user_id, "GET", event_path(event_id)))


# ============================================================================================ tasks


def task_out(t: Task, today: date | None = None) -> dict[str, Any]:
    return {
        "id": str(t.id),
        "title": t.title,
        "notes": t.notes,
        "status": t.status,
        "priority": t.priority,
        "due_on": t.due_on.isoformat() if t.due_on else None,
        "overdue": bool(t.due_on and today and t.due_on < today and t.status != "done"),
        "estimate_minutes": t.estimate_minutes,
        "project": t.project,
        "source": t.source,
        "source_ref": t.source_ref,
        "scheduled_start": t.scheduled_start.isoformat() if t.scheduled_start else None,
        "scheduled_end": t.scheduled_end.isoformat() if t.scheduled_end else None,
        "calendar_event_id": t.calendar_event_id,
        "created_by": t.created_by,
        "completed_at": t.completed_at.isoformat() if t.completed_at else None,
        "created_at": t.created_at.isoformat() if t.created_at else None,
    }


async def _today(session: AsyncSession, user_id: uuid.UUID) -> date:
    return datetime.now(zone(await user_timezone(session, user_id))).date()


_PRIO = {"high": 0, "normal": 1, "low": 2}


async def tasks(
    session: AsyncSession, user_id: uuid.UUID, status: str | None = None, project: str | None = None
) -> list[dict[str, Any]]:
    stmt = select(Task).where(Task.user_id == user_id)
    if status == "open":
        stmt = stmt.where(Task.status != "done")
    elif status:
        stmt = stmt.where(Task.status == status)
    if project:
        stmt = stmt.where(Task.project == project)
    rows = list(await session.scalars(stmt.limit(MAX_TASKS)))
    today = await _today(session, user_id)
    rows.sort(
        key=lambda t: (
            t.status == "done",
            t.due_on or date.max,
            _PRIO.get(t.priority, 1),
            t.created_at or _now(),
        )
    )
    return [task_out(t, today) for t in rows]


def _clean_task(data: dict[str, Any], t: Task) -> None:
    if "title" in data and data["title"] is not None:
        title = " ".join(str(data["title"]).split())[:300]
        if not title:
            raise ProductivityRefused("A task needs a title.")
        t.title = title
    if data.get("notes") is not None:
        t.notes = str(data["notes"])[:10000]
    if data.get("priority") is not None:
        if data["priority"] not in _PRIO:
            raise ProductivityRefused("Priority is low, normal or high.")
        t.priority = data["priority"]
    if "due_on" in data:
        t.due_on = data["due_on"]
    if "estimate_minutes" in data:
        m = data["estimate_minutes"]
        if m is not None and not 5 <= int(m) <= 960:
            raise ProductivityRefused("Estimates are 5 minutes to 16 hours.")
        t.estimate_minutes = int(m) if m is not None else None
    if "project" in data:
        t.project = (" ".join(str(data["project"]).split())[:120] or None) if data["project"] else None
    if data.get("status") is not None:
        if data["status"] not in ("open", "doing", "done"):
            raise ProductivityRefused("Status is open, doing or done.")
        if data["status"] == "done" and t.status != "done":
            t.completed_at = _now()
        elif data["status"] != "done":
            t.completed_at = None
        t.status = data["status"]


async def create_task(
    session: AsyncSession,
    user_id: uuid.UUID,
    data: dict[str, Any],
    *,
    by: str = "owner",
    source: str | None = None,
    source_ref: str | None = None,
) -> dict[str, Any]:
    from jarvis.modules.memory.service import sensitive_reason

    n = await session.scalar(select(func.count()).select_from(Task).where(Task.user_id == user_id))
    if (n or 0) >= MAX_TASKS:
        raise ProductivityRefused(f"You can keep up to {MAX_TASKS} tasks. Delete finished ones first.")
    if by != "owner" and (why := sensitive_reason(f"{data.get('title', '')} {data.get('notes', '')}")):
        raise ProductivityRefused(f"Not saved: {why}.")
    t = Task(
        user_id=user_id,
        title="",
        created_by=by,
        source=source or ("owner" if by == "owner" else "agent"),
        source_ref=source_ref,
    )
    _clean_task({"title": data.get("title", ""), **data}, t)
    session.add(t)
    await session.commit()
    return task_out(t, await _today(session, user_id))


async def _task(session: AsyncSession, user_id: uuid.UUID, task_id: str) -> Task:
    t = await session.get(Task, _uuid(task_id, "Task"))
    if t is None or t.user_id != user_id:
        raise NotFound("Task not found.")
    return t


async def update_task(
    session: AsyncSession, user_id: uuid.UUID, task_id: str, data: dict[str, Any]
) -> dict[str, Any]:
    t = await _task(session, user_id, task_id)
    _clean_task(data, t)
    if data.get("clear_schedule"):
        t.scheduled_start = t.scheduled_end = None
    await session.commit()
    return task_out(t, await _today(session, user_id))


async def delete_task(
    session: AsyncSession, user_id: uuid.UUID, task_id: str, *, actor: str = "owner"
) -> None:
    t = await _task(session, user_id, task_id)
    await session.delete(t)
    audit.record(session, "tasks.deleted", user_id, actor=actor)
    await session.commit()


# ============================================================================================ email tasks


async def email_suggestions(session: AsyncSession, user_id: uuid.UUID) -> list[dict[str, Any]]:
    """Messages with a deadline or that need a reply, from the last 21 days, not already a task."""
    from jarvis.modules.mail.models import MailMessage

    today = await _today(session, user_id)
    rows = list(
        await session.scalars(
            select(MailMessage)
            .where(
                MailMessage.user_id == user_id,
                MailMessage.from_me.is_(False),
                MailMessage.received_at >= _now() - timedelta(days=21),
                (MailMessage.next_deadline >= today) | MailMessage.needs_reply.is_(True),
            )
            .order_by(MailMessage.received_at.desc())
            .limit(60)
        )
    )
    taken = set(
        await session.scalars(select(Task.source_ref).where(Task.user_id == user_id, Task.source == "email"))
    )
    out = []
    for m in rows:
        if f"mail:{m.gmail_id}" in taken:
            continue
        why = []
        if m.next_deadline and m.next_deadline >= today:
            why.append(f"deadline {m.next_deadline.isoformat()}")
        if m.needs_reply:
            why.append("needs a reply")
        out.append(
            {
                "gmail_id": m.gmail_id,
                "subject": m.subject or "(no subject)",
                "from": m.from_name or m.from_addr,
                "received_at": m.received_at.isoformat(),
                "due_on": m.next_deadline.isoformat()
                if m.next_deadline and m.next_deadline >= today
                else None,
                "suggested_title": (
                    ("Reply: " if m.needs_reply and not m.next_deadline else "") + (m.subject or "Email")
                )[:300],
                "reasons": why,
                "priority": "high" if m.priority == "high" else "normal",
            }
        )
    return out[:30]


async def task_from_email(
    session: AsyncSession, user_id: uuid.UUID, gmail_id: str, title: str | None = None, *, by: str = "owner"
) -> dict[str, Any]:
    from jarvis.modules.mail.models import MailMessage

    m = await session.scalar(
        select(MailMessage).where(MailMessage.user_id == user_id, MailMessage.gmail_id == gmail_id[:64])
    )
    if m is None:
        raise NotFound("That email is not in JARVIS (sync Gmail on the Mail page first).")
    existing = await session.scalar(
        select(Task).where(
            Task.user_id == user_id, Task.source == "email", Task.source_ref == f"mail:{m.gmail_id}"
        )
    )
    if existing is not None:
        return {**task_out(existing, await _today(session, user_id)), "created": False}
    today = await _today(session, user_id)
    data = {
        "title": title
        or (("Reply: " if m.needs_reply and not m.next_deadline else "") + (m.subject or "Email")),
        "notes": f"From {m.from_name or m.from_addr}, received {m.received_at.date().isoformat()}.",
        "due_on": m.next_deadline if m.next_deadline and m.next_deadline >= today else None,
        "priority": "high" if m.priority == "high" else "normal",
    }
    out = await create_task(session, user_id, data, by=by, source="email", source_ref=f"mail:{m.gmail_id}")
    return {**out, "created": True}


# ============================================================================================ reminders


def reminder_out(r: Reminder) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "title": r.title,
        "body": r.body,
        "remind_at": r.remind_at.isoformat(),
        "repeat": r.repeat,
        "status": r.status,
        "task_id": str(r.task_id) if r.task_id else None,
        "last_delivered_at": r.last_delivered_at.isoformat() if r.last_delivered_at else None,
        "deliveries": r.deliveries,
        "created_by": r.created_by,
    }


async def reminders(
    session: AsyncSession, user_id: uuid.UUID, include_done: bool = False
) -> list[dict[str, Any]]:
    stmt = select(Reminder).where(Reminder.user_id == user_id)
    if not include_done:
        stmt = stmt.where(Reminder.status == "active")
    rows = await session.scalars(stmt.order_by(Reminder.remind_at).limit(MAX_REMINDERS))
    return [reminder_out(r) for r in rows]


async def create_reminder(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    title: str,
    remind_at: datetime,
    body: str = "",
    repeat: str = "none",
    task_id: str | None = None,
    by: str = "owner",
) -> dict[str, Any]:
    from jarvis.modules.memory.service import sensitive_reason

    title = " ".join(title.split())[:300]
    if not title:
        raise ProductivityRefused("A reminder needs a title.")
    if repeat not in REPEATS:
        raise ProductivityRefused("Repeat is none, daily, weekdays or weekly.")
    if remind_at.tzinfo is None:
        remind_at = remind_at.replace(tzinfo=zone(await user_timezone(session, user_id)))
    if remind_at < _now() - timedelta(minutes=1):
        raise ProductivityRefused("That time has already passed.")
    if remind_at > _now() + timedelta(days=366):
        raise ProductivityRefused("Reminders can be set up to a year ahead.")
    if by != "owner" and (why := sensitive_reason(f"{title} {body}")):
        raise ProductivityRefused(f"Not saved: {why}.")
    n = await session.scalar(
        select(func.count())
        .select_from(Reminder)
        .where(Reminder.user_id == user_id, Reminder.status == "active")
    )
    if (n or 0) >= MAX_REMINDERS:
        raise ProductivityRefused(f"You can keep up to {MAX_REMINDERS} active reminders.")
    tid = (await _task(session, user_id, task_id)).id if task_id else None
    r = Reminder(
        user_id=user_id,
        title=title,
        body=body.strip()[:2000],
        remind_at=remind_at,
        repeat=repeat,
        task_id=tid,
        created_by=by,
    )
    session.add(r)
    await session.commit()
    return reminder_out(r)


async def _reminder(session: AsyncSession, user_id: uuid.UUID, reminder_id: str) -> Reminder:
    r = await session.get(Reminder, _uuid(reminder_id, "Reminder"))
    if r is None or r.user_id != user_id:
        raise NotFound("Reminder not found.")
    return r


async def update_reminder(
    session: AsyncSession, user_id: uuid.UUID, reminder_id: str, data: dict[str, Any]
) -> dict[str, Any]:
    r = await _reminder(session, user_id, reminder_id)
    if data.get("title") is not None:
        t = " ".join(str(data["title"]).split())[:300]
        if not t:
            raise ProductivityRefused("A reminder needs a title.")
        r.title = t
    if data.get("body") is not None:
        r.body = str(data["body"])[:2000]
    if data.get("repeat") is not None:
        if data["repeat"] not in REPEATS:
            raise ProductivityRefused("Repeat is none, daily, weekdays or weekly.")
        r.repeat = data["repeat"]
    if data.get("remind_at") is not None:
        at = data["remind_at"]
        if at.tzinfo is None:
            at = at.replace(tzinfo=zone(await user_timezone(session, user_id)))
        if at < _now() - timedelta(minutes=1):
            raise ProductivityRefused("That time has already passed.")
        r.remind_at, r.status = at, "active"
    if data.get("status") in ("active", "done", "cancelled"):
        r.status = data["status"]
    await session.commit()
    return reminder_out(r)


async def delete_reminder(session: AsyncSession, user_id: uuid.UUID, reminder_id: str) -> None:
    await session.delete(await _reminder(session, user_id, reminder_id))
    await session.commit()


def next_time(at: datetime, repeat: str, tz: ZoneInfo, now: datetime) -> datetime | None:
    """The next occurrence after `now`, keeping the local wall-clock time."""
    if repeat == "none":
        return None
    local = at.astimezone(tz)
    for _ in range(800):
        local = local + timedelta(days=7 if repeat == "weekly" else 1)
        if repeat == "weekdays" and local.weekday() >= 5:
            continue
        candidate = datetime.combine(local.date(), local.timetz().replace(tzinfo=None), tzinfo=tz)
        if candidate > now:
            return candidate
    return None


async def deliver_due(session: AsyncSession, now: datetime | None = None) -> int:
    """Turn due reminders into notifications. Repeating ones move to their next time."""
    now = now or _now()
    rows = list(
        await session.scalars(
            select(Reminder)
            .where(Reminder.status == "active", Reminder.remind_at <= now)
            .limit(200)
            .with_for_update(skip_locked=True)
        )
    )
    tzs: dict[uuid.UUID, ZoneInfo] = {}
    for r in rows:
        if r.user_id not in tzs:
            tzs[r.user_id] = zone(await user_timezone(session, r.user_id))
        notify(
            session,
            r.user_id,
            f"Reminder: {r.title}",
            source="productivity",
            body=r.body or None,
            link="/productivity",
        )
        r.deliveries += 1
        r.last_delivered_at = now
        nxt = next_time(r.remind_at, r.repeat, tzs[r.user_id], now)
        if nxt is None:
            r.status = "done"
        else:
            r.remind_at = nxt
    await session.commit()
    return len(rows)


# ============================================================================================ deadlines


async def deadlines(session: AsyncSession, user_id: uuid.UUID, days: int = 14) -> dict[str, Any]:
    """Everything with a date in the next `days` days (and anything overdue), from every module."""
    from jarvis.modules.career.models import CareerApplication, CareerOpportunity
    from jarvis.modules.mail.models import MailMessage

    days = max(1, min(days, 90))
    today = await _today(session, user_id)
    until = today + timedelta(days=days)
    items: list[dict[str, Any]] = []
    for t in await session.scalars(
        select(Task).where(
            Task.user_id == user_id, Task.status != "done", Task.due_on.is_not(None), Task.due_on <= until
        )
    ):
        if t.due_on is None:
            continue
        items.append(
            {
                "kind": "task",
                "title": t.title,
                "due_on": t.due_on.isoformat(),
                "id": str(t.id),
                "priority": t.priority,
                "link": "/productivity",
                "source": "Tasks",
            }
        )
    tz = zone(await user_timezone(session, user_id))
    for r in await session.scalars(
        select(Reminder).where(
            Reminder.user_id == user_id,
            Reminder.status == "active",
            Reminder.remind_at <= datetime.combine(until, time(23, 59), tzinfo=tz),
        )
    ):
        items.append(
            {
                "kind": "reminder",
                "title": r.title,
                "due_on": r.remind_at.astimezone(tz).date().isoformat(),
                "at": r.remind_at.isoformat(),
                "id": str(r.id),
                "link": "/productivity",
                "source": "Reminders",
            }
        )
    res = await session.execute(
        select(CareerApplication, CareerOpportunity)
        .join(CareerOpportunity, CareerOpportunity.id == CareerApplication.opportunity_id)
        .where(CareerApplication.user_id == user_id, CareerApplication.outcome.is_(None))
    )
    for app, opp in res.all():
        if opp.deadline and opp.deadline <= until and app.stage not in ("submit", "track"):
            items.append(
                {
                    "kind": "application_deadline",
                    "title": f"Apply: {opp.title} at {opp.company}",
                    "due_on": opp.deadline.isoformat(),
                    "id": str(app.id),
                    "link": "/career",
                    "source": "Career",
                }
            )
        if app.next_action_on and app.next_action_on <= until:
            items.append(
                {
                    "kind": "application_action",
                    "title": f"{app.next_action or 'Next step'}: {opp.company}",
                    "due_on": app.next_action_on.isoformat(),
                    "id": str(app.id),
                    "link": "/career",
                    "source": "Career",
                }
            )
    for m in await session.scalars(
        select(MailMessage)
        .where(
            MailMessage.user_id == user_id,
            MailMessage.next_deadline.is_not(None),
            MailMessage.next_deadline >= today - timedelta(days=7),
            MailMessage.next_deadline <= until,
            MailMessage.from_me.is_(False),
        )
        .limit(50)
    ):
        if m.next_deadline is None:
            continue
        items.append(
            {
                "kind": "email_deadline",
                "title": m.subject or "(no subject)",
                "due_on": m.next_deadline.isoformat(),
                "id": m.gmail_id,
                "from": m.from_name or m.from_addr,
                "link": "/mail",
                "source": "Mail",
            }
        )
    for it in items:
        d = date.fromisoformat(it["due_on"])
        it["overdue"] = d < today
        it["days_left"] = (d - today).days
    items.sort(key=lambda i: (i["due_on"], i["kind"]))
    return {
        "today": today.isoformat(),
        "until": until.isoformat(),
        "items": items[:200],
        "overdue": sum(1 for i in items if i["overdue"]),
    }


# ============================================================================================ briefings


async def _events_between(
    session: AsyncSession, user_id: uuid.UUID, start: datetime, end: datetime
) -> tuple[list[dict[str, Any]], str | None]:
    acc = await calendar_account(session, user_id)
    if acc is None or not settings().gmail_configured:
        return [], "Google Calendar is not connected."
    try:
        return await events(session, user_id, start, end), None
    except JarvisError as exc:
        return [], exc.detail


def _fmt_time(value: str | None, tz: ZoneInfo, all_day: bool) -> str:
    if not value:
        return ""
    if all_day:
        return "all day"
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(tz).strftime("%H:%M")
    except ValueError:
        return value


async def briefing(session: AsyncSession, user_id: uuid.UUID, day: date | None = None) -> dict[str, Any]:
    from jarvis.modules.mail.models import MailMessage
    from jarvis.modules.notifications.models import Notification

    tzname = await user_timezone(session, user_id)
    tz = zone(tzname)
    today = await _today(session, user_id)
    day = day or today
    start = datetime.combine(day, time(0, 0), tzinfo=tz)
    evs, cal_note = await _events_between(session, user_id, start, start + timedelta(days=1))
    all_tasks = await tasks(session, user_id, "open")
    due_today = [t for t in all_tasks if t["due_on"] == day.isoformat()]
    overdue = [t for t in all_tasks if t["due_on"] and t["due_on"] < day.isoformat()]
    scheduled = [
        t for t in all_tasks if t["scheduled_start"] and t["scheduled_start"][:10] == day.isoformat()
    ]
    rems = [
        r
        for r in await reminders(session, user_id)
        if datetime.fromisoformat(r["remind_at"]).astimezone(tz).date() == day
    ]
    dl = await deadlines(session, user_id, 7)
    upcoming = [i for i in dl["items"] if not i["overdue"] and i["kind"] not in ("reminder",)][:10]
    needs_reply = list(
        await session.scalars(
            select(MailMessage)
            .where(
                MailMessage.user_id == user_id,
                MailMessage.needs_reply.is_(True),
                MailMessage.from_me.is_(False),
                MailMessage.received_at >= _now() - timedelta(days=7),
            )
            .order_by(MailMessage.received_at.desc())
            .limit(5)
        )
    )
    unread = await session.scalar(
        select(func.count())
        .select_from(Notification)
        .where(Notification.user_id == user_id, Notification.read_at.is_(None), delivered())
    )
    lines = [f"## {day.strftime('%A, %d %B %Y')}", ""]
    lines.append(f"**Calendar:** {len(evs)} event(s)" + (f" ({cal_note})" if cal_note else ""))
    lines += [f"- {_fmt_time(e['start'], tz, e['all_day'])} {e['summary']}" for e in evs[:12]]
    lines.append(f"\n**Tasks due today:** {len(due_today)}; **overdue:** {len(overdue)}")
    lines += [f"- {t['title']}" + (" (overdue)" if t["overdue"] else "") for t in (overdue + due_today)[:10]]
    if rems:
        lines.append(f"\n**Reminders today:** {len(rems)}")
        lines += [f"- {_fmt_time(r['remind_at'], tz, False)} {r['title']}" for r in rems[:8]]
    if upcoming:
        lines.append("\n**Coming up this week:**")
        lines += [f"- {i['due_on']}: {i['title']} ({i['source']})" for i in upcoming]
    if needs_reply:
        lines.append(f"\n**Emails that may need a reply:** {len(needs_reply)}")
        lines += [f"- {m.subject or '(no subject)'} ({m.from_name or m.from_addr})" for m in needs_reply]
    return {
        "date": day.isoformat(),
        "timezone": tzname,
        "events": evs,
        "calendar_note": cal_note,
        "tasks_due": due_today,
        "overdue": overdue,
        "scheduled": scheduled,
        "reminders": rems,
        "upcoming_deadlines": upcoming,
        "needs_reply": [
            {"subject": m.subject, "from": m.from_name or m.from_addr, "gmail_id": m.gmail_id}
            for m in needs_reply
        ],
        "unread_notifications": int(unread or 0),
        "markdown": "\n".join(lines),
        "generated_by": "rules",
        "note": (
            "Counted from your tasks, reminders, mail, career and calendar; nothing here was "
            "written by a model."
        ),
    }


async def weekly(session: AsyncSession, user_id: uuid.UUID, end: date | None = None) -> dict[str, Any]:
    from jarvis.modules.career.models import CareerApplication

    tzname = await user_timezone(session, user_id)
    tz = zone(tzname)
    end = end or await _today(session, user_id)
    start = end - timedelta(days=6)
    t0 = datetime.combine(start, time(0, 0), tzinfo=tz)
    t1 = datetime.combine(end + timedelta(days=1), time(0, 0), tzinfo=tz)
    done = list(
        await session.scalars(
            select(Task).where(Task.user_id == user_id, Task.completed_at >= t0, Task.completed_at < t1)
        )
    )
    created = await session.scalar(
        select(func.count())
        .select_from(Task)
        .where(Task.user_id == user_id, Task.created_at >= t0, Task.created_at < t1)
    )
    open_tasks = await tasks(session, user_id, "open")
    overdue = [t for t in open_tasks if t["overdue"]]
    past, note1 = await _events_between(session, user_id, t0, t1)
    nxt, _ = await _events_between(session, user_id, t1, t1 + timedelta(days=7))
    apps = await session.scalar(
        select(func.count())
        .select_from(CareerApplication)
        .where(
            CareerApplication.user_id == user_id,
            CareerApplication.updated_at >= t0,
            CareerApplication.updated_at < t1,
        )
    )
    dl = await deadlines(session, user_id, 7)
    lines = [f"## Week of {start.strftime('%d %b')} to {end.strftime('%d %b %Y')}", ""]
    lines.append(
        f"- Tasks completed: {len(done)}; added: {int(created or 0)}; open: {len(open_tasks)}; overdue: "
        f"{len(overdue)}"
    )
    lines.append(
        f"- Calendar events this week: {len(past)}; next week: {len(nxt)}" + (f" ({note1})" if note1 else "")
    )
    lines.append(f"- Career applications updated: {int(apps or 0)}")
    if done:
        lines.append("\n**Completed:**")
        lines += [f"- {t.title}" for t in done[:15]]
    if dl["items"]:
        lines.append("\n**Due in the next 7 days:**")
        lines += [f"- {i['due_on']}: {i['title']} ({i['source']})" for i in dl["items"] if not i["overdue"]][
            :12
        ]
    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "timezone": tzname,
        "completed": [task_out(t) for t in done],
        "created": int(created or 0),
        "open": len(open_tasks),
        "overdue": overdue,
        "events_this_week": len(past),
        "events_next_week": len(nxt),
        "calendar_note": note1,
        "applications_updated": int(apps or 0),
        "upcoming": [i for i in dl["items"] if not i["overdue"]][:20],
        "markdown": "\n".join(lines),
        "generated_by": "rules",
    }


# ============================================================================================ scheduling


async def prefs(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    row = await session.get(ProductivityPrefs, user_id)
    return {**DEFAULT_PREFS, **(row.data if row else {})}


async def save_prefs(session: AsyncSession, user_id: uuid.UUID, data: dict[str, Any]) -> dict[str, Any]:
    merged = {
        **await prefs(session, user_id),
        **{k: v for k, v in data.items() if k in DEFAULT_PREFS and v is not None},
    }
    ws, we = _hm(merged["work_start"], "09:00"), _hm(merged["work_end"], "18:00")
    if we <= ws:
        raise ProductivityRefused("Working hours must end after they start.")
    merged["work_days"] = sorted({int(d) for d in merged["work_days"] if 0 <= int(d) <= 6})
    if not merged["work_days"]:
        raise ProductivityRefused("Choose at least one working day.")
    row = await session.get(ProductivityPrefs, user_id)
    if row is None:
        row = ProductivityPrefs(user_id=user_id, data={}, state={})
        session.add(row)
    before = bool(row.enabled)
    row.data = merged
    row.enabled = bool(merged["daily_briefing"] or merged["weekly_summary"] or merged["deadline_alerts"])
    if row.enabled != before or row.enabled:
        audit.record(
            session,
            "productivity.automations",
            user_id,
            daily_briefing=merged["daily_briefing"],
            weekly_summary=merged["weekly_summary"],
            deadline_alerts=merged["deadline_alerts"],
        )
    await session.commit()
    return merged


def _busy_from(evs: list[dict[str, Any]], tz: ZoneInfo) -> list[tuple[datetime, datetime]]:
    out = []
    for e in evs:
        if not e["start"] or not e["end"]:
            continue
        try:
            if e["all_day"]:
                s = datetime.combine(date.fromisoformat(e["start"]), time(0), tzinfo=tz)
                f = datetime.combine(date.fromisoformat(e["end"]), time(0), tzinfo=tz)
            else:
                s = datetime.fromisoformat(e["start"].replace("Z", "+00:00"))
                f = datetime.fromisoformat(e["end"].replace("Z", "+00:00"))
        except ValueError:
            continue
        out.append((s, f))
    return out


async def propose_schedule(session: AsyncSession, user_id: uuid.UUID, days: int = 5) -> dict[str, Any]:
    """Place open tasks into free working time: earliest due date first, then priority. Nothing is changed."""
    days = max(1, min(days, 14))
    tzname = await user_timezone(session, user_id)
    tz = zone(tzname)
    p = await prefs(session, user_id)
    ws, we = _hm(p["work_start"], "09:00"), _hm(p["work_end"], "18:00")
    now = datetime.now(tz)
    start_day = now.date()
    horizon = datetime.combine(start_day + timedelta(days=days), time(0), tzinfo=tz)
    evs, note = await _events_between(session, user_id, now, horizon)
    busy = _busy_from(evs, tz)
    open_rows = list(
        await session.scalars(select(Task).where(Task.user_id == user_id, Task.status != "done"))
    )
    for t in open_rows:
        if t.scheduled_start and t.scheduled_end and t.scheduled_end > now:
            busy.append((t.scheduled_start, t.scheduled_end))
    todo = [t for t in open_rows if not (t.scheduled_start and t.scheduled_end and t.scheduled_end > now)]
    todo.sort(key=lambda t: (t.due_on or date.max, _PRIO.get(t.priority, 1), t.created_at or _now()))
    free: list[list[datetime]] = []
    for i in range(days):
        d = start_day + timedelta(days=i)
        if d.weekday() not in p["work_days"]:
            continue
        s = max(datetime.combine(d, ws, tzinfo=tz), now)
        f = datetime.combine(d, we, tzinfo=tz)
        # round the start up to the next quarter hour
        s = s + timedelta(minutes=(-s.minute) % 15, seconds=-s.second, microseconds=-s.microsecond)
        if f - s >= timedelta(minutes=15):
            free.append([s, f])
    for bs, bf in sorted(busy):
        nxt: list[list[datetime]] = []
        for s, f in free:
            if bf <= s or bs >= f:
                nxt.append([s, f])
                continue
            if bs > s:
                nxt.append([s, bs])
            if bf < f:
                nxt.append([bf, f])
        free = [x for x in nxt if x[1] - x[0] >= timedelta(minutes=15)]
    placed, unplaced = [], []
    for t in todo:
        need = timedelta(minutes=t.estimate_minutes or 30)
        slot = next((x for x in free if x[1] - x[0] >= need), None)
        if slot is None:
            unplaced.append(
                {
                    "task_id": str(t.id),
                    "title": t.title,
                    "reason": "No free working time long enough in this range.",
                }
            )
            continue
        s, f = slot[0], slot[0] + need
        slot[0] = f
        placed.append(
            {
                "task_id": str(t.id),
                "title": t.title,
                "start": s.isoformat(),
                "end": f.isoformat(),
                "minutes": int(need.total_seconds() // 60),
                "estimated": t.estimate_minutes is None,
                "due_on": t.due_on.isoformat() if t.due_on else None,
                "late": bool(t.due_on and f.date() > t.due_on),
                "priority": t.priority,
            }
        )
        free = [x for x in free if x[1] - x[0] >= timedelta(minutes=15)]
    return {
        "timezone": tzname,
        "days": days,
        "working_hours": f"{p['work_start']} to {p['work_end']}",
        "placed": placed,
        "unplaced": unplaced,
        "busy_blocks": len(busy),
        "calendar_note": note,
        "method": "Earliest due date first, then priority; tasks without an estimate get 30 minutes. "
        "Calendar events and already scheduled tasks are kept free.",
    }


async def apply_schedule(
    session: AsyncSession,
    user_id: uuid.UUID,
    items: list[dict[str, Any]],
    *,
    add_to_calendar: bool = False,
    actor: str = "owner",
) -> dict[str, Any]:
    if not items or len(items) > 60:
        raise ProductivityRefused("Give between 1 and 60 scheduled tasks.")
    spans = []
    for it in items:
        s, f = it["start"], it["end"]
        if f <= s or f - s > timedelta(hours=16):
            raise ProductivityRefused("Each block must end after it starts and last at most 16 hours.")
        if s < _now() - timedelta(minutes=5):
            raise ProductivityRefused("A block starts in the past; make a new proposal.")
        spans.append((s, f))
    spans.sort()
    if any(spans[i][1] > spans[i + 1][0] for i in range(len(spans) - 1)):
        raise ProductivityRefused("Two blocks overlap.")
    if add_to_calendar:
        await _connected(session, user_id)
    out = []
    for it in items:
        t = await _task(session, user_id, str(it["task_id"]))
        t.scheduled_start, t.scheduled_end = it["start"], it["end"]
        if add_to_calendar:
            body = f"Task from JARVIS.{(' ' + t.notes[:500]) if t.notes else ''}"
            if t.calendar_event_id:
                try:
                    ev = await update_event(
                        session,
                        user_id,
                        t.calendar_event_id,
                        {"start": it["start"], "end": it["end"]},
                        actor=actor,
                    )
                except NotFound:
                    t.calendar_event_id = None
            if not t.calendar_event_id:
                ev = await create_event(
                    session,
                    user_id,
                    summary=t.title,
                    start=it["start"],
                    end=it["end"],
                    description=body,
                    actor=actor,
                )
                t.calendar_event_id = ev["id"]
        out.append(task_out(t))
    await session.commit()
    return {"scheduled": out, "added_to_calendar": add_to_calendar}


# ============================================================================================ automations


async def run_automations(session: AsyncSession, now: datetime | None = None) -> int:
    """The briefings, summaries and deadline alerts the owner turned on, once per period, as notifications."""
    now = now or _now()
    sent = 0
    for row in list(
        await session.scalars(select(ProductivityPrefs).where(ProductivityPrefs.enabled.is_(True)))
    ):
        p = {**DEFAULT_PREFS, **row.data}
        tz = zone(await user_timezone(session, row.user_id))
        local = now.astimezone(tz)
        today = local.date().isoformat()
        state = dict(row.state or {})
        # ADR 0019: held during quiet hours; the proactive briefing / deadline monitors replace these when on.
        held = await hold_until(session, row.user_id, now)
        from jarvis.modules.proactive.service import enabled_kinds

        taken = await enabled_kinds(session, row.user_id)
        if (
            p["daily_briefing"]
            and "briefing" not in taken
            and local.time() >= _hm(p["briefing_time"], "08:00")
            and state.get("briefing") != today
        ):
            b = await briefing(session, row.user_id, local.date())
            body = (
                f"{len(b['events'])} event(s), {len(b['tasks_due'])} task(s) due, {len(b['overdue'])} "
                f"overdue, "
                f"{len(b['reminders'])} reminder(s)."
            )
            notify(
                session,
                row.user_id,
                f"Your briefing for {local.strftime('%d %b')}",
                source="productivity",
                deliver_after=held,
                body=body,
                link="/productivity",
            )
            state["briefing"] = today
            sent += 1
        if (
            p["weekly_summary"]
            and local.weekday() == int(p["weekly_day"])
            and local.time() >= _hm(p["weekly_time"], "18:00")
            and state.get("weekly") != today
        ):
            w = await weekly(session, row.user_id, local.date())
            notify(
                session,
                row.user_id,
                "Your weekly summary",
                source="productivity",
                deliver_after=held,
                link="/productivity",
                body=(
                    f"{len(w['completed'])} task(s) completed, {w['open']} open, {len(w['overdue'])} overdue."
                ),
            )
            state["weekly"] = today
            sent += 1
        if (
            p["deadline_alerts"]
            and "deadlines" not in taken
            and local.time() >= _hm(p["briefing_time"], "08:00")
            and state.get("deadlines") != today
        ):
            dl = await deadlines(session, row.user_id, int(p["deadline_days"] or 3))
            if dl["items"]:
                first = ", ".join(i["title"][:60] for i in dl["items"][:3])
                notify(
                    session,
                    row.user_id,
                    f"{len(dl['items'])} deadline(s) in the next {p['deadline_days']} day(s)",
                    source="productivity",
                    deliver_after=held,
                    level="warning" if dl["overdue"] else "info",
                    body=first,
                    link="/productivity",
                )
                sent += 1
            state["deadlines"] = today
        row.state = state
    await session.commit()
    return sent


async def sweeper(db: Any, every: float = 30.0) -> None:
    """Reminders and the owner's automations. Sleeps first; nothing runs at startup."""
    while True:
        await asyncio.sleep(every)
        try:
            async with db.sessionmaker() as session:
                await deliver_due(session)
            async with db.sessionmaker() as session:
                await run_automations(session)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # the database or Google may be down: try again next round
            log.warning("productivity_sweep_failed", error_type=type(exc).__name__)


async def overview(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    open_tasks = await tasks(session, user_id, "open")
    return {
        "calendar": await calendar_status(session, user_id),
        "open_tasks": len(open_tasks),
        "overdue_tasks": sum(1 for t in open_tasks if t["overdue"]),
        "active_reminders": len(await reminders(session, user_id)),
        "prefs": await prefs(session, user_id),
        "timezone": await user_timezone(session, user_id),
    }


async def erase(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    cal = await disconnect(session, user_id)
    out: dict[str, Any] = {}
    for model, name in (
        (Reminder, "reminders"),
        (Task, "tasks"),
        (ProductivityPrefs, "productivity_prefs"),
        (CalendarOAuthState, "calendar_oauth_states"),
    ):
        res = await session.execute(delete(model).where(model.user_id == user_id))
        out[name] = int(getattr(res, "rowcount", 0) or 0)
    audit.record(session, "productivity.erased", user_id, **out)
    await session.commit()
    return {**out, "calendar_disconnected": cal["disconnected"]}


async def get_task(session: AsyncSession, user_id: uuid.UUID, task_id: str) -> Task:
    return await _task(session, user_id, task_id)

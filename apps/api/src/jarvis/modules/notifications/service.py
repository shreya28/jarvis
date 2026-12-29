"""Notifications are raised by modules for real events only (never fabricated activity).

Background notifications raised during the owner's quiet hours carry `deliver_after` (ADR 0019): they stay
out of every list and count until quiet hours end, so the desktop and phone show them only then.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, time, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import ColumnElement, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from jarvis.core.errors import NotFound
from jarvis.modules.notifications.models import Notification

Level = Literal["info", "success", "warning", "error"]


def notify(
    session: AsyncSession,
    user_id: uuid.UUID,
    title: str,
    *,
    source: str,
    level: Level = "info",
    body: str | None = None,
    link: str | None = None,
    deliver_after: datetime | None = None,
) -> Notification:
    """Add to the caller's unit of work; committed with the caller's transaction."""
    if link is not None and not link.startswith("/"):
        raise ValueError("Notification links must be in-app paths")
    n = Notification(
        id=uuid.uuid4(),
        user_id=user_id,
        title=title,
        body=body,
        source=source,
        level=level,
        link=link,
        deliver_after=deliver_after,
    )
    session.add(n)
    return n


def delivered() -> ColumnElement[bool]:
    """Notifications the owner may see now: not held for quiet hours, or held until a time that has passed."""
    return or_(Notification.deliver_after.is_(None), Notification.deliver_after <= func.now())


def _hm(value: Any) -> time | None:
    m = re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)", str(value or ""))
    return time(int(m.group(1)), int(m.group(2))) if m else None


def quiet_end(settings_data: dict[str, Any], now: datetime | None = None) -> datetime | None:
    """When the owner's quiet hours end, if `now` falls inside them; None outside them or when they are off.

    Hours are the owner's local time; a window like 22:00-07:00 crosses midnight. Equal start and end means
    no window."""
    q = settings_data.get("quiet_hours") or {}
    if not q.get("enabled"):
        return None
    start, end = _hm(q.get("start")), _hm(q.get("end"))
    if start is None or end is None or start == end:
        return None
    try:
        tz = ZoneInfo(str(settings_data.get("timezone") or "Asia/Kolkata"))
    except (ZoneInfoNotFoundError, ValueError):
        tz = ZoneInfo("Asia/Kolkata")
    local = (now or datetime.now(UTC)).astimezone(tz)
    t = local.time().replace(second=0, microsecond=0)
    if start < end:
        inside = start <= t < end
        end_day = local.date()
    else:  # crosses midnight
        inside = t >= start or t < end
        end_day = local.date() + timedelta(days=1) if t >= start else local.date()
    if not inside:
        return None
    return datetime.combine(end_day, end, tzinfo=tz).astimezone(UTC)


async def hold_until(
    session: AsyncSession, user_id: uuid.UUID, now: datetime | None = None
) -> datetime | None:
    """The end of the owner's quiet hours if they are in them now, for background notifications."""
    from jarvis.modules.settings.models import UserSettings

    row = await session.get(UserSettings, user_id)
    return quiet_end(row.data if row else {}, now)


async def list_for(
    session: AsyncSession, user_id: uuid.UUID, *, unread_only: bool, limit: int
) -> list[Notification]:
    q = select(Notification).where(Notification.user_id == user_id, delivered())
    if unread_only:
        q = q.where(Notification.read_at.is_(None))
    q = q.order_by(Notification.created_at.desc(), Notification.id).limit(limit)
    return list((await session.execute(q)).scalars())


async def unread_count(session: AsyncSession, user_id: uuid.UUID) -> int:
    q = select(func.count()).where(
        Notification.user_id == user_id, Notification.read_at.is_(None), delivered()
    )
    return int((await session.execute(q)).scalar_one())


async def mark_read(session: AsyncSession, user_id: uuid.UUID, notification_id: uuid.UUID) -> None:
    result = await session.execute(
        update(Notification)
        .where(Notification.id == notification_id, Notification.user_id == user_id)
        .values(read_at=func.coalesce(Notification.read_at, datetime.now(UTC)))
    )
    if not result.rowcount:  # type: ignore[attr-defined]
        raise NotFound("Notification not found.")
    await session.commit()


async def mark_all_read(session: AsyncSession, user_id: uuid.UUID) -> int:
    result = await session.execute(
        update(Notification)
        .where(Notification.user_id == user_id, Notification.read_at.is_(None), delivered())
        .values(read_at=datetime.now(UTC))
    )
    await session.commit()
    return int(result.rowcount or 0)  # type: ignore[attr-defined]

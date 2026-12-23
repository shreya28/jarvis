"""Notifications are raised by modules for real events only (never fabricated activity)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import func, select, update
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
) -> Notification:
    """Add to the caller's unit of work; committed with the caller's transaction."""
    if link is not None and not link.startswith("/"):
        raise ValueError("Notification links must be in-app paths")
    n = Notification(
        id=uuid.uuid4(), user_id=user_id, title=title, body=body, source=source, level=level, link=link
    )
    session.add(n)
    return n


async def list_for(
    session: AsyncSession, user_id: uuid.UUID, *, unread_only: bool, limit: int
) -> list[Notification]:
    q = select(Notification).where(Notification.user_id == user_id)
    if unread_only:
        q = q.where(Notification.read_at.is_(None))
    q = q.order_by(Notification.created_at.desc(), Notification.id).limit(limit)
    return list((await session.execute(q)).scalars())


async def unread_count(session: AsyncSession, user_id: uuid.UUID) -> int:
    q = select(func.count()).where(Notification.user_id == user_id, Notification.read_at.is_(None))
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
        .where(Notification.user_id == user_id, Notification.read_at.is_(None))
        .values(read_at=datetime.now(UTC))
    )
    await session.commit()
    return int(result.rowcount or 0)  # type: ignore[attr-defined]

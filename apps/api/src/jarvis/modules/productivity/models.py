"""Productivity tables (ADR 0017): Google Calendar access (its own consent, separate from Gmail), tasks,
reminders
and the owner's productivity preferences. Briefings and summaries are computed, not stored; the ones the owner
schedules arrive as local notifications.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Index, Integer, LargeBinary, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from jarvis.db.base import Base


def _now() -> Any:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


def _owner() -> Any:
    return mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )


class CalendarAccount(Base):
    """Google Calendar access for one owner. Tokens are sealed like Gmail's (AES-GCM, key from the secret)."""

    __tablename__ = "calendar_accounts"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    email: Mapped[str] = mapped_column(String(320), nullable=False, default="")
    calendar_timezone: Mapped[str | None] = mapped_column(String(60))
    scopes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    refresh_token: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    access_token: Mapped[bytes | None] = mapped_column(LargeBinary)
    access_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="connected")  # | reconnect
    connected_at: Mapped[datetime] = _now()
    last_error: Mapped[str | None] = mapped_column(String(300))


class CalendarOAuthState(Base):
    """A pending "Connect Google Calendar": state hash, owner and sealed PKCE verifier. Single use, 10
    minutes."""

    __tablename__ = "calendar_oauth_states"

    state_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = _owner()
    verifier: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[datetime] = _now()


class Task(Base):
    __tablename__ = "tasks"
    __table_args__ = (Index("ix_tasks_user_status_due", "user_id", "status", "due_on"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = _owner()
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="open")  # open | doing | done
    priority: Mapped[str] = mapped_column(String(8), nullable=False, default="normal")  # low | normal | high
    due_on: Mapped[date | None] = mapped_column(Date)
    estimate_minutes: Mapped[int | None] = mapped_column(Integer)
    project: Mapped[str | None] = mapped_column(String(120))  # a free label the owner groups tasks by
    source: Mapped[str] = mapped_column(
        String(20), nullable=False, default="owner"
    )  # owner|agent|email|career
    source_ref: Mapped[str | None] = mapped_column(String(200))  # e.g. "mail:<gmail id>"
    scheduled_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    scheduled_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    calendar_event_id: Mapped[str | None] = mapped_column(String(200))
    created_by: Mapped[str] = mapped_column(String(40), nullable=False, default="owner")
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class Reminder(Base):
    """A local reminder: a notification in JARVIS at `remind_at`, repeating only if the owner set it to."""

    __tablename__ = "reminders"
    __table_args__ = (Index("ix_reminders_due", "status", "remind_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = _owner()
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    remind_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    repeat: Mapped[str] = mapped_column(
        String(10), nullable=False, default="none"
    )  # none|daily|weekdays|weekly
    status: Mapped[str] = mapped_column(
        String(10), nullable=False, default="active"
    )  # active | done | cancelled
    task_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tasks.id", ondelete="SET NULL")
    )
    last_delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deliveries: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_by: Mapped[str] = mapped_column(String(40), nullable=False, default="owner")
    created_at: Mapped[datetime] = _now()


class ProductivityPrefs(Base):
    """Working hours for scheduling, and the background automations the owner turned on (all off by default).
    `data`: work_start, work_end ("09:00"), work_days ([0..6], Monday = 0), daily_briefing (bool),
    briefing_time ("08:00"), weekly_summary (bool), weekly_day (0..6), weekly_time, deadline_alerts (bool),
    deadline_days (int). `state` records when each automation last ran so it runs once per period."""

    __tablename__ = "productivity_prefs"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    state: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)  # any automation on
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

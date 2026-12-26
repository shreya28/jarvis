"""Computer use (Phase 10, ADR 0011): the owner's switch, sessions and every action with its evidence."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from jarvis.db.base import Base


def _now() -> Any:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class ComputerProfile(Base):
    """One per owner: whether computer use is on, and the workspace project used as the computer folder."""

    __tablename__ = "computer_profiles"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspace_projects.id", ondelete="SET NULL"), nullable=True
    )
    updated_at: Mapped[datetime] = _now()


class ComputerSession(Base):
    __tablename__ = "computer_sessions"
    __table_args__ = (Index("ix_computer_sessions_user", "user_id", "started_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")  # active | ended
    started_at: Mapped[datetime] = _now()
    last_action_at: Mapped[datetime] = _now()
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    end_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    actions: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")


class ComputerAction(Base):
    """One tool call against the computer: what was asked, the decision, before/after and verification."""

    __tablename__ = "computer_actions"
    __table_args__ = (
        Index("ix_computer_actions_user_time", "user_id", "created_at"),
        Index("ix_computer_actions_session", "session_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("computer_sessions.id", ondelete="SET NULL"), nullable=True
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    actor: Mapped[str] = mapped_column(String(40), nullable=False)
    tool: Mapped[str] = mapped_column(String(60), nullable=False)
    target: Mapped[str] = mapped_column(String(16), nullable=False)  # browser | desktop | files | command
    arguments: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    level: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)  # done | failed | refused
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    observation: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)  # state after
    verified: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    verification: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    # File name under the screens folder (computer.service.screens_dir).
    screenshot: Mapped[str | None] = mapped_column(String(200), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = _now()

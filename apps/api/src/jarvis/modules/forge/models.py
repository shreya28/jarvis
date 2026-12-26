"""JARVIS Forge (Phase 9): builds, their milestones and the execution timeline. See ADR 0010.

A build turns the owner's requirements into a working project inside a workspace project, stage by stage:
specification → architecture → milestones → (owner approves the plan) → structure → per milestone
implement → test → review → fix → docs → checkpoint → security review. Every stage commits before the next
starts, so the database is the checkpoint and a crashed build resumes at its current stage.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, SmallInteger, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from jarvis.db.base import Base

# planning: Architect is working · awaiting_approval: the owner must approve the plan · building: structure
# and milestones · needs_attention: stopped, the owner may retry · completed · failed · cancelled
BUILD_STATUSES = (
    "planning",
    "awaiting_approval",
    "building",
    "needs_attention",
    "completed",
    "failed",
    "cancelled",
)
ACTIVE_STATUSES = ("planning", "building")
STAGES = (
    "specification",
    "architecture",
    "milestones",
    "plan_review",
    "structure",
    "implement",
    "test",
    "review",
    "fix",
    "docs",
    "checkpoint",
    "security",
    "done",
)
MILESTONE_STATUSES = ("pending", "in_progress", "done", "failed")
EVENT_KINDS = ("stage", "turn", "test", "review", "checkpoint", "approval", "error", "note")


def _now() -> Any:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class ForgeBuild(Base):
    __tablename__ = "forge_builds"
    __table_args__ = (
        Index("ix_forge_builds_user_created", "user_id", "created_at"),
        Index("ix_forge_builds_status_lease", "status", "lease_expires_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspace_projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    requirements: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="planning")
    stage: Mapped[str] = mapped_column(String(20), nullable=False, default="specification")
    spec: Mapped[str | None] = mapped_column(Text)
    architecture: Mapped[str | None] = mapped_column(Text)
    test_command: Mapped[str | None] = mapped_column(String(200))
    plan_source: Mapped[str | None] = mapped_column(String(16))  # model | fallback
    plan_feedback: Mapped[str | None] = mapped_column(Text)  # the owner's revision request, if any
    revisions: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0, server_default="0")
    approved_hash: Mapped[str | None] = mapped_column(String(64))  # the exact plan the owner approved
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    current_milestone: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default="0"
    )
    git_available: Mapped[bool | None] = mapped_column(Boolean)
    model_chain: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    error: Mapped[str | None] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)
    security: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_owner: Mapped[str | None] = mapped_column(String(120))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resumed_count: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0, server_default="0")


class ForgeMilestone(Base):
    __tablename__ = "forge_milestones"
    __table_args__ = (Index("ix_forge_milestones_build", "build_id", "position", unique=True),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    build_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("forge_builds.id", ondelete="CASCADE"), nullable=False
    )
    position: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    goal: Mapped[str] = mapped_column(Text, nullable=False)
    roles: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    acceptance: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    round: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default="0"
    )  # fix rounds
    done_roles: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)  # within this round
    history: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)  # per round
    report: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # the mandatory checkpoint report
    commit: Mapped[str | None] = mapped_column(String(64))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ForgeEvent(Base):
    __tablename__ = "forge_events"
    __table_args__ = (Index("ix_forge_events_build_time", "build_id", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    build_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("forge_builds.id", ondelete="CASCADE"), nullable=False
    )
    milestone: Mapped[int | None] = mapped_column(SmallInteger)  # position, if the event belongs to one
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    stage: Mapped[str] = mapped_column(String(20), nullable=False)
    role: Mapped[str | None] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    command_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspace_commands.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = _now()

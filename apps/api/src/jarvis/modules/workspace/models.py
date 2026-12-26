"""Workspace projects, file history and command runs (Phase 8, ADR 0009).

A project is a folder on disk (its current files). Every change JARVIS makes, or notices, is recorded in
`workspace_file_versions` with the full new content, so the timeline can show who changed what and any
version can be restored. A deletion is a version with `deleted = true`, so it can be undone.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from jarvis.db.base import Base

ACTORS_FIXED = ("owner", "command", "external")  # plus agent names
COMMAND_STATUSES = ("running", "succeeded", "failed", "timed_out", "refused")


def _now() -> Any:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class WorkspaceProject(Base):
    __tablename__ = "workspace_projects"
    __table_args__ = (Index("ix_workspace_projects_user", "user_id", "updated_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


class FileVersion(Base):
    __tablename__ = "workspace_file_versions"
    __table_args__ = (
        UniqueConstraint("project_id", "path", "version", name="uq_workspace_file_version"),
        Index("ix_workspace_versions_project_time", "project_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspace_projects.id", ondelete="CASCADE"), nullable=False
    )
    path: Mapped[str] = mapped_column(String(400), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    deleted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    # created | edited | deleted | renamed | restored
    operation: Mapped[str] = mapped_column(String(16), nullable=False)
    # "owner", "command", "external" or an agent name
    actor: Mapped[str] = mapped_column(String(40), nullable=False)
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agent_runs.id", ondelete="SET NULL")
    )
    command_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspace_commands.id", ondelete="SET NULL")
    )
    note: Mapped[str | None] = mapped_column(String(200))  # e.g. "renamed from a.py"
    created_at: Mapped[datetime] = _now()


class CommandRun(Base):
    __tablename__ = "workspace_commands"
    __table_args__ = (Index("ix_workspace_commands_project_time", "project_id", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspace_projects.id", ondelete="CASCADE"), nullable=False
    )
    command: Mapped[str] = mapped_column(String(500), nullable=False)
    actor: Mapped[str] = mapped_column(String(40), nullable=False)
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agent_runs.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="running")
    exit_code: Mapped[int | None] = mapped_column(Integer)
    output: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    truncated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = _now()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

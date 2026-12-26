"""Gmail (Phase 11, ADR 0012): the connected account, cached message triage, drafts and follow-ups.

Kept to the minimum (DPDP): headers, Gmail's snippet and JARVIS's own analysis. Bodies of received mail are
never stored; only drafts the owner or an agent wrote. Disconnecting deletes all of it.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from jarvis.db.base import Base


def _now() -> Any:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


def _owner() -> Any:
    return mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)


class MailAccount(Base):
    __tablename__ = "mail_accounts"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    scopes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # AES-GCM under a key derived from JARVIS_SECRET_KEY; never returned by the API.
    refresh_token: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    access_token: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    access_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="connected")  # | reconnect
    connected_at: Mapped[datetime] = _now()
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(300), nullable=True)


class MailOAuthState(Base):
    """A pending "Connect Gmail": the state's hash, owner and PKCE verifier. Single use, 10 minutes."""

    __tablename__ = "mail_oauth_states"

    state_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = _owner()
    verifier: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)  # sealed like the tokens
    created_at: Mapped[datetime] = _now()


class MailMessage(Base):
    __tablename__ = "mail_messages"
    __table_args__ = (
        UniqueConstraint("user_id", "gmail_id", name="uq_mail_messages_user_gmail"),
        Index("ix_mail_messages_user_time", "user_id", "received_at"),
        Index("ix_mail_messages_thread", "user_id", "thread_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = _owner()
    gmail_id: Mapped[str] = mapped_column(String(64), nullable=False)
    thread_id: Mapped[str] = mapped_column(String(64), nullable=False)
    message_id_header: Mapped[str | None] = mapped_column(String(500), nullable=True)
    from_name: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    from_addr: Mapped[str] = mapped_column(String(320), nullable=False, default="")
    to_addrs: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    cc_addrs: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    subject: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    snippet: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    labels: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    from_me: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    unread: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    category: Mapped[str] = mapped_column(String(20), nullable=False, default="other")
    priority: Mapped[str] = mapped_column(String(8), nullable=False, default="normal")
    score: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reasons: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    deadlines: Mapped[list[dict[str, str]]] = mapped_column(JSONB, nullable=False, default=list)
    next_deadline: Mapped[date | None] = mapped_column(Date, nullable=True)
    needs_reply: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    analysed_at: Mapped[datetime] = _now()


class MailDraft(Base):
    __tablename__ = "mail_drafts"
    __table_args__ = (Index("ix_mail_drafts_user", "user_id", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = _owner()
    gmail_draft_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    thread_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    to_addrs: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    subject: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    in_reply_to: Mapped[str | None] = mapped_column(String(500), nullable=True)
    references: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="draft")  # | sent | discarded
    created_by: Mapped[str] = mapped_column(String(40), nullable=False, default="owner")
    run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = _now()
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sent_message_id: Mapped[str | None] = mapped_column(String(64), nullable=True)


class MailFollowUp(Base):
    __tablename__ = "mail_follow_ups"
    __table_args__ = (Index("ix_mail_follow_ups_due", "status", "due_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = _owner()
    thread_id: Mapped[str] = mapped_column(String(64), nullable=False)
    subject: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    note: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="open")  # | done | replied
    created_by: Mapped[str] = mapped_column(String(40), nullable=False, default="owner")
    created_at: Mapped[datetime] = _now()
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

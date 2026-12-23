from __future__ import annotations

import uuid
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from jarvis.modules.audit.models import AuditEvent


def record(session: AsyncSession, action: str, user_id: uuid.UUID | None, **detail: Any) -> None:
    """Add an audit row to the current unit of work (committed with the caller's transaction)."""
    request_id = structlog.contextvars.get_contextvars().get("request_id")
    session.add(AuditEvent(action=action, user_id=user_id, detail=detail, request_id=request_id))

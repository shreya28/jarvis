"""Activity history = the owner's audit trail, rendered for humans. Read-only."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import select

from jarvis.core.deps import CurrentUser, SessionDep
from jarvis.modules.audit.models import AuditEvent

router = APIRouter(prefix="/activity", tags=["activity"])

# action -> (category, human label). Unknown actions fall back to the raw action name.
LABELS: dict[str, tuple[str, str]] = {
    "auth.register": ("security", "Owner account created"),
    "auth.login": ("security", "Signed in"),
    "auth.login_failed": ("security", "Failed sign-in attempt"),
    "auth.logout": ("security", "Signed out"),
    "auth.logout_all": ("security", "Signed out of all sessions"),
    "auth.session_revoked": ("security", "Session revoked"),
    "auth.refresh_reuse_detected": ("security", "Suspicious token reuse blocked"),
    "settings.update": ("settings", "Settings updated"),
}


class ActivityItem(BaseModel):
    id: int
    action: str
    category: str
    label: str
    detail: dict[str, Any]
    request_id: str | None
    created_at: datetime


class ActivityPage(BaseModel):
    items: list[ActivityItem]
    next_before: int | None


@router.get("", response_model=ActivityPage)
async def list_activity(
    user: CurrentUser,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    before: Annotated[int | None, Query(ge=1, description="Return items with id < before")] = None,
    category: str | None = None,
) -> ActivityPage:
    q = select(AuditEvent).where(AuditEvent.user_id == user.id)
    if before is not None:
        q = q.where(AuditEvent.id < before)
    if category:
        actions = [a for a, (c, _) in LABELS.items() if c == category]
        q = q.where(
            AuditEvent.action.in_(actions) if actions else AuditEvent.action.startswith(category + ".")
        )
    rows = list((await session.execute(q.order_by(AuditEvent.id.desc()).limit(limit + 1))).scalars())
    more = len(rows) > limit
    rows = rows[:limit]
    items = []
    for r in rows:
        cat, label = LABELS.get(r.action, (r.action.split(".", 1)[0], r.action))
        items.append(
            ActivityItem(
                id=r.id,
                action=r.action,
                category=cat,
                label=label,
                detail=r.detail,
                request_id=r.request_id,
                created_at=r.created_at,
            )
        )
    return ActivityPage(items=items, next_before=rows[-1].id if more and rows else None)

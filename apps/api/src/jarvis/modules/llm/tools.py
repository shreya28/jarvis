"""Tools the model may call during a conversation.

Phase 3 ships only level-1 tools: read-only, scoped to the signed-in owner, no side effects.
Tools that change anything (send, buy, delete, write) arrive with the permission gateway in Phase 6
and will always require the owner's approval.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from jarvis.modules.audit.models import AuditEvent
from jarvis.modules.notifications.models import Notification


@dataclass(slots=True)
class ToolContext:
    session: AsyncSession
    user_id: uuid.UUID
    timezone: str
    embedder: Any = None  # memory.embeddings.Embedder; None means full-text memory search only


ToolFn = Callable[[ToolContext, dict[str, Any]], Awaitable[dict[str, Any]]]


@dataclass(frozen=True, slots=True)
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    level: int
    fn: ToolFn

    def schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {"name": self.name, "description": self.description, "parameters": self.parameters},
        }


async def _current_time(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    tz_name = str(args.get("timezone") or ctx.timezone)
    try:
        tz = ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError):
        return {"error": f"Unknown time zone '{tz_name}'"}
    now = datetime.now(tz)
    return {"timezone": tz_name, "iso": now.isoformat(timespec="seconds"), "weekday": now.strftime("%A")}


async def _recent_activity(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    limit = max(1, min(int(args.get("limit") or 10), 25))
    rows = (
        await ctx.session.execute(
            select(AuditEvent.action, AuditEvent.created_at)
            .where(AuditEvent.user_id == ctx.user_id)
            .order_by(AuditEvent.id.desc())
            .limit(limit)
        )
    ).all()
    return {"events": [{"action": a, "at": t.astimezone(UTC).isoformat(timespec="seconds")} for a, t in rows]}


async def _unread_notifications(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    rows = (
        await ctx.session.execute(
            select(Notification.title, Notification.level, Notification.created_at)
            .where(Notification.user_id == ctx.user_id, Notification.read_at.is_(None))
            .order_by(Notification.created_at.desc())
            .limit(10)
        )
    ).all()
    total = (
        await ctx.session.execute(
            select(func.count()).where(Notification.user_id == ctx.user_id, Notification.read_at.is_(None))
        )
    ).scalar_one()
    return {
        "unread": int(total),
        "latest": [{"title": t, "level": lv, "at": c.isoformat(timespec="seconds")} for t, lv, c in rows],
    }


async def _search_memory(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    from jarvis.modules.memory.service import search_episodes, search_memories  # avoid an import cycle

    query = str(args.get("query") or "").strip()[:300]
    if not query:
        return {"error": "query is required"}
    hits = await search_memories(ctx.session, ctx.embedder, ctx.user_id, query, limit=6)
    episodes = (
        await search_episodes(ctx.session, ctx.user_id, query, limit=4)
        if args.get("include_conversations")
        else []
    )
    return {
        "memories": [
            {
                "kind": h.item.kind,
                "subject": h.item.subject,
                "content": h.item.content,
                "updated": h.item.updated_at.date().isoformat(),
            }
            for h in hits
        ],
        "conversation_excerpts": [
            {
                "conversation": e.conversation_title,
                "role": e.role,
                "excerpt": e.snippet,
                "date": e.created_at.date().isoformat(),
            }
            for e in episodes
        ],
    }


TOOLS: dict[str, Tool] = {
    t.name: t
    for t in (
        Tool(
            "get_current_time",
            "Get the current date and time. Uses the owner's time zone unless another IANA zone is given.",
            {
                "type": "object",
                "properties": {"timezone": {"type": "string", "description": "IANA zone, e.g. Asia/Kolkata"}},
            },
            1,
            _current_time,
        ),
        Tool(
            "get_recent_activity",
            "List the owner's most recent JARVIS activity (sign-ins, settings changes). Read-only.",
            {"type": "object", "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 25}}},
            1,
            _recent_activity,
        ),
        Tool(
            "search_memory",
            "Search what you remember about the owner (long-term memory), and optionally past conversations. "
            "Use it when the owner refers to something they told you before. Read-only.",
            {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "What to look for, in a few words"},
                    "include_conversations": {"type": "boolean", "description": "Also search past messages"},
                },
                "required": ["query"],
            },
            1,
            _search_memory,
        ),
        Tool(
            "get_unread_notifications",
            "Count and list the owner's unread JARVIS notifications. Read-only.",
            {"type": "object", "properties": {}},
            1,
            _unread_notifications,
        ),
    )
}


def tool_schemas() -> list[dict[str, Any]]:
    return [t.schema() for t in TOOLS.values()]


async def run_tool(ctx: ToolContext, name: str, raw_args: str) -> tuple[bool, dict[str, Any]]:
    tool = TOOLS.get(name)
    if tool is None:
        return False, {"error": f"Unknown tool '{name}'"}
    try:
        args = json.loads(raw_args) if raw_args.strip() else {}
        if not isinstance(args, dict):
            raise ValueError("arguments must be an object")
    except (json.JSONDecodeError, ValueError) as exc:
        return False, {"error": f"Invalid arguments: {exc}"}
    try:
        return True, await tool.fn(ctx, args)
    except Exception as exc:  # a failing tool must never crash the conversation
        return False, {"error": f"Tool failed: {type(exc).__name__}"}

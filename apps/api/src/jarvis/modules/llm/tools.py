"""Tools the model (in chat) and the agents may call.

Every tool has a permission level:
  L1 read-only · L2 reversible change · L3 destructive or sensitive · L4 financial or external submission.
Chat only ever gets L1 tools. Agents reach every tool through the permission gateway
(jarvis.modules.agents.gateway), which decides whether it runs, needs the owner's approval, or is refused.
`run_tool` refuses anything above the level its caller was cleared for, so nothing can skip the gateway.

A tool whose integration does not exist yet carries `blocked` (why, and which phase builds it): it is
listed so agents can say what they would do, but the gateway refuses to run it.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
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
    actor: str = "chat"  # "chat" or the agent's name, recorded with anything a tool changes


ToolFn = Callable[[ToolContext, dict[str, Any]], Awaitable[dict[str, Any]]]


def _no_summary(args: dict[str, Any]) -> str:
    return ""


@dataclass(frozen=True, slots=True)
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    level: int
    fn: ToolFn
    summarize: Callable[[dict[str, Any]], str] = _no_summary  # plain-words description for approvals
    blocked: str | None = None  # why it cannot run yet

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


async def _find_procedure(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    """The owner's saved step-by-step procedures whose name or description mentions the query."""
    from jarvis.modules.memory.models import Procedure

    q = " ".join(str(args.get("query") or "").split())[:80]
    stmt = select(Procedure).where(Procedure.user_id == ctx.user_id)
    if q:
        like = f"%{q.replace('%', '').replace('_', '')}%"
        stmt = stmt.where(Procedure.name.ilike(like) | Procedure.description.ilike(like))
    rows = list((await ctx.session.execute(stmt.order_by(Procedure.updated_at.desc()).limit(5))).scalars())
    return {
        "procedures": [
            {"name": p.name, "description": p.description, "steps": p.steps, "version": p.version}
            for p in rows
        ],
        "note": "Follow the owner's procedure when one fits the task."
        if rows
        else "No saved procedure matches.",
    }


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
    from jarvis.modules.memory.service import (  # avoid an import cycle
        Filters,
        items_for_named_entities,
        search_episodes,
        search_memories,
    )

    query = str(args.get("query") or "").strip()[:300]
    if not query:
        return {"error": "query is required"}

    def _day(name: str) -> datetime | None:
        raw = str(args.get(name) or "").strip()
        try:
            return datetime.combine(date.fromisoformat(raw), datetime.min.time(), tzinfo=UTC) if raw else None
        except ValueError:
            return None

    after, before = _day("learned_after"), _day("learned_before")
    filters = Filters(learned_from=after, learned_to=before + timedelta(days=1) if before else None)
    hits = await search_memories(ctx.session, ctx.embedder, ctx.user_id, query, limit=6, filters=filters)
    if not hits and not (after or before):  # a name alone ("Priya") may not match words or meaning
        named = await items_for_named_entities(ctx.session, ctx.user_id, query, limit=6)
    else:
        named = []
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
                "learned": h.item.created_at.date().isoformat(),
                "updated": h.item.updated_at.date().isoformat(),
                **({"date": h.item.happened_on.isoformat()} if h.item.happened_on else {}),
            }
            for h in hits
        ]
        + [
            {
                "kind": i.kind,
                "subject": i.subject,
                "content": i.content,
                "learned": i.created_at.date().isoformat(),
                "updated": i.updated_at.date().isoformat(),
                **({"date": i.happened_on.isoformat()} if i.happened_on else {}),
            }
            for i in named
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


def _s(args: dict[str, Any], key: str, limit: int = 120) -> str:
    return " ".join(str(args.get(key) or "").split())[:limit]


async def _remember(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    from jarvis.modules.memory.models import MEMORY_KINDS
    from jarvis.modules.memory.service import SensitiveData, save_memory

    kind = str(args.get("kind") or "fact")
    if kind not in MEMORY_KINDS:
        return {"error": f"kind must be one of {', '.join(MEMORY_KINDS)}"}
    try:
        result = await save_memory(
            ctx.session,
            user_id=ctx.user_id,
            kind=kind,
            subject=_s(args, "subject"),
            content=_s(args, "content", 1000),
            source="agent",
            reason=f"Saved by the {ctx.actor} agent",
        )
    except SensitiveData as exc:
        return {"error": exc.detail}
    except ValueError as exc:
        return {"error": str(exc)}
    await ctx.session.commit()
    return {"saved": result.outcome, "id": str(result.item.id), "subject": result.item.subject}


async def _forget_memory(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    from jarvis.modules.memory.models import MemoryItem
    from jarvis.modules.memory.service import normalize_subject, prune_entities

    subject = normalize_subject(_s(args, "subject"))
    items = list(
        (
            await ctx.session.execute(
                select(MemoryItem).where(MemoryItem.user_id == ctx.user_id, MemoryItem.subject == subject)
            )
        ).scalars()
    )
    if not items:
        return {"deleted": 0, "note": f"No memory about '{subject}'."}
    for item in items:
        await ctx.session.delete(item)
    await ctx.session.flush()
    await prune_entities(ctx.session, ctx.user_id)
    await ctx.session.commit()
    return {"deleted": len(items), "subject": subject}


async def _create_reminder(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    from jarvis.modules.memory.service import sensitive_reason

    title, body = _s(args, "title", 200), _s(args, "body", 2000)
    if not title:
        return {"error": "title is required"}
    if sensitive_reason(f"{title} {body}"):
        return {"error": "Refused: reminders may not contain passwords, PINs, OTPs or account numbers."}
    note = Notification(user_id=ctx.user_id, level="info", title=title, body=body or None, source="agents")
    ctx.session.add(note)
    await ctx.session.commit()
    return {
        "created": True,
        "id": str(note.id),
        "title": title,
        "note": "Shown in notifications now. JARVIS cannot schedule it for a later time yet.",
    }


async def _save_procedure(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    from jarvis.modules.memory.procedures import save_procedure
    from jarvis.modules.memory.service import SensitiveData

    steps = [" ".join(str(x).split())[:500] for x in (args.get("steps") or []) if str(x).strip()][:50]
    if not steps:
        return {"error": "steps are required"}
    try:
        proc, changed = await save_procedure(
            ctx.session,
            ctx.user_id,
            name=_s(args, "name", 80),
            description=_s(args, "description", 2000),
            steps=steps,
        )
    except SensitiveData as exc:
        return {"error": exc.detail}
    except ValueError as exc:
        return {"error": str(exc)}
    await ctx.session.commit()
    return {"saved": changed, "name": proc.name, "version": proc.version}


async def _unavailable(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:  # never reached: gateway
    return {"error": "This integration is not connected."}


def _blocked(name: str, description: str, level: int, why: str, props: dict[str, Any]) -> Tool:
    return Tool(
        name,
        description,
        {"type": "object", "properties": props},
        level,
        _unavailable,
        summarize=lambda a: f"{name}: {json.dumps(a, ensure_ascii=False)[:200]}",
        blocked=why,
    )


_TEXT = {"type": "string"}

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
                    "learned_after": {
                        "type": "string",
                        "description": "YYYY-MM-DD: only memories you were told on or after this day",
                    },
                    "learned_before": {
                        "type": "string",
                        "description": "YYYY-MM-DD: only memories you were told on or before this day",
                    },
                },
                "required": ["query"],
            },
            1,
            _search_memory,
        ),
        Tool(
            "find_procedure",
            "Look up the owner's saved step-by-step procedures (how they like something done). Read-only.",
            {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "words from the task, e.g. 'weekly review'"}
                },
            },
            1,
            _find_procedure,
        ),
        Tool(
            "get_unread_notifications",
            "Count and list the owner's unread JARVIS notifications. Read-only.",
            {"type": "object", "properties": {}},
            1,
            _unread_notifications,
        ),
        # ---- L2: reversible changes (the owner can undo them on the Memory or Notifications page)
        Tool(
            "remember",
            "Save a lasting fact about the owner to long-term memory (same kind + subject updates it).",
            {
                "type": "object",
                "properties": {
                    "kind": {
                        "type": "string",
                        "description": "fact, preference, person, project, decision, goal…",
                    },
                    "subject": {"type": "string", "description": "short label, e.g. 'deep work time'"},
                    "content": {"type": "string", "description": "one sentence, e.g. 'Prefers mornings.'"},
                },
                "required": ["subject", "content"],
            },
            2,
            _remember,
            summarize=lambda a: f"Remember “{_s(a, 'subject')}: {_s(a, 'content')}”",
        ),
        Tool(
            "create_reminder",
            "Create a reminder for the owner. It appears in JARVIS notifications straight away; "
            "reminders at a set time are not available yet, so never say it will appear later.",
            {
                "type": "object",
                "properties": {"title": _TEXT, "body": _TEXT},
                "required": ["title"],
            },
            2,
            _create_reminder,
            summarize=lambda a: f"Create the reminder “{_s(a, 'title')}”",
        ),
        Tool(
            "save_procedure",
            "Save a named step-by-step procedure (how the owner likes something done).",
            {
                "type": "object",
                "properties": {
                    "name": _TEXT,
                    "description": _TEXT,
                    "steps": {"type": "array", "items": _TEXT},
                },
                "required": ["name", "steps"],
            },
            2,
            _save_procedure,
            summarize=lambda a: f"Save the procedure “{_s(a, 'name')}”",
        ),
        # ---- L3: destructive
        Tool(
            "forget_memory",
            "Permanently delete the owner's memory about a subject. Needs the owner's approval.",
            {"type": "object", "properties": {"subject": _TEXT}, "required": ["subject"]},
            3,
            _forget_memory,
            summarize=lambda a: f"Permanently delete the memory about “{_s(a, 'subject')}”",
        ),
        # ---- Integrations that are not built yet: listed honestly, refused by the gateway.
        _blocked("web_search", "Search the web.", 1, "Web research arrives in Phase 16.", {"query": _TEXT}),
        _blocked(
            "open_web_page",
            "Open and read a web page.",
            1,
            "Browser automation arrives in Phase 10.",
            {"url": _TEXT},
        ),
        _blocked(
            "desktop_action",
            "Act on the desktop.",
            3,
            "Desktop control arrives in Phase 10.",
            {"action": _TEXT},
        ),
        _blocked(
            "send_email",
            "Send an email.",
            4,
            "Gmail is not connected (Phase 11, needs your Google consent).",
            {"to": _TEXT, "subject": _TEXT, "body": _TEXT},
        ),
        _blocked(
            "github_create_issue",
            "Open a GitHub issue.",
            3,
            "GitHub is not connected (Phase 12, needs a GitHub App).",
            {"repo": _TEXT, "title": _TEXT, "body": _TEXT},
        ),
        _blocked(
            "finance_summary",
            "Summarise spending from imported statements.",
            1,
            "Statement import arrives in Phase 13.",
            {"period": _TEXT},
        ),
        _blocked(
            "place_order",
            "Place a food or grocery order.",
            4,
            "No authorised Swiggy/Blinkit API is available (Phase 14).",
            {"store": _TEXT, "items": {"type": "array", "items": _TEXT}},
        ),
        _blocked(
            "submit_job_application",
            "Submit a job application.",
            4,
            "Career tools arrive in Phase 15; applications always need your approval.",
            {"job_url": _TEXT},
        ),
    )
}


def tool_schemas(names: list[str] | None = None, max_level: int = 1) -> list[dict[str, Any]]:
    """Schemas offered to a model: chat gets runnable L1 tools; agents get their own list."""
    if names is None:
        return [t.schema() for t in TOOLS.values() if t.level <= max_level and t.blocked is None]
    return [TOOLS[n].schema() for n in names if n in TOOLS]


def parse_args(raw_args: str) -> dict[str, Any]:
    args = json.loads(raw_args) if raw_args.strip() else {}
    if not isinstance(args, dict):
        raise ValueError("arguments must be an object")
    return args


async def run_tool(
    ctx: ToolContext, name: str, raw_args: str, *, cleared_level: int = 1
) -> tuple[bool, dict[str, Any]]:
    """Run a tool. `cleared_level` is the highest level the caller is allowed to run: 1 for chat; the
    gateway passes the tool's own level only after it has authorised (or the owner approved) the call."""
    tool = TOOLS.get(name)
    if tool is None:
        return False, {"error": f"Unknown tool '{name}'"}
    if tool.blocked is not None:
        return False, {"error": f"Not available: {tool.blocked}"}
    if tool.level > cleared_level:
        return False, {"error": f"'{name}' changes things and must go through the permission gateway."}
    try:
        args = parse_args(raw_args)
    except (json.JSONDecodeError, ValueError) as exc:
        return False, {"error": f"Invalid arguments: {exc}"}
    try:
        return True, await tool.fn(ctx, args)
    except Exception as exc:  # a failing tool must never crash the conversation
        return False, {"error": f"Tool failed: {type(exc).__name__}"}

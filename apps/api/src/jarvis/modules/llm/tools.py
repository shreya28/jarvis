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
from jarvis.modules.notifications.service import delivered


@dataclass(slots=True)
class ToolContext:
    session: AsyncSession
    user_id: uuid.UUID
    timezone: str
    embedder: Any = None  # memory.embeddings.Embedder; None means full-text memory search only
    actor: str = "chat"  # "chat" or the agent's name, recorded with anything a tool changes
    # Workspace (Phase 8): set when an agent run was started from a project.
    project_id: uuid.UUID | None = None
    run_id: uuid.UUID | None = None
    workspace: Any = None  # workspace.commands.RunnerConfig
    # The level this call was cleared at by the gateway (or the owner's approval); set by run_tool. Tools
    # whose risk depends on the real target (computer use) re-check against it at the moment of acting.
    cleared_level: int = 1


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
    # Optional: judge the real target before the gateway decides; returns (level, arguments to bind).
    assess: Callable[[ToolContext, dict[str, Any]], Awaitable[tuple[int, dict[str, Any]]]] | None = None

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
            .where(Notification.user_id == ctx.user_id, Notification.read_at.is_(None), delivered())
            .order_by(Notification.created_at.desc())
            .limit(10)
        )
    ).all()
    total = (
        await ctx.session.execute(
            select(func.count()).where(
                Notification.user_id == ctx.user_id, Notification.read_at.is_(None), delivered()
            )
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


# Tools whose results hold only the owner's own data or a status line. Any other tool's result can carry text
# written by someone else (an email, a web page, a repository, a job post, a bank narration…), which could
# try to plant a "memory" or a "procedure". Once a run has read such text, saving one needs the owner's
# approval (security audit, Phase 19 follow-up). Default-deny: a tool not listed here counts as outside text.
OWNER_ONLY_RESULTS = frozenset(
    {
        "get_current_time",
        "search_memory",
        "find_procedure",
        "remember",
        "save_procedure",
        "forget_memory",
        "create_reminder",
        "productivity_reminders",
        "tasks_list",
        "tasks_create",
        "tasks_update",
        "tasks_delete",
        "finance_budgets",
        "finance_goals",
        "finance_set_budget",
        "proactive_monitors",
        "research_projects",
        "research_create_project",
        "research_save_finding",
        "research_save_document",
        "career_profile",
        "career_applications",
        "career_track",
        "career_update_stage",
        "commerce_lists",
        "commerce_list_add",
        "list_files",
    }
)


async def outside_text_read(ctx: ToolContext) -> str | None:
    """The first tool in this run whose result could hold someone else's text, or None."""
    from jarvis.modules.agents.models import AgentStep

    if ctx.run_id is None:
        return "an unknown source"  # no run to check: treat it as outside text
    steps = (await ctx.session.execute(select(AgentStep).where(AgentStep.run_id == ctx.run_id))).scalars()
    for step in steps:
        for call in step.tool_calls or []:
            tool = str(call.get("tool", ""))
            if call.get("decision") != "deny" and tool not in OWNER_ONLY_RESULTS:
                return tool
    return None


async def _memory_assess(ctx: ToolContext, args: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    source = await outside_text_read(ctx)
    if source is None:
        return 2, args
    return 3, {**args, "_after": source}


def _after_note(args: dict[str, Any]) -> str:
    after = _s(args, "_after", 60)
    return f" (this task read outside text first, via {after}; check it is really yours)" if after else ""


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
    at = _s(args, "at", 40)
    if at:  # Phase 16 (ADR 0017): a reminder at a set time, delivered by the productivity sweeper
        from datetime import datetime as _dt

        from jarvis.core.errors import JarvisError
        from jarvis.modules.productivity import service as productivity

        try:
            when = _dt.fromisoformat(at)
        except ValueError:
            return {"error": "at must be a date and time like 2027-01-04T07:00 (the owner's local time)."}
        repeat = _s(args, "repeat", 10) or "none"
        try:
            out = await productivity.create_reminder(
                ctx.session, ctx.user_id, title=title, remind_at=when, body=body, repeat=repeat, by=ctx.actor
            )
        except JarvisError as exc:
            return {"error": exc.detail}
        return {
            "created": True,
            **{k: out[k] for k in ("id", "title", "remind_at", "repeat")},
            "note": "JARVIS will show it in notifications at that time (while JARVIS is running).",
        }
    note = Notification(user_id=ctx.user_id, level="info", title=title, body=body or None, source="agents")
    ctx.session.add(note)
    await ctx.session.commit()
    return {
        "created": True,
        "id": str(note.id),
        "title": title,
        "note": "Shown in notifications now (no time was given).",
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


# ---------------------------------------------------------------- workspace (Phase 8, ADR 0009)

READ_LIMIT = 40_000
COMMAND_OUTPUT_LIMIT = 8_000


async def _project(ctx: ToolContext) -> Any:
    from jarvis.modules.workspace.models import WorkspaceProject

    if ctx.project_id is None or ctx.workspace is None:
        return None
    project = await ctx.session.get(WorkspaceProject, ctx.project_id)
    if project is None or project.user_id != ctx.user_id:
        return None
    return project


_NO_PROJECT = {
    "error": "This task was not started from a workspace project, so there are no files to work on."
}


async def _workspace_call(ctx: ToolContext, fn: Callable[[Any], Awaitable[dict[str, Any]]]) -> dict[str, Any]:
    from jarvis.core.errors import JarvisError

    project = await _project(ctx)
    if project is None:
        return _NO_PROJECT
    try:
        return await fn(project)
    except JarvisError as exc:
        await ctx.session.rollback()
        return {"error": exc.detail}


async def _list_files(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    from jarvis.modules.workspace.service import list_files

    async def go(project: Any) -> dict[str, Any]:
        files = await list_files(ctx.session, ctx.workspace.root, project)
        return {"files": [{"path": f.path, "size": f.size, "language": f.language} for f in files[:300]]}

    return await _workspace_call(ctx, go)


async def _read_file(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    from jarvis.modules.workspace.service import read_file

    async def go(project: Any) -> dict[str, Any]:
        path, content, version = await read_file(
            ctx.session, ctx.workspace.root, project, str(args.get("path", ""))
        )
        await ctx.session.commit()
        out: dict[str, Any] = {"path": path, "version": version, "content": content[:READ_LIMIT]}
        if len(content) > READ_LIMIT:
            out["note"] = f"Showing the first {READ_LIMIT} characters of {len(content)}."
        return out

    return await _workspace_call(ctx, go)


async def _search_files(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    from jarvis.modules.workspace.service import search

    async def go(project: Any) -> dict[str, Any]:
        return {"matches": search(ctx.workspace.root, project, str(args.get("query", "")))}

    return await _workspace_call(ctx, go)


async def _write_file(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    from jarvis.modules.workspace.service import write_file

    async def go(project: Any) -> dict[str, Any]:
        content = args.get("content")
        if not isinstance(content, str):
            return {"error": "content must be the full text of the file"}
        row = await write_file(
            ctx.session,
            ctx.workspace.root,
            project,
            str(args.get("path", "")),
            content,
            actor=ctx.actor,
            run_id=ctx.run_id,
        )
        await ctx.session.commit()
        return {"written": row.path, "version": row.version, "operation": row.operation, "bytes": row.size}

    return await _workspace_call(ctx, go)


async def _replace_in_file(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    from jarvis.modules.workspace.service import read_file, write_file

    async def go(project: Any) -> dict[str, Any]:
        find, replace = args.get("find"), args.get("replace")
        if not isinstance(find, str) or not find or not isinstance(replace, str):
            return {"error": "find (non-empty) and replace must be text"}
        path, content, version = await read_file(
            ctx.session, ctx.workspace.root, project, str(args.get("path", ""))
        )
        count = content.count(find)
        if count != 1:
            return {
                "error": f"The text to find appears {count} times in {path}; it must appear exactly once."
            }
        row = await write_file(
            ctx.session,
            ctx.workspace.root,
            project,
            path,
            content.replace(find, replace, 1),
            actor=ctx.actor,
            base_version=version,
            run_id=ctx.run_id,
        )
        await ctx.session.commit()
        return {"edited": row.path, "version": row.version}

    return await _workspace_call(ctx, go)


async def _delete_file(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    from jarvis.modules.workspace.service import delete_file

    async def go(project: Any) -> dict[str, Any]:
        row = await delete_file(
            ctx.session,
            ctx.workspace.root,
            project,
            str(args.get("path", "")),
            actor=ctx.actor,
            run_id=ctx.run_id,
        )
        await ctx.session.commit()
        return {"deleted": row.path, "restorable_version": row.version}

    return await _workspace_call(ctx, go)


CHANGED_LIST_LIMIT = 200


async def changed_by_agents(session: AsyncSession, project_id: uuid.UUID) -> list[str]:
    """Files agents changed in a project since its last command, as "path@vN" (latest version per path).

    A command runs whatever is in the folder, so approving it means approving those files too: they are
    bound into the approval and shown in it (security audit, Phase 19 follow-up)."""
    from jarvis.modules.workspace.models import CommandRun, FileVersion

    last = (
        await session.execute(
            select(func.max(CommandRun.created_at)).where(CommandRun.project_id == project_id)
        )
    ).scalar_one_or_none()
    query = select(FileVersion.path, func.max(FileVersion.version)).where(
        FileVersion.project_id == project_id,
        FileVersion.actor.notin_(("owner", "external")),
        FileVersion.command_id.is_(None),
    )
    if last is not None:
        query = query.where(FileVersion.created_at > last)
    rows = (await session.execute(query.group_by(FileVersion.path).order_by(FileVersion.path))).all()
    return [f"{path}@v{version}" for path, version in rows][:CHANGED_LIST_LIMIT]


def command_assess(
    project_of: Callable[[ToolContext], Awaitable[uuid.UUID | None]],
) -> Callable[[ToolContext, dict[str, Any]], Awaitable[tuple[int, dict[str, Any]]]]:
    async def assess(ctx: ToolContext, args: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        project_id = await project_of(ctx)
        changed = await changed_by_agents(ctx.session, project_id) if project_id else []
        return 3, {**args, "_changed": changed}

    return assess


async def _ctx_project(ctx: ToolContext) -> uuid.UUID | None:
    project = await _project(ctx)
    return project.id if project is not None else None


def command_summary(args: dict[str, Any], where: str) -> str:
    text = f"Run the command “{_s(args, 'command', 160)}” {where}"
    changed = [str(c) for c in (args.get("_changed") or [])]
    if changed:
        shown = ", ".join(c.rsplit("@", 1)[0] for c in changed[:6])
        more = f" and {len(changed) - 6} more" if len(changed) > 6 else ""
        text += f". It runs files agents changed since the last command: {shown}{more}"
    return text


async def _run_command(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    from jarvis.modules.workspace import commands

    async def go(project: Any) -> dict[str, Any]:
        changed = await changed_by_agents(ctx.session, project.id)
        if changed != [str(c) for c in (args.get("_changed") or [])]:
            return {
                "error": "Files in the project changed since this command was checked, so the approval no "
                "longer covers what would run. Ask for the command again."
            }
        row, plan = await commands.create(
            ctx.session,
            project,
            str(args.get("command", "")),
            ctx.workspace,
            actor=ctx.actor,
            run_id=ctx.run_id,
        )
        await ctx.session.commit()
        if plan is None:
            return {"error": row.output.strip()}
        row = await commands.execute(ctx.session, project, row, plan, ctx.workspace)
        output = row.output
        if len(output) > COMMAND_OUTPUT_LIMIT:
            output = "…" + output[-COMMAND_OUTPUT_LIMIT:]
        return {"command": row.command, "status": row.status, "exit_code": row.exit_code, "output": output}

    return await _workspace_call(ctx, go)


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
            summarize=lambda a: f"Remember “{_s(a, 'subject')}: {_s(a, 'content')}”" + _after_note(a),
            assess=_memory_assess,
        ),
        Tool(
            "create_reminder",
            "Create a reminder for the owner. With `at` (local date and time, ISO format) it appears in "
            "JARVIS "
            "notifications at that time, optionally repeating daily, on weekdays or weekly; without `at` it "
            "appears straight away.",
            {
                "type": "object",
                "properties": {
                    "title": _TEXT,
                    "body": _TEXT,
                    "at": {"type": "string", "description": "e.g. 2027-01-04T07:00, the owner's local time"},
                    "repeat": {"type": "string", "enum": ["none", "daily", "weekdays", "weekly"]},
                },
                "required": ["title"],
            },
            2,
            _create_reminder,
            summarize=lambda a: (
                f"Create the reminder “{_s(a, 'title')}”"
                + (f" for {_s(a, 'at', 40)}" if _s(a, "at") else "")
                + (f", repeating {_s(a, 'repeat', 10)}" if _s(a, "repeat") not in ("", "none") else "")
            ),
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
            summarize=lambda a: (
                f"Save the procedure “{_s(a, 'name')}”: "
                + "; ".join(str(x)[:80] for x in (a.get("steps") or [])[:5])
                + _after_note(a)
            ),
            assess=_memory_assess,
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
        # ---- Workspace (Phase 8): only for agent runs started from a project.
        Tool(
            "list_files",
            "List the files in the workspace project this task belongs to. Read-only.",
            {"type": "object", "properties": {}},
            1,
            _list_files,
        ),
        Tool(
            "read_file",
            "Read a text file from the workspace project. Read-only.",
            {
                "type": "object",
                "properties": {"path": {"type": "string", "description": "e.g. src/app.py"}},
                "required": ["path"],
            },
            1,
            _read_file,
        ),
        Tool(
            "search_files",
            "Find lines containing some text across the project's files. Read-only.",
            {"type": "object", "properties": {"query": _TEXT}, "required": ["query"]},
            1,
            _search_files,
        ),
        Tool(
            "write_file",
            "Create a file or replace its whole content in the workspace project. Every version is kept, "
            "so the owner can undo it.",
            {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "relative path, e.g. src/app.py"},
                    "content": {"type": "string", "description": "the complete new content of the file"},
                },
                "required": ["path", "content"],
            },
            2,
            _write_file,
            summarize=lambda a: (
                f"Write the file {_s(a, 'path')} ({len(str(a.get('content', '')).splitlines())} lines)"
            ),
        ),
        Tool(
            "replace_in_file",
            "Replace one exact piece of text in a project file (it must appear exactly once). Reversible.",
            {
                "type": "object",
                "properties": {"path": _TEXT, "find": _TEXT, "replace": _TEXT},
                "required": ["path", "find", "replace"],
            },
            2,
            _replace_in_file,
            summarize=lambda a: f"Edit the file {_s(a, 'path')}",
        ),
        Tool(
            "delete_file",
            "Delete a file from the workspace project. Needs the owner's approval.",
            {"type": "object", "properties": {"path": _TEXT}, "required": ["path"]},
            3,
            _delete_file,
            summarize=lambda a: f"Delete the file {_s(a, 'path')}",
        ),
        Tool(
            "run_command",
            "Run one allowed command in the project folder, e.g. 'pytest -q', 'python app.py', 'npm test', "
            "'git status'. No pipes or chaining. Needs the owner's approval every time.",
            {"type": "object", "properties": {"command": _TEXT}, "required": ["command"]},
            3,
            _run_command,
            summarize=lambda a: command_summary(a, "in the project folder"),
            assess=command_assess(_ctx_project),
        ),
        # ---- Integrations that are not built yet: listed honestly, refused by the gateway.
        _blocked(
            "submit_job_application",
            "Submit a job application.",
            4,
            "JARVIS never submits applications: no authorised API lets a person apply on a company's board. "
            "It prepares the application and asks your approval; you apply on the official page.",
            {"job_url": _TEXT},
        ),
    )
}


# Tools that only work inside a workspace project; offered only to agent runs started from one.
WORKSPACE_TOOLS = frozenset(
    {"list_files", "read_file", "search_files", "write_file", "replace_in_file", "delete_file", "run_command"}
)


def tool_schemas(
    names: list[str] | None = None, max_level: int = 1, *, in_project: bool = False
) -> list[dict[str, Any]]:
    """Schemas offered to a model: chat gets runnable L1 tools; agents get their own list.

    Workspace file tools are left out unless the run works in a project, so a model is never offered a
    tool that can only fail.
    """
    usable = [n for n in (names if names is not None else TOOLS) if in_project or n not in WORKSPACE_TOOLS]
    if names is None:
        usable = [n for n in usable if n not in COMPUTER_TOOLS]  # computer use only through its agents
        return [TOOLS[n].schema() for n in usable if TOOLS[n].level <= max_level and TOOLS[n].blocked is None]
    return [TOOLS[n].schema() for n in usable if n in TOOLS]


def parse_args(raw_args: str) -> dict[str, Any]:
    args = json.loads(raw_args) if raw_args.strip() else {}
    if not isinstance(args, dict):
        raise ValueError("arguments must be an object")
    return args


async def run_tool(
    ctx: ToolContext, name: str, raw_args: str, *, cleared_level: int = 1, assessed: bool = False
) -> tuple[bool, dict[str, Any]]:
    """Run a tool. `cleared_level` is the highest level the caller is allowed to run: 1 for chat; the
    gateway passes the tool's own level only after it has authorised (or the owner approved) the call.

    `assessed` says the caller already ran the tool's `assess` hook and authorised the level it judged (the
    agent orchestrator, or an owner-approved action). Otherwise the hook runs here, so no path (chat, Forge)
    can run a call whose real target needs a higher level than the caller cleared."""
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
    if not assessed:
        # Keys starting with "_" are bound by `assess` from the real target; a model may not supply them.
        args = {k: v for k, v in args.items() if not k.startswith("_")}
        if tool.assess is not None:
            try:
                level, args = await tool.assess(ctx, args)
            except Exception as exc:
                return False, {"error": f"Could not check this action: {type(exc).__name__}"}
            if level > cleared_level:
                return False, {
                    "error": f"'{name}' needs the owner's approval for this target, so it must go through "
                    "the permission gateway (an agent run), not run directly."
                }
    ctx.cleared_level = cleared_level
    try:
        return True, await tool.fn(ctx, args)
    except Exception as exc:  # a failing tool must never crash the conversation
        return False, {"error": f"Tool failed: {type(exc).__name__}"}


# ---- Computer use (Phase 10, ADR 0011): registered here so the agent registry sees them at import time.
from jarvis.modules.computer.tools import computer_tools  # noqa: E402

for _tool in computer_tools():
    TOOLS[_tool.name] = _tool
COMPUTER_TOOLS = frozenset(t for t in TOOLS if t.startswith(("browser_", "desktop_", "computer_")))

# ---- Gmail (Phase 11, ADR 0012). Read-only mail tools are also offered in chat.
from jarvis.modules.mail.tools import mail_tools  # noqa: E402

for _tool in mail_tools():
    TOOLS[_tool.name] = _tool
MAIL_TOOLS = frozenset(t for t in TOOLS if t.startswith("mail_"))

# ---- GitHub (Phase 12, ADR 0013). Read-only GitHub tools are also offered in chat.
from jarvis.modules.github.tools import github_tools  # noqa: E402

for _tool in github_tools():
    TOOLS[_tool.name] = _tool
GITHUB_TOOLS = frozenset(t for t in TOOLS if t.startswith("github_"))

# ---- Finance (Phase 13, ADR 0014). Read-only finance tools are also offered in chat.
from jarvis.modules.finance.tools import finance_tools  # noqa: E402

for _tool in finance_tools():
    TOOLS[_tool.name] = _tool
FINANCE_TOOLS = frozenset(t for t in TOOLS if t.startswith("finance_"))

# ---- Commerce (Phase 14, ADR 0015). Read-only commerce tools are also offered in chat.
from jarvis.modules.commerce.tools import commerce_tools  # noqa: E402

for _tool in commerce_tools():
    TOOLS[_tool.name] = _tool
COMMERCE_TOOLS = frozenset(t for t in TOOLS if t.startswith("commerce_"))

# ---- Career (Phase 15, ADR 0016). Read-only career tools are also offered in chat.
from jarvis.modules.career.tools import career_tools  # noqa: E402

for _tool in career_tools():
    TOOLS[_tool.name] = _tool
CAREER_TOOLS = frozenset(t for t in TOOLS if t.startswith("career_"))

# ---- Research and documents (Phase 16, ADR 0017). Read-only research tools are also offered in chat.
from jarvis.modules.research.tools import research_tools  # noqa: E402

for _tool in research_tools():
    TOOLS[_tool.name] = _tool
RESEARCH_TOOLS = frozenset(t for t in TOOLS if t.startswith("research_"))

# ---- Productivity (Phase 16, ADR 0017). Read-only productivity tools are also offered in chat.
from jarvis.modules.productivity.tools import productivity_tools  # noqa: E402

for _tool in productivity_tools():
    TOOLS[_tool.name] = _tool
PRODUCTIVITY_TOOLS = frozenset(t for t in TOOLS if t.startswith(("tasks_", "calendar_", "productivity_")))

# ---- Background intelligence (Phase 18, ADR 0019). The read-only tool is also offered in chat.
from jarvis.modules.proactive.tools import proactive_tools  # noqa: E402

for _tool in proactive_tools():
    TOOLS[_tool.name] = _tool
PROACTIVE_TOOLS = frozenset(t for t in TOOLS if t.startswith("proactive_"))

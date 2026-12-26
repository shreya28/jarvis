"""Mail tools for the Email Agent and (read-only ones) chat (ADR 0012).

L1 read, L2 draft and follow-up, L4 send. Every result that carries email content says it is untrusted data.
Sending binds the draft's recipients and subject into the approval and re-checks them when it runs.
"""

from __future__ import annotations

from datetime import UTC, datetime, time
from typing import Any

from jarvis.core.errors import JarvisError
from jarvis.modules.llm import tools as llm
from jarvis.modules.mail import service as svc
from jarvis.modules.mail.classify import CATEGORY_LABELS

_TEXT = {"type": "string"}


def _settings() -> Any:
    return svc.settings()


async def _guard(fn: Any) -> dict[str, Any]:
    try:
        return dict(await fn())
    except JarvisError as exc:
        return {"error": exc.detail}


def _untrusted(payload: dict[str, Any]) -> dict[str, Any]:
    return {"note": svc.UNTRUSTED, **payload}


async def _attention(ctx: llm.ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        await svc.ensure_fresh(ctx.session, _settings(), ctx.user_id, ctx.timezone)
        return _untrusted(await svc.attention(ctx.session, ctx.user_id, ctx.timezone))

    return await _guard(go)


async def _digest(ctx: llm.ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    period = str(args.get("period") or "today")
    if period not in ("today", "yesterday", "week"):
        period = "today"

    async def go() -> dict[str, Any]:
        await svc.ensure_fresh(ctx.session, _settings(), ctx.user_id, ctx.timezone)
        return _untrusted(await svc.digest(ctx.session, ctx.user_id, period, ctx.timezone))

    return await _guard(go)


async def _search(ctx: llm.ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    query = " ".join(str(args.get("query") or "").split())
    cat = str(args.get("category") or "").lower() or None
    if cat and cat not in CATEGORY_LABELS:
        return {"error": f"Unknown category. Use one of: {', '.join(CATEGORY_LABELS)}."}
    if not query and not cat:
        return {"error": "Give a search query, a category, or both."}

    async def go() -> dict[str, Any]:
        settings = _settings()
        out: dict[str, Any] = {}
        if cat:
            await svc.ensure_fresh(ctx.session, settings, ctx.user_id, ctx.timezone)
            out["in_category"] = await svc.messages(ctx.session, ctx.user_id, category=cat, limit=20)
        if query:
            out["gmail_search"] = await svc.search(ctx.session, settings, ctx.user_id, query)
        return _untrusted(out)

    return await _guard(go)


async def _read_thread(ctx: llm.ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        return _untrusted(
            await svc.thread(ctx.session, _settings(), ctx.user_id, str(args.get("thread_id") or ""))
        )

    return await _guard(go)


async def _draft_reply(ctx: llm.ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        d = await svc.create_reply_draft(
            ctx.session,
            _settings(),
            ctx.user_id,
            str(args.get("thread_id") or ""),
            str(args.get("body") or ""),
            actor=ctx.actor,
            run_id=ctx.run_id,
        )
        note = "Saved as a draft in Gmail; nothing was sent. " + (
            "It has [CONFIRM: …] placeholders: the owner must fill them in before it can be sent."
            if d["has_placeholders"]
            else "Sending needs the owner's approval (mail_send_draft)."
        )
        return {"draft": d, "note": note}

    return await _guard(go)


def _due(value: str, tz_name: str) -> datetime:
    value = value.strip()
    try:
        if len(value) == 10:  # a date: 9:00 that morning in the owner's time zone
            from zoneinfo import ZoneInfo

            d = datetime.fromisoformat(value).date()
            return datetime.combine(d, time(9, 0), tzinfo=ZoneInfo(tz_name)).astimezone(UTC)
        dt = datetime.fromisoformat(value)
        return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
    except ValueError as exc:
        raise svc.MailRefused("Give the follow-up date as YYYY-MM-DD.") from exc


async def _follow_up(ctx: llm.ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        due = _due(str(args.get("due") or ""), ctx.timezone)
        if due <= datetime.now(UTC):
            raise svc.MailRefused("The follow-up date must be in the future.")
        f = await svc.set_follow_up(
            ctx.session,
            ctx.user_id,
            str(args.get("thread_id") or ""),
            due,
            str(args.get("note") or ""),
            actor=ctx.actor,
        )
        return {"follow_up": f, "note": "JARVIS will send a notification when it is due."}

    return await _guard(go)


async def _send_assess(ctx: llm.ToolContext, args: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """Bind what the owner approves: the draft's recipients and subject, and why it would be refused."""
    d = await svc._draft(ctx.session, ctx.user_id, str(args.get("draft_id") or ""))
    bound = {**args, "_to": ", ".join(d.to_addrs), "_subject": d.subject}
    reason = svc.send_refusal(d)
    if reason:
        bound["_refused"] = reason
    return 4, bound


async def _send(ctx: llm.ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        draft_id = str(args.get("draft_id") or "")
        d = await svc._draft(ctx.session, ctx.user_id, draft_id)
        if "_to" in args and (", ".join(d.to_addrs) != args["_to"] or d.subject != args.get("_subject")):
            raise svc.MailRefused("The draft changed after it was approved. Ask the owner again.")
        sent = await svc.send_draft(ctx.session, _settings(), ctx.user_id, draft_id, actor=ctx.actor)
        return {"sent": sent, "note": "Sent from the owner's Gmail."}

    return await _guard(go)


def _send_summary(a: dict[str, Any]) -> str:
    text = f"Send the email “{str(a.get('_subject') or '')[:120]}” to {str(a.get('_to') or '?')[:200]}"
    if a.get("_refused"):
        text += f" (will be refused: {a['_refused']})"
    return text


def mail_tools() -> list[llm.Tool]:
    return [
        llm.Tool(
            "mail_attention",
            "Emails that need the owner's attention: high priority, needing a reply, deadlines within 7 "
            "days, threads waiting for someone's reply, and follow-ups that are due. Read-only.",
            {"type": "object", "properties": {}},
            1,
            _attention,
        ),
        llm.Tool(
            "mail_digest",
            "The owner's emails received today, yesterday or this week, with category, priority, deadlines "
            "and reasons, for summarising. Read-only.",
            {
                "type": "object",
                "properties": {"period": {"type": "string", "enum": ["today", "yesterday", "week"]}},
            },
            1,
            _digest,
        ),
        llm.Tool(
            "mail_search",
            "Find emails. `query` uses Gmail search (e.g. 'internship', 'from:coordinator', "
            "'subject:assignment newer_than:7d'); `category` lists recent mail JARVIS filed under careers, "
            "academic, finance, events, newsletter, promotions, social, updates, personal or other. "
            "Read-only.",
            {"type": "object", "properties": {"query": _TEXT, "category": _TEXT}},
            1,
            _search,
        ),
        llm.Tool(
            "mail_read_thread",
            "Read a whole email thread (by thread_id from another mail tool), with dates and deadlines found "
            "in it. Read-only.",
            {"type": "object", "properties": {"thread_id": _TEXT}, "required": ["thread_id"]},
            1,
            _read_thread,
        ),
        llm.Tool(
            "mail_draft_reply",
            "Save a reply to the latest message in a thread as a Gmail draft. Nothing is sent. Use only "
            "facts from the thread or the owner's instructions; write [CONFIRM: what is needed] for anything "
            "else.",
            {
                "type": "object",
                "properties": {
                    "thread_id": _TEXT,
                    "body": {"type": "string", "description": "plain-text reply"},
                },
                "required": ["thread_id", "body"],
            },
            2,
            _draft_reply,
            summarize=lambda a: f"Save a reply draft in Gmail for thread {str(a.get('thread_id', ''))[:40]}",
        ),
        llm.Tool(
            "mail_set_follow_up",
            "Remind the owner to follow up on a thread on a date (YYYY-MM-DD), with a short note.",
            {
                "type": "object",
                "properties": {"thread_id": _TEXT, "due": _TEXT, "note": _TEXT},
                "required": ["thread_id", "due"],
            },
            2,
            _follow_up,
            summarize=lambda a: f"Set a follow-up reminder for {str(a.get('due', ''))[:20]}",
        ),
        llm.Tool(
            "mail_send_draft",
            "Send a saved draft (draft_id from mail_draft_reply). Always needs the owner's approval and "
            "typed code. Drafts with [CONFIRM: …] placeholders are refused.",
            {"type": "object", "properties": {"draft_id": _TEXT}, "required": ["draft_id"]},
            4,
            _send,
            summarize=_send_summary,
            assess=_send_assess,
        ),
    ]

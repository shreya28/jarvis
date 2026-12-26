"""Where language is needed: summaries, thread analysis and reply drafts (ADR 0012).

The model always gets the source messages and is told to use nothing else; summaries cite emails by number and
the sources are returned alongside. If no model answers, summaries fall back to a plain count from the triage.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from jarvis.modules.mail import service as svc
from jarvis.modules.mail.classify import CATEGORY_LABELS

PERIOD_WORDS = {"today": "today", "yesterday": "yesterday", "week": "this week"}


async def _chain(session: AsyncSession, settings: Any, user_id: uuid.UUID) -> list[str]:
    from jarvis.modules.agents.router import _chain as model_chain
    from jarvis.modules.settings.models import UserSettings
    from jarvis.modules.settings.router import SettingsData

    row = await session.get(UserSettings, user_id)
    return await model_chain(settings, SettingsData.model_validate(row.data if row else {}), None)


async def _ask(
    app_state: Any, session: AsyncSession, user_id: uuid.UUID, system: str, user: str
) -> tuple[str | None, str | None]:
    from jarvis.modules.agents import orchestrator

    deps = orchestrator.deps_from_state(app_state)
    chain = await _chain(session, deps.settings, user_id)
    text, ref, _err = await orchestrator.complete(
        deps, chain, [{"role": "system", "content": system}, {"role": "user", "content": user}]
    )
    return (text.strip() if text else None), ref


async def _owner_name(session: AsyncSession, user_id: uuid.UUID) -> str:
    from jarvis.modules.auth.models import User

    user = await session.get(User, user_id)
    return (user.display_name if user else "").strip() or "the owner"


def _line(n: int, m: dict[str, Any]) -> str:
    extra = []
    if m.get("next_deadline"):
        extra.append(f"deadline {m['next_deadline']}")
    if m.get("needs_reply"):
        extra.append("needs a reply")
    tags = ", ".join(
        [CATEGORY_LABELS.get(m.get("category") or "", "Other"), f"{m.get('priority')} priority", *extra]
    )
    return f"[{n}] From {m['from']} | Subject: {m['subject']} | {m['snippet']} | ({tags})"


def _rules_summary(d: dict[str, Any], word: str) -> str:
    cats = ", ".join(f"{n} {CATEGORY_LABELS.get(c, c).lower()}" for c, n in d["by_category"].items())
    parts = [f"{d['total']} email{'s' if d['total'] != 1 else ''} {word}: {cats}."]
    top = [
        (i, m) for i, m in enumerate(d["messages"][:20], 1) if m["priority"] == "high" or m["needs_reply"]
    ][:5]
    if top:
        parts.append("Needs attention:")
        parts += [
            f"- [{i}] {m['subject'] or '(no subject)'} — {m['from']} ({'; '.join(m['reasons'][:2])})"
            for i, m in top
        ]
    return "\n".join(parts)


def _valid_citations(text: str, count: int) -> str:
    return re.sub(r"\[(\d{1,3})\]", lambda m: m.group(0) if 1 <= int(m.group(1)) <= count else "", text)


async def summarise(
    app_state: Any, session: AsyncSession, user_id: uuid.UUID, period: str, timezone: str
) -> dict[str, Any]:
    word = PERIOD_WORDS.get(period, "today")
    d = await svc.digest(session, user_id, period, timezone)
    msgs = d["messages"][:20]
    sources = [
        {"n": i, "id": m["id"], "thread_id": m["thread_id"], "subject": m["subject"], "from": m["from"]}
        for i, m in enumerate(msgs, 1)
    ]
    if not msgs:
        return {
            "summary": f"No emails {word}.",
            "generated_by": "rules",
            "model": None,
            "sources": [],
            "total": 0,
        }
    system = (
        f"You summarise the owner's email received {word}. Use only the numbered emails below and cite them "
        "by number in brackets, like [2]. Start with what needs the owner's attention (deadlines, replies "
        "needed), then the rest briefly. Never invent senders, dates, amounts, deadlines or content. At most "
        "8 short bullet points. " + svc.UNTRUSTED
    )
    lines = "\n".join(_line(i, m) for i, m in enumerate(msgs, 1))
    text, ref = await _ask(app_state, session, user_id, system, f"{d['total']} emails {word}:\n{lines}")
    if text:
        return {
            "summary": _valid_citations(text, len(msgs)),
            "generated_by": "model",
            "model": ref,
            "sources": sources,
            "total": d["total"],
        }
    return {
        "summary": _rules_summary(d, word),
        "generated_by": "rules",
        "model": None,
        "sources": sources,
        "total": d["total"],
    }


def _thread_text(th: dict[str, Any], limit: int = 8) -> str:
    return "\n\n".join(
        f"--- Message {i} from {m['from']}{' (the owner)' if m['from_me'] else ''}, {m['date']}:\n{m['text']}"
        for i, m in enumerate(th["messages"][-limit:], 1)
    )


async def analyse_thread(
    app_state: Any, session: AsyncSession, settings: Any, user_id: uuid.UUID, thread_id: str
) -> dict[str, Any]:
    th = await svc.thread(session, settings, user_id, thread_id)
    deadlines = sorted(
        {d["date"]: d for m in th["messages"] for d in m["deadlines"]}.values(), key=lambda d: d["date"]
    )
    participants = sorted({m["from_addr"] for m in th["messages"]})
    system = (
        "You analyse an email thread for its owner. Write four short sections with these headings: Summary; "
        "What is asked of you; Open questions; Suggested next step. Use only what the messages say; if "
        "something is unclear, say so. Never invent facts, dates or commitments. " + svc.UNTRUSTED
    )
    text, ref = await _ask(
        app_state, session, user_id, system, f"Subject: {th['subject']}\n\n{_thread_text(th)}"
    )
    return {
        "thread_id": thread_id,
        "subject": th["subject"],
        "messages": len(th["messages"]),
        "participants": participants,
        "deadlines": deadlines,
        "analysis": text,
        "model": ref,
        "note": None if text else "No model answered, so only the facts JARVIS found by itself are shown.",
    }


async def write_reply(
    app_state: Any,
    session: AsyncSession,
    settings: Any,
    user_id: uuid.UUID,
    thread_id: str,
    instructions: str,
) -> str:
    th = await svc.thread(session, settings, user_id, thread_id)
    target = svc.reply_target(th)
    name = await _owner_name(session, user_id)
    system = (
        f"You write the body of a reply email for {name}. Clear, polite, short; plain text only; no subject "
        "line. Use only facts that appear in the thread or in the owner's instructions. Whenever the reply "
        "needs something you do not have (a date, a number, a document, a decision, a commitment), write "
        "[CONFIRM: what is needed] instead of guessing. Never claim something was done or attached unless "
        "the "
        f"instructions say so. End with {name.split()[0]}. " + svc.UNTRUSTED
    )
    user = (
        f'Reply to {target["replying_to"]["from"]} in the thread "{th["subject"]}".\n'
        f"Owner's instructions: {instructions.strip() or 'Write a suitable reply.'}\n\n{_thread_text(th, 5)}"
    )
    text, _ref = await _ask(app_state, session, user_id, system, user)
    if not text:
        raise svc.MailRefused("No model is available to write the reply. Write it yourself in the box.")
    return text.strip().strip("`").strip()

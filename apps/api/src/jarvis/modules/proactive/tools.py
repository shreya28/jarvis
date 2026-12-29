"""Proactive tools for agents (ADR 0019).

L1: list the owner's monitors. L3: propose a new monitor; the owner approves each one through the gateway
because a monitor is a recurring background job, and an approved monitor is still created switched off.
"""

from __future__ import annotations

from typing import Any

from jarvis.core.errors import JarvisError
from jarvis.modules.llm import tools as llm
from jarvis.modules.proactive import service as svc
from jarvis.modules.proactive.kinds import KINDS


async def _list(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    items = await svc.monitors(ctx.session, ctx.user_id)
    return {
        "monitors": [
            {
                k: m[k]
                for k in (
                    "id",
                    "kind",
                    "name",
                    "enabled",
                    "every_minutes",
                    "delivery",
                    "last_status",
                    "last_message",
                )
            }
            for m in items
        ]
    }


async def _create(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    p = await svc.prefs(ctx.session, ctx.user_id)
    if not p.agents_may_propose:
        return {"error": "The owner does not allow agents to propose monitors."}
    try:
        m = await svc.create(
            ctx.session,
            ctx.user_id,
            kind=str(a.get("kind") or ""),
            name=str(a.get("name") or "")[:80] or None,
            every_minutes=int(a["every_minutes"]) if a.get("every_minutes") else None,
            delivery="notify",
            config=a.get("config") if isinstance(a.get("config"), dict) else {},
            created_by=ctx.actor,
        )
    except JarvisError as exc:
        return {"error": exc.detail}
    return {
        "created": m["id"],
        "name": m["name"],
        "enabled": False,
        "note": "Created switched off; the owner turns it on on the Proactive page.",
    }


def _summary(a: dict[str, Any]) -> str:
    kind = str(a.get("kind") or "")
    title = KINDS[kind].title if kind in KINDS else kind
    url = (a.get("config") or {}).get("url") if isinstance(a.get("config"), dict) else None
    return f"Create a '{title}' monitor" + (f" for {url}" if url else "") + " (created switched off)"


def proactive_tools() -> list[llm.Tool]:
    return [
        llm.Tool(
            "proactive_monitors",
            "List the owner's background monitors (briefings, email, GitHub, projects, deadlines, "
            "internships, budgets, task follow-ups, websites): whether each is on, how often it runs "
            "and its last result.",
            {"type": "object", "properties": {}},
            1,
            _list,
        ),
        llm.Tool(
            "proactive_create_monitor",
            "Propose a new background monitor. The owner must approve it, and it is created switched off. "
            "kind is one of: " + ", ".join(KINDS) + ". For 'website', config needs url (https://...) and "
            "optionally contains (a phrase to watch for).",
            {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": list(KINDS)},
                    "name": {"type": "string"},
                    "every_minutes": {"type": "integer", "minimum": 15, "maximum": 10080},
                    "config": {"type": "object"},
                },
                "required": ["kind"],
            },
            3,
            _create,
            summarize=_summary,
        ),
    ]

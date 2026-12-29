"""What each monitor kind looks at (ADR 0019). Checks only read and report; they never act.

A check returns `Found` items; the scheduler de-duplicates them by `key`, applies quiet hours and delivery.
`Skip` means the check could not run for a reason the owner can fix (access off, service not connected).
"""

from __future__ import annotations

import difflib
import hashlib
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from jarvis.core.config import Settings
from jarvis.core.errors import JarvisError
from jarvis.modules.proactive.kinds import SOURCE_LABELS
from jarvis.modules.proactive.models import Monitor

MAX_PAGE_TEXT = 50_000


class Skip(Exception):
    """The check could not run; `reason` is shown to the owner."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(slots=True)
class Item:
    key: str
    title: str
    body: str = ""
    link: str | None = None
    level: str = "info"


@dataclass(slots=True)
class Found:
    items: list[Item] = field(default_factory=list)
    message: str = ""
    # Budget alerts are raised (and de-duplicated) by the finance module itself.
    delivered_by_source: bool = False
    # First run of a kind that would otherwise report everything that already exists: remember, don't notify.
    baseline: bool = False


@dataclass(slots=True)
class Ctx:
    session: AsyncSession
    settings: Settings
    user_id: uuid.UUID
    monitor: Monitor
    cfg: dict[str, Any]
    grants: dict[str, bool]
    now: datetime
    tz: ZoneInfo
    state: dict[str, Any]  # the monitor's own state; changes are saved after the run
    deliver_after: datetime | None = None
    notify_owner: bool = True

    @property
    def today(self) -> date:
        return self.now.astimezone(self.tz).date()

    def allowed(self, source: str) -> bool:
        return bool(self.grants.get(source))

    def require(self, source: str) -> None:
        if not self.allowed(source):
            raise Skip(f"Data access to {SOURCE_LABELS[source]} is off (Proactive → Data access).")


def _clip(text: Any, n: int) -> str:
    s = " ".join(str(text or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


# ------------------------------------------------------------------------------------------- briefing


async def briefing(ctx: Ctx) -> Found:
    from jarvis.modules.agents.models import AgentRun, Approval
    from jarvis.modules.productivity import service as prod

    day = ctx.today
    lines: list[str] = []
    open_tasks = await prod.tasks(ctx.session, ctx.user_id, "open")
    due = [t for t in open_tasks if t["due_on"] == day.isoformat()]
    overdue = [t for t in open_tasks if t["due_on"] and t["due_on"] < day.isoformat()]
    first = ", ".join(_clip(t["title"], 40) for t in (overdue + due)[:3])
    lines.append(f"Tasks: {len(due)} due today, {len(overdue)} overdue" + (f" ({first})." if first else "."))
    waiting = await ctx.session.scalar(
        select(func.count()).where(Approval.user_id == ctx.user_id, Approval.status == "pending")
    )
    running = await ctx.session.scalar(
        select(func.count()).where(
            AgentRun.user_id == ctx.user_id, AgentRun.status.in_(("planning", "running", "waiting_approval"))
        )
    )
    if waiting or running:
        lines.append(f"Agents: {running or 0} run(s) in progress, {waiting or 0} approval(s) waiting.")
    if ctx.allowed("calendar"):
        start = datetime.combine(day, datetime.min.time(), tzinfo=ctx.tz)
        evs, note = await prod._events_between(ctx.session, ctx.user_id, start, start + timedelta(days=1))
        lines.append(f"Calendar: {len(evs)} event(s) today." if not note else f"Calendar: {note}")
    if ctx.allowed("mail"):
        from jarvis.modules.mail.models import MailMessage

        n = await ctx.session.scalar(
            select(func.count()).where(
                MailMessage.user_id == ctx.user_id,
                MailMessage.from_me.is_(False),
                MailMessage.needs_reply.is_(True),
                MailMessage.received_at >= ctx.now - timedelta(days=7),
            )
        )
        lines.append(f"Mail: {n or 0} message(s) from the last week may need a reply.")
    if ctx.allowed("finance"):
        from jarvis.modules.finance import service as fin

        b = await fin.budgets(ctx.session, ctx.user_id)
        near = [i for i in b["items"] if i["state"] != "ok"]
        if b["items"]:
            names = ", ".join(f"{i['category']} {i['percent']}%" for i in near[:3])
            lines.append(
                f"Budgets: {len(near)} of {len(b['items'])} at 80% or more"
                + (f" ({names})." if names else ".")
            )
    if ctx.allowed("career"):
        from jarvis.modules.career.models import CareerOpportunity

        closing = await ctx.session.scalar(
            select(func.count()).where(
                CareerOpportunity.user_id == ctx.user_id,
                CareerOpportunity.is_internship.is_(True),
                CareerOpportunity.status == "open",
                CareerOpportunity.deadline.is_not(None),
                CareerOpportunity.deadline.between(day, day + timedelta(days=7)),
            )
        )
        lines.append(f"Internships: {closing or 0} open internship(s) close within 7 days.")
    title = f"Your briefing for {day.strftime('%d %b')}"
    return Found(
        [Item(f"briefing:{day.isoformat()}", title, "\n".join(lines), "/proactive")],
        message="Briefing prepared from your own records; nothing was written by a model.",
    )


# ------------------------------------------------------------------------------------------------ email


async def email(ctx: Ctx) -> Found:
    from jarvis.modules.mail import service as mail

    ctx.require("mail")
    tzname = str(ctx.tz)
    try:
        await mail.ensure_fresh(ctx.session, ctx.settings, ctx.user_id, tzname)
        att = await mail.attention(ctx.session, ctx.user_id, tzname)
    except JarvisError as exc:
        raise Skip(exc.detail) from exc
    items = []
    for m in att["messages"]:
        if ctx.cfg["only_high_priority"] and m["priority"] != "high":
            continue
        if not (m["priority"] == "high" or m["needs_reply"]):
            continue
        why = "high priority" if m["priority"] == "high" else "may need a reply"
        items.append(
            Item(
                f"mail:{m['id']}",
                f"Email ({why}): {_clip(m['subject'] or '(no subject)', 80)}",
                f"From {_clip(m['from'], 60)}",
                "/mail",
                "warning" if m["priority"] == "high" else "info",
            )
        )
    return Found(items, message=f"Checked {len(att['messages'])} message(s) needing attention.")


# ----------------------------------------------------------------------------------------------- github


async def github(ctx: Ctx) -> Found:
    from jarvis.modules.github import service as gh

    ctx.require("github")
    if not ctx.settings.github_configured:
        raise Skip("GitHub is not set up: install your GitHub App first (see the GitHub page).")
    repos = list(ctx.cfg["repos"]) or sorted({i["repo"] for i in await gh.imports(ctx.session, ctx.user_id)})
    if not repos:
        raise Skip("No repositories chosen, and none imported into the workspace yet.")
    items: list[Item] = []
    errors: list[str] = []
    for full in repos[:10]:
        try:
            if ctx.cfg["failed_runs"]:
                for r in await gh.workflow_runs(ctx.settings, full):
                    if r.get("conclusion") in ("failure", "timed_out"):
                        items.append(
                            Item(
                                f"gh-run:{full}:{r['id']}",
                                f"{full}: workflow '{_clip(r.get('name'), 50)}' failed",
                                f"Branch {r.get('branch')}, commit {r.get('sha')}.",
                                "/github",
                                "warning",
                            )
                        )
            if ctx.cfg["new_pull_requests"]:
                for p in await gh.pulls(ctx.settings, full):
                    items.append(
                        Item(
                            f"gh-pr:{full}:{p['number']}",
                            f"{full}: new pull request #{p['number']}",
                            f"{_clip(p.get('title'), 100)} (by {p.get('author')})",
                            "/github",
                        )
                    )
            if ctx.cfg["security_alerts"]:
                v = await gh.vulnerabilities(ctx.settings, full)
                for a in v.get("alerts") or []:
                    items.append(
                        Item(
                            f"gh-alert:{full}:{a.get('url') or a.get('package')}",
                            f"{full}: {a.get('severity') or 'security'} alert in {a.get('package')}",
                            _clip(a.get("summary"), 160),
                            "/github",
                            "warning",
                        )
                    )
        except JarvisError as exc:
            errors.append(f"{full}: {exc.detail}")
    if errors and not items and len(errors) == len(repos[:10]):
        raise Skip("; ".join(errors)[:280])
    first = not ctx.state.get("baseline")
    ctx.state["baseline"] = True
    if first:  # the first run learns what already exists instead of reporting all of it
        return Found(
            items,
            baseline=True,
            message=f"First check of {len(repos)} repositor{'y' if len(repos) == 1 else 'ies'}: "
            f"{len(items)} existing item(s) noted; you will hear about new ones." + _errs(errors),
        )
    return Found(
        items, message=f"Checked {len(repos)} repositor{'y' if len(repos) == 1 else 'ies'}." + _errs(errors)
    )


def _errs(errors: list[str]) -> str:
    return (" Problems: " + "; ".join(errors))[:200] if errors else ""


# --------------------------------------------------------------------------------------------- projects


async def projects(ctx: Ctx) -> Found:
    from jarvis.modules.agents.models import AgentRun
    from jarvis.modules.forge.models import ForgeBuild

    stale = ctx.now - timedelta(hours=int(ctx.cfg["stale_hours"]))
    since_raw = ctx.state.get("since")
    since = datetime.fromisoformat(since_raw) if since_raw else ctx.now - timedelta(days=1)
    items: list[Item] = []
    failed = await ctx.session.scalars(
        select(AgentRun).where(
            AgentRun.user_id == ctx.user_id, AgentRun.status == "failed", AgentRun.updated_at >= since
        )
    )
    for r in failed:
        items.append(
            Item(
                f"run-failed:{r.id}",
                "An agent run failed",
                _clip(r.goal, 140),
                f"/agents?run={r.id}",
                "error",
            )
        )
    waiting = await ctx.session.scalars(
        select(AgentRun).where(
            AgentRun.user_id == ctx.user_id,
            AgentRun.status == "waiting_approval",
            AgentRun.updated_at <= stale,
        )
    )
    for r in waiting:
        items.append(
            Item(
                f"run-waiting:{r.id}",
                "An agent run is waiting for your approval",
                _clip(r.goal, 140),
                f"/agents?run={r.id}",
                "warning",
            )
        )
    plans = await ctx.session.scalars(
        select(ForgeBuild).where(
            ForgeBuild.user_id == ctx.user_id,
            ForgeBuild.status == "awaiting_approval",
            ForgeBuild.updated_at <= stale,
        )
    )
    for b in plans:
        items.append(
            Item(
                f"forge-plan:{b.id}",
                "A Forge plan is waiting for your approval",
                _clip(b.title, 140),
                f"/forge/{b.id}",
                "warning",
            )
        )
    ctx.state["since"] = ctx.now.isoformat()
    return Found(items, message="Checked agent runs and Forge builds.")


# -------------------------------------------------------------------------------------------- deadlines


async def deadlines(ctx: Ctx) -> Found:
    from jarvis.modules.productivity import service as prod

    days = int(ctx.cfg["days"])
    dl = await prod.deadlines(ctx.session, ctx.user_id, days)
    keep = []
    for i in dl["items"]:
        k = i["kind"]
        if k == "reminder":
            continue  # reminders are delivered at their own time
        if k.startswith("application") and not ctx.allowed("career"):
            continue
        if k == "email_deadline" and not ctx.allowed("mail"):
            continue
        keep.append(i)
    if not keep:
        return Found(message=f"Nothing due in the next {days} day(s).")
    overdue = sum(1 for i in keep if i.get("overdue"))
    first = "; ".join(f"{i['due_on']}: {_clip(i['title'], 60)}" for i in keep[:4])
    return Found(
        [
            Item(
                f"deadlines:{ctx.today.isoformat()}",
                f"{len(keep)} deadline(s) in the next {days} day(s)"
                + (f", {overdue} overdue" if overdue else ""),
                first,
                "/productivity",
                "warning" if overdue else "info",
            )
        ],
        message=f"{len(keep)} item(s) due.",
    )


# ------------------------------------------------------------------------------------------ internships


async def internships(ctx: Ctx) -> Found:
    from jarvis.modules.career import service as career

    ctx.require("career")
    note = ""
    if ctx.cfg["refresh_boards"]:
        got = await career.refresh_all(ctx.session, ctx.settings, ctx.user_id, notify_new=False)
        note = f" Refreshed {len(got['refreshed'])} board(s)" + (
            f", {len(got['failed'])} failed." if got["failed"] else "."
        )
    rec = await career.recommendations(ctx.session, ctx.user_id, limit=200, internships=True)
    if rec["profile_empty"]:
        note += " Your career profile is empty, so match scores are low; fill it in on the Career page."
    min_match = int(ctx.cfg["min_match"])
    items = [
        Item(
            f"intern:{o['id']}",
            f"Internship: {_clip(o['title'], 70)} at {_clip(o['company'], 40)}",
            f"Match {o['match']['score']}/100"
            + (f", deadline {o['deadline']}" if o.get("deadline") else "")
            + (f", stipend {o['stipend']}" if o.get("stipend") else ""),
            "/career",
        )
        for o in rec["items"]
        if o.get("match", {}).get("score", 0) >= min_match
    ]
    first = not ctx.state.get("baseline")
    ctx.state["baseline"] = True
    msg = f"{len(items)} internship(s) at match {min_match} or more.{note}"
    if first:
        msg = f"First check: {len(items)} matching internship(s) already listed were noted.{note}"
    return Found(items, message=msg.strip(), baseline=first)


# ----------------------------------------------------------------------------------------------- budget


async def budget(ctx: Ctx) -> Found:
    from jarvis.modules.finance import service as fin

    ctx.require("finance")
    created = await fin.check_alerts(
        ctx.session, ctx.user_id, notify_owner=ctx.notify_owner, deliver_after=ctx.deliver_after
    )
    month = ctx.today.strftime("%Y-%m")
    return Found(
        [Item(f"budget:{month}:{t}", t, "", "/finance", "warning") for t in created],
        message="Checked this month's budgets."
        if created
        else "No budget crossed 80% or 100% since the last check.",
        delivered_by_source=True,
    )


# -------------------------------------------------------------------------------------------- followups


async def followups(ctx: Ctx) -> Found:
    from jarvis.modules.productivity.models import Task

    today = ctx.today
    stale = ctx.now - timedelta(days=int(ctx.cfg["stale_days"]))
    rows = list(
        await ctx.session.scalars(select(Task).where(Task.user_id == ctx.user_id, Task.status != "done"))
    )
    items = []
    for t in rows:
        if t.due_on is not None and t.due_on < today:
            items.append(
                Item(
                    f"overdue:{t.id}",
                    f"Overdue: {_clip(t.title, 80)}",
                    f"Was due {t.due_on.isoformat()}.",
                    "/productivity",
                )
            )
        elif t.status == "doing" and t.updated_at <= stale:
            items.append(
                Item(
                    f"stalled:{t.id}:{t.updated_at.isoformat()}",
                    f"Still in progress: {_clip(t.title, 80)}",
                    f"No change since {t.updated_at.astimezone(ctx.tz).strftime('%d %b')}.",
                    "/productivity",
                )
            )
    return Found(items, message=f"Checked {len(rows)} open task(s).")


# ---------------------------------------------------------------------------------------------- website


async def website(ctx: Ctx) -> Found:
    from jarvis.modules.research.sources import SourceError, fetch_page

    ctx.require("web")
    url = ctx.cfg["url"]
    try:
        page = await fetch_page(ctx.settings, url)
    except SourceError as exc:
        raise Skip(str(exc)) from exc
    text = "\n".join(" ".join(line.split()) for line in str(page["text"]).splitlines() if line.strip())
    text = text[:MAX_PAGE_TEXT]
    digest = hashlib.sha256(text.encode()).hexdigest()
    title = _clip(page.get("title") or ctx.monitor.name, 80)
    prev_hash, prev_text = ctx.state.get("hash"), str(ctx.state.get("text") or "")
    ctx.state.update(hash=digest, text=text, checked_url=page.get("final_url") or url)
    phrase = ctx.cfg["contains"]
    if phrase:
        present = phrase.lower() in text.lower()
        was = bool(ctx.state.get("present"))
        ctx.state["present"] = present
        if prev_hash is None:
            return Found(
                message=f"Baseline saved: '{phrase}' is {'already' if present else 'not yet'} on the page."
            )
        if present and not was:
            return Found(
                [
                    Item(
                        f"web:{ctx.monitor.id}:{digest}",
                        f"'{phrase}' now appears on {title}",
                        url,
                        "/proactive",
                    )
                ],
                message=f"'{phrase}' appeared.",
            )
        return Found(message=f"'{phrase}' is {'still' if present else 'not'} on the page.")
    if prev_hash is None:
        return Found(message="Baseline saved; you will hear when the page changes.")
    if digest == prev_hash:
        return Found(message="No change.")
    added = [
        line[1:].strip()
        for line in difflib.unified_diff(prev_text.splitlines(), text.splitlines(), lineterm="", n=0)
        if line.startswith("+") and not line.startswith("+++") and line[1:].strip()
    ]
    body = (
        "New: " + " · ".join(_clip(a, 120) for a in added[:3]) if added else "Text was removed from the page."
    )
    return Found(
        [Item(f"web:{ctx.monitor.id}:{digest}", f"{title} changed", _clip(body, 400), "/proactive")],
        message=f"Changed: {len(added)} new line(s).",
    )


CHECKS = {
    "briefing": briefing,
    "email": email,
    "github": github,
    "projects": projects,
    "deadlines": deadlines,
    "internships": internships,
    "budget": budget,
    "followups": followups,
    "website": website,
}

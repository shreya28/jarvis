"""Background intelligence (Phase 18, ADR 0019) against real Postgres + Redis.

Outside services are stand-ins: a tiny local website (loopback fetch is allowed only in tests), Gmail rows
written straight into the database, and GitHub / career functions replaced in the test. Every name, address
and number is invented.
"""

from __future__ import annotations

import asyncio
import threading
import uuid
from datetime import UTC, date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select, update

from jarvis.modules.agents.models import AgentRun
from jarvis.modules.agents.registry import REGISTRY
from jarvis.modules.auth.models import User
from jarvis.modules.llm.tools import PROACTIVE_TOOLS, TOOLS, ToolContext
from jarvis.modules.mail.models import MailMessage
from jarvis.modules.notifications.models import Notification
from jarvis.modules.notifications.service import quiet_end
from jarvis.modules.proactive import checks
from jarvis.modules.proactive import service as svc
from jarvis.modules.proactive.models import Monitor, MonitorRun
from jarvis.modules.productivity import service as prod
from tests.conftest import _test_settings, register_owner

PR = "/api/v1/proactive"
IST = ZoneInfo("Asia/Kolkata")


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def owner(client: httpx.AsyncClient, email: str = "owner@example.com") -> dict[str, str]:
    return bearer((await register_owner(client, email))["access_token"])


async def uid(app: FastAPI, email: str = "owner@example.com") -> uuid.UUID:
    async with app.state.db.sessionmaker() as s:
        return (await s.scalars(select(User.id).where(User.email == email))).one()


async def make(client: httpx.AsyncClient, h: dict[str, str], kind: str, **body: Any) -> dict[str, Any]:
    r = await client.post(f"{PR}/monitors", headers=h, json={"kind": kind, **body})
    assert r.status_code == 201, r.text
    return r.json()  # type: ignore[no-any-return]


async def grant(client: httpx.AsyncClient, h: dict[str, str], *sources: str) -> None:
    r = await client.patch(f"{PR}/prefs", headers=h, json={"sources": dict.fromkeys(sources, True)})
    assert r.status_code == 200, r.text


async def run(client: httpx.AsyncClient, h: dict[str, str], mid: str) -> dict[str, Any]:
    r = await client.post(f"{PR}/monitors/{mid}/run", headers=h)
    assert r.status_code == 200, r.text
    return r.json()  # type: ignore[no-any-return]


async def notes(
    client: httpx.AsyncClient, h: dict[str, str], source: str = "proactive"
) -> list[dict[str, Any]]:
    items = (await client.get("/api/v1/notifications", headers=h, params={"limit": 100})).json()["items"]
    return [n for n in items if n["source"] == source]


# ----------------------------------------------------------------------------------------- pure rules


def test_quiet_hours_window() -> None:
    on = {"timezone": "Asia/Kolkata", "quiet_hours": {"enabled": True, "start": "22:00", "end": "07:00"}}
    at = lambda h, m=0, d=1: datetime(2027, 1, d, h, m, tzinfo=IST)  # noqa: E731
    assert quiet_end(on, at(23, 30)) == datetime(2027, 1, 2, 7, 0, tzinfo=IST).astimezone(UTC)
    assert quiet_end(on, at(2, 0)) == datetime(2027, 1, 1, 7, 0, tzinfo=IST).astimezone(UTC)
    assert quiet_end(on, at(7, 0)) is None and quiet_end(on, at(12, 0)) is None
    day = {**on, "quiet_hours": {"enabled": True, "start": "13:00", "end": "14:00"}}
    assert quiet_end(day, at(13, 30)) == datetime(2027, 1, 1, 14, 0, tzinfo=IST).astimezone(UTC)
    assert quiet_end(day, at(14, 0)) is None
    assert (
        quiet_end({**on, "quiet_hours": {"enabled": False, "start": "22:00", "end": "07:00"}}, at(23)) is None
    )
    assert (
        quiet_end({**on, "quiet_hours": {"enabled": True, "start": "09:00", "end": "09:00"}}, at(9)) is None
    )


def test_schedule_and_backoff() -> None:
    now = datetime(2027, 1, 1, 9, 0, tzinfo=IST).astimezone(UTC)
    daily = Monitor(kind="briefing", every_minutes=60, config={"time": "08:00"}, failures=0)
    assert svc.next_due(daily, now, IST) == datetime(2027, 1, 2, 8, 0, tzinfo=IST).astimezone(UTC)
    daily.config = {"time": "10:30"}
    assert svc.next_due(daily, now, IST) == datetime(2027, 1, 1, 10, 30, tzinfo=IST).astimezone(UTC)
    every = Monitor(kind="email", every_minutes=60, config={}, failures=1)
    assert svc.next_due(every, now, IST) == now + timedelta(minutes=60)
    assert svc.backoff(every, now) == now + timedelta(minutes=60)
    every.failures = 3
    assert svc.backoff(every, now) == now + timedelta(minutes=240)
    every.failures = 20
    assert svc.backoff(every, now) == now + timedelta(minutes=960)
    slow = Monitor(kind="website", every_minutes=1440, config={}, failures=9)
    assert svc.backoff(slow, now) == now + timedelta(days=1)  # never more than a day


# ------------------------------------------------------------------------------------ configuration


async def test_monitors_start_off_and_need_data_access(app: FastAPI, client: httpx.AsyncClient) -> None:
    h = await owner(client)
    kinds = (await client.get(f"{PR}/kinds", headers=h)).json()
    assert [k["kind"] for k in kinds] == [
        "briefing",
        "email",
        "github",
        "projects",
        "deadlines",
        "internships",
        "budget",
        "followups",
        "website",
    ]
    prefs = (await client.get(f"{PR}/prefs", headers=h)).json()
    assert prefs["background"] is True and not any(prefs["sources"].values())

    m = await make(client, h, "email")
    assert m["enabled"] is False and m["next_run_at"] is None and m["missing_access"] == ["mail"]
    assert (await client.post(f"{PR}/monitors", headers=h, json={"kind": "email"})).status_code == 409
    refused = await client.patch(f"{PR}/monitors/{m['id']}", headers=h, json={"enabled": True})
    assert refused.status_code == 409 and "Mail (Gmail)" in refused.json()["detail"]
    await grant(client, h, "mail")
    on = (await client.patch(f"{PR}/monitors/{m['id']}", headers=h, json={"enabled": True})).json()
    assert on["enabled"] is True and on["next_run_at"] is not None and on["missing_access"] == []

    too_often = await client.patch(f"{PR}/monitors/{m['id']}", headers=h, json={"every_minutes": 5})
    assert too_often.status_code == 422 and "every 15" in too_often.json()["detail"]
    bad_url = await client.post(
        f"{PR}/monitors", headers=h, json={"kind": "website", "config": {"url": "ftp://x"}}
    )
    assert bad_url.status_code == 422
    creds = await client.post(
        f"{PR}/monitors", headers=h, json={"kind": "website", "config": {"url": "https://a:b@example.org/"}}
    )
    assert creds.status_code == 422
    unknown = await client.patch(f"{PR}/prefs", headers=h, json={"sources": {"bank": True}})
    assert unknown.status_code == 422

    app.state.settings = app.state.settings.model_copy(update={"allow_registration": True})
    other = await owner(client, "other@example.com")
    assert (await client.get(f"{PR}/monitors", headers=other)).json() == []
    assert (
        await client.patch(f"{PR}/monitors/{m['id']}", headers=other, json={"enabled": False})
    ).status_code == 404
    assert (await client.post(f"{PR}/monitors/{m['id']}/run", headers=other)).status_code == 404

    # Turning access off later does not silently disable the monitor: its runs say why they were skipped.
    await client.patch(f"{PR}/prefs", headers=h, json={"sources": {"mail": False}})
    out = await run(client, h, m["id"])
    assert out["status"] == "skipped" and "Data access to Mail (Gmail) is off" in out["message"]
    listed = (await client.get(f"{PR}/monitors", headers=h)).json()[0]
    assert listed["enabled"] is True and listed["missing_access"] == ["mail"]
    assert (await client.delete(f"{PR}/monitors/{m['id']}", headers=h)).status_code == 204


# ------------------------------------------------------------------------------- follow-ups and holds


async def _task(client: httpx.AsyncClient, h: dict[str, str], title: str, due: date | None, **kw: Any) -> str:
    body: dict[str, Any] = {"title": title, **kw}
    if due:
        body["due_on"] = due.isoformat()
    r = await client.post("/api/v1/productivity/tasks", headers=h, json=body)
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


async def test_follow_ups_notify_once_and_feed_keeps_quiet(app: FastAPI, client: httpx.AsyncClient) -> None:
    h = await owner(client)
    today = datetime.now(IST).date()
    await _task(client, h, "Return library books", today - timedelta(days=2))
    stalled = await _task(client, h, "Draft lab report", None)
    await client.patch(f"/api/v1/productivity/tasks/{stalled}", headers=h, json={"status": "doing"})
    async with app.state.db.sessionmaker() as s:
        from jarvis.modules.productivity.models import Task

        await s.execute(
            update(Task)
            .where(Task.id == uuid.UUID(stalled))
            .values(updated_at=datetime.now(UTC) - timedelta(days=5))
        )
        await s.commit()
    m = await make(client, h, "followups", config={"stale_days": 3})
    first = await run(client, h, m["id"])
    assert first["status"] == "ok" and first["found"] == 2 and first["notified"] == 2 and first["held"] == 0
    titles = sorted(n["title"] for n in await notes(client, h))
    assert titles == ["Overdue: Return library books", "Still in progress: Draft lab report"]
    again = await run(client, h, m["id"])
    assert again["found"] == 0 and again["notified"] == 0  # nothing repeated
    assert len(await notes(client, h)) == 2

    # "feed": found and kept on the Proactive page, no notification.
    await _task(client, h, "Pay hostel fee", today - timedelta(days=1))
    await client.patch(f"{PR}/monitors/{m['id']}", headers=h, json={"delivery": "feed"})
    quiet = await run(client, h, m["id"])
    assert quiet["found"] == 1 and quiet["notified"] == 0
    assert len(await notes(client, h)) == 2
    feed = (await client.get(f"{PR}/feed", headers=h)).json()
    assert feed[0]["title"] == "Overdue: Pay hostel fee" and feed[0]["monitor"] == "Task follow-ups"
    history = (await client.get(f"{PR}/monitors/{m['id']}/runs", headers=h)).json()
    assert [r["trigger"] for r in history] == ["manual"] * 3


async def test_quiet_hours_hold_notifications_until_they_end(app: FastAPI, client: httpx.AsyncClient) -> None:
    h = await owner(client)
    now = datetime.now(IST)
    window = {
        "enabled": True,
        "start": (now - timedelta(hours=1)).strftime("%H:%M"),
        "end": (now + timedelta(hours=1)).strftime("%H:%M"),
    }
    assert (
        await client.patch("/api/v1/settings", headers=h, json={"quiet_hours": window})
    ).status_code == 200
    await _task(client, h, "Renew bus pass", now.date() - timedelta(days=1))
    m = await make(client, h, "followups")
    before = (await client.get("/api/v1/notifications", headers=h)).json()["unread"]
    out = await run(client, h, m["id"])
    assert out["notified"] == 1 and out["held"] == 1
    assert await notes(client, h) == []
    listing = (await client.get("/api/v1/notifications", headers=h)).json()
    assert listing["unread"] == before  # held notifications are not counted yet
    ov = (await client.get(f"{PR}/overview", headers=h)).json()
    assert ov["in_quiet_hours"] is True and ov["quiet_until"]
    assert (await client.post("/api/v1/notifications/read-all", headers=h)).status_code in (200, 204)
    async with app.state.db.sessionmaker() as s:
        held = (await s.scalars(select(Notification).where(Notification.source == "proactive"))).one()
        assert held.read_at is None  # "mark all read" did not swallow it
        held.deliver_after = datetime.now(UTC) - timedelta(seconds=1)  # quiet hours are over
        await s.commit()
    shown = await notes(client, h)
    assert [n["title"] for n in shown] == ["Overdue: Renew bus pass"] and shown[0]["read_at"] is None


async def test_productivity_automations_hold_and_step_aside(app: FastAPI, client: httpx.AsyncClient) -> None:
    h = await owner(client)
    noon = datetime.combine(datetime.now(IST).date(), datetime.min.time(), tzinfo=IST) + timedelta(hours=12)
    await client.put(
        "/api/v1/productivity/preferences", headers=h, json={"daily_briefing": True, "deadline_alerts": True}
    )
    await _task(client, h, "Submit form", noon.date() + timedelta(days=1))
    b = await make(client, h, "briefing")
    await client.patch(f"{PR}/monitors/{b['id']}", headers=h, json={"enabled": True})
    async with app.state.db.sessionmaker() as s:
        assert await prod.run_automations(s, noon.astimezone(UTC)) == 1  # deadline alert only
    await client.patch(
        "/api/v1/settings",
        headers=h,
        json={"quiet_hours": {"enabled": True, "start": "11:00", "end": "13:00"}},
    )
    async with app.state.db.sessionmaker() as s:
        n = (await s.scalars(select(Notification).where(Notification.source == "productivity"))).one()
        assert n.deliver_after is None  # raised before quiet hours were set
        await s.delete(n)
        from jarvis.modules.productivity.models import ProductivityPrefs

        row = (await s.scalars(select(ProductivityPrefs))).one()
        row.state = {}
        await s.commit()
    async with app.state.db.sessionmaker() as s:
        assert await prod.run_automations(s, noon.astimezone(UTC)) == 1
        held = (await s.scalars(select(Notification).where(Notification.source == "productivity"))).one()
        assert held.deliver_after == datetime.combine(noon.date(), datetime.min.time(), tzinfo=IST).replace(
            hour=13
        ).astimezone(UTC)


# ----------------------------------------------------------------------------------------- scheduler


async def test_scheduler_claims_once_recovers_and_backs_off(
    app: FastAPI, client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = await owner(client)
    m = await make(client, h, "projects")
    await client.patch(f"{PR}/monitors/{m['id']}", headers=h, json={"enabled": True})
    db = app.state.db

    async def claim() -> list[uuid.UUID]:
        async with db.sessionmaker() as s:
            return await svc.claim_due(s)

    a, b = await asyncio.gather(claim(), claim())
    assert sorted(a + b) == [uuid.UUID(m["id"])]  # exactly one worker got it
    assert await claim() == []  # leased
    async with db.sessionmaker() as s:  # the worker crashed: its lease lapses
        await s.execute(update(Monitor).values(lease_until=datetime.now(UTC) - timedelta(seconds=1)))
        await s.commit()
    assert await claim() == [uuid.UUID(m["id"])]
    async with db.sessionmaker() as s:
        await s.execute(update(Monitor).values(lease_until=None))
        await s.commit()

    assert await svc.sweep_once(db, app.state.settings) == 1
    async with db.sessionmaker() as s:
        mon = await s.get(Monitor, uuid.UUID(m["id"]))
        assert mon is not None and mon.last_status == "ok" and mon.lease_until is None
        assert mon.next_run_at is not None and mon.next_run_at > datetime.now(UTC) + timedelta(minutes=55)
        run_row = (await s.scalars(select(MonitorRun))).one()
        assert run_row.trigger == "schedule"

    # Background execution off: due monitors wait; back on, they run once at the next sweep.
    await client.patch(f"{PR}/prefs", headers=h, json={"background": False})
    async with db.sessionmaker() as s:
        await s.execute(update(Monitor).values(next_run_at=datetime.now(UTC) - timedelta(days=3)))
        await s.commit()
    assert await svc.sweep_once(db, app.state.settings) == 0
    await client.patch(f"{PR}/prefs", headers=h, json={"background": True})
    assert await svc.sweep_once(db, app.state.settings) == 1
    assert await svc.sweep_once(db, app.state.settings) == 0  # no backfill of missed runs

    async def broken(ctx: checks.Ctx) -> checks.Found:
        raise RuntimeError("boom")

    monkeypatch.setitem(checks.CHECKS, "projects", broken)
    for _ in range(3):
        out = await run(client, h, m["id"])
        assert out["status"] == "error" and out["message"] == "The check failed (RuntimeError)."
    listed = (await client.get(f"{PR}/monitors", headers=h)).json()[0]
    assert listed["failures"] == 3 and listed["enabled"] is True
    alert = await notes(client, h)
    assert len(alert) == 1 and "failed 3 times in a row" in alert[0]["title"]
    await run(client, h, m["id"])
    assert len(await notes(client, h)) == 1  # one alert, not one per failure


# ---------------------------------------------------------------------------------- what monitors see


async def test_projects_reports_failures_and_long_waits_once(app: FastAPI, client: httpx.AsyncClient) -> None:
    h = await owner(client)
    user = await uid(app)
    old = datetime.now(UTC) - timedelta(hours=6)
    async with app.state.db.sessionmaker() as s:
        s.add(AgentRun(user_id=user, goal="Summarise my week", status="failed"))
        s.add(AgentRun(user_id=user, goal="Book a hall", status="waiting_approval", updated_at=old))
        s.add(AgentRun(user_id=user, goal="Fresh one", status="waiting_approval"))
        await s.commit()
    m = await make(client, h, "projects", config={"stale_hours": 4})
    out = await run(client, h, m["id"])
    assert out["found"] == 2
    titles = sorted(n["title"] for n in await notes(client, h))
    assert titles == ["An agent run failed", "An agent run is waiting for your approval"]
    assert all(n["link"].startswith("/agents?run=") for n in await notes(client, h))
    assert (await run(client, h, m["id"]))["found"] == 0


async def test_briefing_includes_only_allowed_sources(app: FastAPI, client: httpx.AsyncClient) -> None:
    h = await owner(client)
    user = await uid(app)
    today = datetime.now(IST).date()
    await _task(client, h, "Revise chapter 4", today)
    async with app.state.db.sessionmaker() as s:
        s.add(
            MailMessage(
                user_id=user,
                gmail_id="g1",
                thread_id="t1",
                from_name="Dean (example)",
                from_addr="dean@example.edu",
                subject="Project review",
                received_at=datetime.now(UTC) - timedelta(hours=3),
                needs_reply=True,
            )
        )
        await s.commit()
    m = await make(client, h, "briefing")
    await run(client, h, m["id"])
    body = (await notes(client, h))[0]["body"]
    assert "Tasks: 1 due today, 0 overdue (Revise chapter 4)." in body and "Mail:" not in body
    await grant(client, h, "mail")
    async with app.state.db.sessionmaker() as s:
        await s.execute(update(Monitor).values(state={}))
        await s.commit()
    await run(client, h, m["id"])
    assert "Mail: 1 message(s) from the last week may need a reply." in (await notes(client, h))[0]["body"]


async def test_email_monitor(
    app: FastAPI, client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from jarvis.modules.mail import service as mail

    h = await owner(client)
    user = await uid(app)
    m = await make(client, h, "email")
    await grant(client, h, "mail")
    out = await run(client, h, m["id"])
    assert out["status"] == "skipped"  # no Google client in tests: the reason is shown, nothing invented

    async def fresh(*_a: Any, **_k: Any) -> None:
        return None

    monkeypatch.setattr(mail, "ensure_fresh", fresh)
    async with app.state.db.sessionmaker() as s:
        for gid, extra in {
            "h1": {"subject": "Fee deadline moved", "priority": "high"},
            "r1": {"subject": "Can you confirm?", "needs_reply": True},
            "n1": {"subject": "Newsletter"},
        }.items():
            s.add(
                MailMessage(
                    user_id=user,
                    gmail_id=gid,
                    thread_id="t" + gid,
                    from_name="Office (example)",
                    from_addr="office@example.edu",
                    received_at=datetime.now(UTC) - timedelta(hours=1),
                    **extra,
                )
            )
        await s.commit()
    out = await run(client, h, m["id"])
    assert out["status"] == "ok" and out["notified"] == 2
    titles = sorted(n["title"] for n in await notes(client, h))
    assert titles == [
        "Email (high priority): Fee deadline moved",
        "Email (may need a reply): Can you confirm?",
    ]
    await client.patch(f"{PR}/monitors/{m['id']}", headers=h, json={"config": {"only_high_priority": True}})
    assert (await run(client, h, m["id"]))["notified"] == 0


async def test_github_monitor_learns_first_then_reports_new(
    app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    from jarvis.modules.github import service as gh

    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 50000))
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        h = await owner(client)
        m = await make(client, h, "github", config={"repos": ["example-org/site"]})
        await grant(client, h, "github")
        skipped = await run(client, h, m["id"])
        assert skipped["status"] == "skipped" and "GitHub App" in skipped["message"]
    runs = [{"id": 1, "name": "CI", "branch": "main", "sha": "abc1234", "conclusion": "failure"}]
    pulls = [{"number": 7, "title": "Fix footer", "author": "dev-example"}]

    async def wr(_s: Any, full: str, branch: str | None = None) -> list[dict[str, Any]]:
        return list(runs)

    async def pl(_s: Any, full: str, state: str = "open") -> list[dict[str, Any]]:
        return list(pulls)

    async def vu(_s: Any, full: str) -> dict[str, Any]:
        return {"available": True, "alerts": []}

    monkeypatch.setattr(gh, "workflow_runs", wr)
    monkeypatch.setattr(gh, "pulls", pl)
    monkeypatch.setattr(gh, "vulnerabilities", vu)
    fake = SimpleNamespace(github_configured=True)
    user = await uid(app)
    async with app.state.db.sessionmaker() as s:
        mon = (await s.scalars(select(Monitor))).one()
        first = await svc.run_monitor(s, fake, mon)  # type: ignore[arg-type]
        assert (
            first["status"] == "ok"
            and first["notified"] == 0
            and "existing item(s) noted" in first["message"]
        )
    runs.append({"id": 2, "name": "CI", "branch": "main", "sha": "def5678", "conclusion": "failure"})
    async with app.state.db.sessionmaker() as s:
        mon = (await s.scalars(select(Monitor))).one()
        second = await svc.run_monitor(s, fake, mon)  # type: ignore[arg-type]
        assert second["notified"] == 1
        n = (
            await s.scalars(
                select(Notification).where(Notification.user_id == user, Notification.source == "proactive")
            )
        ).one()
        assert n.title == "example-org/site: workflow 'CI' failed" and "def5678" in (n.body or "")


async def test_internships_quietly_refresh_and_report_good_matches(
    app: FastAPI, client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from jarvis.modules.career import service as career

    h = await owner(client)
    calls: list[bool] = []
    listed = [{"id": "o1", "title": "Data intern", "company": "Example Labs", "match": {"score": 72}}]

    async def refresh(_s: Any, _c: Any, _u: Any, *, notify_new: bool = True) -> dict[str, Any]:
        calls.append(notify_new)
        return {"refreshed": [1], "failed": []}

    async def rec(*_a: Any, **_k: Any) -> dict[str, Any]:
        return {"items": list(listed), "profile_empty": False}

    monkeypatch.setattr(career, "refresh_all", refresh)
    monkeypatch.setattr(career, "recommendations", rec)
    m = await make(client, h, "internships", config={"min_match": 60})
    await grant(client, h, "career")
    first = await run(client, h, m["id"])
    assert first["notified"] == 0 and calls == [False]  # boards refreshed without their own notification
    listed.append({"id": "o2", "title": "Design intern", "company": "Example Studio", "match": {"score": 40}})
    listed.append(
        {
            "id": "o3",
            "title": "ML intern",
            "company": "Example AI",
            "match": {"score": 81},
            "stipend": "₹15,000",
        }
    )
    second = await run(client, h, m["id"])
    assert second["notified"] == 1
    n = (await notes(client, h))[0]
    assert n["title"] == "Internship: ML intern at Example AI" and "₹15,000" in n["body"]


async def test_budget_monitor_passes_delivery_choices(
    app: FastAPI, client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from jarvis.modules.finance import service as fin

    h = await owner(client)
    seen: list[dict[str, Any]] = []

    async def alerts(_s: Any, _u: Any, **kw: Any) -> list[str]:
        seen.append(kw)
        return ["Food budget exceeded"] if len(seen) == 1 else []

    monkeypatch.setattr(fin, "check_alerts", alerts)
    m = await make(client, h, "budget", delivery="feed")
    await grant(client, h, "finance")
    out = await run(client, h, m["id"])
    assert out["found"] == 1 and out["notified"] == 0
    assert seen[0] == {"notify_owner": False, "deliver_after": None}


# ------------------------------------------------------------------------------------------- websites


class _Site(BaseHTTPRequestHandler):
    body = "<html><head><title>Results</title></head><body><p>Results will be posted soon.</p></body></html>"

    def do_GET(self) -> None:
        if self.path != "/notice":
            self.send_response(404)
            self.end_headers()
            return
        raw = self.body.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *_a: Any) -> None:
        pass


@pytest.fixture
def site() -> Any:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Site)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}/notice"
    srv.shutdown()


async def test_website_monitor(app: FastAPI, client: httpx.AsyncClient, site: str) -> None:
    h = await owner(client)
    m = await make(client, h, "website", config={"url": site})
    await grant(client, h, "web")
    # The app's own settings refuse local addresses, as in production.
    refused = await run(client, h, m["id"])
    assert refused["status"] == "skipped" and "private or local network" in refused["message"]
    loopback = _test_settings(research_fetch_loopback=True)

    async def go() -> dict[str, Any]:
        async with app.state.db.sessionmaker() as s:
            mon = (await s.scalars(select(Monitor))).one()
            return await svc.run_monitor(s, loopback, mon)

    assert (await go())["message"] == "Baseline saved; you will hear when the page changes."
    assert (await go())["message"] == "No change."
    _Site.body = _Site.body.replace("Results will be posted soon.", "Results are out: see list B.")
    changed = await go()
    assert changed["notified"] == 1
    n = (await notes(client, h))[0]
    assert n["title"] == "Results changed" and "Results are out: see list B." in n["body"]

    await client.patch(f"{PR}/monitors/{m['id']}", headers=h, json={"config": {"contains": "list C"}})
    assert "not yet" in (await go())["message"]  # a new phrase starts a new baseline
    _Site.body = _Site.body.replace("list B", "list C")
    appeared = await go()
    assert appeared["notified"] == 1
    assert (await notes(client, h))[0]["title"] == "'list C' now appears on Results"
    assert (await go())["notified"] == 0


# ---------------------------------------------------------------------------------------- agent tools


async def test_agent_tools_need_approval_and_create_switched_off(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    assert TOOLS["proactive_monitors"].level == 1 and TOOLS["proactive_create_monitor"].level == 3
    assert set(PROACTIVE_TOOLS) <= set(REGISTRY["productivity"].tools)
    assert "Create a 'Website monitoring' monitor for https://example.org" in TOOLS[
        "proactive_create_monitor"
    ].summarize({"kind": "website", "config": {"url": "https://example.org"}})
    h = await owner(client)
    user = await uid(app)
    async with app.state.db.sessionmaker() as s:
        ctx = ToolContext(session=s, user_id=user, timezone="Asia/Kolkata", actor="productivity")
        made = await TOOLS["proactive_create_monitor"].fn(ctx, {"kind": "deadlines"})
        assert made["enabled"] is False
        listed = await TOOLS["proactive_monitors"].fn(ctx, {})
        assert listed["monitors"][0]["kind"] == "deadlines" and listed["monitors"][0]["enabled"] is False
    mon = (await client.get(f"{PR}/monitors", headers=h)).json()[0]
    assert mon["created_by"] == "productivity"
    await client.patch(f"{PR}/prefs", headers=h, json={"agents_may_propose": False})
    async with app.state.db.sessionmaker() as s:
        ctx = ToolContext(session=s, user_id=user, timezone="Asia/Kolkata", actor="productivity")
        refused = await TOOLS["proactive_create_monitor"].fn(
            ctx, {"kind": "website", "config": {"url": "https://example.org"}}
        )
        assert "does not allow" in refused["error"]

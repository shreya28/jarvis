"""Phase 16 — Productivity (ADR 0017): Google Calendar (its own consent, calendar.events only), tasks,
reminders, email-derived tasks, deadlines from every module, daily briefings and weekly summaries,
project scheduling, notifications, and background automations that run only when the owner turns them on.
Checkpoint 16: the calendar demo. Tested against tests/fake_gmail.py (Google stand-in, invented data).
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr

from jarvis.core.reliability import reset_breakers
from jarvis.main import create_app
from jarvis.modules.agents.registry import REGISTRY
from jarvis.modules.llm.tools import PRODUCTIVITY_TOOLS, TOOLS
from jarvis.modules.mail.models import MailMessage
from jarvis.modules.productivity import service as svc
from tests.conftest import _test_settings, _truncate
from tests.fake_gmail import CALENDAR_SCOPE, CLIENT_ID, CLIENT_SECRET, OWNER, SCOPE, FakeGoogle
from tests.fake_llm import tool_call_reply
from tests.test_agents import AP, Script, detail, local_models, out, second_user, start, use  # noqa: F401
from tests.test_computer import last_tool_result
from tests.test_memory_api import drain, owner

P = "/api/v1/productivity"
CALLBACK = "http://testserver/api/v1/productivity/calendar/oauth/callback"
IST = ZoneInfo("Asia/Kolkata")


@pytest.fixture
def google() -> Iterator[FakeGoogle]:
    fake = FakeGoogle()
    fake.base = fake.start()  # type: ignore[attr-defined]
    yield fake
    fake.stop()


@pytest.fixture
async def app(migrated_db: str, google: FakeGoogle) -> AsyncIterator[FastAPI]:
    _truncate(migrated_db)
    reset_breakers()
    application = create_app(
        _test_settings(
            google_client_id=CLIENT_ID,
            google_client_secret=SecretStr(CLIENT_SECRET),
            google_calendar_redirect_uri=CALLBACK,
            web_url="http://web.test",
            **google.urls(google.base),  # type: ignore[attr-defined]
        )
    )
    async with application.router.lifespan_context(application):
        await application.state.redis.flushdb()
        yield application


async def connect(client: httpx.AsyncClient, h: dict[str, str]) -> httpx.Response:
    r = await client.post(f"{P}/calendar/connect", headers=h)
    assert r.status_code == 200, r.text
    url = r.json()["url"]
    q = parse_qs(urlparse(url).query)
    assert q["scope"] == [CALENDAR_SCOPE] and q["redirect_uri"] == [CALLBACK]
    assert q["include_granted_scopes"] == ["false"] and q["access_type"] == ["offline"]
    async with httpx.AsyncClient() as browser:
        consent = await browser.get(url)
    back = urlparse(consent.headers["location"])
    return await client.get(f"{back.path}?{back.query}")


async def connected(client: httpx.AsyncClient) -> dict[str, str]:
    h = await owner(client)
    r = await connect(client, h)
    assert r.status_code == 303, r.text
    assert r.headers["location"] == "http://web.test/productivity?calendar=connected"
    return h


def _local(days: int = 0, hour: int = 10, minute: int = 0) -> datetime:
    d = datetime.now(IST).date() + timedelta(days=days)
    return datetime(d.year, d.month, d.day, hour, minute, tzinfo=IST)


# ============================================================================================ calendar


async def test_calendar_needs_the_owners_google_client(app_factory: Any, migrated_db: str) -> None:
    _truncate(migrated_db)
    application = app_factory(google_client_id="", google_client_secret=SecretStr(""))
    async with application.router.lifespan_context(application):
        await application.state.redis.flushdb()
        transport = httpx.ASGITransport(app=application, client=("127.0.0.1", 50000))
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
            h = await owner(c)
            st = (await c.get(f"{P}/calendar/status", headers=h)).json()
            assert st["configured"] is False and "JARVIS_GOOGLE_CLIENT_ID" in st["setup_note"]
            assert st["scope"] == CALENDAR_SCOPE
            r = await c.post(f"{P}/calendar/connect", headers=h)
            assert r.status_code == 409 and "redirect URI" in r.text
            ev = await c.get(f"{P}/calendar/events", headers=h)
            assert ev.status_code == 409 and "calendar-not-configured" in ev.text
            # the briefing still works without a calendar, and says why it has no events
            b = (await c.get(f"{P}/briefing", headers=h)).json()
            assert b["events"] == [] and b["calendar_note"] == "Google Calendar is not connected."


async def test_connect_read_and_refresh(app: FastAPI, client: httpx.AsyncClient, google: FakeGoogle) -> None:
    h = await owner(client)
    assert (await client.get(f"{P}/calendar/events", headers=h)).status_code == 409  # not connected yet
    r = await connect(client, h)
    assert r.headers["location"].endswith("calendar=connected")
    st = (await client.get(f"{P}/calendar/status", headers=h)).json()
    assert st["connected"] and st["email"] == OWNER and st["calendar_timezone"] == "Asia/Kolkata"
    start_ = datetime.now(UTC) - timedelta(days=1)
    evs = (
        await client.get(
            f"{P}/calendar/events",
            headers=h,
            params={"start": start_.isoformat(), "end": (start_ + timedelta(days=7)).isoformat()},
        )
    ).json()
    assert [e["summary"] for e in evs] == ["Team stand-up", "Project review", "Office holiday"]
    assert evs[0]["attendees"] == 1 and evs[2]["all_day"] is True and evs[1]["location"] == "Room 2"
    google.expire_access_tokens()
    again = await client.get(f"{P}/calendar/events", headers=h, params={"start": start_.isoformat()})
    assert again.status_code == 200 and len(again.json()) == 3
    assert google.requests.count("POST /token") == 2  # the code exchange, then one refresh
    # a same-origin callback replay is refused: the state is single-use
    replay = await client.get(f"{P}/calendar/oauth/callback", params={"state": "made-up", "code": "x"})
    assert replay.headers["location"].endswith("calendar=expired")


async def test_consent_problems_are_reported(
    app: FastAPI, client: httpx.AsyncClient, google: FakeGoogle
) -> None:
    h = await owner(client)
    google.deny = True
    assert (await connect(client, h)).headers["location"].endswith("calendar=denied")
    google.deny = False
    google.grant_scope = SCOPE  # the owner unticked the calendar box: only Gmail scopes came back
    assert (await connect(client, h)).headers["location"].endswith("calendar=scopes")
    assert google.revoked  # the unusable token is revoked at once
    google.grant_scope = None
    google.give_refresh = False
    assert (await connect(client, h)).headers["location"].endswith("calendar=no-refresh")
    st = (await client.get(f"{P}/calendar/status", headers=h)).json()
    assert st["connected"] is False


async def test_events_are_created_changed_and_deleted_without_emailing_guests(
    app: FastAPI, client: httpx.AsyncClient, google: FakeGoogle
) -> None:
    h = await connected(client)
    body = {"summary": "Thesis review", "start": _local(2, 15).isoformat(), "end": _local(2, 16).isoformat()}
    ev = (await client.post(f"{P}/calendar/events", headers=h, json=body)).json()
    assert ev["created_by_jarvis"] is True and ev["summary"] == "Thesis review"
    assert google.event_calls[-1]["sendUpdates"] == "none"
    assert google.event_calls[-1]["body"]["start"]["timeZone"] == "Asia/Kolkata"
    invite = {**body, "summary": "Lab sync", "attendees": ["Asha@Example.com"], "notify_guests": True}
    await client.post(f"{P}/calendar/events", headers=h, json=invite)
    assert google.event_calls[-1]["sendUpdates"] == "all"
    assert google.event_calls[-1]["body"]["attendees"] == [{"email": "asha@example.com"}]
    bad = await client.post(f"{P}/calendar/events", headers=h, json={**body, "attendees": ["not-an-email"]})
    assert bad.status_code == 422 and "not an email address" in bad.text
    backwards = await client.post(f"{P}/calendar/events", headers=h, json={**body, "end": body["start"]})
    assert backwards.status_code == 422
    allday = {"summary": "Pongal", "start": "2027-01-14", "end": "2027-01-15"}
    assert (await client.post(f"{P}/calendar/events", headers=h, json=allday)).json()["all_day"] is True
    ch = await client.patch(f"{P}/calendar/events/{ev['id']}", headers=h, json={"location": "Library"})
    assert ch.json()["location"] == "Library" and google.event_calls[-1]["sendUpdates"] == "none"
    no = await client.post(f"{P}/calendar/events/{ev['id']}/delete", headers=h, json={"confirm": False})
    assert no.status_code == 422
    gone = await client.post(f"{P}/calendar/events/{ev['id']}/delete", headers=h, json={"confirm": True})
    assert gone.status_code == 204 and ev["id"] not in google.events
    missing = await client.patch(f"{P}/calendar/events/nope", headers=h, json={"summary": "x"})
    assert missing.status_code == 404


async def test_disconnect_revokes(app: FastAPI, client: httpx.AsyncClient, google: FakeGoogle) -> None:
    h = await connected(client)
    out_ = (await client.delete(f"{P}/calendar/account", headers=h)).json()
    assert out_ == {"disconnected": True, "revoked_at_google": True}
    assert (await client.get(f"{P}/calendar/status", headers=h)).json()["connected"] is False


# ============================================================================================ tasks


async def test_tasks_sort_and_complete(app: FastAPI, client: httpx.AsyncClient) -> None:
    h = await owner(client)
    today = datetime.now(IST).date()
    for title, due, prio in (
        ("Later", today + timedelta(days=9), "normal"),
        ("Late", today - timedelta(days=2), "low"),
        ("Soon high", today + timedelta(days=1), "high"),
        ("No date", None, "high"),
    ):
        body: dict[str, Any] = {"title": title, "priority": prio}
        if due:
            body["due_on"] = due.isoformat()
        assert (await client.post(f"{P}/tasks", headers=h, json=body)).status_code == 201
    got = (await client.get(f"{P}/tasks", headers=h)).json()
    assert [t["title"] for t in got] == ["Late", "Soon high", "Later", "No date"]
    assert got[0]["overdue"] is True and got[0]["source"] == "owner"
    done = await client.patch(f"{P}/tasks/{got[0]['id']}", headers=h, json={"status": "done"})
    assert done.json()["completed_at"] and done.json()["overdue"] is False
    assert len((await client.get(f"{P}/tasks", headers=h, params={"status": "open"})).json()) == 3
    assert (
        await client.post(f"{P}/tasks", headers=h, json={"title": "x", "estimate_minutes": 2})
    ).status_code == 422
    assert (await client.delete(f"{P}/tasks/{got[1]['id']}", headers=h)).status_code == 204
    other = await second_user(app, client)
    assert (await client.get(f"{P}/tasks", headers=other)).json() == []
    assert (
        await client.patch(f"{P}/tasks/{got[2]['id']}", headers=other, json={"title": "x"})
    ).status_code == 404


async def _mail(app: FastAPI, user_email: str, **rows: dict[str, Any]) -> None:
    from sqlalchemy import select

    from jarvis.modules.auth.models import User

    async with app.state.db.sessionmaker() as s:
        uid = (await s.scalars(select(User.id).where(User.email == user_email))).one()
        for gid, extra in rows.items():
            s.add(
                MailMessage(
                    user_id=uid,
                    gmail_id=gid,
                    thread_id="t" + gid,
                    from_name="Registrar (example)",
                    from_addr="registrar@example.edu",
                    subject=extra.pop("subject"),
                    received_at=datetime.now(UTC) - timedelta(days=1),
                    **extra,
                )
            )
        await s.commit()


async def test_tasks_come_from_email_once(app: FastAPI, client: httpx.AsyncClient) -> None:
    h = await owner(client)
    me = (await client.get("/api/v1/auth/me", headers=h)).json()["email"]
    due = datetime.now(IST).date() + timedelta(days=4)
    await _mail(
        app,
        me,
        g1={"subject": "Submit the fee form", "next_deadline": due, "priority": "high"},
        g2={"subject": "Can you confirm Friday?", "needs_reply": True},
        g3={"subject": "Newsletter"},
    )
    sug = (await client.get(f"{P}/tasks/from-email", headers=h)).json()
    assert {s["gmail_id"] for s in sug} == {"g1", "g2"}
    reply = next(s for s in sug if s["gmail_id"] == "g2")
    assert reply["suggested_title"] == "Reply: Can you confirm Friday?" and reply["reasons"] == [
        "needs a reply"
    ]
    t = (await client.post(f"{P}/tasks/from-email", headers=h, json={"gmail_id": "g1"})).json()
    assert t["created"] and t["due_on"] == due.isoformat() and t["priority"] == "high"
    assert t["source"] == "email" and t["source_ref"] == "mail:g1"
    again = (await client.post(f"{P}/tasks/from-email", headers=h, json={"gmail_id": "g1"})).json()
    assert again["created"] is False and again["id"] == t["id"]
    assert {s["gmail_id"] for s in (await client.get(f"{P}/tasks/from-email", headers=h)).json()} == {"g2"}
    nope = await client.post(f"{P}/tasks/from-email", headers=h, json={"gmail_id": "zzz"})
    assert nope.status_code == 404 and "sync Gmail" in nope.text
    dl = (await client.get(f"{P}/deadlines", headers=h)).json()
    kinds = {(i["kind"], i["title"]) for i in dl["items"]}
    assert ("task", "Submit the fee form") in kinds and ("email_deadline", "Submit the fee form") in kinds


# ============================================================================================ reminders


async def test_reminders_deliver_and_repeat(app: FastAPI, client: httpx.AsyncClient) -> None:
    h = await owner(client)
    past = await client.post(
        f"{P}/reminders",
        headers=h,
        json={"title": "x", "remind_at": (datetime.now(UTC) - timedelta(hours=1)).isoformat()},
    )
    assert past.status_code == 422 and "already passed" in past.text
    soon = datetime.now(UTC) + timedelta(minutes=2)
    once = (
        await client.post(
            f"{P}/reminders", headers=h, json={"title": "Call the bank", "remind_at": soon.isoformat()}
        )
    ).json()
    daily = (
        await client.post(
            f"{P}/reminders",
            headers=h,
            json={"title": "Stand up", "remind_at": soon.isoformat(), "repeat": "daily"},
        )
    ).json()
    async with app.state.db.sessionmaker() as s:
        assert await svc.deliver_due(s, datetime.now(UTC)) == 0  # not due yet
    async with app.state.db.sessionmaker() as s:
        assert await svc.deliver_due(s, soon + timedelta(seconds=5)) == 2
    rems = {
        r["id"]: r
        for r in (await client.get(f"{P}/reminders", headers=h, params={"include_done": True})).json()
    }
    assert rems[once["id"]]["status"] == "done" and rems[once["id"]]["deliveries"] == 1
    nxt = datetime.fromisoformat(rems[daily["id"]]["remind_at"])
    assert rems[daily["id"]]["status"] == "active" and nxt - soon == timedelta(days=1)
    notes = [
        n
        for n in (await client.get("/api/v1/notifications", headers=h, params={"limit": 50})).json()["items"]
        if n["source"] == "productivity"
    ]
    assert sorted(n["title"] for n in notes) == ["Reminder: Call the bank", "Reminder: Stand up"]
    assert all(n["link"] == "/productivity" for n in notes)


def test_weekday_reminders_skip_the_weekend() -> None:
    fri = datetime(2027, 1, 1, 9, 0, tzinfo=IST)  # a Friday
    assert svc.next_time(fri, "weekdays", IST, fri).date() == date(2027, 1, 4)
    assert svc.next_time(fri, "weekly", IST, fri).date() == date(2027, 1, 8)
    assert svc.next_time(fri, "none", IST, fri) is None


# ============================================================================================ briefings


async def test_briefing_and_weekly_are_counted_not_written(app: FastAPI, client: httpx.AsyncClient) -> None:
    h = await connected(client)
    today = datetime.now(IST).date()
    await client.post(
        f"{P}/tasks", headers=h, json={"title": "Pay hostel fee ₹12,500", "due_on": today.isoformat()}
    )
    t = (await client.post(f"{P}/tasks", headers=h, json={"title": "Read chapter 4"})).json()
    await client.patch(f"{P}/tasks/{t['id']}", headers=h, json={"status": "done"})
    b = (await client.get(f"{P}/briefing", headers=h, params={"day": today.isoformat()})).json()
    assert b["generated_by"] == "rules" and "nothing here was written by a model" in b["note"]
    assert [x["title"] for x in b["tasks_due"]] == ["Pay hostel fee ₹12,500"]
    assert "**Tasks due today:** 1" in b["markdown"] and b["timezone"] == "Asia/Kolkata"
    w = (await client.get(f"{P}/weekly", headers=h)).json()
    assert [x["title"] for x in w["completed"]] == ["Read chapter 4"] and w["open"] == 1
    assert "Tasks completed: 1" in w["markdown"] and w["generated_by"] == "rules"


async def test_automations_run_only_when_turned_on(app: FastAPI, client: httpx.AsyncClient) -> None:
    h = await owner(client)
    prefs = (await client.get(f"{P}/preferences", headers=h)).json()
    assert not (prefs["daily_briefing"] or prefs["weekly_summary"] or prefs["deadline_alerts"])
    noon = _local(0, 12).astimezone(UTC)
    await client.post(
        f"{P}/tasks", headers=h, json={"title": "Submit form", "due_on": _local(1).date().isoformat()}
    )
    async with app.state.db.sessionmaker() as s:
        assert await svc.run_automations(s, noon) == 0  # nothing configured, nothing sent
    bad = await client.put(f"{P}/preferences", headers=h, json={"work_start": "18:00", "work_end": "09:00"})
    assert bad.status_code == 422
    on = await client.put(
        f"{P}/preferences",
        headers=h,
        json={"daily_briefing": True, "briefing_time": "08:30", "deadline_alerts": True},
    )
    assert on.json()["daily_briefing"] is True
    async with app.state.db.sessionmaker() as s:
        assert await svc.run_automations(s, _local(0, 7).astimezone(UTC)) == 0  # before 08:30
    async with app.state.db.sessionmaker() as s:
        assert await svc.run_automations(s, noon) == 2  # briefing + deadline alert
    async with app.state.db.sessionmaker() as s:
        assert await svc.run_automations(s, noon + timedelta(hours=1)) == 0  # once a day
    notes = [
        n
        for n in (await client.get("/api/v1/notifications", headers=h, params={"limit": 50})).json()["items"]
        if n["source"] == "productivity"
    ]
    titles = sorted(n["title"] for n in notes)
    assert titles[0] == "1 deadline(s) in the next 3 day(s)" and titles[1].startswith("Your briefing for")
    await client.put(f"{P}/preferences", headers=h, json={"daily_briefing": False, "deadline_alerts": False})
    async with app.state.db.sessionmaker() as s:
        assert await svc.run_automations(s, noon + timedelta(days=1)) == 0


async def test_schedule_fits_tasks_around_the_calendar(
    app: FastAPI, client: httpx.AsyncClient, google: FakeGoogle
) -> None:
    h = await connected(client)
    await client.put(
        f"{P}/preferences",
        headers=h,
        json={"work_start": "00:00", "work_end": "23:59", "work_days": [0, 1, 2, 3, 4, 5, 6]},
    )
    a = (
        await client.post(
            f"{P}/tasks",
            headers=h,
            json={"title": "Essay draft", "estimate_minutes": 90, "due_on": _local(2).date().isoformat()},
        )
    ).json()
    b = (await client.post(f"{P}/tasks", headers=h, json={"title": "Email the guide"})).json()
    plan = (await client.post(f"{P}/schedule/propose", headers=h, params={"days": 3})).json()
    placed = {p["task_id"]: p for p in plan["placed"]}
    assert set(placed) == {a["id"], b["id"]} and placed[a["id"]]["minutes"] == 90
    assert placed[b["id"]]["estimated"] is True and placed[b["id"]]["minutes"] == 30
    assert plan["busy_blocks"] >= 1 and "Earliest due date first" in plan["method"]
    assert plan["placed"][0]["task_id"] == a["id"]  # the dated task comes first
    busy = [
        (google._instant(e["start"]), google._instant(e["end"]))
        for e in google.events.values()
        if "dateTime" in e["start"]
    ]
    for p in plan["placed"]:
        s, f = datetime.fromisoformat(p["start"]), datetime.fromisoformat(p["end"])
        assert all(f <= bs or s >= bf for bs, bf in busy), p
    items = [{"task_id": p["task_id"], "start": p["start"], "end": p["end"]} for p in plan["placed"]]
    applied = (
        await client.post(f"{P}/schedule/apply", headers=h, json={"items": items, "add_to_calendar": True})
    ).json()
    ids = [t["calendar_event_id"] for t in applied["scheduled"]]
    assert all(i in google.events for i in ids)
    assert all(google.events[i]["extendedProperties"]["private"]["jarvis"] == "1" for i in ids)
    clash = [{**items[0]}, {**items[0], "task_id": b["id"]}]
    assert (await client.post(f"{P}/schedule/apply", headers=h, json={"items": clash})).status_code == 422
    # deleting the event unlinks the task
    await client.post(f"{P}/calendar/events/{ids[0]}/delete", headers=h, json={"confirm": True})
    assert all(t["calendar_event_id"] != ids[0] for t in (await client.get(f"{P}/tasks", headers=h)).json())


async def test_erase_everything(app: FastAPI, client: httpx.AsyncClient, google: FakeGoogle) -> None:
    h = await connected(client)
    await client.post(f"{P}/tasks", headers=h, json={"title": "One"})
    await client.post(f"{P}/reminders", headers=h, json={"title": "Two", "remind_at": _local(3).isoformat()})
    assert (await client.post(f"{P}/erase", headers=h, json={"confirm": "yes"})).status_code == 422
    gone = (await client.post(f"{P}/erase", headers=h, json={"confirm": "ERASE PRODUCTIVITY DATA"})).json()
    assert gone["tasks"] == 1 and gone["reminders"] == 1 and gone["calendar_disconnected"] is True
    ov = (await client.get(f"{P}/overview", headers=h)).json()
    assert ov["open_tasks"] == 0 and ov["calendar"]["connected"] is False


# ============================================================================================ agents


def test_productivity_tools_and_agent_are_wired() -> None:
    levels = {n: TOOLS[n].level for n in PRODUCTIVITY_TOOLS}
    assert (
        levels["tasks_list"] == 1 and levels["calendar_events"] == 1 and levels["productivity_briefing"] == 1
    )
    assert levels["tasks_create"] == 2 and levels["calendar_create_event"] == 2
    assert levels["calendar_delete_event"] == 3 and levels["tasks_delete"] == 3
    assert TOOLS["calendar_create_event"].assess is not None
    spec = REGISTRY["productivity"]
    assert spec.status == "live" and spec.max_level == 3 and "OAuth" in spec.note
    assert set(PRODUCTIVITY_TOOLS) <= set(spec.tools)


def _run(handler: Any) -> Script:
    return Script(
        {"steps": [{"id": "s1", "agent": "productivity", "task": "Plan the owner's week."}]},
        {"productivity": handler},
    )


async def test_checkpoint_16_calendar_demo(
    app: FastAPI,
    client: httpx.AsyncClient,
    google: FakeGoogle,
    local_models: None,  # noqa: F811
) -> None:
    h = await connected(client)
    await client.put(
        f"{P}/preferences",
        headers=h,
        json={"work_start": "00:00", "work_end": "23:59", "work_days": [0, 1, 2, 3, 4, 5, 6]},
    )
    results: list[dict[str, Any]] = []
    calls = [0]
    slot = (_local(3, 11).isoformat(), _local(3, 12).isoformat())

    def agent(p: dict[str, Any]) -> bytes:
        n = calls[0]
        calls[0] += 1
        if n:
            results.append(last_tool_result(p))
        task_id = results[1]["id"] if len(results) > 1 else ""
        steps: list[tuple[str, dict[str, Any]]] = [
            ("calendar_events", {"days": 7}),
            ("tasks_create", {"title": "Prepare viva slides", "estimate_minutes": 60, "priority": "high"}),
            ("productivity_propose_schedule", {"days": 3}),
            (
                "productivity_apply_schedule",
                {
                    "items": [{"task_id": task_id, "start": "PLAN_START", "end": "PLAN_END"}],
                    "add_to_calendar": True,
                },
            ),
            ("calendar_create_event", {"summary": "Library slot", "start": slot[0], "end": slot[1]}),
            (
                "calendar_create_event",
                {
                    "summary": "Viva prep with Asha",
                    "start": slot[0],
                    "end": slot[1],
                    "attendees": ["asha@example.com"],
                    "notify_guests": True,
                },
            ),
            ("calendar_delete_event", {"event_id": "ev2"}),
        ]
        if n < len(steps):
            name, args = steps[n]
            if name == "productivity_apply_schedule":
                placed = results[2]["placed"][0]
                args = {
                    **args,
                    "items": [{"task_id": task_id, "start": placed["start"], "end": placed["end"]}],
                }
            return tool_call_reply(name, args)
        return out("Your viva prep is on the calendar.")

    use(app, _run(agent))
    run_id = await start(client, h, "Plan my viva preparation this week and put it on my calendar")
    await drain(app)
    assert [e["summary"] for e in results[0]["items"]][:2] == ["Team stand-up", "Project review"]
    assert results[1]["created_by"] == "agent:productivity" or results[1]["source"] == "agent"
    assert results[2]["placed"][0]["task_id"] == results[1]["id"]
    ev_id = results[3]["scheduled"][0]["calendar_event_id"]
    assert ev_id in google.events and google.events[ev_id]["summary"] == "Prepare viva slides"
    assert results[4]["summary"] == "Library slot" and google.event_calls[-1]["sendUpdates"] == "none"
    run = await detail(client, h, run_id)
    decisions = [(c["tool"], c["decision"]) for c in run["steps"][0]["tool_calls"]]
    assert decisions[:5] == [
        ("calendar_events", "allow"),
        ("tasks_create", "allow"),
        ("productivity_propose_schedule", "allow"),
        ("productivity_apply_schedule", "allow"),
        ("calendar_create_event", "allow"),
    ]
    # inviting a guest, and deleting, wait for the owner
    assert decisions[5:] == [("calendar_create_event", "approval"), ("calendar_delete_event", "approval")]
    assert "ev2" in google.events and not any(
        e["body"].get("attendees") for e in google.event_calls if "body" in e
    )
    aps = {a["tool"]: a for a in (await client.get(AP, headers=h)).json()["items"]}
    assert "asha@example.com" in aps["calendar_create_event"]["summary"]
    assert "Google will email them an invitation" in aps["calendar_create_event"]["summary"]
    assert aps["calendar_delete_event"]["summary"].startswith("Delete “Project review”")

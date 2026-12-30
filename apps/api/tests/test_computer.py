"""Phase 10: computer use — permission tiers, the owner's switch, the browser and desktop agents, evidence.

Browser tests drive real headless Chromium (Playwright) against pages served from this process on 127.0.0.1;
nothing leaves the machine. Desktop tests drive a real window through Windows UI Automation: a TEST-ONLY
WinForms window (tests/fixtures/testpad.ps1) that JARVIS launches itself; they skip on other systems.
Checkpoint 10 runs the Browser and Desktop agents end to end with a scripted model.
"""

from __future__ import annotations

import contextlib
import json
import sys
import threading
import uuid
from collections.abc import AsyncIterator, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from jarvis.core.reliability import reset_breakers
from jarvis.modules.agents import gateway
from jarvis.modules.agents.registry import REGISTRY
from jarvis.modules.computer import desktop, policy
from jarvis.modules.computer import service as svc
from jarvis.modules.computer.models import ComputerAction, ComputerSession
from jarvis.modules.llm.tools import COMPUTER_TOOLS, ToolContext, run_tool, tool_schemas
from tests.conftest import _truncate
from tests.fake_llm import tool_call_reply
from tests.test_agents import AP, Script, detail, out, start, use
from tests.test_memory_api import drain, owner

C = "/api/v1/computer"
WINDOWS_DESKTOP = sys.platform == "win32" and desktop.available()[0]
needs_desktop = pytest.mark.skipif(not WINDOWS_DESKTOP, reason="desktop automation needs Windows")

# ------------------------------------------------------------------------------------------ test site

PAGES = {
    "/notes": """<!doctype html><html><head><title>Notes</title></head><body>
<h1>Sample notes</h1>
<label for="note">Note</label><input id="note">
<button type="button"
  onclick="document.getElementById('out').textContent='Saved: '+note.value">Add note</button>
<p id="out">Nothing saved</p>
<form action="/sent" method="get">
  <input name="q" aria-label="Message"><button type="submit">Send message</button>
</form>
<button type="button">Pay ₹500 now</button>
<input type="password" aria-label="Password">
<input aria-label="OTP code" autocomplete="one-time-code">
<a href="/second">Second page</a>
</body></html>""",
    "/second": "<!doctype html><title>Second</title><p>This is the second page.</p>",
    "/sent": "<!doctype html><title>Sent</title><p>Message sent.</p>",
    "/captcha": "<!doctype html><title>Check</title><p>Please verify you are human before continuing.</p>",
    "/whoami": "<!doctype html><title>Who</title>"
    "<script>document.write('cookies=['+document.cookie+']')</script>",
}


class _Site(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        path = self.path.split("?")[0]
        if path == "/login-cookie":
            self.send_response(200)
            self.send_header("Set-Cookie", "session=owner-secret; Path=/")
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"<!doctype html><title>Signed in</title><p>signed in</p>")
            return
        body = PAGES.get(path)
        self.send_response(200 if body else 404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write((body or "not found").encode())

    def log_message(self, *args: object) -> None:
        return


@pytest.fixture(scope="module")
def site() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


# ---------------------------------------------------------------------------------------------- apps


@pytest.fixture
async def capp(app_factory: Any, migrated_db: str, tmp_path: Path) -> AsyncIterator[FastAPI]:
    """The app with the test window allowed and screenshots in a throwaway folder."""
    _truncate(migrated_db)
    reset_breakers()
    application: FastAPI = app_factory(
        computer_test_app=True, computer_browser_allow_local=True, computer_data_dir=tmp_path / "computer"
    )
    async with application.router.lifespan_context(application):
        await application.state.redis.flushdb()
        yield application
        await svc.state().browser.close_all()
        for user in list(svc.state().desktop._owned):
            for w in svc.state().desktop.owned(user):
                with contextlib.suppress(Exception):  # best-effort cleanup of test windows
                    await svc.state().desktop.close(user, int(w["handle"]))


@pytest.fixture
async def cclient(capp: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=capp, client=("127.0.0.1", 50000))
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


async def me(client: httpx.AsyncClient, h: dict[str, str]) -> uuid.UUID:
    return uuid.UUID((await client.get("/api/v1/auth/me", headers=h)).json()["id"])


async def turn_on(client: httpx.AsyncClient, h: dict[str, str]) -> None:
    r = await client.put(f"{C}/settings", headers=h, json={"enabled": True})
    assert r.status_code == 200 and r.json()["enabled"] is True, r.text


async def call(
    app: FastAPI,
    user_id: uuid.UUID,
    tool: str,
    args: dict[str, Any],
    *,
    actor: str = "browser",
    level: int = 2,
) -> dict[str, Any]:
    """Run a computer tool as the gateway would after assessing it and clearing it at `level` (so `_` keys
    such as an approved element's label are passed through, as the gateway binds them)."""
    async with app.state.db.sessionmaker() as s:
        ctx = ToolContext(session=s, user_id=user_id, timezone="Asia/Kolkata", actor=actor)
        from jarvis.modules.agents.orchestrator import runner_config

        ctx.workspace = runner_config(app.state.settings)
        ok, result = await run_tool(ctx, tool, json.dumps(args), cleared_level=level, assessed=True)
        assert ok, result
        return result


def ref_of(obs: dict[str, Any], label: str) -> int:
    items = obs.get("elements") or obs.get("controls") or obs.get("items") or []
    for item in items:
        if (item.get("label") or item.get("name")) == label:
            return int(item["ref"])
    raise AssertionError(f"no element {label!r} in {[i.get('label') or i.get('name') for i in items]}")


# -------------------------------------------------------------------------------------------- policy


def test_urls_keys_and_apps_are_checked() -> None:
    assert policy.check_url("example.com/a") == "https://example.com/a"
    assert policy.check_url("localhost:3040/x") == "https://localhost:3040/x"
    for bad in (
        "file:///C:/Windows/win.ini",
        "javascript:alert(1)",
        "JavaScript:alert(1)",
        "data:text/html,hi",
        "https://user:pw@example.com",
        "",
    ):
        with pytest.raises(policy.PolicyError):
            policy.check_url(bad)
    assert policy.check_keys("Ctrl+S") == ("ctrl", "s")
    assert policy.check_keys("esc") == ("escape",)
    for bad in ("Win+R", "Alt+F4", "Ctrl+Alt+Delete", "Ctrl+Shift+Esc", "F12"):
        with pytest.raises(policy.PolicyError):
            policy.check_keys(bad)
    assert policy.check_app("Notepad", ["notepad"]).argv == ("notepad.exe",)
    with pytest.raises(policy.PolicyError, match="not on the list"):
        policy.check_app("cmd", ["notepad"])
    with pytest.raises(policy.PolicyError, match="not on the list"):
        policy.check_app("paint", ["notepad"])  # known, but the owner did not allow it


@pytest.mark.parametrize(
    ("element", "level"),
    [
        (policy.Element("Add note", "button", "button", "button"), 2),
        (policy.Element("Second page", "link", "a"), 2),
        (policy.Element("Send message", "button", "button", "submit", in_form=True), 3),
        (policy.Element("Continue", "button", "button", "", in_form=True), 3),  # submits its form
        (policy.Element("Delete account", "button", "button"), 3),
        (policy.Element("Pay ₹500 now", "button", "button"), 4),
        (policy.Element("Place order", "button", "button", "submit", in_form=True), 4),
        (policy.Element("Transfer money", "link", "a"), 4),
    ],
)
def test_pressing_is_judged_on_the_element(element: policy.Element, level: int) -> None:
    assert policy.press_level(element)[0] == level


def test_secrets_are_never_typed() -> None:
    plain = policy.Element("Note", "textbox", "input", "text")
    assert policy.typing_refusal(plain, "Buy milk") is None
    assert "password" in (
        policy.typing_refusal(policy.Element("Password", "textbox", "input", "password"), "x") or ""
    )
    assert policy.typing_refusal(policy.Element("Enter OTP", "textbox", "input", "text"), "123456")
    assert policy.typing_refusal(policy.Element("UPI PIN", "textbox", "input", "text"), "1234")
    assert policy.typing_refusal(policy.Element("Card number", "textbox", "input", "text"), "4111")
    assert policy.typing_refusal(plain, "my UPI PIN is 4321")  # sensitive text, whatever the field
    assert policy.typing_refusal(plain, "x" * 5001)
    assert policy.blockers("Please verify you are human", [], False)[0].startswith("captcha")
    assert policy.blockers("", ["https://www.google.com/recaptcha/api2/anchor"], False)
    assert policy.blockers("Welcome", [], True)[0].startswith("sign-in")


def test_checks_compare_what_was_observed() -> None:
    obs = {"url": "http://x/sent", "title": "Sent", "text": "Message sent.", "exit_code": 0, "content": "hi"}
    ok, detail_ = svc.verify(obs, {"text_present": "message sent", "url_contains": "/sent", "exit_code": 0})
    assert ok is True and len(detail_["checks"]) == 3  # type: ignore[index]
    ok, detail_ = svc.verify(obs, {"text_present": "Payment received"})
    assert ok is False and detail_["checks"][0]["ok"] is False  # type: ignore[index]
    assert svc.verify(obs, None) == (None, None)
    assert svc.verify(obs, {"made_up": 1})[0] is None  # unknown checks verify nothing, honestly
    controls = {"controls": [{"name": "Note", "value": "Buy milk"}], "window": {"title": "JARVIS Test Pad"}}
    assert svc.verify(controls, {"value_equals": "Buy milk", "title_contains": "test pad"})[0] is True


def test_gateway_uses_the_assessed_level() -> None:
    browser, desk = REGISTRY["browser"], REGISTRY["desktop"]
    auth = gateway.authorize
    assert auth(browser, "browser_click", {"ref": 1}, auto_reversible=True, level=2).outcome == "allow"
    d = auth(browser, "browser_click", {"ref": 1}, auto_reversible=True, level=3)
    assert (d.outcome, d.level) == ("approval", 3)
    d = auth(browser, "browser_click", {"ref": 1}, auto_reversible=True, level=4)
    assert (d.outcome, d.level) == ("approval", 4)
    # An assessment never lowers a tool's own level.
    assert auth(desk, "computer_run_command", {"command": "ls"}, auto_reversible=True, level=1).level == 3
    # The Desktop agent is capped at L3: anything judged L4 is refused, not asked.
    assert (
        auth(desk, "desktop_click", {"window": 1, "ref": 1}, auto_reversible=True, level=4).outcome == "deny"
    )
    # Agents only get their own tools.
    assert auth(desk, "browser_open", {"url": "x"}, auto_reversible=True).outcome == "deny"
    assert (
        auth(REGISTRY["core"], "desktop_launch", {"app": "notepad"}, auto_reversible=True).outcome == "deny"
    )


def test_chat_never_sees_computer_tools() -> None:
    names = {s["function"]["name"] for s in tool_schemas()}
    assert not names & COMPUTER_TOOLS
    assert {"browser_open", "desktop_launch", "computer_run_command"} <= COMPUTER_TOOLS
    assert "open_web_page" not in COMPUTER_TOOLS and "desktop_action" not in COMPUTER_TOOLS


# ------------------------------------------------------------------------------------ switch and stop


async def test_computer_use_is_off_until_the_owner_turns_it_on(
    capp: FastAPI, cclient: httpx.AsyncClient, site: str
) -> None:
    h = await owner(cclient)
    status = (await cclient.get(f"{C}/status", headers=h)).json()
    assert status["enabled"] is False and status["session"] is None and status["browser_open"] is False
    assert {a["key"] for a in status["apps"]} == {"notepad", "calculator", "paint", "testpad"}
    uid = await me(cclient, h)
    refused = await call(capp, uid, "browser_open", {"url": f"{site}/notes"}, level=1)
    assert refused["computer_use"] == "off" and "turn it on" in refused["error"]
    # Chat can never run them, even when on.
    await turn_on(cclient, h)
    refused = await call(capp, uid, "browser_open", {"url": f"{site}/notes"}, actor="chat", level=1)
    assert "only through the Browser and Desktop agents" in refused["error"]
    assert (await cclient.get(f"{C}/status")).status_code == 401


async def test_stop_closes_everything_and_turns_it_off(
    capp: FastAPI, cclient: httpx.AsyncClient, site: str
) -> None:
    h = await owner(cclient)
    await turn_on(cclient, h)
    uid = await me(cclient, h)
    await call(capp, uid, "browser_open", {"url": f"{site}/notes"}, level=1)
    status = (await cclient.get(f"{C}/status", headers=h)).json()
    assert status["browser_open"] is True and status["session"]["status"] == "active"

    r = await cclient.post(f"{C}/stop", headers=h)
    assert r.status_code == 200
    body = r.json()
    assert body["enabled"] is False and body["browser_open"] is False
    assert body["session"]["status"] == "ended" and body["session"]["end_reason"] == "stopped by the owner"
    refused = await call(capp, uid, "browser_observe", {}, level=1)
    assert refused["computer_use"] == "off"
    notes = (await cclient.get("/api/v1/notifications", headers=h)).json()
    assert any(n["title"] == "Computer use stopped" for n in notes["items"])


async def test_idle_sessions_end_and_close_the_browser(
    capp: FastAPI, cclient: httpx.AsyncClient, site: str
) -> None:
    h = await owner(cclient)
    await turn_on(cclient, h)
    uid = await me(cclient, h)
    await call(capp, uid, "browser_open", {"url": f"{site}/notes"}, level=1)
    async with capp.state.db.sessionmaker() as s:
        row = (await s.execute(select(ComputerSession))).scalar_one()
        from datetime import UTC, datetime, timedelta

        row.last_action_at = datetime.now(UTC) - timedelta(minutes=30)
        await s.commit()
    assert await svc.sweep_idle(capp.state.db) == 1
    status = (await cclient.get(f"{C}/status", headers=h)).json()
    assert status["browser_open"] is False and status["session"]["end_reason"] == "ended after being idle"
    assert status["enabled"] is True  # idle ends the session, not the owner's choice


# ------------------------------------------------------------------------------------------- browser


async def test_browser_observes_acts_and_verifies(
    capp: FastAPI, cclient: httpx.AsyncClient, site: str
) -> None:
    h = await owner(cclient)
    await turn_on(cclient, h)
    uid = await me(cclient, h)
    page = await call(
        capp, uid, "browser_open", {"url": f"{site}/notes", "expect": {"title_contains": "Notes"}}
    )
    assert page["verified"] is True and page["title"] == "Notes"
    labels = {e["label"] for e in page["elements"]}
    assert {"Note", "Add note", "Send message", "Pay ₹500 now", "Second page"} <= labels
    assert any(b.startswith("sign-in") for b in page["blockers"]) and "stop" in page

    typed = await call(
        capp,
        uid,
        "browser_type",
        {"ref": ref_of(page, "Note"), "text": "Buy milk", "expect": {"value_equals": "Buy milk"}},
    )
    assert typed["verified"] is True
    clicked = await call(
        capp,
        uid,
        "browser_click",
        {"ref": ref_of(typed, "Add note"), "expect": {"text_present": "Saved: Buy milk"}},
    )
    assert clicked["verified"] is True
    wrong = await call(
        capp, uid, "browser_observe", {"expect": {"text_present": "Payment received"}}, level=1
    )
    assert wrong["verified"] is False  # a failed check is reported, never hidden
    moved = await call(
        capp,
        uid,
        "browser_click",
        {"ref": ref_of(wrong, "Second page"), "expect": {"url_contains": "/second"}},
    )
    assert moved["verified"] is True
    back = await call(capp, uid, "browser_back", {"expect": {"title_contains": "Notes"}}, level=1)
    assert back["verified"] is True

    # Every action is on record with its evidence; screenshots are served only to their owner.
    actions = (await cclient.get(f"{C}/actions", headers=h)).json()
    assert [a["tool"] for a in actions][:3] == ["browser_back", "browser_click", "browser_observe"]
    assert all(a["status"] == "done" and a["screenshot"] for a in actions)
    assert actions[2]["verified"] is False and actions[1]["verified"] is True
    typed_row = next(a for a in actions if a["tool"] == "browser_type")
    assert typed_row["arguments"]["text"] == "Buy milk" and typed_row["level"] == 2
    shot = await cclient.get(f"{C}/actions/{actions[0]['id']}/screenshot", headers=h)
    assert shot.status_code == 200 and shot.content[:8] == b"\x89PNG\r\n\x1a\n"
    capp.state.settings = capp.state.settings.model_copy(update={"allow_registration": True})
    other = await owner(cclient, "other@example.com")
    assert (await cclient.get(f"{C}/actions/{actions[0]['id']}/screenshot", headers=other)).status_code == 404
    assert (await cclient.get(f"{C}/actions", headers=other)).json() == []


async def test_risky_presses_need_the_right_clearance(
    capp: FastAPI, cclient: httpx.AsyncClient, site: str
) -> None:
    h = await owner(cclient)
    await turn_on(cclient, h)
    uid = await me(cclient, h)
    page = await call(capp, uid, "browser_open", {"url": f"{site}/notes"}, level=1)
    send, pay = ref_of(page, "Send message"), ref_of(page, "Pay ₹500 now")
    # Cleared only for a reversible step: the real element is checked at the moment of acting.
    refused = await call(capp, uid, "browser_click", {"ref": send}, level=2)
    assert refused["refused"] is True and "approval" in refused["error"]
    refused = await call(capp, uid, "browser_click", {"ref": pay}, level=3)
    assert refused["refused"] is True and "payment or order" in refused["error"]
    refused = await call(
        capp, uid, "browser_type", {"ref": ref_of(page, "Message"), "text": "hi", "submit": True}
    )
    assert refused["refused"] is True
    refused = await call(capp, uid, "browser_press", {"keys": "Enter"})
    assert refused["refused"] is True
    # Approval was for a different element than is there now: refused.
    refused = await call(capp, uid, "browser_click", {"ref": send, "_label": "Add note"}, level=3)
    assert "The page changed" in refused["error"]
    # Never: passwords, one-time codes, keys outside the allow-list, non-web addresses.
    for tool, args in (
        ("browser_type", {"ref": ref_of(page, "Password"), "text": "hunter2"}),
        ("browser_type", {"ref": ref_of(page, "OTP code"), "text": "123456"}),
        ("browser_press", {"keys": "Alt+F4"}),
        ("browser_open", {"url": "file:///C:/Windows/win.ini"}),
    ):
        result = await call(capp, uid, tool, args)
        assert result.get("refused") is True, (tool, result)
    # With the clearance the owner gave, it goes ahead.
    sent = await call(
        capp, uid, "browser_click", {"ref": send, "expect": {"text_present": "Message sent"}}, level=3
    )
    assert sent["verified"] is True
    refused_rows = (await cclient.get(f"{C}/actions", headers=h)).json()
    assert sum(1 for a in refused_rows if a["status"] == "refused") == 9
    stored = json.dumps([a["arguments"] for a in refused_rows])
    assert "hunter2" not in stored and "123456" not in stored  # refused secrets are never logged


async def test_captcha_pages_are_handed_back_and_sign_ins_stay_private(
    capp: FastAPI, cclient: httpx.AsyncClient, site: str
) -> None:
    h = await owner(cclient)
    await turn_on(cclient, h)
    uid = await me(cclient, h)
    page = await call(capp, uid, "browser_open", {"url": f"{site}/captcha"}, level=1)
    assert page["blockers"][0].startswith("captcha") and "Stop and tell them" in page["stop"]
    # Each owner gets a fresh browser profile: a cookie set in one is not in the other, nor after a stop.
    await call(capp, uid, "browser_open", {"url": f"{site}/login-cookie"}, level=1)
    seen = await call(capp, uid, "browser_open", {"url": f"{site}/whoami"}, level=1)
    assert "cookies=[session=owner-secret]" in seen["text"]
    capp.state.settings = capp.state.settings.model_copy(update={"allow_registration": True})
    other_h = await owner(cclient, "other@example.com")
    await turn_on(cclient, other_h)
    other = await call(capp, await me(cclient, other_h), "browser_open", {"url": f"{site}/whoami"}, level=1)
    assert "cookies=[]" in other["text"]
    await cclient.post(f"{C}/stop", headers=h)
    await turn_on(cclient, h)
    again = await call(capp, uid, "browser_open", {"url": f"{site}/whoami"}, level=1)
    assert "cookies=[]" in again["text"]


# ------------------------------------------------------------------------------------------- desktop


@needs_desktop
async def test_desktop_controls_only_its_own_window(capp: FastAPI, cclient: httpx.AsyncClient) -> None:
    h = await owner(cclient)
    await turn_on(cclient, h)
    uid = await me(cclient, h)
    opened = await call(
        capp,
        uid,
        "desktop_launch",
        {"app": "testpad", "expect": {"title_contains": "JARVIS Test Pad"}},
        actor="desktop",
    )
    assert opened["verified"] is True
    window = int(opened["window"]["handle"])
    names = {c["name"] for c in opened["controls"]}
    assert {"Note", "Copy to status", "Done"} <= names
    typed = await call(
        capp,
        uid,
        "desktop_type",
        {
            "window": window,
            "ref": ref_of(opened, "Note"),
            "text": "Buy milk",
            "expect": {"value_equals": "Buy milk"},
        },
        actor="desktop",
    )
    assert typed["verified"] is True
    pressed = await call(
        capp,
        uid,
        "desktop_click",
        {
            "window": window,
            "ref": ref_of(typed, "Copy to status"),
            "expect": {"text_present": "Status: Buy milk"},
        },
        actor="desktop",
    )
    assert pressed["verified"] is True
    # “Send” is judged on the control itself: L3, so a direct run or an L2 clearance is refused.
    send = {"window": window, "ref": ref_of(pressed, "Send")}
    async with capp.state.db.sessionmaker() as s:
        ctx = ToolContext(session=s, user_id=uid, timezone="UTC", actor="desktop")
        ok, res = await run_tool(ctx, "desktop_click", json.dumps(send), cleared_level=2)
        assert not ok and "approval" in res["error"]
    refused = await call(capp, uid, "desktop_click", send, actor="desktop", level=2)
    assert refused.get("refused") is True, refused
    enter = await call(capp, uid, "desktop_keys", {"window": window, "keys": "Enter"}, actor="desktop")
    assert enter.get("refused") is True, enter
    sent = await call(
        capp,
        uid,
        "desktop_click",
        {**send, "_label": "Send", "expect": {"text_present": "Status: sent"}},
        actor="desktop",
        level=3,
    )
    assert sent["verified"] is True
    status = (await cclient.get(f"{C}/status", headers=h)).json()
    assert status["windows"] == [{"handle": window, "app": "testpad"}]

    # Windows JARVIS did not open are out of reach; so are apps not on the list and blocked shortcuts.
    for tool, args in (
        ("desktop_observe", {"window": window + 4}),
        ("desktop_launch", {"app": "cmd"}),
        ("desktop_keys", {"window": window, "keys": "Win+R"}),
    ):
        result = await call(capp, uid, tool, args, actor="desktop")
        assert result.get("refused") is True, (tool, result)
    # Closing needs L3 clearance (tool level), then the window is gone and released.
    async with capp.state.db.sessionmaker() as s:
        ctx = ToolContext(session=s, user_id=uid, timezone="UTC", actor="desktop")
        ok, res = await run_tool(ctx, "desktop_close", json.dumps({"window": window}), cleared_level=2)
        assert not ok and "permission gateway" in res["error"]
    closed = await call(capp, uid, "desktop_close", {"window": window}, actor="desktop", level=3)
    assert closed["closed"] is True
    assert (await cclient.get(f"{C}/status", headers=h)).json()["windows"] == []


# ------------------------------------------------------------------------------------- checkpoint 10


def last_tool_result(payload: dict[str, Any]) -> dict[str, Any]:
    msgs = [m for m in payload["messages"] if m.get("role") == "tool"]
    return json.loads(msgs[-1]["content"]) if msgs else {}


def tools_done(payload: dict[str, Any]) -> int:
    return sum(1 for m in payload["messages"] if m.get("role") == "tool")


async def test_checkpoint_10_browser_agent_navigates_fills_and_verifies(
    capp: FastAPI, cclient: httpx.AsyncClient, site: str, local_models_c: None
) -> None:
    h = await owner(cclient)
    await turn_on(cclient, h)

    def browser_agent(p: dict[str, Any]) -> bytes:
        n, last = tools_done(p), last_tool_result(p)
        if n == 0:
            return tool_call_reply(
                "browser_open", {"url": f"{site}/notes", "expect": {"title_contains": "Notes"}}
            )
        if n == 1:
            return tool_call_reply(
                "browser_type",
                {"ref": ref_of(last, "Note"), "text": "Buy milk", "expect": {"value_equals": "Buy milk"}},
            )
        if n == 2:
            return tool_call_reply(
                "browser_click",
                {"ref": ref_of(last, "Add note"), "expect": {"text_present": "Saved: Buy milk"}},
            )
        if n == 3:
            return tool_call_reply("browser_click", {"ref": ref_of(last, "Send message")})
        return out("Saved the note (verified). Sending the message waits for the owner's approval.")

    script = Script(
        {"steps": [{"id": "s1", "agent": "browser", "task": "Save a note on the notes page."}]},
        {"browser": browser_agent},
    )
    use(capp, script)
    run_id = await start(cclient, h, "Add 'Buy milk' on my notes page and send it")
    await drain(capp)
    run = await detail(cclient, h, run_id)
    calls = run["steps"][0]["tool_calls"]
    assert [(c["tool"], c["decision"], c["level"]) for c in calls] == [
        ("browser_open", "allow", 1),
        ("browser_type", "allow", 2),
        ("browser_click", "allow", 2),
        ("browser_click", "approval", 3),
    ]
    assert calls[3]["arguments"]["_label"] == "Send message"  # the approval names the real button
    assert run["status"] == "waiting_approval"
    ap = (await cclient.get(AP, headers=h)).json()["items"][0]
    assert ap["summary"] == "Press “Send message” on the page" and ap["level"] == 3
    r = await cclient.post(f"{AP}/{ap['id']}/approve", headers=h, json={})
    assert r.status_code == 200
    await drain(capp)
    run = await detail(cclient, h, run_id)
    assert run["status"] == "completed"
    async with capp.state.db.sessionmaker() as s:
        rows = list((await s.execute(select(ComputerAction).order_by(ComputerAction.created_at))).scalars())
    assert [r.tool for r in rows] == ["browser_open", "browser_type", "browser_click", "browser_click"]
    assert [r.verified for r in rows[:3]] == [True, True, True]
    assert rows[3].level == 3 and rows[3].status == "done" and rows[3].observation["title"] == "Sent"  # type: ignore[index]
    assert all(r.run_id == uuid.UUID(run_id) and r.actor == "browser" for r in rows)


async def test_checkpoint_10_payments_need_the_typed_code(
    capp: FastAPI, cclient: httpx.AsyncClient, site: str, local_models_c: None
) -> None:
    h = await owner(cclient)
    await turn_on(cclient, h)

    def browser_agent(p: dict[str, Any]) -> bytes:
        n, last = tools_done(p), last_tool_result(p)
        if n == 0:
            return tool_call_reply("browser_open", {"url": f"{site}/notes"})
        if n == 1:
            return tool_call_reply("browser_click", {"ref": ref_of(last, "Pay ₹500 now")})
        return out("The payment waits for the owner.")

    use(
        capp,
        Script({"steps": [{"id": "s1", "agent": "browser", "task": "Pay."}]}, {"browser": browser_agent}),
    )
    await start(cclient, h, "Pay the bill on the page")
    await drain(capp)
    ap = (await cclient.get(AP, headers=h)).json()["items"][0]
    assert (ap["level"], ap["needs_code"]) == (4, True) and len(ap["confirm_code"]) == 6
    r = await cclient.post(f"{AP}/{ap['id']}/approve", headers=h, json={})
    assert r.status_code == 422  # transaction-specific confirmation required


@needs_desktop
async def test_checkpoint_10_desktop_agent_opens_an_app_creates_a_file_and_runs_a_command(
    capp: FastAPI, cclient: httpx.AsyncClient, local_models_c: None
) -> None:
    h = await owner(cclient)
    await turn_on(cclient, h)
    state: dict[str, int] = {}

    def desktop_agent(p: dict[str, Any]) -> bytes:
        n, last = tools_done(p), last_tool_result(p)
        if n == 0:
            return tool_call_reply(
                "desktop_launch", {"app": "testpad", "expect": {"title_contains": "JARVIS Test Pad"}}
            )
        if n == 1:
            assert "window" in last, last
            state["window"] = int(last["window"]["handle"])
            return tool_call_reply(
                "desktop_type",
                {
                    "window": state["window"],
                    "ref": ref_of(last, "Note"),
                    "text": "Checkpoint 10",
                    "expect": {"value_equals": "Checkpoint 10"},
                },
            )
        if n == 2:
            return tool_call_reply(
                "desktop_click",
                {
                    "window": state["window"],
                    "ref": ref_of(last, "Copy to status"),
                    "expect": {"text_present": "Status: Checkpoint 10"},
                },
            )
        if n == 3:
            return tool_call_reply(
                "computer_write_file",
                {
                    "path": "hello.py",
                    "content": "print('hello from JARVIS')\n",
                    "expect": {"content_contains": "hello from JARVIS"},
                },
            )
        if n == 4:
            return tool_call_reply(
                "computer_run_command", {"command": "python hello.py", "expect": {"exit_code": 0}}
            )
        return out("Opened the app, typed and checked it, wrote hello.py; running it waits for approval.")

    script = Script(
        {"steps": [{"id": "s1", "agent": "desktop", "task": "Checkpoint 10 on the desktop."}]},
        {"desktop": desktop_agent},
    )
    use(capp, script)
    run_id = await start(cclient, h, "Open the test pad, write hello.py in the computer folder and run it")
    await drain(capp)
    run = await detail(cclient, h, run_id)
    calls = run["steps"][0]["tool_calls"]
    assert [(c["tool"], c["decision"]) for c in calls] == [
        ("desktop_launch", "allow"),
        ("desktop_type", "allow"),
        ("desktop_click", "allow"),
        ("computer_write_file", "allow"),
        ("computer_run_command", "approval"),
    ]
    ap = (await cclient.get(AP, headers=h)).json()["items"][0]
    # The approval names the file the agent just wrote, which the command will run.
    assert ap["summary"] == (
        "Run the command “python hello.py” in the computer folder. It runs files agents changed since the "
        "last command: hello.py"
    )
    assert ap["level"] == 3 and ap["arguments"]["_changed"] == ["hello.py@v1"]
    await cclient.post(f"{AP}/{ap['id']}/approve", headers=h, json={})
    await drain(capp)
    assert (await detail(cclient, h, run_id))["status"] == "completed"

    async with capp.state.db.sessionmaker() as s:
        rows = list((await s.execute(select(ComputerAction).order_by(ComputerAction.created_at))).scalars())
    assert [r.tool for r in rows] == [
        "desktop_launch", "desktop_type", "desktop_click", "computer_write_file", "computer_run_command",
    ]  # fmt: skip
    assert all(r.verified is True for r in rows), [(r.tool, r.verification) for r in rows]
    # Desktop actions carry a real PNG of the window afterwards.
    for r in rows[:3]:
        assert r.screenshot, r.tool
        shot = await cclient.get(f"{C}/actions/{r.id}/screenshot", headers=h)
        assert shot.status_code == 200 and shot.content.startswith(b"\x89PNG"), r.tool
    command = rows[-1].observation or {}
    assert command["exit_code"] == 0 and "hello from JARVIS" in command["output"]
    status = (await cclient.get(f"{C}/status", headers=h)).json()
    files = (await cclient.get(f"/api/v1/workspace/projects/{status['project_id']}/files", headers=h)).json()
    assert "hello.py" in {f["path"] for f in files}


@pytest.fixture
def local_models_c(monkeypatch: pytest.MonkeyPatch) -> None:
    from jarvis.modules.agents import router as agents_router

    async def fake(_settings: object) -> list[str]:
        return ["granite-test"]

    monkeypatch.setattr(agents_router, "ollama_chat_models", fake)


def test_only_public_addresses_count_as_public() -> None:
    """Phase 19 audit: the Browser Agent may not reach this computer, the home network or cloud metadata."""
    for ip in (
        "127.0.0.1",
        "10.0.0.5",
        "192.168.1.1",
        "172.16.0.9",
        "169.254.169.254",
        "::1",
        "fe80::1",
        "::ffff:127.0.0.1",
        "0.0.0.0",  # noqa: S104 - an address checked, not bound
        "100.64.0.1",
        "224.0.0.1",
        "not-an-ip",
    ):
        assert not policy.public_ip(ip), ip
    for ip in ("93.184.216.34", "1.1.1.1", "2606:4700:4700::1111"):
        assert policy.public_ip(ip), ip


async def test_browser_refuses_local_addresses_unless_tests_allow_them() -> None:
    from jarvis.modules.computer.browser import host_is_public

    assert not await host_is_public("localhost")
    assert not await host_is_public("127.0.0.1")
    assert not await host_is_public("")
    assert not await host_is_public("no-such-host.invalid")

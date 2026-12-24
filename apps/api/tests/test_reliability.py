"""Phase 7: retries with jitter, circuit breakers, durable agent runs, recovery and telemetry (in process).

Faults that need a real outage (database or Redis connection cut, API process killed) are in
test_faults.py.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from sqlalchemy import func, select

from jarvis.core import reliability, telemetry
from jarvis.core.reliability import BreakerConfig, CircuitBreaker, backoff_delay
from jarvis.modules.agents import durable, gateway, orchestrator
from jarvis.modules.agents.models import AgentRun, AgentStep, Approval
from jarvis.modules.audit.models import AuditEvent
from jarvis.modules.llm import engine
from jarvis.modules.memory.models import MemoryItem
from jarvis.modules.notifications.models import Notification
from tests.fake_llm import FakeProviders, text_reply, tool_call_reply
from tests.test_agents import Script, _user_id, detail, local_models, out, start, use, used_tool
from tests.test_memory_api import add, owner

pytestmark = pytest.mark.usefixtures("local_models")
__all__ = ["local_models"]  # the fixture is shared with test_agents


async def settle(app: FastAPI) -> None:
    """Wait for every background task, including ones started by tasks that finished meanwhile."""
    for _ in range(50):
        tasks = [t for t in app.state.background_tasks if not t.done()]
        if not tasks:
            return
        await asyncio.gather(*tasks)
    raise AssertionError("background work did not settle")


# ------------------------------------------------------------------------------------------ backoff


def test_backoff_has_jitter_and_a_floor() -> None:
    assert backoff_delay(1, 0) == 0
    assert backoff_delay(1, 1.0, rng=lambda: 0.0) == 0.5  # never less than half the exponential delay
    assert backoff_delay(1, 1.0, rng=lambda: 1.0) == 1.0
    assert backoff_delay(3, 1.0, rng=lambda: 0.0) == 2.0
    assert backoff_delay(20, 1.0, cap=10, rng=lambda: 1.0) == 10  # capped
    delays = {round(backoff_delay(2, 1.0), 6) for _ in range(20)}
    assert len(delays) > 1 and all(1.0 <= d <= 2.0 for d in delays)


# ------------------------------------------------------------------------------------------ breaker


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_breaker_opens_cools_down_and_lets_one_trial_through() -> None:
    clock = Clock()
    b = CircuitBreaker(
        "ollama", BreakerConfig(failure_threshold=3, window_seconds=60, cooldown_seconds=30), clock
    )
    b.record_failure("down")
    b.record_failure("down")
    assert b.state == "closed" and b.allow()
    b.record_failure("down")
    assert b.state == "open" and not b.allow()
    assert b.snapshot()["retry_in_seconds"] == 30
    clock.now += 31
    assert b.state == "half_open"
    assert b.allow() is True
    assert b.allow() is False  # exactly one trial at a time
    b.record_failure("still down")  # failed trial: open again for a full cooldown
    assert b.state == "open" and b.times_opened == 2
    clock.now += 31
    assert b.allow()
    b.record_success()
    assert b.state == "closed" and b.snapshot()["recent_failures"] == 0


def test_breaker_forgets_failures_outside_the_window() -> None:
    clock = Clock()
    b = CircuitBreaker("x", BreakerConfig(failure_threshold=2, window_seconds=10, cooldown_seconds=5), clock)
    b.record_failure()
    clock.now += 11
    b.record_failure()
    assert b.state == "closed"
    b.record_failure()
    assert b.state == "open"


async def _turn(settings: Any, factory: Any, chain: list[str]) -> list[Any]:
    events = []
    async for ev in engine.run_turn(
        settings=settings,
        messages=[{"role": "user", "content": "hi"}],
        model_chain=chain,
        tool_ctx=None,
        client_factory=factory,
    ):
        events.append(ev)
    return events


async def test_open_breaker_skips_the_provider_and_falls_back(app: FastAPI) -> None:
    settings = app.state.settings.model_copy(
        update={"breaker_failure_threshold": 2, "breaker_cooldown_seconds": 60}
    )
    fake = FakeProviders({"ollama": [503], "openrouter": [text_reply("from the fallback")]})
    chain = ["ollama:granite-test", "openrouter:some/model"]
    for _ in range(2):  # two outages open the ollama breaker
        events = await _turn(settings, fake.factory, chain)
        assert isinstance(events[-1], engine.Completed) and events[-1].model_ref == chain[1]
    before = sum(1 for p, _ in fake.requests if p == "ollama")
    events = await _turn(settings, fake.factory, chain)
    assert sum(1 for p, _ in fake.requests if p == "ollama") == before  # not even tried
    fell = next(e for e in events if isinstance(e, engine.FellBack))
    assert "paused after repeated failures" in fell.reason
    assert isinstance(events[-1], engine.Completed) and events[-1].text == "from the fallback"
    assert reliability.breakers(settings).get("ollama").state == "open"
    assert reliability.breakers(settings).get("openrouter").state == "closed"


async def test_a_rejected_request_does_not_trip_the_breaker(app: FastAPI) -> None:
    settings = app.state.settings.model_copy(update={"breaker_failure_threshold": 1})
    fake = FakeProviders({"ollama": [400]})
    events = await _turn(settings, fake.factory, ["ollama:granite-test"])
    assert isinstance(events[-1], engine.Failed)
    assert reliability.breakers(settings).get("ollama").state == "closed"


async def test_reliability_endpoint_and_breaker_reset(app: FastAPI, client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/v1/system/reliability")).status_code == 401
    h = await owner(client)
    breaker = reliability.breakers(app.state.settings).get("ollama")
    for _ in range(app.state.settings.breaker_failure_threshold):
        breaker.record_failure("Cannot reach provider")
    r = await client.get("/api/v1/system/reliability", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert {s["name"]: s["status"] for s in body["services"]} == {"postgres": "ok", "redis": "ok"}
    providers = {p["name"]: p for p in body["providers"]}
    assert set(providers) == {"ollama", "gemini", "openrouter", "xai"}
    assert providers["ollama"]["state"] == "open" and providers["ollama"]["configured"] is True
    assert providers["gemini"]["configured"] is False  # no key in tests
    assert body["status"] == "degraded"
    assert body["agents"]["worker"] == durable.WORKER_ID
    assert (await client.post("/api/v1/system/breakers/nope/reset", headers=h)).status_code == 404
    r = await client.post("/api/v1/system/breakers/ollama/reset", headers=h)
    assert r.status_code == 200 and r.json()["state"] == "closed"
    body = (await client.get("/api/v1/system/reliability", headers=h)).json()
    assert body["status"] == "ok"
    async with app.state.db.sessionmaker() as s:
        actions = (await s.execute(select(AuditEvent.action))).scalars().all()
    assert "system.breaker_reset" in actions


# ------------------------------------------------------------------------------------ durable runs


def _reminder_agent() -> Script:
    def productivity(p: dict[str, Any]) -> httpx.Response | bytes:
        if not used_tool(p):
            return tool_call_reply("create_reminder", {"title": "Walk at 7"})
        return out("Reminder set.")

    return Script(
        {"steps": [{"id": "s1", "agent": "productivity", "task": "Remind me."}]},
        {"productivity": productivity},
    )


async def _interrupted_run(
    app: FastAPI, uid: uuid.UUID, *, reminder_made: bool, resumed: int = 0
) -> uuid.UUID:
    """A run as a crashed worker leaves it: step mid-flight, lease lapsed. If `reminder_made`, the
    reminder was already created before the crash (and recorded as the step's tool call)."""
    args = {"title": "Walk at 7"}
    async with app.state.db.sessionmaker() as s:
        run = AgentRun(
            user_id=uid,
            goal="Remind me to walk",
            status="running",
            plan_source="model",
            model_chain=["ollama:granite-test"],
            lease_owner="dead-host:1:abc",
            lease_expires_at=datetime.now(UTC) - timedelta(seconds=5),
            resumed_count=resumed,
        )
        s.add(run)
        await s.flush()
        calls = []
        if reminder_made:
            s.add(Notification(user_id=uid, level="info", title="Walk at 7", body="", source="agents"))
            calls = [
                {
                    "agent": "productivity",
                    "tool": "create_reminder",
                    "arguments": args,
                    "level": 2,
                    "decision": "allow",
                    "hash": gateway.args_hash("create_reminder", args),
                    "ok": True,
                }
            ]
        s.add(
            AgentStep(
                run_id=run.id,
                key="s1",
                position=0,
                agent="productivity",
                task="Remind me.",
                status="running",
                attempts=1,
                tool_calls=calls,
            )
        )
        await s.commit()
        return run.id


async def _reminders(app: FastAPI) -> int:
    async with app.state.db.sessionmaker() as s:
        return int(
            (
                await s.execute(select(func.count(Notification.id)).where(Notification.title == "Walk at 7"))
            ).scalar_one()
        )


async def test_interrupted_run_resumes_without_repeating_its_change(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    h = await owner(client)
    use(app, _reminder_agent())
    run_id = await _interrupted_run(app, await _user_id(client, h), reminder_made=True)
    counts = await orchestrator.recover(app.state, orchestrator.deps_from_state(app.state))
    assert counts["resumed"] == 1
    await settle(app)
    run = await detail(client, h, str(run_id))
    assert run["status"] == "completed", run
    assert run["resumed_count"] == 1 and run["last_resumed_at"]
    step = run["steps"][0]
    assert step["status"] == "done"
    # The model asked to create the reminder again; the gateway runner answered "already done".
    assert await _reminders(app) == 1
    async with app.state.db.sessionmaker() as s:
        row = await s.get(AgentRun, run_id)
        assert row is not None and row.lease_owner is None  # released when finished
        assert "agents.resumed" in (await s.execute(select(AuditEvent.action))).scalars().all()


async def test_a_run_interrupted_too_often_is_stopped(app: FastAPI, client: httpx.AsyncClient) -> None:
    h = await owner(client)
    use(app, _reminder_agent())
    limit = app.state.settings.agent_max_resumes
    run_id = await _interrupted_run(app, await _user_id(client, h), reminder_made=False, resumed=limit)
    counts = await orchestrator.recover(app.state, orchestrator.deps_from_state(app.state))
    assert counts == {"resumed": 0, "given_up": 1, "approvals_failed": 0, "approvals_settled": 0}
    run = await detail(client, h, str(run_id))
    assert run["status"] == "failed" and f"Stopped after {limit} interruptions" in run["error"]
    assert run["steps"][0]["status"] == "failed"
    notes = (await client.get("/api/v1/notifications", headers=h)).json()["items"]
    assert any(n["title"] == "Agents could not finish" for n in notes)


async def test_a_live_lease_is_respected(app: FastAPI, client: httpx.AsyncClient) -> None:
    h = await owner(client)
    use(app, _reminder_agent())
    run_id = await _interrupted_run(app, await _user_id(client, h), reminder_made=False)
    async with app.state.db.sessionmaker() as s:
        row = await s.get(AgentRun, run_id)
        assert row is not None
        row.lease_owner, row.lease_expires_at = "other-worker:2:def", datetime.now(UTC) + timedelta(minutes=5)
        await s.commit()
    deps = orchestrator.deps_from_state(app.state)
    assert (await orchestrator.recover(app.state, deps))["resumed"] == 0
    assert await durable.claim(app.state.db, run_id, 30) is False
    await orchestrator.drive(deps, run_id)  # another worker owns it: this one does nothing
    async with app.state.db.sessionmaker() as s:
        row = await s.get(AgentRun, run_id)
        assert row is not None and row.status == "running" and row.lease_owner == "other-worker:2:def"
    assert await _reminders(app) == 0


async def test_finished_runs_are_never_run_again(app: FastAPI, client: httpx.AsyncClient) -> None:
    h = await owner(client)
    script = _reminder_agent()
    use(app, script)
    run_id = await start(client, h, "Remind me to walk")
    await settle(app)
    assert (await detail(client, h, run_id))["status"] == "completed"
    calls = len(script.seen)
    await orchestrator.drive(orchestrator.deps_from_state(app.state), uuid.UUID(run_id))
    assert len(script.seen) == calls  # no second review or summary
    assert await _reminders(app) == 1


async def _waiting_approval(app: FastAPI, client: httpx.AsyncClient, h: dict[str, str]) -> tuple[str, str]:
    await add(client, h, kind="fact", subject="home city", content="Lives in Chennai.")

    def memory(p: dict[str, Any]) -> httpx.Response | bytes:
        if not used_tool(p):
            return tool_call_reply("forget_memory", {"subject": "home city"})
        return out("Asked to forget the home city.")

    use(app, Script({"steps": [{"id": "s1", "agent": "memory", "task": "Forget it."}]}, {"memory": memory}))
    run_id = await start(client, h, "Forget where I live")
    await settle(app)
    approvals = (await client.get("/api/v1/approvals", headers=h)).json()["items"]
    return run_id, approvals[0]["id"]


async def _memories(app: FastAPI) -> int:
    async with app.state.db.sessionmaker() as s:
        return int((await s.execute(select(func.count(MemoryItem.id)))).scalar_one())


async def test_an_interrupted_approved_action_is_reported_not_repeated(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    h = await owner(client)
    run_id, approval_id = await _waiting_approval(app, client, h)
    async with app.state.db.sessionmaker() as s:  # the worker died after claiming the action
        approval = await s.get(Approval, uuid.UUID(approval_id))
        assert approval is not None
        approval.status = "executing"
        approval.decided_at = datetime.now(UTC) - orchestrator.EXECUTING_STALE - timedelta(seconds=1)
        await s.commit()
    counts = await orchestrator.recover(app.state, orchestrator.deps_from_state(app.state))
    assert counts["approvals_failed"] == 1
    await settle(app)
    items = (await client.get("/api/v1/approvals", headers=h, params={"state": "all"})).json()["items"]
    assert items[0]["status"] == "failed" and "may or may not have happened" in items[0]["result"]["error"]
    assert await _memories(app) == 1  # it was not run (again) automatically
    run = await detail(client, h, run_id)
    assert run["status"] == "completed"
    assert "did not finish" in run["steps"][0]["output"]["result"]
    notes = (await client.get("/api/v1/notifications", headers=h)).json()["items"]
    assert any(n["title"] == "An approved action was interrupted" for n in notes)


async def test_a_decision_whose_follow_up_never_ran_is_settled(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    h = await owner(client)
    run_id, approval_id = await _waiting_approval(app, client, h)
    async with app.state.db.sessionmaker() as s:  # approved, then the server died before acting on it
        approval = await s.get(Approval, uuid.UUID(approval_id))
        assert approval is not None
        approval.status = "approved"
        approval.decided_at = datetime.now(UTC) - orchestrator.SETTLE_STALE - timedelta(seconds=1)
        await s.commit()
    counts = await orchestrator.recover(app.state, orchestrator.deps_from_state(app.state))
    assert counts["approvals_settled"] == 1
    await settle(app)
    assert await _memories(app) == 0  # executed exactly once
    assert (await detail(client, h, run_id))["status"] == "completed"
    # A second sweep finds nothing left to do.
    again = await orchestrator.recover(app.state, orchestrator.deps_from_state(app.state))
    assert not any(again.values())


def test_transient_errors_are_told_apart_from_bugs() -> None:
    from sqlalchemy.exc import IntegrityError, OperationalError

    assert durable.is_transient(OperationalError("SELECT 1", {}, Exception("server closed the connection")))
    assert durable.is_transient(ConnectionResetError())
    assert not durable.is_transient(IntegrityError("INSERT", {}, Exception("duplicate key")))
    assert not durable.is_transient(ValueError("bug"))


# --------------------------------------------------------------------------------------- telemetry


@pytest.fixture
def spans() -> InMemorySpanExporter:
    exporter = InMemorySpanExporter()
    telemetry.add_span_processor(SimpleSpanProcessor(exporter))
    return exporter


async def test_spans_cover_requests_model_calls_agent_steps_and_tools(
    app: FastAPI, client: httpx.AsyncClient, spans: InMemorySpanExporter
) -> None:
    h = await owner(client)
    use(app, _reminder_agent())
    goal = "Remind me to walk, my secret plan"
    run_id = await start(client, h, goal)
    await settle(app)
    assert (await detail(client, h, run_id))["status"] == "completed"
    finished = spans.get_finished_spans()
    names = {s.name for s in finished}
    assert {"agent.run", "agent.step", "agent.tool", "llm.call"} <= names
    assert any(s.name.startswith("POST /api/v1/agents/runs") for s in finished)  # HTTP server span
    tool = next(s for s in finished if s.name == "agent.tool")
    assert tool.attributes is not None
    assert (
        tool.attributes["tool.name"] == "create_reminder" and tool.attributes["gateway.decision"] == "allow"
    )
    llm = next(s for s in finished if s.name == "llm.call")
    assert llm.attributes is not None and llm.attributes["llm.outcome"] == "ok"
    # No message text, goal or tool arguments end up in span attributes.
    for s in finished:
        for value in (s.attributes or {}).values():
            assert "secret plan" not in str(value) and "Walk at 7" not in str(value)
    # Agent spans of one run share a trace.
    step = next(s for s in finished if s.name == "agent.step")
    run_span = next(s for s in finished if s.name == "agent.run")
    assert step.context is not None and run_span.context is not None
    assert step.context.trace_id == run_span.context.trace_id

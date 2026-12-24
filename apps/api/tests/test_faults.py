"""Phase 7 fault injection: real outages, not mocks.

* Database and Redis connections run through a TCP proxy that the test can cut and restore, so JARVIS sees
  exactly what it would see if Postgres or Redis went away (refused connections, dropped sockets).
* The API process itself is started, hard-killed in the middle of an agent run and started again.

These tests use the test database and Redis DB 15, like the rest of the suite.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr

from jarvis.modules.agents import orchestrator
from jarvis.modules.agents.models import AgentRun
from tests.conftest import STRONG_PASSWORD, _test_settings, _truncate
from tests.fake_llm import FakeProviders, text_reply, tool_call_reply
from tests.test_agents import Script, detail, local_models, out, start, use, used_tool
from tests.test_conversations_api import local_models as chat_models
from tests.test_memory_api import bearer, owner
from tests.test_reliability import settle

pytestmark = [pytest.mark.fault, pytest.mark.usefixtures("local_models")]
__all__ = ["chat_models", "local_models"]

API_ROOT = Path(__file__).resolve().parents[1]


# ------------------------------------------------------------------------------------------- proxy


class TcpProxy:
    """A cuttable TCP proxy: `cut()` drops every open connection and refuses new ones until `restore()`."""

    def __init__(self, target_host: str, target_port: int) -> None:
        self.target = (target_host, target_port)
        self.port = 0
        self.up = True
        self._server: asyncio.Server | None = None
        self._writers: set[asyncio.StreamWriter] = set()

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if not self.up:
            writer.close()
            return
        try:
            up_reader, up_writer = await asyncio.open_connection(*self.target)
        except OSError:
            writer.close()
            return
        self._writers |= {writer, up_writer}

        async def pipe(src: asyncio.StreamReader, dst: asyncio.StreamWriter) -> None:
            with contextlib.suppress(Exception):
                while self.up and (data := await src.read(65536)):
                    dst.write(data)
                    await dst.drain()
            with contextlib.suppress(Exception):
                dst.close()

        await asyncio.gather(pipe(reader, up_writer), pipe(up_reader, writer))
        self._writers -= {writer, up_writer}

    def cut(self) -> None:
        self.up = False
        for w in list(self._writers):
            with contextlib.suppress(Exception):
                w.transport.abort()  # like a crashed server: no goodbye
        self._writers.clear()

    def restore(self) -> None:
        self.up = True

    async def stop(self) -> None:
        self.cut()
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()


def _via(url: str, port: int) -> str:
    parts = urlsplit(url)
    netloc = parts.netloc.rsplit("@", 1)
    host = f"127.0.0.1:{port}"
    return urlunsplit(parts._replace(netloc=f"{netloc[0]}@{host}" if len(netloc) == 2 else host))


def _target(url: str) -> tuple[str, int]:
    parts = urlsplit(url)
    return parts.hostname or "127.0.0.1", parts.port or 5432


@contextlib.asynccontextmanager
async def proxied_app(
    migrated_db: str, which: str
) -> AsyncIterator[tuple[FastAPI, httpx.AsyncClient, TcpProxy]]:
    _truncate(migrated_db)
    base = _test_settings()
    if which == "postgres":
        url = base.effective_database_url
        proxy = TcpProxy(*_target(url))
        await proxy.start()
        settings = base.model_copy(update={"test_database_url": SecretStr(_via(url, proxy.port))})
    else:
        url = base.redis_url.get_secret_value()
        host, port = _target(url)
        proxy = TcpProxy(host, port if urlsplit(url).port else 6379)
        await proxy.start()
        settings = base.model_copy(update={"redis_url": SecretStr(_via(url, proxy.port))})
    from jarvis.core.reliability import reset_breakers
    from jarvis.main import create_app

    reset_breakers()
    app = create_app(settings)
    try:
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 50000))
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                yield app, client, proxy
    finally:
        proxy.restore()
        await proxy.stop()


async def _wait_ok(
    client: httpx.AsyncClient, path: str, h: dict[str, str] | None = None, within: float = 20
) -> httpx.Response:
    deadline = time.monotonic() + within
    while True:
        r = await client.get(path, headers=h)
        if r.status_code == 200 or time.monotonic() > deadline:
            return r
        await asyncio.sleep(0.3)


# -------------------------------------------------------------------------------------- database


async def test_database_outage_is_reported_and_recovered_without_restart(migrated_db: str) -> None:
    async with proxied_app(migrated_db, "postgres") as (_app, client, proxy):
        h = await owner(client)
        assert (await client.get("/api/v1/auth/me", headers=h)).status_code == 200

        proxy.cut()
        r = await client.get("/api/v1/auth/me", headers=h)
        assert r.status_code == 503, r.text
        assert r.headers["content-type"].startswith("application/problem+json")
        assert r.json()["type"].endswith("/database-unavailable") and r.headers["retry-after"] == "5"
        ready = await client.get("/health/ready")
        assert ready.status_code == 503
        assert {c["name"]: c["status"] for c in ready.json()["checks"]}["postgres"] == "down"
        assert (await client.get("/health/live")).status_code == 200  # the process itself is fine

        proxy.restore()
        assert (await _wait_ok(client, "/api/v1/auth/me", h)).status_code == 200  # no restart needed
        assert (await _wait_ok(client, "/health/ready")).status_code == 200


async def test_agent_run_survives_a_database_outage(migrated_db: str) -> None:
    async with proxied_app(migrated_db, "postgres") as (app, client, proxy):
        app.state.settings = app.state.settings.model_copy(update={"agent_lease_seconds": 2})
        h = await owner(client)
        cut_once = {"done": False}

        def productivity(p: dict[str, Any]) -> httpx.Response | bytes:
            if not used_tool(p):
                return tool_call_reply("create_reminder", {"title": "Walk at 7"})
            if not cut_once["done"]:
                cut_once["done"] = True
                proxy.cut()  # the database disappears while the agent is finishing its step
            return out("Reminder set.")

        use(
            app,
            Script(
                {"steps": [{"id": "s1", "agent": "productivity", "task": "Remind me."}]},
                {"productivity": productivity},
            ),
        )
        run_id = await start(client, h, "Remind me to walk")
        await settle(app)  # the driver gives up quietly, keeping its lease
        proxy.restore()
        await asyncio.sleep(2.5)  # the lease lapses
        counts = await orchestrator.recover(app.state, orchestrator.deps_from_state(app.state))
        assert counts["resumed"] == 1, counts
        await settle(app)
        run = await detail(client, h, run_id)
        assert run["status"] == "completed", run
        notes = (await client.get("/api/v1/notifications", headers=h, params={"limit": 50})).json()["items"]
        assert [n["title"] for n in notes].count("Walk at 7") == 1


# ----------------------------------------------------------------------------------------- redis


async def test_redis_outage_degrades_but_does_not_break(migrated_db: str, chat_models: list[str]) -> None:
    async with proxied_app(migrated_db, "redis") as (app, client, proxy):
        h = await owner(client)
        convo = (await client.post("/api/v1/conversations", headers=h, json={})).json()
        proxy.cut()
        # Sign-in still works: the rate limiter counts in memory while Redis is away.
        r = await client.post(
            "/api/v1/auth/login", json={"email": "owner@example.com", "password": STRONG_PASSWORD}
        )
        assert r.status_code == 200, r.text
        h = bearer(r.json()["access_token"])
        # Working memory lives in Redis: without it there is simply nothing to show.
        r = await client.get(f"/api/v1/memory/working/{convo['id']}", headers=h)
        assert r.status_code == 200 and r.json()["recalled"] == []
        # A reply still streams (memory recall skips working memory).
        app.state.llm_client_factory = FakeProviders({"ollama": [text_reply("Still here.")]}).factory
        r = await client.post(
            f"/api/v1/conversations/{convo['id']}/messages", headers=h, json={"content": "hello there"}
        )
        assert r.status_code == 200 and "event: done" in r.text and "Still" in r.text, r.text[-500:]
        ready = await client.get("/health/ready")
        assert ready.status_code == 503
        assert {c["name"]: c["status"] for c in ready.json()["checks"]}["redis"] == "down"
        proxy.restore()
        assert (await _wait_ok(client, "/health/ready")).status_code == 200


# ------------------------------------------------------------------------------------ process kill


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class Api:
    """A real API process (python -m jarvis) on the test database, talking to the scripted model server."""

    def __init__(self, env: dict[str, str], port: int) -> None:
        self.env, self.port = env, port
        self.proc: subprocess.Popen[bytes] | None = None
        self.log = Path(tempfile.gettempdir()) / f"jarvis-fault-api-{port}.log"

    def start(self) -> None:
        handle = self.log.open("ab")
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "jarvis"],
            cwd=API_ROOT,
            env=self.env,
            stdout=handle,
            stderr=subprocess.STDOUT,
        )
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            with contextlib.suppress(httpx.HTTPError):
                if httpx.get(f"http://127.0.0.1:{self.port}/health/live", timeout=1).status_code == 200:
                    return
            time.sleep(0.3)
        raise AssertionError(f"API did not start; see {self.log}")

    def kill(self) -> None:
        assert self.proc is not None
        self.proc.kill()  # SIGKILL / TerminateProcess: no shutdown hooks, no lease release
        self.proc.wait(timeout=20)

    def stop(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.proc.wait(timeout=20)
            if self.proc.poll() is None:
                self.proc.kill()


@pytest.fixture
def model_server() -> Iterator[int]:
    port = _free_port()
    server = str(API_ROOT / "tests" / "e2e_fake_model_server.py")
    proc = subprocess.Popen([sys.executable, server, str(port)])  # noqa: S603 - fixed argv
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        with contextlib.suppress(httpx.HTTPError):
            httpx.get(f"http://127.0.0.1:{port}/api/tags", timeout=1)
            break
        time.sleep(0.2)
    yield port
    proc.kill()
    proc.wait(timeout=10)


def _poll(fn: Any, timeout: float, what: str) -> Any:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = fn()
        if value:
            return value
        time.sleep(0.5)
    raise AssertionError(f"timed out waiting for {what}")


def test_killed_api_resumes_the_run_after_restart_without_repeating_work(
    migrated_db: str, model_server: int
) -> None:
    _truncate(migrated_db)
    base = _test_settings()
    import redis as redis_sync

    redis_sync.Redis.from_url(base.redis_url.get_secret_value()).flushdb()
    port = _free_port()
    env = {
        **os.environ,
        "JARVIS_ENV": "test",
        "JARVIS_PORT": str(port),
        "JARVIS_LOG_JSON": "true",
        "JARVIS_LOG_LEVEL": "INFO",
        "JARVIS_ALLOW_REGISTRATION": "true",
        "JARVIS_REDIS_URL": base.redis_url.get_secret_value(),
        "OLLAMA_BASE_URL": f"http://127.0.0.1:{model_server}",
        "GEMINI_API_KEY": "",
        "OPENROUTER_API_KEY": "",
        "XAI_API_KEY": "",
        "JARVIS_DEFAULT_MODEL": "",
        "JARVIS_EMBED_FAKE": "true",
        "JARVIS_AGENT_LEASE_SECONDS": "3",
        "JARVIS_AGENT_SWEEP_SECONDS": "1",
    }
    api = Api(env, port)
    base_url = f"http://127.0.0.1:{port}"
    try:
        api.start()
        with httpx.Client(base_url=base_url, timeout=30) as c:
            r = c.post(
                "/api/v1/auth/register",
                json={"email": "owner@example.com", "display_name": "Owner", "password": STRONG_PASSWORD},
            )
            assert r.status_code == 201, r.text
            h = bearer(r.json()["access_token"])
            r = c.post("/api/v1/agents/runs", headers=h, json={"goal": "Plan my workouts slowly this week"})
            assert r.status_code == 202, r.text
            run_id = r.json()["id"]

            def reminder_made() -> bool:
                run = c.get(f"/api/v1/agents/runs/{run_id}", headers=h).json()
                return any(
                    call["tool"] == "create_reminder" and call.get("ok")
                    for s in run.get("steps", [])
                    for call in s["tool_calls"]
                )

            _poll(reminder_made, 60, "the reminder to be created")
        # The Productivity Agent has made its change and is "thinking" (the scripted model waits 8 s).
        api.kill()

        api.start()  # a new process: it finds the run through its lapsed lease
        with httpx.Client(base_url=base_url, timeout=30) as c:
            login = c.post(
                "/api/v1/auth/login", json={"email": "owner@example.com", "password": STRONG_PASSWORD}
            )
            h = bearer(login.json()["access_token"])

            def finished() -> dict[str, Any] | None:
                run = c.get(f"/api/v1/agents/runs/{run_id}", headers=h).json()
                return run if run["status"] in ("completed", "failed") else None

            run = _poll(finished, 90, "the resumed run to finish")
            assert run["status"] == "completed", run
            assert run["resumed_count"] == 1
            assert {s["key"]: s["status"] for s in run["steps"]} == {"s1": "done", "s2": "done", "s3": "done"}
            notes = c.get("/api/v1/notifications", headers=h, params={"limit": 50}).json()["items"]
            assert [n["title"] for n in notes].count("Morning workout") == 1  # not created twice
            productivity = next(s for s in run["steps"] if s["agent"] == "productivity")
            assert productivity["attempts"] >= 2  # started again after the crash
    finally:
        api.stop()
    # The run row agrees with what the API reported.
    import sqlalchemy as sa

    engine = sa.create_engine(migrated_db)
    with engine.connect() as conn:
        row = conn.execute(
            sa.select(AgentRun.status, AgentRun.lease_owner).where(AgentRun.id == uuid.UUID(run_id))
        ).one()
    engine.dispose()
    assert row.status == "completed" and row.lease_owner is None

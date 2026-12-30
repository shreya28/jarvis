"""Test fixtures. Integration tests use the real `jarvis_test` Postgres database and Redis DB 15."""

from __future__ import annotations

import asyncio
import os
import secrets
import sys
import tempfile
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import pytest

os.environ["JARVIS_ENV"] = "test"
os.environ.setdefault("JARVIS_LOG_JSON", "false")
os.environ.setdefault("JARVIS_LOG_LEVEL", "WARNING")

if sys.platform == "win32":  # psycopg async requires a selector loop on Windows
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

import httpx
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from pydantic import SecretStr
from redis.asyncio import Redis
from sqlalchemy import create_engine, text

from jarvis.core.config import Settings, get_settings
from jarvis.core.reliability import reset_breakers
from jarvis.db.models import metadata
from jarvis.main import create_app

API_ROOT = Path(__file__).resolve().parents[1]
# Generated per run so no credential-looking literal lives in the repo.
STRONG_PASSWORD = "pw-" + secrets.token_urlsafe(18)


def _test_settings(**overrides: object) -> Settings:
    base = get_settings()
    redis_url = base.redis_url.get_secret_value().rsplit("/", 1)[0] + "/15"
    data = {
        "redis_url": SecretStr(redis_url),
        # Tests never call real model providers: no cloud keys, and Ollama points at a closed port.
        "gemini_api_key": None,
        "openrouter_api_key": None,
        "xai_api_key": None,
        "default_model": None,
        "ollama_base_url": "http://127.0.0.1:9",
        # Voice engines look in an empty folder, so tests never load real speech models.
        "voice_model_dir": API_ROOT / ".no-voice-models",
        "voice_fake": False,
        # Memory: deterministic offline embeddings, so tests never need the embedding model.
        "embed_fake": True,
        # Breakers would pause the scripted provider between unrelated tests; breaker tests set their own.
        "breaker_failure_threshold": 50,
        # Recovery sweeps run only when a test calls them (fault tests use short leases explicitly).
        "agent_sweep_seconds": 300,
        # The Gmail follow-up sweeper likewise stays out of the way; tests call sweep_follow_ups directly.
        "mail_sweep_seconds": 3600,
        "productivity_sweep_seconds": 3600,
        # Proactive monitors (Phase 18) likewise; tests call claim_due / sweep_once / run_monitor directly.
        "proactive_sweep_seconds": 3600,
        # Workspace projects live in a throwaway folder, never in the developer's data/ folder.
        "workspace_root": Path(tempfile.gettempdir()) / "jarvis-test-workspaces",
        **overrides,
    }
    return base.model_copy(update=data)


def alembic_config(url: str) -> Config:
    cfg = Config(str(API_ROOT / "alembic.ini"))
    cfg.attributes["database_url"] = url
    cfg.attributes["configure_logger"] = False
    return cfg


@pytest.fixture(scope="session")
def settings() -> Settings:
    return _test_settings()


@pytest.fixture(scope="session")
def migrated_db(settings: Settings) -> Iterator[str]:
    url = settings.effective_database_url
    cfg = alembic_config(url)
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    yield url


def _truncate(url: str) -> None:
    engine = create_engine(url)
    with engine.begin() as conn:
        tables = ", ".join(t.name for t in metadata.sorted_tables)
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    engine.dispose()


SHUTDOWN_LIMIT = 60.0


async def _shutdown(lifespan: Any) -> None:
    """Leave the app's lifespan; if shutdown hangs, print what every task is waiting on and fail."""
    current = asyncio.current_task()
    exit_task = asyncio.ensure_future(lifespan.__aexit__(None, None, None))
    done, _ = await asyncio.wait({exit_task}, timeout=SHUTDOWN_LIMIT)
    if done:
        exit_task.result()
        return
    print(f"\nApp shutdown did not finish in {SHUTDOWN_LIMIT:.0f} s. Pending tasks:", file=sys.stderr)
    for task in asyncio.all_tasks():
        if task is not current:
            print(f"--- {task.get_name()}: {task.get_coro()!r}", file=sys.stderr)
            task.print_stack(file=sys.stderr)
    exit_task.cancel()
    raise AssertionError("App shutdown hung (stacks above).")


@pytest.fixture
async def app(settings: Settings, migrated_db: str) -> AsyncIterator[FastAPI]:
    _truncate(migrated_db)
    reset_breakers()
    application = create_app(settings)
    lifespan = application.router.lifespan_context(application)
    await lifespan.__aenter__()
    try:
        redis: Redis = application.state.redis
        await redis.flushdb()
        yield application
    finally:
        await _shutdown(lifespan)


@pytest.fixture
def app_factory(migrated_db: str):  # type: ignore[no-untyped-def]
    """Build an app with custom settings (e.g. registration open)."""

    def factory(**overrides: object) -> FastAPI:
        return create_app(_test_settings(**overrides))

    return factory


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 50000))
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


async def register_owner(client: httpx.AsyncClient, email: str = "owner@example.com") -> dict:  # type: ignore[type-arg]
    resp = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "display_name": "Test Owner", "password": STRONG_PASSWORD},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()  # type: ignore[no-any-return]

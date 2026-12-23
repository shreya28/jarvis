"""Health, error model, middleware and system endpoints."""

from __future__ import annotations

import httpx
from fastapi import FastAPI
from redis.asyncio import Redis

from tests.conftest import register_owner


async def test_live(client: httpx.AsyncClient) -> None:
    r = await client.get("/health/live")
    assert r.status_code == 200 and r.json()["status"] == "ok"


async def test_ready_checks_postgres_and_redis(client: httpx.AsyncClient) -> None:
    r = await client.get("/health/ready")
    assert r.status_code == 200
    checks = {c["name"]: c["status"] for c in r.json()["checks"]}
    assert checks == {"postgres": "ok", "redis": "ok"}


async def test_ready_reports_redis_outage(client: httpx.AsyncClient, app: FastAPI) -> None:
    real: Redis = app.state.redis
    app.state.redis = Redis.from_url("redis://127.0.0.1:1/0", socket_connect_timeout=0.5)
    try:
        r = await client.get("/health/ready")
    finally:
        await app.state.redis.aclose()
        app.state.redis = real
    assert r.status_code == 503
    checks = {c["name"]: c["status"] for c in r.json()["checks"]}
    assert checks == {"postgres": "ok", "redis": "down"}


async def test_request_id_and_security_headers(client: httpx.AsyncClient) -> None:
    r = await client.get("/health/live", headers={"X-Request-ID": "trace-abc-12345"})
    assert r.headers["x-request-id"] == "trace-abc-12345"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    bad = await client.get("/health/live", headers={"X-Request-ID": "bad id with spaces"})
    assert bad.headers["x-request-id"] != "bad id with spaces"


async def test_unknown_route_is_problem_json(client: httpx.AsyncClient) -> None:
    r = await client.get("/api/v1/does-not-exist")
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/problem+json")
    assert r.json()["request_id"] == r.headers["x-request-id"]


async def test_system_info_requires_auth_and_reports_migration(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/v1/system/info")).status_code == 401
    token = (await register_owner(client))["access_token"]
    r = await client.get("/api/v1/system/info", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    body = r.json()
    assert body["environment"] == "test" and body["migration_revision"]


async def test_unhandled_error_hides_internals(app: FastAPI) -> None:
    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("secret internal detail")

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        r = await c.get("/boom")
    assert r.status_code == 500
    assert "secret internal detail" not in r.text
    assert r.json()["type"].endswith("internal-error")


async def test_docs_enabled_outside_production(client: httpx.AsyncClient) -> None:
    assert (await client.get("/openapi.json")).status_code == 200

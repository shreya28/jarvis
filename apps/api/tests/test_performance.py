"""Performance budgets (Phase 19) against real Postgres + Redis, in process (no network hop).

These are regression guards, not benchmarks: the budgets are generous so a shared CI runner or a busy laptop
passes, and a change that makes a common page many times slower (an N+1 query, a missing index, a blocking
call) fails. Each test prints its measurements so the testing
report can quote them. Data is invented (DPDP: no real personal data).
"""

from __future__ import annotations

import asyncio
import statistics
import time
from collections.abc import Awaitable, Callable

import httpx
import pytest

from tests.conftest import register_owner

pytestmark = pytest.mark.perf

# Generous budgets (milliseconds). The testing report quotes the measured numbers.
P95_READ_MS = 1500.0
P95_WRITE_MS = 2000.0
# About two pages' worth of parallel requests: JARVIS has one user, and the database pool holds 10
# connections (requests beyond that queue). /health/ready is left out on purpose: under a full pool its 2 s
# database probe honestly reports "degraded".
BURST = 20
BURST_BUDGET_S = 30.0


def _bearer(body: dict) -> dict[str, str]:  # type: ignore[type-arg]
    return {"Authorization": f"Bearer {body['access_token']}"}


async def _timed(n: int, call: Callable[[], Awaitable[httpx.Response]], ok: int = 200) -> list[float]:
    times: list[float] = []
    for _ in range(n):
        start = time.perf_counter()
        r = await call()
        times.append((time.perf_counter() - start) * 1000)
        assert r.status_code == ok, r.text
    return times


def _report(name: str, times: list[float]) -> float:
    times = sorted(times)
    p50 = statistics.median(times)
    p95 = times[max(0, int(len(times) * 0.95) - 1)]
    print(f"\nPERF {name}: n={len(times)} p50={p50:.1f} ms p95={p95:.1f} ms max={times[-1]:.1f} ms")
    return p95


async def test_common_reads_stay_fast(client: httpx.AsyncClient) -> None:
    h = _bearer(await register_owner(client))
    for i in range(30):  # some rows so the queries do real work
        await client.post("/api/v1/productivity/tasks", headers=h, json={"title": f"Sample task {i}"})
        await client.post(
            "/api/v1/memory/items", headers=h, json={"content": f"Sample fact number {i} about tea."}
        )
    reads = {
        "notifications": "/api/v1/notifications",
        "tasks": "/api/v1/productivity/tasks",
        "memory items": "/api/v1/memory/items",
        "conversations": "/api/v1/conversations",
        "activity": "/api/v1/activity",
        "proactive monitors": "/api/v1/proactive/monitors",
    }
    for name, path in reads.items():
        await client.get(path, headers=h)  # warm up
        p95 = _report(f"GET {name}", await _timed(40, lambda p=path: client.get(p, headers=h)))
        assert p95 < P95_READ_MS, f"{name}: p95 {p95:.0f} ms over {P95_READ_MS:.0f} ms"


async def test_writes_stay_fast(client: httpx.AsyncClient) -> None:
    h = _bearer(await register_owner(client))
    counter = iter(range(10_000))
    p95 = _report(
        "POST task",
        await _timed(
            40,
            lambda: client.post(
                "/api/v1/productivity/tasks", headers=h, json={"title": f"Write {next(counter)}"}
            ),
            ok=201,
        ),
    )
    assert p95 < P95_WRITE_MS


async def test_a_burst_of_concurrent_requests_all_succeed(client: httpx.AsyncClient) -> None:
    h = _bearer(await register_owner(client))
    paths = ["/api/v1/notifications", "/api/v1/productivity/tasks", "/api/v1/memory/items", "/health/live"]
    start = time.perf_counter()
    rs = await asyncio.gather(*(client.get(paths[i % len(paths)], headers=h) for i in range(BURST)))
    elapsed = time.perf_counter() - start
    print(f"\nPERF burst: {BURST} concurrent requests in {elapsed * 1000:.0f} ms")
    assert [r.status_code for r in rs] == [200] * BURST
    assert elapsed < BURST_BUDGET_S

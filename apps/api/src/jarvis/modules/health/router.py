from __future__ import annotations

import asyncio
import time
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from jarvis.core.config import __version__
from jarvis.core.logging import get_logger

router = APIRouter(prefix="/health", tags=["health"])
log = get_logger(__name__)
CHECK_TIMEOUT_S = 2.0


@router.get("/live")
async def live() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


async def _check(name: str, coro: Any) -> dict[str, Any]:
    start = time.perf_counter()
    try:
        await asyncio.wait_for(coro, timeout=CHECK_TIMEOUT_S)
        return {"name": name, "status": "ok", "latency_ms": round((time.perf_counter() - start) * 1000, 1)}
    except Exception as exc:  # report every failure as "down", never crash the probe
        log.warning("readiness_check_failed", check=name, error_type=type(exc).__name__)
        return {"name": name, "status": "down", "error": type(exc).__name__}


async def _db(request: Request) -> None:
    async with request.app.state.db.engine.connect() as conn:
        await conn.execute(text("SELECT 1"))


async def _redis(request: Request) -> None:
    if not await request.app.state.redis.ping():
        raise ConnectionError("redis ping failed")


@router.get("/ready")
async def ready(request: Request) -> JSONResponse:
    checks = await asyncio.gather(_check("postgres", _db(request)), _check("redis", _redis(request)))
    healthy = all(c["status"] == "ok" for c in checks)
    return JSONResponse(
        {"status": "ok" if healthy else "degraded", "version": __version__, "checks": list(checks)},
        status_code=200 if healthy else 503,
    )

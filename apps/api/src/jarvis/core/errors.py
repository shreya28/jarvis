"""RFC 9457 problem+json error model and exception handlers."""

from __future__ import annotations

from typing import Any

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from redis.exceptions import RedisError
from sqlalchemy.exc import DBAPIError, InterfaceError, OperationalError
from starlette.exceptions import HTTPException as StarletteHTTPException

from jarvis.core.logging import get_logger

PROBLEM_BASE = "https://jarvis.local/problems/"
log = get_logger(__name__)


class JarvisError(Exception):
    """Base class for expected, user-facing errors."""

    status: int = 400
    code: str = "bad-request"
    title: str = "Bad request"

    def __init__(self, detail: str | None = None, *, headers: dict[str, str] | None = None) -> None:
        super().__init__(detail or self.title)
        self.detail = detail or self.title
        self.headers = headers


class NotAuthenticated(JarvisError):
    status, code, title = 401, "not-authenticated", "Authentication required"


class InvalidCredentials(JarvisError):
    status, code, title = 401, "invalid-credentials", "Invalid email or password"


class Forbidden(JarvisError):
    status, code, title = 403, "forbidden", "Not allowed"


class NotFound(JarvisError):
    status, code, title = 404, "not-found", "Not found"


class Conflict(JarvisError):
    status, code, title = 409, "conflict", "Conflict"


class RateLimited(JarvisError):
    status, code, title = 429, "rate-limited", "Too many attempts"


class ServiceUnavailable(JarvisError):
    status, code, title = 503, "service-unavailable", "A dependency is unavailable"


def _request_id() -> str | None:
    value = structlog.contextvars.get_contextvars().get("request_id")
    return str(value) if value is not None else None


def problem(
    status: int,
    code: str,
    title: str,
    detail: str | None = None,
    headers: dict[str, str] | None = None,
    **extra: Any,
) -> JSONResponse:
    body: dict[str, Any] = {
        "type": PROBLEM_BASE + code,
        "title": title,
        "status": status,
        "detail": detail or title,
        "request_id": _request_id(),
        **extra,
    }
    return JSONResponse(body, status_code=status, media_type="application/problem+json", headers=headers)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(JarvisError)
    async def _jarvis(_: Request, exc: JarvisError) -> JSONResponse:
        return problem(exc.status, exc.code, exc.title, exc.detail, exc.headers)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [
            {
                "field": ".".join(str(p) for p in err.get("loc", ()) if p not in ("body", "query", "path")),
                "message": err.get("msg", "invalid"),
            }
            for err in exc.errors()
        ]
        return problem(
            422, "validation-error", "Validation failed", "One or more fields are invalid.", errors=errors
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        titles = {404: ("not-found", "Not found"), 405: ("method-not-allowed", "Method not allowed")}
        code, title = titles.get(exc.status_code, ("http-error", "Request failed"))
        return problem(exc.status_code, code, title, str(exc.detail) if exc.detail else None)

    # Phase 7: an outage of a backing service is reported as such (503 + Retry-After), not as a bug.
    @app.exception_handler(OperationalError)
    @app.exception_handler(InterfaceError)
    @app.exception_handler(DBAPIError)
    async def _database(_: Request, exc: Exception) -> JSONResponse:
        outage = isinstance(exc, OperationalError | InterfaceError) or (
            isinstance(exc, DBAPIError) and exc.connection_invalidated
        )
        if not outage:  # e.g. a constraint violation: a bug, not an outage
            return await _unhandled(_, exc)
        log.warning("database_unavailable", error_type=type(exc).__name__)
        return problem(
            503,
            "database-unavailable",
            "Database unavailable",
            "JARVIS cannot reach its database right now. Try again in a moment.",
            headers={"Retry-After": "5"},
        )

    @app.exception_handler(RedisError)
    async def _redis(_: Request, exc: Exception) -> JSONResponse:
        log.warning("redis_unavailable", error_type=type(exc).__name__)
        return problem(
            503,
            "cache-unavailable",
            "Cache unavailable",
            "JARVIS cannot reach Redis right now. Try again in a moment.",
            headers={"Retry-After": "5"},
        )

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled_error", error_type=type(exc).__name__)
        return problem(500, "internal-error", "Internal error", "Something went wrong. Quote the request id.")

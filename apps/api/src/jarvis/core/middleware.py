"""Request context (request id, timing, access log) and security headers."""

from __future__ import annotations

import re
import time
import uuid

import structlog
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from jarvis.core.logging import get_logger

log = get_logger("jarvis.request")
_VALID_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")

SECURITY_HEADERS: list[tuple[bytes, bytes]] = [
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
    (b"cross-origin-opener-policy", b"same-origin"),
    (b"permissions-policy", b"camera=(), geolocation=(), microphone=()"),
]
# The workspace preview is shown in an iframe on the JARVIS page itself; it carries its own sandbox CSP.
PREVIEW_PREFIX = "/api/v1/workspace/preview/"
PREVIEW_HEADERS = [
    (b"x-frame-options", b"SAMEORIGIN") if name == b"x-frame-options" else (name, value)
    for name, value in SECURITY_HEADERS
]


def loggable_path(path: str) -> str:
    """The request path with the workspace preview token removed (it grants read access to a project)."""
    if path.startswith(PREVIEW_PREFIX):
        rest = path[len(PREVIEW_PREFIX) :].split("/", 1)
        return PREVIEW_PREFIX + "<token>" + ("/" + rest[1] if len(rest) > 1 else "")
    return path


class RequestContextMiddleware:
    """Pure ASGI middleware: assigns X-Request-ID, binds it to logs, logs one line per request."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = dict(scope.get("headers", [])).get(b"x-request-id", b"").decode("latin-1")
        request_id = incoming if _VALID_ID.match(incoming) else uuid.uuid4().hex
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=request_id)
        start = time.perf_counter()
        status = 500

        async def send_wrapper(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = list(message.get("headers", []))
                headers.append((b"x-request-id", request_id.encode()))
                preview = str(scope.get("path", "")).startswith(PREVIEW_PREFIX)
                headers.extend(PREVIEW_HEADERS if preview else SECURITY_HEADERS)
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            path = scope.get("path", "")
            if not path.startswith("/health/live"):
                log.info(
                    "request",
                    method=scope.get("method"),
                    path=loggable_path(path),
                    status=status,
                    duration_ms=round((time.perf_counter() - start) * 1000, 1),
                )
            structlog.contextvars.clear_contextvars()

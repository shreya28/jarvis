"""Shared WebSocket checks: same-origin only, and sign-in with the access token as the first message."""

from __future__ import annotations

import asyncio
import contextlib
import json
from urllib.parse import urlsplit

from fastapi import WebSocket, WebSocketDisconnect

from jarvis.core.config import Settings
from jarvis.core.deps import user_for_claims
from jarvis.core.errors import JarvisError
from jarvis.core.security import decode_access_token
from jarvis.db.session import Database
from jarvis.modules.auth.models import User

AUTH_TIMEOUT = 5.0


def origin_allowed(ws: WebSocket, settings: Settings) -> bool:
    """Block cross-site WebSocket hijacking: a browser page from another site cannot connect.

    Same-origin is judged against the Host header, or X-Forwarded-Host when the web app's proxy
    forwarded the request (browsers cannot set that header, so it cannot be used to spoof an origin).
    """
    origin = ws.headers.get("origin")
    if origin is None:
        return True  # non-browser clients; they still need a valid token
    if origin in settings.cors_origins:
        return True
    netloc = urlsplit(origin).netloc
    hosts = {
        ws.headers.get("host", ""),
        *(h.strip() for h in ws.headers.get("x-forwarded-host", "").split(",")),
    }
    return netloc in hosts - {""}


async def close(ws: WebSocket, code: int, reason: str) -> None:
    with contextlib.suppress(RuntimeError):  # already closed
        await ws.close(code=code, reason=reason)


async def accept_and_authenticate(ws: WebSocket) -> User | None:
    """Accept the socket and read {"type": "auth", "token": ...}. Closes with 4403/4401 and returns None
    when the origin or the token is refused."""
    settings: Settings = ws.app.state.settings
    if not origin_allowed(ws, settings):
        await ws.close(code=4403)
        return None
    await ws.accept()
    try:
        first = await asyncio.wait_for(ws.receive_text(), timeout=AUTH_TIMEOUT)
        token = json.loads(first).get("token", "")
    except (TimeoutError, ValueError, AttributeError, WebSocketDisconnect, KeyError, RuntimeError):
        await close(ws, 4401, "Sign-in required")
        return None
    claims = decode_access_token(str(token), settings.secret_key.get_secret_value())
    if claims is None:
        await close(ws, 4401, "Sign-in required")
        return None
    db: Database = ws.app.state.db
    try:
        async with db.sessionmaker() as session:
            return await user_for_claims(session, claims)
    except JarvisError:
        await close(ws, 4401, "Session has ended")
        return None

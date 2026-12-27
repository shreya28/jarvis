"""Swiggy's official MCP servers: OAuth 2.1 (metadata, dynamic client registration, PKCE) and a small
MCP client over Streamable HTTP (ADR 0015).

Only documented endpoints are used: `/.well-known/oauth-authorization-server`, the registration, authorisation
and token endpoints it names, `/auth/logout`, and one JSON-RPC URL per server (`/food`, `/im`). Tokens are
never logged. Tool arguments are built from the schemas the server lists, never guessed (`schema_args`).
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx

TIMEOUT = httpx.Timeout(25.0, connect=10.0)
PROTOCOL = "2025-06-18"
SCOPE = "mcp:tools"
CLIENT_NAME = "JARVIS (personal assistant, runs on the owner's computer)"

_SHARED: dict[int, httpx.AsyncClient] = {}


def http() -> httpx.AsyncClient:
    """One pool per event loop (building a client loads the TLS context, about a second on Windows)."""
    loop = id(asyncio.get_running_loop())
    client = _SHARED.get(loop)
    if client is None or client.is_closed:
        client = _SHARED[loop] = httpx.AsyncClient(timeout=TIMEOUT)
    return client


async def close_pool() -> None:
    client = _SHARED.pop(id(asyncio.get_running_loop()), None)
    if client is not None:
        await client.aclose()


# ------------------------------------------------------------------------------------------- errors


class SwiggyError(Exception):
    def __init__(self, message: str, status: int = 502) -> None:
        super().__init__(message)
        self.status = status


class AuthExpired(SwiggyError):
    """The access token was refused (401): refresh once and retry."""


class ReconnectNeeded(SwiggyError):
    """The session was revoked or the refresh token no longer works: the owner must sign in again."""


class RateLimited(SwiggyError):
    def __init__(self, retry_after: str | None) -> None:
        wait = f" Try again in {retry_after} seconds." if retry_after and retry_after.isdigit() else ""
        super().__init__(f"Swiggy is limiting requests right now.{wait}", 429)


def _short(text: str, n: int = 240) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1] + "…"


# -------------------------------------------------------------------------------------------- OAuth


@dataclass(frozen=True, slots=True)
class Tokens:
    access_token: str
    expires_in: int | None
    refresh_token: str | None
    scope: str


_META: dict[str, tuple[float, dict[str, Any]]] = {}


async def metadata(base: str) -> dict[str, Any]:
    """RFC 8414 authorisation-server metadata, cached for an hour."""
    cached = _META.get(base)
    if cached and time.monotonic() - cached[0] < 3600:
        return cached[1]
    try:
        r = await http().get(f"{base}/.well-known/oauth-authorization-server")
    except httpx.HTTPError as exc:
        raise SwiggyError(f"Could not reach Swiggy ({type(exc).__name__}).") from exc
    if r.status_code != 200:
        raise SwiggyError(f"Swiggy's sign-in details are unavailable (HTTP {r.status_code}).")
    meta: dict[str, Any] = r.json()
    for key in ("authorization_endpoint", "token_endpoint"):
        if not isinstance(meta.get(key), str):
            raise SwiggyError(f"Swiggy's sign-in details do not include {key}.")
    _META[base] = (time.monotonic(), meta)
    return meta


async def register(base: str, redirect_uri: str) -> str:
    """RFC 7591 dynamic client registration as a public client (no secret). Returns the client id."""
    meta = await metadata(base)
    endpoint = meta.get("registration_endpoint") or f"{base}/auth/register"
    body = {
        "client_name": CLIENT_NAME,
        "redirect_uris": [redirect_uri],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
        "scope": SCOPE,
    }
    try:
        r = await http().post(str(endpoint), json=body)
    except httpx.HTTPError as exc:
        raise SwiggyError(f"Could not reach Swiggy ({type(exc).__name__}).") from exc
    if r.status_code not in (200, 201):
        raise SwiggyError(f"Swiggy refused to register JARVIS: {_short(r.text)}", 502)
    client_id = r.json().get("client_id")
    if not isinstance(client_id, str) or not client_id:
        raise SwiggyError("Swiggy's registration answer has no client id.")
    return client_id


def auth_url(meta: dict[str, Any], *, client_id: str, redirect_uri: str, state: str, challenge: str) -> str:
    query = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "state": state,
        "scope": SCOPE,
    }
    return f"{meta['authorization_endpoint']}?{urlencode(query)}"


async def _token(meta: dict[str, Any], body: dict[str, str]) -> Tokens:
    endpoint = str(meta["token_endpoint"])
    try:
        r = await http().post(endpoint, data=body)  # RFC 6749 form encoding
        if r.status_code in (400, 415) and "invalid_grant" not in r.text:
            r = await http().post(endpoint, json=body)  # Swiggy's documented example sends JSON
    except httpx.HTTPError as exc:
        raise SwiggyError(f"Could not reach Swiggy ({type(exc).__name__}).") from exc
    if r.status_code in (400, 401) and body.get("grant_type") == "refresh_token":
        raise ReconnectNeeded("Swiggy no longer accepts JARVIS's sign-in. Connect Swiggy again.", 401)
    if r.status_code != 200:
        raise SwiggyError(f"Swiggy refused the sign-in: {_short(r.text)}")
    data = r.json()
    token = data.get("access_token")
    if not isinstance(token, str) or not token:
        raise SwiggyError("Swiggy's answer has no access token.")
    expires = data.get("expires_in")
    return Tokens(
        access_token=token,
        expires_in=int(expires)
        if isinstance(expires, int | float | str) and str(expires).isdigit()
        else None,
        refresh_token=data.get("refresh_token") if isinstance(data.get("refresh_token"), str) else None,
        scope=str(data.get("scope") or ""),
    )


async def exchange(base: str, *, client_id: str, code: str, verifier: str, redirect_uri: str) -> Tokens:
    meta = await metadata(base)
    return await _token(
        meta,
        {
            "grant_type": "authorization_code",
            "code": code,
            "code_verifier": verifier,
            "client_id": client_id,
            "redirect_uri": redirect_uri,
        },
    )


async def refresh(base: str, *, client_id: str, refresh_token: str) -> Tokens:
    meta = await metadata(base)
    return await _token(
        meta, {"grant_type": "refresh_token", "refresh_token": refresh_token, "client_id": client_id}
    )


async def logout(base: str, access_token: str) -> bool:
    """Swiggy's documented `POST /auth/logout`. Best effort: JARVIS forgets the tokens whatever happens."""
    try:
        r = await http().post(f"{base}/auth/logout", headers={"Authorization": f"Bearer {access_token}"})
    except httpx.HTTPError:
        return False
    return r.status_code < 300


# ---------------------------------------------------------------------------------------------- MCP


def _sse_messages(text: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    data: list[str] = []
    for line in [*text.splitlines(), ""]:
        if line.startswith("data:"):
            data.append(line[5:].lstrip())
        elif not line.strip() and data:
            try:
                msg = json.loads("\n".join(data))
            except json.JSONDecodeError:
                msg = None
            if isinstance(msg, dict):
                out.append(msg)
            data = []
    return out


def tool_output(result: dict[str, Any]) -> Any:
    """The useful part of a `tools/call` result: structured content, else the text parsed as JSON if it is."""
    if result.get("isError"):
        texts = [c.get("text", "") for c in result.get("content") or [] if isinstance(c, dict)]
        raise SwiggyError(_short(" ".join(texts) or "Swiggy reported an error.", 300), 422)
    if result.get("structuredContent") is not None:
        return result["structuredContent"]
    texts = [str(c.get("text", "")) for c in result.get("content") or [] if c.get("type") == "text"]
    joined = "\n".join(t for t in texts if t)
    try:
        return json.loads(joined)
    except (json.JSONDecodeError, ValueError):
        return {"text": joined}


class McpClient:
    """One MCP session on one Swiggy server, for the length of one operation."""

    def __init__(self, url: str, access_token: str) -> None:
        self.url = url
        self.token = access_token
        self.session_id: str | None = None
        self._next = 0

    def _headers(self) -> dict[str, str]:
        h = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
            "MCP-Protocol-Version": PROTOCOL,
        }
        if self.session_id:
            h["Mcp-Session-Id"] = self.session_id
        return h

    async def _send(self, method: str, params: dict[str, Any] | None, *, notify: bool = False) -> Any:
        body: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            body["params"] = params
        if not notify:
            self._next += 1
            body["id"] = self._next
        try:
            r = await http().post(self.url, json=body, headers=self._headers())
        except httpx.HTTPError as exc:
            raise SwiggyError(f"Could not reach Swiggy ({type(exc).__name__}).") from exc
        if r.status_code == 401:
            raise AuthExpired("Swiggy refused the access token.", 401)
        if r.status_code == 419:
            raise ReconnectNeeded("Swiggy ended the session. Connect Swiggy again.", 401)
        if r.status_code == 403:
            raise SwiggyError("Swiggy did not allow this (the sign-in does not cover it).", 403)
        if r.status_code == 429:
            raise RateLimited(r.headers.get("Retry-After"))
        if notify:
            return None
        if r.status_code >= 400:
            raise SwiggyError(f"Swiggy answered HTTP {r.status_code}: {_short(r.text)}")
        sid = r.headers.get("Mcp-Session-Id")
        if sid:
            self.session_id = sid
        if "text/event-stream" in r.headers.get("content-type", ""):
            messages = _sse_messages(r.text)
        else:
            parsed = r.json()
            messages = parsed if isinstance(parsed, list) else [parsed]
        reply = next((m for m in messages if m.get("id") == body["id"]), None)
        if reply is None:
            raise SwiggyError("Swiggy's answer did not match the request.")
        if "error" in reply:
            err = reply["error"] or {}
            if err.get("code") == -32001:
                raise AuthExpired("Swiggy refused the access token.", 401)
            raise SwiggyError(_short(str(err.get("message") or "Swiggy reported an error."), 300), 422)
        return reply.get("result")

    async def open(self) -> None:
        await self._send(
            "initialize",
            {
                "protocolVersion": PROTOCOL,
                "capabilities": {},
                "clientInfo": {"name": "jarvis", "version": "0.14"},
            },
        )
        await self._send("notifications/initialized", None, notify=True)

    async def tools(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        cursor: str | None = None
        for _ in range(10):
            res = await self._send("tools/list", {"cursor": cursor} if cursor else {}) or {}
            out.extend(t for t in res.get("tools") or [] if isinstance(t, dict) and t.get("name"))
            cursor = res.get("nextCursor")
            if not cursor:
                break
        return out

    async def call(self, name: str, arguments: dict[str, Any]) -> Any:
        res = await self._send("tools/call", {"name": name, "arguments": arguments}) or {}
        return tool_output(res)


# ------------------------------------------------------------------------------- schema → arguments

# What JARVIS means → property names servers commonly use for it. Only names a tool's schema lists are sent.
SYNONYMS: dict[str, tuple[str, ...]] = {
    "query": ("query", "q", "search_query", "searchQuery", "searchTerm", "search_term", "keyword", "text"),
    "address_id": ("addressId", "address_id", "addressID", "deliveryAddressId"),
    "order_id": ("orderId", "order_id", "orderID"),
    "items": ("items", "cartItems", "cart_items", "products", "itemList"),
    "page": ("page", "pageNumber", "page_number"),
    "restaurant_id": ("restaurantId", "restaurant_id"),
}


class SchemaMismatch(SwiggyError):
    pass


def schema_args(tool: dict[str, Any], intent: dict[str, Any]) -> dict[str, Any]:
    """Arguments for `tool` from what JARVIS wants to send. Raises if a required property cannot be filled."""
    schema = tool.get("inputSchema") or {}
    props: dict[str, Any] = schema.get("properties") or {}
    required: list[str] = [str(r) for r in schema.get("required") or []]
    args: dict[str, Any] = {}
    for meaning, value in intent.items():
        if value is None:
            continue
        for name in SYNONYMS.get(meaning, (meaning,)):
            if name in props:
                args[name] = value
                break
    missing = [r for r in required if r not in args]
    if missing:
        if any(m in SYNONYMS["address_id"] for m in missing):
            raise SchemaMismatch("Choose a delivery address on the Shopping page first.", 422)
        raise SchemaMismatch(
            f"Swiggy's {tool.get('name')} needs {', '.join(missing)}, which JARVIS cannot fill in yet.", 422
        )
    return args

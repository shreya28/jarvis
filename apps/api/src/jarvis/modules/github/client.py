"""GitHub REST client acting as the owner's GitHub App installation (ADR 0013).

The App's private key signs a short RS256 JWT; GitHub exchanges it for a one-hour installation token. Tokens
are kept only in memory, per App and installation, and refreshed a few minutes before they expire.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any

import httpx
import jwt

from jarvis.core.config import Settings

TIMEOUT = httpx.Timeout(20.0, connect=10.0)
API_VERSION = "2022-11-28"


class GitHubError(Exception):
    def __init__(self, message: str, status: int = 502) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


@dataclass(slots=True)
class _Token:
    value: str
    expires_at: float


_TOKENS: dict[tuple[str, str], _Token] = {}
_INSTALLATIONS: dict[str, str] = {}


# One connection pool per event loop: building an httpx client loads the TLS context (about a second on
# Windows), so a client per request made every page wait. Tests run each case on a new loop, hence the key.
_SHARED: dict[int, httpx.AsyncClient] = {}


def _shared_http() -> httpx.AsyncClient:
    loop = id(asyncio.get_running_loop())
    client = _SHARED.get(loop)
    if client is None or client.is_closed:
        for key, old in list(_SHARED.items()):
            if old.is_closed:
                del _SHARED[key]
        client = _SHARED[loop] = httpx.AsyncClient(timeout=TIMEOUT)
    return client


async def close_shared() -> None:
    """Close this loop's pool (app shutdown)."""
    client = _SHARED.pop(id(asyncio.get_running_loop()), None)
    if client is not None:
        await client.aclose()


def forget_tokens() -> None:
    """Drop cached installation tokens (tests, or after GitHub stops accepting one)."""
    _TOKENS.clear()
    _INSTALLATIONS.clear()


def _message(r: httpx.Response) -> str:
    try:
        body = r.json()
    except ValueError:
        return ""
    return str(body.get("message", ""))[:300] if isinstance(body, dict) else ""


class GitHubClient:
    def __init__(self, settings: Settings, http: httpx.AsyncClient | None = None) -> None:
        self.settings = settings
        self._http = http

    # ------------------------------------------------------------------------------------------ auth

    def app_jwt(self) -> str:
        path = self.settings.github_private_key_path
        if path is None:
            raise GitHubError("The GitHub App private key path is not set.", 409)
        try:
            key = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise GitHubError(f"JARVIS could not read the GitHub App private key at {path}.", 409) from exc
        now = int(time.time())
        payload = {"iat": now - 60, "exp": now + 540, "iss": self.settings.github_app_id.strip()}
        try:
            return jwt.encode(payload, key, algorithm="RS256")
        except (ValueError, TypeError, jwt.PyJWTError) as exc:
            raise GitHubError("The GitHub App private key is not a valid RSA key (.pem).", 409) from exc

    async def _send(
        self,
        method: str,
        path: str,
        auth: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
        accept: str = "application/vnd.github+json",
    ) -> httpx.Response:
        client = self._http or _shared_http()
        try:
            return await client.request(
                method,
                f"{self.settings.github_api_url.rstrip('/')}/{path.lstrip('/')}",
                params=params,
                json=json,
                headers={
                    "Authorization": auth,
                    "Accept": accept,
                    "X-GitHub-Api-Version": API_VERSION,
                    "User-Agent": "JARVIS-personal-assistant",
                },
            )
        except httpx.HTTPError as exc:
            raise GitHubError(f"GitHub could not be reached ({type(exc).__name__}).", 503) from exc

    async def installation_id(self) -> str:
        configured = self.settings.github_installation_id.strip()
        if configured:
            return configured
        app_id = self.settings.github_app_id.strip()
        if app_id in _INSTALLATIONS:
            return _INSTALLATIONS[app_id]
        r = await self._send("GET", "/app/installations", f"Bearer {self.app_jwt()}")
        if r.status_code == 401:
            raise GitHubError("GitHub did not accept the App ID and private key.", 401)
        if r.status_code != 200:
            raise GitHubError(f"GitHub refused to list the App's installations ({r.status_code}).")
        items = r.json()
        if not items:
            raise GitHubError(
                "The GitHub App is not installed anywhere yet. Install it on a repository.", 409
            )
        if len(items) > 1:
            raise GitHubError(
                "The GitHub App has several installations: set JARVIS_GITHUB_INSTALLATION_ID.", 409
            )
        _INSTALLATIONS[app_id] = str(items[0]["id"])
        return _INSTALLATIONS[app_id]

    async def token(self, *, force: bool = False) -> str:
        inst = await self.installation_id()
        key = (self.settings.github_app_id.strip(), inst)
        cached = _TOKENS.get(key)
        if cached and not force and cached.expires_at - time.time() > 300:
            return cached.value
        r = await self._send("POST", f"/app/installations/{inst}/access_tokens", f"Bearer {self.app_jwt()}")
        if r.status_code == 401:
            raise GitHubError("GitHub did not accept the App ID and private key.", 401)
        if r.status_code == 404:
            raise GitHubError("That GitHub App installation was not found (removed or wrong ID).", 409)
        if r.status_code != 201:
            raise GitHubError(f"GitHub refused an installation token ({r.status_code}).")
        body = r.json()
        _TOKENS[key] = _Token(str(body["token"]), time.time() + 3600)  # GitHub: valid for one hour
        return _TOKENS[key].value

    # ------------------------------------------------------------------------------------------ calls

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
        accept: str = "application/vnd.github+json",
        ok: tuple[int, ...] = (200, 201, 202, 204),
    ) -> Any:
        r = await self._send(
            method, path, f"Bearer {await self.token()}", params=params, json=json, accept=accept
        )
        if r.status_code == 401:  # revoked or expired early: one fresh token, then give up
            r = await self._send(
                method,
                path,
                f"Bearer {await self.token(force=True)}",
                params=params,
                json=json,
                accept=accept,
            )
        if r.status_code in ok:
            if not r.content:
                return {}
            if accept.endswith("json"):
                return r.json()
            return r.text
        msg = _message(r)
        if r.status_code == 401:
            raise GitHubError("GitHub did not accept JARVIS's installation token.", 401)
        if r.status_code == 403:
            if r.headers.get("x-ratelimit-remaining") == "0":
                raise GitHubError("GitHub's rate limit is used up; try again later.", 429)
            why = msg or "the App lacks a permission, or the repository is not in its installation"
            raise GitHubError(f"GitHub refused this ({why}).", 403)
        if r.status_code == 404:
            raise GitHubError("GitHub could not find that (or the App is not installed on it).", 404)
        if r.status_code in (405, 409, 422):
            raise GitHubError(
                f"GitHub refused this: {msg or r.status_code}.", 409 if r.status_code != 422 else 422
            )
        raise GitHubError(f"GitHub returned an error ({r.status_code}).")

    async def get_all(self, path: str, params: dict[str, Any] | None = None, limit: int = 300) -> list[Any]:
        """Follow pages (100 per page) up to `limit` items; list bodies or {"items"/"repositories": [...]}."""
        out: list[Any] = []
        page = 1
        while len(out) < limit:
            body = await self.request("GET", path, params={**(params or {}), "per_page": 100, "page": page})
            items = body if isinstance(body, list) else body.get("repositories") or body.get("items") or []
            out.extend(items)
            if len(items) < 100:
                break
            page += 1
        return out[:limit]

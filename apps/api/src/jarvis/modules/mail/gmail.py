"""Google OAuth 2.0 (authorisation code + PKCE) and the Gmail REST API v1 (ADR 0012).

Only documented endpoints and fields are used. Tokens are encrypted at rest with a key derived from
JARVIS_SECRET_KEY; this module never logs them.
"""

from __future__ import annotations

import hashlib
import os
import secrets
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from jarvis.core.config import Settings
from jarvis.modules.mail.mime import b64url_encode

SCOPES = (
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",
)
TIMEOUT = httpx.Timeout(20.0, connect=10.0)


# ------------------------------------------------------------------------------------------- crypto


def _key(settings: Settings) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"jarvis-mail-tokens").derive(
        settings.secret_key.get_secret_value().encode()
    )


def seal(settings: Settings, value: str) -> bytes:
    nonce = os.urandom(12)
    return nonce + AESGCM(_key(settings)).encrypt(nonce, value.encode(), b"mail-token")


def unseal(settings: Settings, blob: bytes) -> str:
    return AESGCM(_key(settings)).decrypt(blob[:12], blob[12:], b"mail-token").decode()


def new_state() -> str:
    return secrets.token_urlsafe(32)


def state_hash(state: str) -> str:
    return hashlib.sha256(state.encode()).hexdigest()


def new_verifier() -> str:
    return secrets.token_urlsafe(64)[:96]  # RFC 7636: 43 to 128 characters


def challenge(verifier: str) -> str:
    return b64url_encode(hashlib.sha256(verifier.encode()).digest())


# ------------------------------------------------------------------------------------------- errors


class GmailError(Exception):
    def __init__(self, message: str, status: int = 502) -> None:
        super().__init__(message)
        self.status = status


class ReconnectNeeded(GmailError):
    """The refresh token no longer works (revoked, expired, or the client changed)."""


@dataclass(frozen=True, slots=True)
class Tokens:
    access_token: str
    expires_in: int
    refresh_token: str | None
    scope: str


# ------------------------------------------------------------------------------------------- client


class GmailClient:
    def __init__(self, settings: Settings, http: httpx.AsyncClient | None = None) -> None:
        self.settings = settings
        self._http = http

    def _client(self) -> httpx.AsyncClient:
        return self._http or httpx.AsyncClient(timeout=TIMEOUT)

    def auth_url(self, state: str, verifier: str) -> str:
        s = self.settings
        query = {
            "client_id": s.google_client_id,
            "redirect_uri": s.google_redirect_uri,
            "response_type": "code",
            "scope": " ".join(SCOPES),
            "access_type": "offline",  # a refresh token, so JARVIS keeps working after an hour
            "prompt": "consent",
            "include_granted_scopes": "true",
            "state": state,
            "code_challenge": challenge(verifier),
            "code_challenge_method": "S256",
        }
        return f"{s.google_auth_url}?{urlencode(query)}"

    async def _token(self, data: dict[str, str]) -> Tokens:
        s = self.settings
        form = {
            **data,
            "client_id": s.google_client_id,
            "client_secret": s.google_client_secret.get_secret_value(),
        }
        client = self._client()
        try:
            r = await client.post(s.google_token_url, data=form)
        except httpx.HTTPError as exc:
            raise GmailError(f"Google could not be reached ({type(exc).__name__}).", 503) from exc
        finally:
            if self._http is None:
                await client.aclose()
        body: dict[str, Any] = (
            r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        )
        if r.status_code != 200:
            if body.get("error") in ("invalid_grant", "unauthorized_client", "invalid_client"):
                raise ReconnectNeeded("Google no longer accepts JARVIS's access. Reconnect Gmail.", 401)
            raise GmailError(f"Google refused the token request ({r.status_code}).")
        return Tokens(
            access_token=str(body["access_token"]),
            expires_in=int(body.get("expires_in", 3600)),
            refresh_token=body.get("refresh_token"),
            scope=str(body.get("scope", "")),
        )

    async def exchange_code(self, code: str, verifier: str) -> Tokens:
        return await self._token(
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self.settings.google_redirect_uri,
                "code_verifier": verifier,
            }
        )

    async def refresh(self, refresh_token: str) -> Tokens:
        return await self._token({"grant_type": "refresh_token", "refresh_token": refresh_token})

    async def revoke(self, token: str) -> bool:
        client = self._client()
        try:
            r = await client.post(self.settings.google_revoke_url, data={"token": token})
            return r.status_code == 200
        except httpx.HTTPError:
            return False
        finally:
            if self._http is None:
                await client.aclose()

    async def api(
        self,
        method: str,
        path: str,
        access_token: str,
        *,
        params: Any = None,
        json: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """One Gmail API call. A 401 is raised as status 401 so the caller can refresh and retry once."""
        client = self._client()
        try:
            r = await client.request(
                method,
                f"{self.settings.gmail_api_url}/users/me/{path}",
                params=params,
                json=json,
                headers={"Authorization": f"Bearer {access_token}"},
            )
        except httpx.HTTPError as exc:
            raise GmailError(f"Gmail could not be reached ({type(exc).__name__}).", 503) from exc
        finally:
            if self._http is None:
                await client.aclose()
        if r.status_code == 401:
            raise GmailError("Gmail did not accept the access token.", 401)
        if r.status_code == 403:
            raise GmailError("Gmail refused this request (missing permission or quota).", 403)
        if r.status_code == 404:
            raise GmailError("Gmail could not find that message or thread.", 404)
        if r.status_code == 429:
            raise GmailError("Gmail asks JARVIS to slow down; try again in a minute.", 429)
        if r.status_code >= 400:
            raise GmailError(f"Gmail returned an error ({r.status_code}).")
        return r.json() if r.content else {}

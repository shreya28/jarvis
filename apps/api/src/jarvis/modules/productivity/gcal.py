"""Google Calendar client (ADR 0017). The owner's own Google OAuth client (the one Gmail uses), its own
consent
and callback, and only the calendar.events scope: JARVIS reads and writes events on the primary calendar and
cannot change calendar settings or sharing.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote, urlencode

import httpx

from jarvis.core.config import Settings
from jarvis.modules.mail.gmail import GmailClient, GmailError, Tokens, challenge

SCOPES = ("https://www.googleapis.com/auth/calendar.events",)


class CalendarClient(GmailClient):
    """Same token handling as Gmail; different scope, redirect and API."""

    def __init__(self, settings: Settings, http: httpx.AsyncClient | None = None) -> None:
        super().__init__(settings, http)

    def auth_url(self, state: str, verifier: str) -> str:
        s = self.settings
        query = {
            "client_id": s.google_client_id,
            "redirect_uri": s.google_calendar_redirect_uri,
            "response_type": "code",
            "scope": " ".join(SCOPES),
            "access_type": "offline",
            "prompt": "consent",
            "include_granted_scopes": "false",  # this consent is for the calendar alone
            "state": state,
            "code_challenge": challenge(verifier),
            "code_challenge_method": "S256",
        }
        return f"{s.google_auth_url}?{urlencode(query)}"

    async def exchange_code(self, code: str, verifier: str) -> Tokens:
        return await self._token(
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self.settings.google_calendar_redirect_uri,
                "code_verifier": verifier,
            }
        )

    async def api(
        self,
        method: str,
        path: str,
        access_token: str,
        *,
        params: Any = None,
        json: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """One Calendar API call on the primary calendar. 401 is raised as 401 so the caller can refresh."""
        client = self._client()
        url = (
            f"{self.settings.google_calendar_api_url}/calendars/primary/{path}"
            if path
            else (f"{self.settings.google_calendar_api_url}/calendars/primary")
        )
        try:
            r = await client.request(
                method, url, params=params, json=json, headers={"Authorization": f"Bearer {access_token}"}
            )
        except httpx.HTTPError as exc:
            raise GmailError(f"Google Calendar could not be reached ({type(exc).__name__}).", 503) from exc
        finally:
            if self._http is None:
                await client.aclose()
        if r.status_code == 401:
            raise GmailError("Google Calendar did not accept the access token.", 401)
        if r.status_code == 403:
            raise GmailError("Google Calendar refused this request (missing permission or quota).", 403)
        if r.status_code in (404, 410):
            raise GmailError("Google Calendar could not find that event.", 404)
        if r.status_code == 429:
            raise GmailError("Google Calendar asks JARVIS to slow down; try again in a minute.", 429)
        if r.status_code >= 400:
            raise GmailError(f"Google Calendar returned an error ({r.status_code}).")
        return r.json() if r.content else {}


def event_path(event_id: str) -> str:
    return "events/" + quote(event_id, safe="")

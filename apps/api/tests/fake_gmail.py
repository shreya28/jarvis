"""TEST ONLY: a local stand-in for Google's OAuth endpoints, the Gmail REST API v1 (ADR 0012) and the Google
Calendar API v3 events on the primary calendar (ADR 0017).

It implements the documented request and response shapes JARVIS uses (authorisation redirect, token
exchange with PKCE, refresh, revoke, users.getProfile, messages.list/get, threads.get,
drafts.create/update/delete/send) so the real Gmail client code is exercised.
It proves JARVIS's side only; it is not Google.

The sample inbox is invented (example.com / example.edu addresses), per the DPDP rule for demos and tests.
"""

from __future__ import annotations

import base64
import hashlib
import html
import json
import re
import secrets
import threading
from datetime import UTC, datetime, timedelta
from email import message_from_bytes
from email.policy import default as default_policy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

CLIENT_ID = "test-client.apps.example"
CLIENT_SECRET = "test-client-secret"
OWNER = "owner.mail@example.com"
SCOPE = "https://www.googleapis.com/auth/gmail.readonly https://www.googleapis.com/auth/gmail.compose"
CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar.events"


def _b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def _unb64(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def sample_inbox(now: datetime) -> list[dict[str, Any]]:
    """Messages as Gmail returns them with format=full, dated relative to `now`."""
    soon = now + timedelta(days=2)
    later = now + timedelta(days=10)

    def msg(
        mid: str,
        thread: str,
        ago: timedelta,
        frm: str,
        to: str,
        subject: str,
        body: str,
        labels: list[str],
        *,
        is_html: bool = False,
        extra: list[tuple[str, str]] | None = None,
        message_id: str | None = None,
        in_reply_to: str | None = None,
    ) -> dict[str, Any]:
        headers = [
            ("From", frm),
            ("To", to),
            ("Subject", subject),
            ("Date", (now - ago).strftime("%a, %d %b %Y %H:%M:%S +0000")),
            ("Message-ID", message_id or f"<{mid}@mail.example.com>"),
            *(extra or []),
        ]
        if in_reply_to:
            headers += [("In-Reply-To", in_reply_to), ("References", in_reply_to)]
        mime = "text/html" if is_html else "text/plain"
        return {
            "id": mid,
            "threadId": thread,
            "labelIds": labels,
            # Gmail's snippet: plain text (tags removed) with HTML entities, e.g. Ma&#39;am.
            "snippet": html.escape(" ".join(re.sub(r"<[^>]+>", " ", body).split())[:120]),
            "internalDate": str(int((now - ago).timestamp() * 1000)),
            "payload": {
                "mimeType": "multipart/alternative",
                "headers": [{"name": n, "value": v} for n, v in headers],
                "parts": [{"mimeType": mime, "filename": "", "body": {"data": _b64(body)}}],
            },
        }

    return [
        msg(
            "m6", "t1", timedelta(days=6), OWNER, "coordinator@college.example.edu",
            "Internship report submission", "Hello Ma'am, when is the internship report due? Thanks.",
            ["SENT"], message_id="<m6@mail.example.com>",
        ),
        msg(
            "m1", "t1", timedelta(hours=2),
            "Priya Raman (Internship Coordinator) <coordinator@college.example.edu>", OWNER,
            "Re: Internship report submission",
            f"Hi,\nPlease submit your internship report by {soon.strftime('%d/%m/%Y')}.\n"
            "Could you also confirm your final project title?\n\nRegards,\nPriya\n\n"
            "On Mon, someone wrote:\n> Hello Ma'am, when is the internship report due?\n"
            "> PRIVATE-QUOTED-MARKER",
            ["INBOX", "UNREAD", "IMPORTANT"], in_reply_to="<m6@mail.example.com>",
        ),
        msg(
            "m2", "t2", timedelta(hours=5), "Acme Careers <careers@acme.example.com>", OWNER,
            "Summer internship opening: Data Analyst Intern",
            f"<p>We are hiring a <b>Data Analyst Intern</b>.</p><p>Stipend ₹15,000 per month.</p>"
            f"<p>Applications close on {later.day} {later.strftime('%B %Y')}.</p>",
            ["INBOX", "UNREAD"], is_html=True,
        ),
        msg(
            "m3", "t3", timedelta(hours=1), "Weekly Tech Digest <news@digest.example.com>", OWNER,
            "This week in tech", "Ten links you might like. Unsubscribe any time.",
            ["INBOX"], extra=[("List-Unsubscribe", "<mailto:leave@digest.example.com>")],
        ),
        msg(
            "m4", "t4", timedelta(days=1, hours=3), "Sample Bank <no-reply@bank.example.com>", OWNER,
            "Your statement is ready", "Your monthly account statement is ready to view in the app.",
            ["INBOX", "CATEGORY_UPDATES"],
        ),
        msg(
            "m5", "t5", timedelta(days=5), OWNER, "Rahul <rahul@example.com>", "Project files",
            "Hi Rahul, could you send me the project files when you can?", ["SENT"],
        ),
        msg(
            "m7", "t7", timedelta(days=40), "Old Sender <old@example.com>", OWNER, "Old news",
            "This is older than the sync window.", ["INBOX"],
        ),
    ]  # fmt: skip


def sample_events(now: datetime) -> list[dict[str, Any]]:
    """Invented calendar events relative to `now` (Calendar API event shape)."""
    day = now.replace(hour=4, minute=30, second=0, microsecond=0)  # 10:00 in India

    def timed(eid: str, summary: str, start: datetime, minutes: int, **extra: Any) -> dict[str, Any]:
        end = start + timedelta(minutes=minutes)
        return {
            "id": eid, "status": "confirmed", "summary": summary, "htmlLink": f"https://calendar.example/{eid}",
            "start": {"dateTime": start.isoformat().replace("+00:00", "Z")},
            "end": {"dateTime": end.isoformat().replace("+00:00", "Z")}, **extra,
        }  # fmt: skip

    holiday = (now + timedelta(days=3)).date()
    return [
        timed("ev1", "Team stand-up", day, 30, attendees=[{"email": "asha@example.com"}]),
        timed("ev2", "Project review", day + timedelta(days=1, hours=5), 60, location="Room 2"),
        {
            "id": "ev3", "status": "confirmed", "summary": "Office holiday",
            "start": {"date": holiday.isoformat()},
            "end": {"date": (holiday + timedelta(days=1)).isoformat()},
        },
    ]  # fmt: skip


class FakeGoogle:
    def __init__(self) -> None:
        self.now = datetime.now(UTC)
        self.events: dict[str, dict[str, Any]] = {e["id"]: e for e in sample_events(self.now)}
        self.event_calls: list[dict[str, Any]] = []  # method, path, sendUpdates, body
        self.access_scope: dict[str, str] = {}
        self.messages: dict[str, dict[str, Any]] = {m["id"]: m for m in sample_inbox(self.now)}
        self.codes: dict[str, dict[str, str]] = {}
        self.access: dict[str, datetime] = {}  # token -> expiry
        self.refresh_tokens: set[str] = set()
        self.refresh_scope: dict[str, str] = {}
        self.revoked: list[str] = []
        self.drafts: dict[str, dict[str, Any]] = {}
        self.sent: list[dict[str, Any]] = []
        self.requests: list[str] = []
        self.deny = False  # the owner presses "Cancel" on Google's consent screen
        self.grant_scope: str | None = None  # None: grant what was requested; a string overrides it
        self.give_refresh = True
        self.lock = threading.Lock()
        self.server: ThreadingHTTPServer | None = None

    # ----------------------------------------------------------------------------------- server
    def start(self, port: int = 0) -> str:
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: object) -> None:
                return

            def _send(self, status: int, body: Any = None, headers: dict[str, str] | None = None) -> None:
                raw = b"" if body is None else json.dumps(body).encode()
                self.send_response(status)
                if body is not None:
                    self.send_header("Content-Type", "application/json; charset=UTF-8")
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _body(self) -> bytes:
                return self.rfile.read(int(self.headers.get("Content-Length") or 0))

            def do_GET(self) -> None:
                fake.handle(self, "GET")

            def do_POST(self) -> None:
                fake.handle(self, "POST")

            def do_PUT(self) -> None:
                fake.handle(self, "PUT")

            def do_DELETE(self) -> None:
                fake.handle(self, "DELETE")

            def do_PATCH(self) -> None:
                fake.handle(self, "PATCH")

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def stop(self) -> None:
        if self.server:
            self.server.shutdown()

    def urls(self, base: str) -> dict[str, str]:
        return {
            "google_auth_url": f"{base}/o/oauth2/v2/auth",
            "google_token_url": f"{base}/token",
            "google_revoke_url": f"{base}/revoke",
            "gmail_api_url": f"{base}/gmail/v1",
            "google_calendar_api_url": f"{base}/calendar/v3",
        }

    def expire_access_tokens(self) -> None:
        with self.lock:
            for t in self.access:
                self.access[t] = datetime.now(UTC) - timedelta(seconds=1)

    # ---------------------------------------------------------------------------------- routing
    def handle(self, h: Any, method: str) -> None:
        url = urlparse(h.path)
        q = {k: v for k, v in parse_qs(url.query).items()}
        self.requests.append(f"{method} {url.path}")
        if url.path == "/o/oauth2/v2/auth" and method == "GET":
            return self._authorize(h, q)
        if url.path == "/token" and method == "POST":
            return self._token(h, {k: v[0] for k, v in parse_qs(h._body().decode()).items()})
        if url.path == "/revoke" and method == "POST":
            token = parse_qs(h._body().decode()).get("token", [""])[0]
            with self.lock:
                self.revoked.append(token)
                self.refresh_tokens.discard(token)
                self.access.pop(token, None)
            return h._send(200, {})
        if url.path.startswith("/gmail/v1/users/me/"):
            auth = h.headers.get("Authorization", "")
            token = auth.removeprefix("Bearer ")
            expiry = self.access.get(token)
            if expiry is None or expiry < datetime.now(UTC):
                return h._send(401, {"error": {"code": 401, "message": "Invalid Credentials"}})
            return self._gmail(h, method, url.path.removeprefix("/gmail/v1/users/me/"), q)
        if url.path.startswith("/calendar/v3/calendars/primary"):
            token = h.headers.get("Authorization", "").removeprefix("Bearer ")
            expiry = self.access.get(token)
            if expiry is None or expiry < datetime.now(UTC):
                return h._send(401, {"error": {"code": 401, "message": "Invalid Credentials"}})
            if CALENDAR_SCOPE not in self.access_scope.get(token, "").split():
                return h._send(403, {"error": {"code": 403, "message": "Insufficient Permission"}})
            return self._calendar(h, method, url.path.removeprefix("/calendar/v3/calendars/primary"), q)
        return h._send(404, {"error": "not found"})

    def _authorize(self, h: Any, q: dict[str, list[str]]) -> None:
        redirect, state = q["redirect_uri"][0], q["state"][0]
        assert q["client_id"][0] == CLIENT_ID and q["code_challenge_method"][0] == "S256"
        assert q["access_type"][0] == "offline"
        if self.deny:
            return h._send(
                302, None, {"Location": f"{redirect}?{urlencode({'state': state, 'error': 'access_denied'})}"}
            )
        code = secrets.token_urlsafe(12)
        self.codes[code] = {"challenge": q["code_challenge"][0], "redirect": redirect, "scope": q["scope"][0]}
        h._send(302, None, {"Location": f"{redirect}?{urlencode({'state': state, 'code': code})}"})

    def _new_access(self, scope: str = SCOPE) -> str:
        token = "ya29." + secrets.token_urlsafe(16)
        self.access[token] = datetime.now(UTC) + timedelta(hours=1)
        self.access_scope[token] = scope
        return token

    def _token(self, h: Any, form: dict[str, str]) -> None:
        if form.get("client_id") != CLIENT_ID or form.get("client_secret") != CLIENT_SECRET:
            return h._send(401, {"error": "invalid_client"})
        with self.lock:
            if form.get("grant_type") == "authorization_code":
                info = self.codes.pop(form.get("code", ""), None)
                verifier = form.get("code_verifier", "")
                digest = (
                    base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
                )
                if (
                    info is None
                    or digest != info["challenge"]
                    or form.get("redirect_uri") != info["redirect"]
                ):
                    return h._send(400, {"error": "invalid_grant"})
                scope = self.grant_scope if self.grant_scope is not None else info["scope"]
                body: dict[str, Any] = {
                    "access_token": self._new_access(scope),
                    "expires_in": 3599,
                    "scope": scope,
                    "token_type": "Bearer",
                }
                if self.give_refresh:
                    refresh = "1//" + secrets.token_urlsafe(24)
                    self.refresh_tokens.add(refresh)
                    self.refresh_scope[refresh] = scope
                    body["refresh_token"] = refresh
                return h._send(200, body)
            if form.get("grant_type") == "refresh_token":
                if form.get("refresh_token") not in self.refresh_tokens:
                    return h._send(
                        400,
                        {"error": "invalid_grant", "error_description": "Token has been expired or revoked."},
                    )
                scope = self.refresh_scope.get(form["refresh_token"], SCOPE)
                return h._send(
                    200,
                    {
                        "access_token": self._new_access(scope),
                        "expires_in": 3599,
                        "scope": scope,
                        "token_type": "Bearer",
                    },
                )
        h._send(400, {"error": "unsupported_grant_type"})

    # ------------------------------------------------------------------------------------ gmail
    def _matches(self, m: dict[str, Any], query: str) -> bool:
        heads = {x["name"].lower(): x["value"] for x in m["payload"]["headers"]}
        text = " ".join(
            [heads.get("subject", ""), heads.get("from", ""), m["snippet"]]
            + [_unb64(p["body"]["data"]).decode() for p in m["payload"].get("parts", [])]
        ).lower()
        for term in query.lower().split():
            if term.startswith("newer_than:"):
                days = int(term.split(":")[1].rstrip("d"))
                if int(m["internalDate"]) / 1000 < (self.now - timedelta(days=days)).timestamp():
                    return False
            elif term.startswith("-in:"):
                continue
            elif term.startswith("from:"):
                if term[5:] not in heads.get("from", "").lower():
                    return False
            elif term not in text:
                return False
        return True

    def _view(self, m: dict[str, Any], fmt: str, wanted: list[str]) -> dict[str, Any]:
        if fmt == "metadata":
            heads = [x for x in m["payload"]["headers"] if not wanted or x["name"] in wanted]
            return {
                **{k: v for k, v in m.items() if k != "payload"},
                "payload": {"mimeType": m["payload"]["mimeType"], "headers": heads},
            }
        return m

    def _gmail(self, h: Any, method: str, path: str, q: dict[str, list[str]]) -> None:
        parts = path.split("/")
        if path == "profile":
            return h._send(
                200,
                {
                    "emailAddress": OWNER,
                    "messagesTotal": len(self.messages),
                    "threadsTotal": 6,
                    "historyId": "100",
                },
            )
        if parts[0] == "messages" and len(parts) == 1 and method == "GET":
            found = sorted(
                (m for m in self.messages.values() if self._matches(m, q.get("q", [""])[0])),
                key=lambda m: -int(m["internalDate"]),
            )
            start = int(q.get("pageToken", ["0"])[0])
            size = int(q.get("maxResults", ["100"])[0])
            page = found[start : start + size]
            body: dict[str, Any] = {
                "messages": [{"id": m["id"], "threadId": m["threadId"]} for m in page],
                "resultSizeEstimate": len(found),
            }
            if start + size < len(found):
                body["nextPageToken"] = str(start + size)
            if not page:
                body.pop("messages")
            return h._send(200, body)
        if parts[0] == "messages" and len(parts) == 2 and method == "GET":
            m = self.messages.get(parts[1])
            if m is None:
                return h._send(404, {"error": {"code": 404}})
            return h._send(200, self._view(m, q.get("format", ["full"])[0], q.get("metadataHeaders", [])))
        if parts[0] == "threads" and len(parts) == 2 and method == "GET":
            msgs = sorted(
                (m for m in self.messages.values() if m["threadId"] == parts[1]),
                key=lambda m: int(m["internalDate"]),
            )
            if not msgs:
                return h._send(404, {"error": {"code": 404}})
            return h._send(200, {"id": parts[1], "messages": msgs})
        if parts[0] == "drafts":
            body_in = json.loads(h._body() or b"{}")
            if method == "POST" and len(parts) == 1:
                did = "r" + secrets.token_hex(4)
                self.drafts[did] = body_in["message"]
                return h._send(
                    200,
                    {"id": did, "message": {"id": "d" + did, "threadId": body_in["message"].get("threadId")}},
                )
            if method == "PUT" and len(parts) == 2 and parts[1] in self.drafts:
                self.drafts[parts[1]] = body_in["message"]
                return h._send(200, {"id": parts[1], "message": {"id": "d" + parts[1]}})
            if method == "DELETE" and len(parts) == 2:
                return h._send(204 if self.drafts.pop(parts[1], None) else 404, None)
            if method == "POST" and parts[1:] == ["send"]:
                draft = self.drafts.pop(body_in.get("id", ""), None)
                if draft is None:
                    return h._send(404, {"error": {"code": 404}})
                mid = "s" + secrets.token_hex(4)
                self.sent.append({"id": mid, **draft, "parsed": self.parse(draft["raw"])})
                return h._send(200, {"id": mid, "threadId": draft.get("threadId"), "labelIds": ["SENT"]})
        h._send(404, {"error": {"code": 404}})

    # --------------------------------------------------------------------------------- calendar
    @staticmethod
    def _instant(v: dict[str, Any]) -> datetime:
        if v.get("dateTime"):
            return datetime.fromisoformat(str(v["dateTime"]).replace("Z", "+00:00"))
        return datetime.fromisoformat(str(v["date"])).replace(tzinfo=UTC)

    def _calendar(self, h: Any, method: str, path: str, q: dict[str, list[str]]) -> None:
        if path == "" and method == "GET":
            return h._send(200, {"id": OWNER, "summary": OWNER, "timeZone": "Asia/Kolkata"})
        send = q.get("sendUpdates", [""])[0]
        if path == "/events" and method == "GET":
            lo = datetime.fromisoformat(q["timeMin"][0].replace("Z", "+00:00"))
            hi = datetime.fromisoformat(q["timeMax"][0].replace("Z", "+00:00"))
            term = q.get("q", [""])[0].lower()
            items = [
                e for e in self.events.values()
                if self._instant(e["end"]) > lo and self._instant(e["start"]) < hi
                and (not term or term in e.get("summary", "").lower())
            ]  # fmt: skip
            items.sort(key=lambda e: self._instant(e["start"]))
            return h._send(200, {"kind": "calendar#events", "timeZone": "Asia/Kolkata", "items": items})
        if path == "/events" and method == "POST":
            body = json.loads(h._body() or b"{}")
            if "summary" not in body or "start" not in body or "end" not in body:
                return h._send(400, {"error": {"code": 400, "message": "Missing fields"}})
            eid = "jv" + secrets.token_hex(5)
            event = {"id": eid, "status": "confirmed", "htmlLink": f"https://calendar.example/{eid}", **body}
            self.events[eid] = event
            self.event_calls.append({"method": "POST", "id": eid, "sendUpdates": send, "body": body})
            return h._send(200, event)
        if path.startswith("/events/"):
            eid = path.removeprefix("/events/")
            event = self.events.get(eid)
            if event is None:
                return h._send(404, {"error": {"code": 404, "message": "Not Found"}})
            if method == "GET":
                return h._send(200, event)
            if method == "PATCH":
                body = json.loads(h._body() or b"{}")
                event.update(body)
                self.event_calls.append({"method": "PATCH", "id": eid, "sendUpdates": send, "body": body})
                return h._send(200, event)
            if method == "DELETE":
                self.events.pop(eid)
                self.event_calls.append({"method": "DELETE", "id": eid, "sendUpdates": send})
                return h._send(204, None)
        h._send(404, {"error": {"code": 404}})

    @staticmethod
    def parse(raw: str) -> dict[str, str]:
        msg = message_from_bytes(_unb64(raw), policy=default_policy)
        body = msg.get_body(preferencelist=("plain",))
        return {
            "from": str(msg["From"]),
            "to": str(msg["To"]),
            "subject": str(msg["Subject"]),
            "in_reply_to": str(msg["In-Reply-To"] or ""),
            "references": str(msg["References"] or ""),
            "body": body.get_content() if body is not None else "",
        }


if __name__ == "__main__":  # E2E: python tests/fake_gmail.py 11510
    import sys

    fake = FakeGoogle()
    base = fake.start(int(sys.argv[1]) if len(sys.argv) > 1 else 11510)
    print(f"Fake Google (TEST ONLY) on {base}", flush=True)
    threading.Event().wait()

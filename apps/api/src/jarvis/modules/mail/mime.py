"""Reading Gmail API message payloads and building reply messages (RFC 5322) for drafts."""

from __future__ import annotations

import base64
import html
import re
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import getaddresses, parseaddr
from typing import Any

MAX_TEXT = 20_000


def b64url_decode(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def headers_of(payload: dict[str, Any]) -> dict[str, str]:
    """Header name (lower case) → value; the first occurrence wins."""
    out: dict[str, str] = {}
    for h in payload.get("headers") or []:
        name = str(h.get("name", "")).lower()
        if name and name not in out:
            out[name] = str(h.get("value", ""))
    return out


def _strip_html(markup: str) -> str:
    markup = re.sub(r"(?is)<(script|style|head)\b.*?</\1>", " ", markup)
    markup = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>|</tr>", "\n", markup)
    text = html.unescape(re.sub(r"<[^>]+>", " ", markup))
    return re.sub(r"[ \t\r\f\v]+", " ", re.sub(r"\n\s*\n+", "\n\n", text)).strip()


def _walk(part: dict[str, Any], plain: list[str], rich: list[str]) -> None:
    mime = str(part.get("mimeType", "")).lower()
    if part.get("filename"):
        return  # attachments are never read
    data = (part.get("body") or {}).get("data")
    if data and mime == "text/plain":
        plain.append(b64url_decode(data).decode("utf-8", errors="replace"))
    elif data and mime == "text/html":
        rich.append(b64url_decode(data).decode("utf-8", errors="replace"))
    for child in part.get("parts") or []:
        _walk(child, plain, rich)


def text_of(payload: dict[str, Any]) -> str:
    """The readable text of a message: text/plain if present, else HTML stripped of markup."""
    plain: list[str] = []
    rich: list[str] = []
    _walk(payload, plain, rich)
    text = "\n".join(plain) if plain else _strip_html("\n".join(rich))
    return text.replace("\r\n", "\n")[:MAX_TEXT]


def addresses(value: str) -> list[str]:
    return [addr.lower() for _, addr in getaddresses([value or ""]) if addr]


def sender(value: str) -> tuple[str, str]:
    name, addr = parseaddr(value or "")
    return name.strip().strip('"'), addr.lower()


def sent_at(message: dict[str, Any]) -> datetime:
    """Gmail's internalDate (ms since the epoch), which Gmail uses for ordering."""
    try:
        return datetime.fromtimestamp(int(message.get("internalDate", "0")) / 1000, tz=UTC)
    except (TypeError, ValueError):
        return datetime.now(UTC)


def strip_quoted(text: str) -> str:
    """Drop the quoted history under a reply ("On … wrote:" and "> " lines), for shorter thread views."""
    lines: list[str] = []
    for line in text.splitlines():
        if re.match(r"^\s*On .{5,200} wrote:\s*$", line) or line.strip().startswith("-----Original Message"):
            break
        if line.lstrip().startswith(">"):
            continue
        lines.append(line)
    return "\n".join(lines).strip()


def reply_subject(subject: str) -> str:
    subject = (subject or "").strip()
    return subject if re.match(r"(?i)^re:", subject) else f"Re: {subject}".strip()


def build_message(
    *,
    sender_addr: str,
    to: list[str],
    subject: str,
    body: str,
    cc: list[str] | None = None,
    in_reply_to: str | None = None,
    references: str | None = None,
) -> str:
    """An RFC 5322 message, base64url-encoded as the Gmail API's `raw` field expects."""
    msg = EmailMessage()
    msg["From"] = sender_addr
    msg["To"] = ", ".join(to)
    if cc:
        msg["Cc"] = ", ".join(cc)
    msg["Subject"] = subject
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = f"{references} {in_reply_to}".strip() if references else in_reply_to
    msg.set_content(body)
    return b64url_encode(msg.as_bytes())


def snippet_of(msg: dict[str, Any], limit: int = 300) -> str:
    """Gmail's snippet is plain text with HTML entities (&#39;, &amp;): decode them for display."""
    return html.unescape(str(msg.get("snippet", "")))[:limit]

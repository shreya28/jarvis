"""Public job boards that companies publish themselves (ADR 0016): Greenhouse, Lever and Ashby. Their
listing endpoints are public and need no key; we only read. Applying through them needs the company's own
key, so JARVIS never submits applications.

Also Wikipedia's page summary for company research. Every fetch goes to a fixed base URL plus a checked
board name, so nothing the owner or a page types can point JARVIS at another host.
"""

from __future__ import annotations

import asyncio
import html
import re
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote, urlparse

import httpx

from jarvis.core.config import Settings, __version__
from jarvis.modules.career import analyze

TIMEOUT = httpx.Timeout(20.0, connect=10.0)
MAX_BYTES = 15 * 1024 * 1024
MAX_JOBS = 500
PROVIDERS = ("greenhouse", "lever", "ashby")
BOARD = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")
_SHARED: dict[int, httpx.AsyncClient] = {}

# Careers-page hosts → provider. The first path segment is the board name.
_HOSTS = {
    "boards.greenhouse.io": "greenhouse",
    "job-boards.greenhouse.io": "greenhouse",
    "boards.eu.greenhouse.io": "greenhouse",
    "job-boards.eu.greenhouse.io": "greenhouse",
    "jobs.lever.co": "lever",
    "jobs.ashbyhq.com": "ashby",
}


class BoardError(Exception):
    """A board could not be read; the message is safe to show."""


def http() -> httpx.AsyncClient:
    loop = id(asyncio.get_running_loop())
    client = _SHARED.get(loop)
    if client is None or client.is_closed:
        client = _SHARED[loop] = httpx.AsyncClient(
            timeout=TIMEOUT, headers={"User-Agent": "JARVIS-career/0.15 (personal job search)"}
        )
    return client


async def close_pool() -> None:
    client = _SHARED.pop(id(asyncio.get_running_loop()), None)
    if client is not None:
        await client.aclose()


def parse_board(text: str, provider: str | None = None) -> tuple[str, str]:
    """A careers URL (https://jobs.lever.co/acme) or a provider and board name → (provider, board)."""
    text = (text or "").strip()
    if "://" in text or "/" in text:
        url = urlparse(text if "://" in text else f"https://{text}")
        host = (url.hostname or "").lower()
        found = _HOSTS.get(host)
        if found is None:
            raise BoardError(
                "Use a Greenhouse, Lever or Ashby careers link (boards.greenhouse.io/…, jobs.lever.co/…, "
                "jobs.ashbyhq.com/…), or choose the provider and type the board name."
            )
        parts = [p for p in url.path.split("/") if p]
        if host.startswith("boards") and parts[:1] == ["embed"]:
            q = dict(p.split("=", 1) for p in (url.query or "").split("&") if "=" in p)
            parts = [q.get("for", "")]
        board = parts[0] if parts else ""
        provider = found
    else:
        board = text
    if provider not in PROVIDERS:
        raise BoardError("Choose Greenhouse, Lever or Ashby.")
    if not BOARD.match(board):
        raise BoardError("That board name does not look right (letters, digits, dots, dashes and _ only).")
    return provider, board


def _plain(raw: str | None) -> str:
    """HTML → readable text (Greenhouse escapes its HTML once more)."""
    text = html.unescape(raw or "")
    if "&lt;" in text or "&gt;" in text:
        text = html.unescape(text)
    text = re.sub(r"(?i)<\s*(br|/p|/li|/h\d|/div)\s*/?>", "\n", text)
    text = re.sub(r"(?i)<\s*li[^>]*>", "• ", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"[ \t\u00a0]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()[:40_000]


def _when(value: Any) -> datetime | None:
    if isinstance(value, (int, float)) and value > 10_000_000_000:  # Lever: epoch milliseconds
        return datetime.fromtimestamp(value / 1000, tz=UTC)
    if isinstance(value, str) and value:
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
        except ValueError:
            return None
    return None


def _https(link: Any) -> str | None:
    if isinstance(link, str) and link.startswith("https://") and len(link) <= 500:
        return link
    return None


def _stipend_from_range(
    low: Any, high: Any, currency: Any, interval: Any, text: str | None
) -> dict[str, Any] | None:
    if not isinstance(low, (int, float)) or low <= 0:
        return None
    iv = str(interval or "").lower()
    period = (
        "month"
        if "month" in iv
        else "year"
        if "year" in iv or "annual" in iv
        else "week"
        if "week" in iv
        else "hour"
        if "hour" in iv
        else None
    )
    return {
        "min": round(low),
        "max": round(high) if isinstance(high, (int, float)) and high > 0 else None,
        "currency": str(currency or "").upper()[:3] or None,
        "period": period,
        "text": (text or "")[:80] or None,
        "from": "board",
    }


def finish(raw: dict[str, Any], description: str, metadata_text: str = "") -> dict[str, Any]:
    """Fill the fields a board does not have structured, from the description. Missing stays None."""
    text = f"{raw['title']}\n{metadata_text}\n{description}"
    stipend = raw.get("stipend") or analyze.stipend_from_text(description)
    if stipend is None and analyze.UNPAID.search(description):
        stipend = {"unpaid": True, "text": "unpaid", "from": "description"}
    return {
        **raw,
        "description": description,
        "work_mode": raw.get("work_mode")
        or analyze.work_mode(raw.get("location"), metadata_text, description[:3000]),
        "duration": analyze.duration(description) if analyze.INTERN.search(text) else raw.get("duration"),
        "stipend": stipend,
        "eligibility": analyze.eligibility(description),
        "skills": analyze.skills_in(description),
        "deadline": raw.get("deadline") or analyze.deadline(description),
        "is_internship": bool(analyze.INTERN.search(f"{raw['title']} {raw.get('employment_type') or ''}")),
    }


def _greenhouse(job: dict[str, Any], board: str) -> dict[str, Any]:
    meta = " ".join(
        f"{m.get('name')}: {m.get('value')}"
        for m in job.get("metadata") or []
        if isinstance(m, dict) and m.get("value")
    )
    deadline = _when(job.get("application_deadline"))
    raw = {
        "external_id": str(job.get("id")),
        "company": str(job.get("company_name") or board)[:120],
        "title": str(job.get("title") or "")[:200],
        "location": str((job.get("location") or {}).get("name") or "")[:200] or None,
        "employment_type": None,
        "link": _https(job.get("absolute_url")),
        "posted_at": _when(job.get("first_published")) or _when(job.get("updated_at")),
        "deadline": deadline.date() if deadline else None,
        "stipend": None,
    }
    return finish(raw, _plain(job.get("content")), meta)


def _lever(job: dict[str, Any], board: str) -> dict[str, Any]:
    cats = job.get("categories") or {}
    sr = job.get("salaryRange") or {}
    lists = "\n".join(
        f"{li.get('text', '')}\n{_plain(li.get('content'))}"
        for li in job.get("lists") or []
        if isinstance(li, dict)
    )
    description = "\n\n".join(
        x
        for x in (
            job.get("descriptionPlain") or _plain(job.get("description")),
            lists,
            job.get("additionalPlain"),
        )
        if x
    )
    mode = str(job.get("workplaceType") or "").lower()
    raw = {
        "external_id": str(job.get("id")),
        "company": board,
        "title": str(job.get("text") or "")[:200],
        "location": str(cats.get("location") or "")[:200] or None,
        "employment_type": str(cats.get("commitment") or "")[:60] or None,
        "work_mode": {"remote": "remote", "hybrid": "hybrid", "on-site": "onsite", "onsite": "onsite"}.get(
            mode
        ),
        "link": _https(job.get("hostedUrl")),
        "posted_at": _when(job.get("createdAt")),
        "deadline": None,
        "stipend": _stipend_from_range(
            sr.get("min"), sr.get("max"), sr.get("currency"), sr.get("interval"), None
        ),
    }
    return finish(raw, description[:40_000], str(cats.get("team") or ""))


def _ashby(job: dict[str, Any], board: str) -> dict[str, Any]:
    comp = job.get("compensation") or {}
    stipend = None
    for c in comp.get("summaryComponents") or []:
        if isinstance(c, dict) and str(c.get("compensationType", "")).lower() in ("salary", "hourly"):
            stipend = _stipend_from_range(
                c.get("minValue"),
                c.get("maxValue"),
                c.get("currencyCode"),
                c.get("interval"),
                comp.get("compensationTierSummary"),
            )
            break
    mode = str(job.get("workplaceType") or "").lower()
    raw = {
        "external_id": str(job.get("id")),
        "company": board,
        "title": str(job.get("title") or "")[:200],
        "location": str(job.get("location") or "")[:200] or None,
        "employment_type": str(job.get("employmentType") or "")[:60] or None,
        "work_mode": {"remote": "remote", "hybrid": "hybrid", "onsite": "onsite"}.get(mode)
        or ("remote" if job.get("isRemote") else None),
        "link": _https(job.get("jobUrl")),
        "posted_at": _when(job.get("publishedAt")),
        "deadline": None,
        "stipend": stipend,
    }
    return finish(raw, job.get("descriptionPlain") or _plain(job.get("descriptionHtml")))


def api_url(settings: Settings, provider: str, board: str) -> str:
    b = quote(board, safe="")
    if provider == "greenhouse":
        return f"{settings.greenhouse_api_url}/boards/{b}/jobs?content=true"
    if provider == "lever":
        return f"{settings.lever_api_url}/postings/{b}?mode=json"
    return f"{settings.ashby_api_url}/job-board/{b}?includeCompensation=true"


async def _get_json(url: str, headers: dict[str, str] | None = None) -> Any:
    try:
        async with http().stream("GET", url, headers=headers) as resp:
            if resp.status_code == 404:
                raise BoardError("No public job board was found with that name.")
            if resp.status_code >= 400:
                raise BoardError(
                    f"The job board answered with an error ({resp.status_code}). Try again later."
                )
            body = bytearray()
            async for chunk in resp.aiter_bytes():
                body.extend(chunk)
                if len(body) > MAX_BYTES:
                    raise BoardError("The job board's answer was too large to read.")
    except httpx.HTTPError as exc:
        raise BoardError("The job board could not be reached. Check your connection and try again.") from exc
    try:
        import json

        return json.loads(bytes(body))
    except ValueError as exc:
        raise BoardError("The job board's answer could not be read.") from exc


async def fetch(settings: Settings, provider: str, board: str) -> dict[str, Any]:
    """Read every open role on a board. Returns the normalised roles and where they came from."""
    provider, board = parse_board(board, provider)
    url = api_url(settings, provider, board)
    data = await _get_json(url)
    jobs: list[Any]
    if provider == "lever":
        jobs = data if isinstance(data, list) else []
        norm = _lever
    elif provider == "greenhouse":
        jobs = (data.get("jobs") or []) if isinstance(data, dict) else []
        norm = _greenhouse
    else:
        jobs = [
            j
            for j in ((data or {}).get("jobs") if isinstance(data, dict) else []) or []
            if j.get("isListed", True)
        ]
        norm = _ashby
    out = []
    for job in (jobs or [])[:MAX_JOBS]:
        if not isinstance(job, dict) or not job.get("id"):
            continue
        row = norm(job, board)
        if row["title"]:
            out.append(row)
    return {
        "provider": provider,
        "board": board,
        "api_url": url,
        "jobs": out,
        "fetched_at": datetime.now(UTC),
    }


async def company_summary(settings: Settings, name: str) -> dict[str, Any] | None:
    """Wikipedia's own summary of the company's article, or None when there is no such article."""
    title = re.sub(r"\s+", "_", name.strip())[:120]
    if not title or not settings.contact:
        return None
    agent = f"JARVIS/{__version__} ({settings.contact.strip()}) httpx/{httpx.__version__}"
    url = f"{settings.wikipedia_api_url}/page/summary/{quote(title, safe='')}"
    try:
        data = await _get_json(url, {"User-Agent": agent})
    except BoardError:
        return None
    if not isinstance(data, dict) or data.get("type") not in ("standard", None) or not data.get("extract"):
        return None
    page = ((data.get("content_urls") or {}).get("desktop") or {}).get("page")
    return {
        "name": str(data.get("title") or name)[:160],
        "description": str(data.get("description") or "")[:200] or None,
        "summary": str(data["extract"])[:1500],
        "url": page if isinstance(page, str) and page.startswith("https://") else None,
        "source": "Wikipedia",
    }

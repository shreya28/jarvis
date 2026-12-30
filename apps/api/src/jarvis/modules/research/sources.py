"""Where research comes from (ADR 0017): documented public APIs, and pages fetched only when they allow it.

Papers: OpenAlex (works search, abstracts, citation counts, open-access links), Crossref (DOIs) and arXiv
(preprints; arXiv asks for at most one request every three seconds, which JARVIS keeps). Web: Brave Search
when
the owner adds their own key; otherwise Wikipedia's search, which needs none. Pages: fetched one at a time
with
robots.txt respected, private and local addresses refused at every redirect, a size cap and no scripts run.

Every result says which service returned it and when. Nothing is invented: a field a service did not return is
None.
"""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import re
import socket
import time
import urllib.robotparser
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote, urljoin, urlparse
from xml.etree import ElementTree

import httpx

from jarvis.core.config import Environment, Settings, __version__
from jarvis.modules.research import docs

TIMEOUT = httpx.Timeout(20.0, connect=10.0)
MAX_JSON = 8 * 1024 * 1024
MAX_PAGE = 6 * 1024 * 1024
ARXIV_GAP = 3.1
_SHARED: dict[int, httpx.AsyncClient] = {}
_ROBOTS: dict[str, tuple[float, urllib.robotparser.RobotFileParser | None]] = {}
_ARXIV_LOCK: dict[int, asyncio.Lock] = {}
_ARXIV_LAST = [0.0]


class SourceError(Exception):
    """A service failed or refused; the message is for the owner."""


def http() -> httpx.AsyncClient:
    loop = id(asyncio.get_running_loop())
    client = _SHARED.get(loop)
    if client is None or client.is_closed:
        client = _SHARED[loop] = httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False)
    return client


async def close_pool() -> None:
    client = _SHARED.pop(id(asyncio.get_running_loop()), None)
    if client is not None:
        await client.aclose()


def user_agent(settings: Settings) -> str:
    contact = (settings.contact or "").strip()
    return f"JARVIS-research/{__version__} ({contact})" if contact else f"JARVIS-research/{__version__}"


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Reply:
    """A capped, fully read answer."""

    def __init__(self, status_code: int, content: bytes, headers: httpx.Headers) -> None:
        self.status_code, self.content, self.headers = status_code, content, headers

    def json(self) -> Any:
        import json

        try:
            return json.loads(self.content)
        except ValueError as exc:
            raise SourceError("The service sent a reply JARVIS could not read.") from exc


async def _get(
    url: str,
    *,
    settings: Settings,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    limit: int = MAX_JSON,
    service: str,
) -> Reply:
    try:
        async with http().stream(
            "GET", url, params=params, headers={"User-Agent": user_agent(settings), **(headers or {})}
        ) as r:
            body = b""
            async for chunk in r.aiter_bytes():
                body += chunk
                if len(body) > limit:
                    raise SourceError(f"{service} sent more data than JARVIS accepts.")
            status, head = r.status_code, r.headers
    except httpx.HTTPError as exc:
        raise SourceError(f"{service} could not be reached ({type(exc).__name__}).") from exc
    if status == 429:
        raise SourceError(f"{service} asks JARVIS to slow down; try again in a minute.")
    if status in (401, 403):
        raise SourceError(f"{service} refused the request ({status}).")
    if status >= 400:
        raise SourceError(f"{service} answered with an error ({status}).")
    return Reply(status, body, head)


def _clean(text: Any, n: int = 4000) -> str:
    if not text:
        return ""
    s = str(text)
    if "<" in s:
        s = docs.html_text(s)[0]
    return " ".join(s.split())[:n]


def _year(v: Any) -> int | None:
    try:
        y = int(str(v)[:4])
        return y if 1500 < y < 2200 else None
    except (TypeError, ValueError):
        return None


def result(**kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "kind": "paper",
        "provider": "",
        "external_id": "",
        "title": "",
        "authors": [],
        "year": None,
        "venue": None,
        "doi": None,
        "url": None,
        "pdf_url": None,
        "landing_url": None,
        "abstract": "",
        "cited_by": None,
        "open_access": None,
        "api_url": "",
        "retrieved_at": _now(),
    }
    base.update(kw)
    base["title"] = _clean(base["title"], 500) or "(untitled)"
    base["authors"] = [a for a in (_clean(x, 120) for x in base["authors"]) if a][:30]
    if base["doi"]:
        base["doi"] = str(base["doi"]).lower().removeprefix("https://doi.org/")
    return base


# ============================================================================================ papers


def _inverted(index: dict[str, list[int]] | None) -> str:
    if not index:
        return ""
    words: dict[int, str] = {}
    for word, positions in index.items():
        for p in positions[:5000]:
            words[p] = word
    return " ".join(words[k] for k in sorted(words))[:6000]


async def openalex(settings: Settings, query: str, limit: int = 10) -> list[dict[str, Any]]:
    params: dict[str, Any] = {"search": query, "per-page": max(1, min(limit, 25))}
    key = settings.openalex_api_key.get_secret_value().strip()
    if key:
        params["api_key"] = key
    elif settings.contact:
        params["mailto"] = settings.contact
    url = f"{settings.openalex_api_url}/works"
    body = (await _get(url, settings=settings, params=params, service="OpenAlex")).json()
    out = []
    for w in body.get("results") or []:
        loc = w.get("primary_location") or {}
        oa = w.get("open_access") or {}
        out.append(
            result(
                provider="openalex",
                external_id=str(w.get("id") or "").rsplit("/", 1)[-1],
                title=w.get("display_name") or w.get("title"),
                authors=[(a.get("author") or {}).get("display_name") for a in (w.get("authorships") or [])],
                year=_year(w.get("publication_year")),
                venue=((loc.get("source") or {}).get("display_name")),
                doi=w.get("doi"),
                url=w.get("doi") or loc.get("landing_page_url") or w.get("id"),
                pdf_url=oa.get("oa_url") or loc.get("pdf_url"),
                landing_url=loc.get("landing_page_url"),
                abstract=_inverted(w.get("abstract_inverted_index")),
                cited_by=w.get("cited_by_count"),
                open_access=oa.get("is_oa"),
                api_url=url,
            )
        )
    return out


def _crossref_item(it: dict[str, Any], api_url: str) -> dict[str, Any]:
    issued = ((it.get("issued") or it.get("published") or {}).get("date-parts") or [[None]])[0]
    authors = [
        " ".join(x for x in (a.get("given"), a.get("family")) if x) or a.get("name")
        for a in it.get("author") or []
    ]
    return result(
        provider="crossref",
        external_id=str(it.get("DOI") or ""),
        title=(it.get("title") or [""])[0],
        authors=authors,
        year=_year(issued[0] if issued else None),
        venue=(it.get("container-title") or [None])[0],
        doi=it.get("DOI"),
        url=f"https://doi.org/{it['DOI']}" if it.get("DOI") else it.get("URL"),
        abstract=_clean(it.get("abstract"), 6000),
        cited_by=it.get("is-referenced-by-count"),
        api_url=api_url,
    )


async def crossref(settings: Settings, query: str, limit: int = 10) -> list[dict[str, Any]]:
    params: dict[str, Any] = {"query": query, "rows": max(1, min(limit, 25))}
    if settings.contact:
        params["mailto"] = settings.contact
    url = f"{settings.crossref_api_url}/works"
    body = (await _get(url, settings=settings, params=params, service="Crossref")).json()
    return [_crossref_item(it, url) for it in (body.get("message") or {}).get("items") or []]


DOI = re.compile(r"\b(10\.\d{4,9}/[^\s\"<>]+)", re.I)


async def by_doi(settings: Settings, doi: str) -> dict[str, Any]:
    m = DOI.search(doi)
    if not m:
        raise SourceError("That does not look like a DOI (they start with 10.).")
    clean = m.group(1).rstrip(".,;")
    url = f"{settings.crossref_api_url}/works/{quote(clean, safe='/')}"
    try:
        body = (await _get(url, settings=settings, service="Crossref")).json()
    except SourceError as exc:
        if "(404)" in str(exc):
            raise SourceError("Crossref has no record of that DOI.") from exc
        raise
    return _crossref_item(body.get("message") or {}, url)


_ATOM = "{http://www.w3.org/2005/Atom}"
_ARXIV = "{http://arxiv.org/schemas/atom}"


async def arxiv(settings: Settings, query: str, limit: int = 10) -> list[dict[str, Any]]:
    """arXiv's API terms ask for one request every three seconds; requests wait their turn."""
    loop = id(asyncio.get_running_loop())
    lock = _ARXIV_LOCK.setdefault(loop, asyncio.Lock())
    async with lock:
        wait = _ARXIV_LAST[0] + ARXIV_GAP - time.monotonic()
        if wait > 0 and settings.env is not Environment.TEST:
            await asyncio.sleep(wait)
        url = f"{settings.arxiv_api_url}/query"
        try:
            r = await _get(
                url,
                settings=settings,
                params={"search_query": f"all:{query}", "start": 0, "max_results": max(1, min(limit, 25))},
                service="arXiv",
            )
        finally:
            _ARXIV_LAST[0] = time.monotonic()
    try:
        # Python's expat (2.4+) refuses entity-expansion bombs and never loads external entities.
        root = ElementTree.fromstring(r.content)  # noqa: S314
    except ElementTree.ParseError as exc:
        raise SourceError("arXiv sent a reply JARVIS could not read.") from exc
    out = []
    for e in root.findall(f"{_ATOM}entry"):
        ident = (e.findtext(f"{_ATOM}id") or "").strip()
        pdf = next((ln.get("href") for ln in e.findall(f"{_ATOM}link") if ln.get("title") == "pdf"), None)
        out.append(
            result(
                provider="arxiv",
                external_id=ident.rsplit("/abs/", 1)[-1],
                title=e.findtext(f"{_ATOM}title"),
                authors=[a.findtext(f"{_ATOM}name") for a in e.findall(f"{_ATOM}author")],
                year=_year(e.findtext(f"{_ATOM}published")),
                venue="arXiv (preprint, not peer reviewed)",
                doi=e.findtext(f"{_ARXIV}doi"),
                url=ident or None,
                pdf_url=pdf,
                abstract=_clean(e.findtext(f"{_ATOM}summary"), 6000),
                open_access=True,
                api_url=url,
            )
        )
    return out


PAPER_PROVIDERS = {"openalex": openalex, "crossref": crossref, "arxiv": arxiv}


# ============================================================================================== web


async def brave(settings: Settings, query: str, limit: int = 10) -> list[dict[str, Any]]:
    key = settings.brave_api_key.get_secret_value().strip()
    if not key:
        raise SourceError("General web search needs your own Brave Search API key (JARVIS_BRAVE_API_KEY).")
    url = f"{settings.brave_api_url}/web/search"
    body = (
        await _get(
            url,
            settings=settings,
            params={"q": query, "count": max(1, min(limit, 20))},
            headers={"X-Subscription-Token": key, "Accept": "application/json"},
            service="Brave Search",
        )
    ).json()
    out = []
    for w in ((body.get("web") or {}).get("results") or [])[:limit]:
        out.append(
            result(
                kind="web",
                provider="brave",
                external_id=hashlib.sha256(str(w.get("url")).encode()).hexdigest()[:24],
                title=w.get("title"),
                url=w.get("url"),
                abstract=_clean(w.get("description"), 1000),
                year=_year(w.get("page_age")),
                venue=urlparse(str(w.get("url") or "")).hostname,
                api_url=url,
            )
        )
    return out


WIKIPEDIA_NEEDS_CONTACT = (
    "Wikipedia refuses automated tools that do not say who they are. Set JARVIS_CONTACT (your email or a web "
    "page) in .env to use it; it is sent only to the services that ask for it."
)


async def wikipedia(settings: Settings, query: str, limit: int = 10) -> list[dict[str, Any]]:
    # Verified live 2026-12-28: without contact details in the User-Agent Wikimedia answers 403.
    if not (settings.contact or "").strip() and not settings.research_fetch_loopback:
        raise SourceError(WIKIPEDIA_NEEDS_CONTACT)
    url = settings.wikipedia_search_url
    body = (
        await _get(
            url,
            settings=settings,
            params={
                "action": "query",
                "list": "search",
                "srsearch": query,
                "srlimit": max(1, min(limit, 20)),
                "format": "json",
            },
            service="Wikipedia",
        )
    ).json()
    out = []
    for hit in ((body.get("query") or {}).get("search") or [])[:limit]:
        title = str(hit.get("title") or "")
        page = "https://en.wikipedia.org/wiki/" + quote(title.replace(" ", "_"))
        out.append(
            result(
                kind="web",
                provider="wikipedia",
                external_id=str(hit.get("pageid") or title),
                title=title,
                url=page,
                abstract=_clean(hit.get("snippet"), 600),
                venue="Wikipedia (encyclopedia; check its cited sources)",
                year=_year(hit.get("timestamp")),
                api_url=url,
            )
        )
    return out


async def web(settings: Settings, query: str, limit: int = 10) -> tuple[list[dict[str, Any]], str | None]:
    """Brave when the owner has a key; otherwise Wikipedia, with a note saying so."""
    if settings.brave_api_key.get_secret_value().strip():
        return await brave(settings, query, limit), None
    note = (
        "General web search needs your own Brave Search API key (JARVIS_BRAVE_API_KEY); these results are "
        "from Wikipedia's search (which needs JARVIS_CONTACT)."
    )
    return await wikipedia(settings, query, limit), note


# ============================================================================================ pages


def _allowed_ip(ip: str, settings: Settings) -> bool:
    addr = ipaddress.ip_address(ip)
    if addr.is_loopback and settings.research_fetch_loopback and settings.env is Environment.TEST:
        return True
    return addr.is_global and not addr.is_multicast


async def _check_host(url: str, settings: Settings) -> None:
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise SourceError("Only http and https web pages can be fetched.")
    if u.username or u.password:
        raise SourceError("Links with a user name or password are not fetched.")
    host = u.hostname
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, u.port or 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise SourceError(f"The address {host} could not be found.") from exc
    for info in infos:
        if not _allowed_ip(str(info[4][0]), settings):
            raise SourceError(
                "That address is on a private or local network; JARVIS fetches public pages only."
            )


def _check_peer(r: httpx.Response, settings: Settings) -> None:
    """The name was checked before connecting, but it is resolved again to connect. Check the address
    actually connected to, so a name that answers differently the second time (DNS rebinding) cannot make
    JARVIS read a local or private service. Nothing of the body is read before this check."""
    stream = r.extensions.get("network_stream")
    peer = stream.get_extra_info("server_addr") if stream is not None else None
    if isinstance(peer, tuple) and peer and not _allowed_ip(str(peer[0]), settings):
        raise SourceError("That address is on a private or local network; JARVIS fetches public pages only.")


async def robots_allow(url: str, settings: Settings) -> str:
    """'allowed' or 'no robots.txt'; raises if the site asks robots not to fetch the page."""
    u = urlparse(url)
    origin = f"{u.scheme}://{u.netloc}"
    cached = _ROBOTS.get(origin)
    if cached is None or cached[0] < time.monotonic():
        parser: urllib.robotparser.RobotFileParser | None = None
        try:
            await _check_host(origin + "/robots.txt", settings)
            r = await http().get(origin + "/robots.txt", headers={"User-Agent": user_agent(settings)})
            if r.status_code == 200 and len(r.content) < 500_000:
                parser = urllib.robotparser.RobotFileParser()
                parser.parse(r.text.splitlines())
            elif r.status_code in (401, 403):
                parser = urllib.robotparser.RobotFileParser()
                parser.parse(["User-agent: *", "Disallow: /"])
        except (httpx.HTTPError, SourceError):
            parser = None
        cached = _ROBOTS[origin] = (time.monotonic() + 3600, parser)
    parser = cached[1]
    if parser is None:
        return "no robots.txt"
    if not parser.can_fetch("JARVIS-research", url):
        raise SourceError("This site's robots.txt asks automated tools not to fetch that page.")
    return "allowed"


async def fetch_page(settings: Settings, url: str) -> dict[str, Any]:
    """Read one public page or PDF. Redirects are followed by hand (at most 4), each re-checked."""
    current = url.strip()
    robots = await robots_allow(current, settings)
    for _hop in range(5):
        await _check_host(current, settings)
        try:
            async with http().stream(
                "GET",
                current,
                headers={
                    "User-Agent": user_agent(settings),
                    "Accept": "text/html,application/pdf,text/plain;q=0.9",
                },
            ) as r:
                _check_peer(r, settings)
                if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                    current = urljoin(current, r.headers["location"])
                    continue
                if r.status_code >= 400:
                    raise SourceError(f"The page answered with an error ({r.status_code}).")
                body = b""
                async for chunk in r.aiter_bytes():
                    body += chunk
                    if len(body) > MAX_PAGE:
                        raise SourceError("The page is larger than JARVIS reads (6 MB).")
                ctype = r.headers.get("content-type", "").split(";")[0].strip().lower()
                charset = r.charset_encoding or "utf-8"
        except httpx.HTTPError as exc:
            raise SourceError(f"The page could not be reached ({type(exc).__name__}).") from exc
        if ctype == "application/pdf" or body.startswith(b"%PDF"):
            try:
                ex = docs.extract("page.pdf", body)
            except docs.DocumentError as exc:
                raise SourceError(str(exc)) from exc
            return {
                "url": url,
                "final_url": current,
                "kind": "pdf",
                "title": ex.title,
                "text": ex.text,
                "pages": ex.pages,
                "bytes": len(body),
                "robots": robots,
                "fetched_at": _now(),
                "notes": ex.notes,
            }
        if ctype not in ("text/html", "application/xhtml+xml", "text/plain", ""):
            raise SourceError(f"JARVIS reads web pages and PDFs, not {ctype} files.")
        raw = body.decode(charset, errors="replace")
        text, title = docs.html_text(raw) if ctype != "text/plain" else (raw[: docs.MAX_TEXT], "")
        return {
            "url": url,
            "final_url": current,
            "kind": "web",
            "title": title,
            "text": text,
            "pages": [],
            "bytes": len(body),
            "robots": robots,
            "fetched_at": _now(),
            "notes": [],
        }
    raise SourceError("The page redirected too many times.")

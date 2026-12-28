"""Phase 16 live check: JARVIS's research sources against the real OpenAlex, Crossref, arXiv and Wikipedia
search APIs, and the careful page reader against a public page. Read-only GET requests with a generic query
("rainwater harvesting"); nothing about the owner is sent.

Marked live: needs the internet (CI skips live tests; run locally with
`pytest -m live tests/test_research_live.py`). A service that is unreachable or rate-limits that day skips.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

import pytest

from jarvis.core.config import Settings, get_settings
from jarvis.modules.research import sources

pytestmark = pytest.mark.live

QUERY = "rainwater harvesting groundwater"


async def _run(fn: Callable[[Settings, str, int], Awaitable[list[dict[str, Any]]]]) -> list[dict[str, Any]]:
    try:
        return await fn(get_settings(), QUERY, 5)
    except sources.SourceError as exc:
        pytest.skip(f"{fn.__name__} not reachable today: {exc}")
    finally:
        await sources.close_pool()


@pytest.mark.parametrize("name", ["openalex", "crossref", "arxiv"])
async def test_real_paper_search_is_attributed(name: str) -> None:
    got = await _run(getattr(sources, name))
    assert got, f"{name} returned nothing for a common query"
    for it in got:
        assert it["provider"] == name
        assert it["title"]
        assert it["retrieved_at"]
        assert it["api_url"].startswith("https://")
        assert it["url"] is None or it["url"].startswith(("https://", "http://"))


async def test_real_doi_lookup() -> None:
    try:
        # LeCun, Bengio and Hinton, "Deep learning", Nature 2015
        got = await sources.by_doi(get_settings(), "10.1038/nature14539")
    except sources.SourceError as exc:
        pytest.skip(f"Crossref not reachable today: {exc}")
    finally:
        await sources.close_pool()
    assert "deep learning" in got["title"].lower()
    assert got["year"] == 2015
    assert got["provider"] == "crossref"


async def test_real_wikipedia_search() -> None:
    if not get_settings().contact:
        pytest.skip("JARVIS_CONTACT is not set (Wikimedia asks clients to say who they are)")
    got = await _run(sources.wikipedia)
    assert got and all(it["url"].startswith("https://en.wikipedia.org/") for it in got)


async def test_real_page_read_respects_robots() -> None:
    try:
        page = await sources.fetch_page(get_settings(), "https://www.rfc-editor.org/rfc/rfc2606.html")
    except sources.SourceError as exc:
        pytest.skip(f"page not readable today: {exc}")
    finally:
        await sources.close_pool()
    assert "example.com" in page["text"].lower()
    assert page["robots"] in ("allowed", "no robots.txt")

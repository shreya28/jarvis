"""Phase 15 live check: JARVIS's job-board reader against the real public Greenhouse, Lever and Ashby APIs and
Wikipedia's summary API. Read-only GET requests to boards that companies publish.

Marked live: needs the internet (CI skips live tests; run locally with
`pytest -m live tests/test_career_live.py`). The boards are public and long-lived; if one has no open roles
that day, its test skips. The Wikipedia check runs only when JARVIS_CONTACT is set (Wikimedia's
User-Agent policy).
"""

from __future__ import annotations

import pytest

from jarvis.core.config import get_settings
from jarvis.modules.career import boards

pytestmark = pytest.mark.live

BOARDS = [("greenhouse", "airbnb"), ("lever", "leverdemo"), ("ashby", "ashby")]


@pytest.mark.parametrize(("provider", "board"), BOARDS)
async def test_real_board_reads_and_normalises(provider: str, board: str) -> None:
    try:
        got = await boards.fetch(get_settings(), provider, board)
    except boards.BoardError as exc:
        pytest.skip(f"{provider}/{board} not reachable: {exc}")
    finally:
        await boards.close_pool()
    if not got["jobs"]:
        pytest.skip(f"{provider}/{board} has no open roles today")
    for job in got["jobs"]:
        assert job["title"] and job["external_id"]
        assert job["link"] is None or job["link"].startswith("https://")
        assert job["work_mode"] in (None, "remote", "hybrid", "onsite")
        st = job["stipend"]
        assert st is None or st.get("unpaid") or st["min"] > 0
    assert got["api_url"].startswith("https://")


async def test_real_wikipedia_summary() -> None:
    if not get_settings().contact:
        pytest.skip("JARVIS_CONTACT is not set (Wikimedia asks clients to say who they are)")
    try:
        got = await boards.company_summary(get_settings(), "Airbnb")
    finally:
        await boards.close_pool()
    if got is None:
        pytest.skip("Wikipedia not reachable")
    assert got["source"] == "Wikipedia" and got["url"] == "https://en.wikipedia.org/wiki/Airbnb"
    assert "Airbnb" in got["summary"]

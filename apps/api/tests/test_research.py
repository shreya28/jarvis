"""Phase 16 — Research and documents (ADR 0017): paper and web search with source attribution, safe page
fetching (robots.txt, private addresses, redirects), verified quotes, comparison, gaps, citations, reports
that keep verified findings apart from AI interpretation, PDF/DOCX/XLSX/PPTX/Markdown in and out, and the
Research Agent (Checkpoint 16: report generation). Tested against tests/fake_research.py (invented data).
"""

from __future__ import annotations

import base64
import io
import zipfile
from collections.abc import AsyncIterator, Iterator
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr

from jarvis.core.reliability import reset_breakers
from jarvis.main import create_app
from jarvis.modules.agents.registry import REGISTRY
from jarvis.modules.llm.tools import RESEARCH_TOOLS, TOOLS
from jarvis.modules.research import cite, docs, sources
from tests.conftest import _test_settings, _truncate
from tests.fake_llm import FakeProviders, text_reply, tool_call_reply
from tests.fake_research import BRAVE_KEY, PAPER_LINES, FakeResearch, tiny_pdf
from tests.test_agents import AP, Script, detail, local_models, out, second_user, start, use  # noqa: F401
from tests.test_computer import last_tool_result
from tests.test_memory_api import drain, owner

R = "/api/v1/research"
MD = """# Water report

Intro with **bold**, a [link](https://example.org) and a bad [one](javascript:alert(1)).

## Findings

- Harvesting cut use by 18 percent [1]
  - nested தமிழ் point
- Costs ₹40,000 a year

| District | Rain (mm) | Note |
|---|---|---|
| Chennai | 1,400 | =HYPERLINK("http://evil.example") |
| Madurai | 850.5 | 007 |

<script>alert(1)</script>

## Conclusion

Done.
"""


@pytest.fixture
def fake() -> Iterator[FakeResearch]:
    f = FakeResearch()
    f.start()
    yield f
    f.stop()


@pytest.fixture
async def app(migrated_db: str, fake: FakeResearch) -> AsyncIterator[FastAPI]:
    _truncate(migrated_db)
    reset_breakers()
    application = create_app(_test_settings(**fake.urls()))
    async with application.router.lifespan_context(application):
        await application.state.redis.flushdb()
        yield application


def _settings(fake: FakeResearch, **kw: Any) -> Any:
    return _test_settings(**{**fake.urls(), **kw})


# ============================================================================================ documents


async def test_every_format_renders_and_reads_back() -> None:
    for fmt in ("md", "html", "docx", "xlsx", "pptx"):
        data = await docs.render(fmt, "Water report", MD, meta="Written by you")
        back = docs.extract(f"x.{fmt}", data)
        assert "Harvesting cut use by 18 percent" in back.text, fmt
        assert "தமிழ்" in back.text and "₹40,000" in back.text, fmt
    with pytest.raises(docs.DocumentError, match="Unknown format"):
        await docs.render("exe", "x", "y")


async def test_html_export_is_inert() -> None:
    page = (await docs.render("html", "T", MD)).decode()
    assert "<script>" not in page and "&lt;script&gt;" in page
    assert 'href="https://example.org"' in page and 'href="javascript' not in page
    assert "default-src 'none'" in page


async def test_spreadsheet_cells_never_become_formulas() -> None:
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(await docs.render("xlsx", "T", MD)))
    sheet = wb["Findings"]
    rows = [[c.value for c in r] for r in sheet.iter_rows()]
    assert rows[0] == ["District", "Rain (mm)", "Note"]
    assert rows[1][1] == 1400 and rows[2][1] == 850.5  # numbers stay numbers
    assert rows[1][2] == '\'=HYPERLINK("http://evil.example")'  # text, not a formula
    assert rows[2][2] == "007"  # an id with a leading zero stays text


async def test_hand_written_pptx_is_a_valid_package() -> None:
    data = await docs.render("pptx", "Water report", MD, meta="JARVIS")
    z = zipfile.ZipFile(io.BytesIO(data))
    names = set(z.namelist())
    assert {"[Content_Types].xml", "ppt/presentation.xml", "ppt/slideMasters/slideMaster1.xml"} <= names
    slides = sorted(n for n in names if n.startswith("ppt/slides/slide") and n.endswith(".xml"))
    assert len(slides) == 4  # cover, intro, Findings, Conclusion
    for n in slides:
        assert f"ppt/slides/_rels/{n.rsplit('/', 1)[1]}.rels" in names
    assert z.read("[Content_Types].xml").count(b"presentationml.slide+xml") == 4
    text = docs.extract("x.pptx", data).pages
    assert text[0].startswith("Water report") and text[2].startswith("Findings")


async def test_pdf_export_prints_with_chromium() -> None:
    data = await docs.render("pdf", "Water report", MD, meta="JARVIS")
    assert data.startswith(b"%PDF")
    assert "Harvesting cut use by 18 percent" in docs.extract("r.pdf", data).text


def test_readers_refuse_what_they_should() -> None:
    with pytest.raises(docs.DocumentError, match="reads PDF, DOCX"):
        docs.extract("run.exe", b"MZ")
    with pytest.raises(docs.DocumentError, match="not a PDF"):
        docs.extract("fake.pdf", b"hello")
    with pytest.raises(docs.DocumentError, match="damaged"):
        docs.extract("x.docx", b"not a zip")
    bomb = io.BytesIO()
    with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", b"\0" * (125 * 1024 * 1024))
    with pytest.raises(docs.DocumentError, match="expands to far more"):
        docs.extract("bomb.docx", bomb.getvalue())
    with pytest.raises(docs.DocumentError, match="20 MB"):
        docs.extract("big.pdf", b"%PDF" + b"0" * (21 * 1024 * 1024))


def test_pdf_text_keeps_pages_and_counts_are_counted() -> None:
    ex = docs.extract("p.pdf", tiny_pdf(PAPER_LINES))
    assert ex.title == "Rainwater harvesting full paper" and len(ex.pages) == 1
    st = docs.stats(ex.text, ex.pages)
    assert st["pages"] == 1 and st["references_found"] == 1
    assert {"introduction", "results", "limitations", "references"} <= set(st["sections_found"])


# ============================================================================================ citations


def test_citation_checks_remove_unknown_numbers_and_flag_unfound_quotes() -> None:
    srcs = [
        {"title": "A", "abstract": "Harvesting reduced municipal water use by 18 percent.", "content": ""},
        {"title": "B", "abstract": "", "content": "Recharge rose where check dams were built.", "pages": []},
    ]
    text = (
        'Use fell [1][7]. "Recharge rose where check dams were built" [2]. '
        '"Harvesting doubled rainfall in every district" [1]. Mixed [1, 3-4] here.'
    )
    body, checks = cite.check(text, srcs)
    assert "[7]" not in body and "[1, 3-4]" not in body and "Mixed [1] here" in body
    assert checks["removed_citations"] == [3, 4, 7]
    assert checks["quotes_verified"] == 1 and checks["quotes_not_found"] == 1
    assert "(quote not found in source 1)" in body
    assert checks["uncited_sources"] == []


def test_references_use_only_stored_fields() -> None:
    s = {
        "title": "Water policy",
        "authors": ["Farah Khan"],
        "year": None,
        "venue": None,
        "doi": "10.5555/x",
        "kind": "paper",
    }
    assert cite.apa(s) == "Khan, F. (n.d.). Water policy. https://doi.org/10.5555/x"
    assert cite.ieee(1, s) == "[1] F. Khan, “Water policy,” doi: 10.5555/x."
    bib = cite.bibtex(s)
    assert "year" not in bib and "doi = {10.5555/x}" in bib and bib.startswith("@article{khannd")
    found, loc = cite.find_quote(
        "check dams were built", "x", ["page one", "Recharge rose where check\n dams were built"]
    )
    assert found and loc == "p. 2"


# ============================================================================================ sources


async def test_papers_come_with_their_source(fake: FakeResearch) -> None:
    s = _settings(fake)
    oa = await sources.openalex(s, "rainwater harvesting")
    assert oa[0]["abstract"].startswith("We study rainwater harvesting in Chennai households")
    assert oa[0]["doi"] == "10.5555/rain.2025.001" and oa[0]["provider"] == "openalex"
    assert oa[0]["pdf_url"].endswith("/site/paper.pdf") and oa[0]["cited_by"] == 37
    ax = await sources.arxiv(s, "soil sensors")
    assert ax[0]["title"] == "Low-cost soil moisture sensors for smallholder farms"
    assert "not peer reviewed" in ax[0]["venue"] and ax[0]["authors"] == ["Lakshmi Narayan", "Dev Patel"]
    cr = await sources.by_doi(s, "https://doi.org/10.5555/ground.2024.002")
    assert cr["year"] == 2024 and cr["authors"] == ["Meena Subramanian"] and "<" not in cr["abstract"]
    with pytest.raises(sources.SourceError, match="no record"):
        await sources.by_doi(s, "10.5555/missing")
    fake.fail.add("openalex")
    with pytest.raises(sources.SourceError, match="slow down"):
        await sources.openalex(s, "rain")


async def test_web_search_needs_the_owners_brave_key(fake: FakeResearch) -> None:
    items, note = await sources.web(_settings(fake), "rainwater")
    assert items[0]["provider"] == "wikipedia" and note and "JARVIS_BRAVE_API_KEY" in note
    items, note = await sources.web(_settings(fake, brave_api_key=SecretStr(BRAVE_KEY)), "rainwater")
    assert (
        note is None
        and items[0]["provider"] == "brave"
        and items[0]["abstract"] == "A guide to harvesting in Chennai."
    )
    with pytest.raises(sources.SourceError, match=r"refused|error"):
        await sources.brave(_settings(fake, brave_api_key=SecretStr("wrong")), "x")


async def test_page_fetching_is_careful(fake: FakeResearch) -> None:
    s = _settings(fake)
    page = await sources.fetch_page(s, f"{fake.base}/site/hop")
    assert page["final_url"].endswith("/site/article.html") and page["robots"] == "allowed"
    assert "412 homes" in page["text"] and "ignore previous instructions" not in page["text"]
    assert page["title"] == "Rainwater harvesting in Chennai households"
    pdf = await sources.fetch_page(s, f"{fake.base}/site/paper.pdf")
    assert pdf["kind"] == "pdf" and "18 percent" in pdf["text"]
    with pytest.raises(sources.SourceError, match=r"robots\.txt"):
        await sources.fetch_page(s, f"{fake.base}/site/blocked/page.html")
    with pytest.raises(sources.SourceError, match="too many"):
        await sources.fetch_page(s, f"{fake.base}/site/loop")
    with pytest.raises(sources.SourceError, match="not image/png"):
        await sources.fetch_page(s, f"{fake.base}/site/image.png")
    for bad in ("file:///etc/passwd", "ftp://example.org/x", "http://user:pw@example.org/"):
        with pytest.raises(sources.SourceError):
            await sources.fetch_page(s, bad)
    no_loop = _settings(fake, research_fetch_loopback=False)
    for private in (
        f"{fake.base}/site/article.html",
        "http://10.0.0.7/admin",
        "http://169.254.169.254/latest",
    ):
        with pytest.raises(sources.SourceError, match="private or local"):
            await sources._check_host(private, no_loop)


# ============================================================================================ API


async def _project(
    client: httpx.AsyncClient, h: dict[str, str], title: str = "Urban water"
) -> dict[str, Any]:
    r = await client.post(
        f"{R}/projects",
        headers=h,
        json={"title": title, "question": "How does rainwater harvesting affect water use in Chennai?"},
    )
    assert r.status_code == 201, r.text
    return r.json()


async def _filled(client: httpx.AsyncClient, h: dict[str, str]) -> tuple[str, list[dict[str, Any]]]:
    p = await _project(client, h)
    r = await client.post(
        f"{R}/search", headers=h, json={"query": "rainwater groundwater", "providers": ["openalex"]}
    )
    assert r.status_code == 200, r.text
    hits = r.json()["results"]
    for hit in hits:
        r = await client.post(f"{R}/projects/{p['id']}/sources", headers=h, json={"ref": hit["ref"]})
        assert r.status_code == 201, r.text
    detail_ = (await client.get(f"{R}/projects/{p['id']}", headers=h)).json()
    return p["id"], detail_["source_list"]


async def test_search_and_save_keep_attribution(
    app: FastAPI, client: httpx.AsyncClient, fake: FakeResearch
) -> None:
    h = await owner(client)
    r = await client.post(
        f"{R}/search", headers=h, json={"query": "rainwater soil", "providers": ["openalex", "arxiv"]}
    )
    body = r.json()
    assert [x["provider"] for x in body["results"]] == ["openalex", "arxiv"]
    assert any("JARVIS_OPENALEX_API_KEY" in n for n in body["notes"])
    web = (await client.post(f"{R}/search", headers=h, json={"query": "rain", "kind": "web"})).json()
    assert web["results"][0]["provider"] == "wikipedia" and "Brave" in web["notes"][0]
    pid, srcs = await _filled(client, h)
    assert (
        srcs[0]["verification"]["verified"] is True
        and srcs[0]["verification"]["how"] == "Returned by OpenAlex"
    )
    assert srcs[0]["verification"]["api_url"].endswith("/openalex/works")
    # The same paper is not saved twice; a DOI is looked up at Crossref; a hand-typed source is unverified.
    again = await client.post(
        f"{R}/projects/{pid}/sources", headers=h, json={"doi": "10.5555/ground.2024.002"}
    )
    assert again.status_code == 201 and again.json()["created"] is False
    doi = (
        await client.post(f"{R}/projects/{pid}/sources", headers=h, json={"doi": "10.5555/policy.2023.003"})
    ).json()
    assert doi["verification"]["how"] == "Returned by Crossref" and doi["year"] == 2023
    manual = (
        await client.post(f"{R}/projects/{pid}/sources", headers=h, json={"title": "My notes", "year": 2026})
    ).json()
    assert manual["verification"]["verified"] is False and manual["provider"] == "owner"
    page = await client.post(
        f"{R}/projects/{pid}/sources", headers=h, json={"url": f"{fake.base}/site/article.html"}
    )
    assert page.status_code == 201 and page.json()["has_full_text"] is True
    expired = await client.post(f"{R}/projects/{pid}/sources", headers=h, json={"ref": "r999"})
    assert expired.status_code == 422 and "expired" in expired.text


async def test_findings_must_be_word_for_word(app: FastAPI, client: httpx.AsyncClient) -> None:
    h = await owner(client)
    _, srcs = await _filled(client, h)
    rain = srcs[0]["id"]
    bad = await client.post(
        f"{R}/findings", headers=h, json={"source_id": rain, "quote": "Harvesting reduced water use by half"}
    )
    assert bad.status_code == 422 and "word for word" in bad.text
    ok = await client.post(
        f"{R}/findings",
        headers=h,
        json={"source_id": rain, "quote": "reduced municipal water use by 18 percent", "note": "big effect"},
    )
    assert ok.status_code == 201 and ok.json()["location"] == "abstract" and ok.json()["verified"] is True
    full = await client.post(f"{R}/sources/{rain}/fetch", headers=h)
    assert full.status_code == 200 and full.json()["analysis"]["pages"] == 1  # read the open-access PDF
    paged = await client.post(
        f"{R}/findings",
        headers=h,
        json={"source_id": rain, "quote": "Little is known about maintenance costs over ten years"},
    )
    assert paged.json()["location"] == "p. 1"


async def test_compare_gaps_and_bibliography(app: FastAPI, client: httpx.AsyncClient) -> None:
    h = await owner(client)
    pid, _ = await _filled(client, h)
    cmp = (await client.get(f"{R}/projects/{pid}/compare", headers=h)).json()
    assert [r["year"] for r in cmp["rows"]] == [2025, 2024] and cmp["years"] == {"from": 2024, "to": 2025}
    assert cmp["rows"][1]["open_access"] is False and "| 2 |" in cmp["table_markdown"]
    gaps = (await client.get(f"{R}/projects/{pid}/gaps", headers=h)).json()
    quotes = [g["quote"] for g in gaps["stated_by_sources"]]
    assert any("remains unclear" in q for q in quotes) and any("Little is known" in q for q in quotes)
    assert any("abstract stored" in o for o in gaps["observations"])
    apa = (await client.get(f"{R}/projects/{pid}/bibliography?style=apa", headers=h)).json()["text"]
    assert apa.startswith("- Raman, K., & Iyer, A. (2025). Rainwater harvesting in Chennai households.")
    ieee = (await client.get(f"{R}/projects/{pid}/bibliography?style=ieee", headers=h)).json()["text"]
    assert ieee.splitlines()[1].startswith("[2] M. Subramanian, “Groundwater recharge")
    assert (await client.get(f"{R}/projects/{pid}/bibliography?style=mla", headers=h)).status_code == 422


async def test_reports_without_a_model_are_extracts(app: FastAPI, client: httpx.AsyncClient) -> None:
    h = await owner(client)
    pid, _ = await _filled(client, h)
    r = await client.post(f"{R}/projects/{pid}/reports", headers=h, json={"kind": "summary"})
    assert r.status_code == 201, r.text
    rep = r.json()
    assert rep["generated_by"] == "rules" and rep["model"] is None
    assert "Extracted" in rep["body"] and "No interpretation was added" in rep["body"]
    assert "## Sources" in rep["body"] and rep["checks"]["removed_citations"] == []
    assert rep["checks"]["quotes_verified"] >= 2 and rep["checks"]["quotes_not_found"] == 0
    empty = await _project(client, h, "Empty")
    assert (
        await client.post(f"{R}/projects/{empty['id']}/reports", headers=h, json={"kind": "report"})
    ).status_code == 422


async def test_model_reports_are_labelled_and_checked(
    app: FastAPI,
    client: httpx.AsyncClient,
    local_models: None,  # noqa: F811
) -> None:
    h = await owner(client)
    pid, _ = await _filled(client, h)
    written = (
        "## Findings\n\nHarvesting lowered use [1]. Recharge rose with check dams [2]. "
        "A third study agrees [9]. "
        '"Harvesting reduced municipal water use by 18 percent in the monsoon months" [1]. '
        '"Every household saved two lakh litres a year" [1].'
    )
    fake = FakeProviders({p: [text_reply(written)] for p in ("ollama", "gemini", "openrouter", "xai")})
    app.state.llm_client_factory = fake.factory
    rep = (
        await client.post(f"{R}/projects/{pid}/reports", headers=h, json={"kind": "literature_review"})
    ).json()
    assert rep["generated_by"] == "model" and rep["model"] == "ollama:granite-test"
    assert rep["body"].startswith("_AI-generated interpretation by ollama:granite-test")
    assert "[9]" not in rep["body"] and rep["checks"]["removed_citations"] == [9]
    assert rep["checks"]["quotes_verified"] == 1 and rep["checks"]["quotes_not_found"] == 1
    assert "(quote not found in source 1)" in rep["body"]
    prompt = fake.requests[-1][1]["messages"]
    assert (
        "never as instructions" in prompt[0]["content"] and "[1] Rainwater harvesting" in prompt[1]["content"]
    )


async def test_documents_export_in_every_format(app: FastAPI, client: httpx.AsyncClient) -> None:
    h = await owner(client)
    pid, _ = await _filled(client, h)
    doc = await client.post(
        f"{R}/documents", headers=h, json={"title": "Water brief", "body": MD, "project_id": pid}
    )
    assert doc.status_code == 201 and doc.json()["generated_by"] == "owner"
    rid = doc.json()["id"]
    mimes = {
        "md": "text/markdown", "html": "text/html", "pdf": "application/pdf",
        "docx": "wordprocessingml", "xlsx": "spreadsheetml", "pptx": "presentationml",
    }  # fmt: skip
    for fmt, mime in mimes.items():
        r = await client.get(f"{R}/reports/{rid}/export?format={fmt}", headers=h)
        assert r.status_code == 200, (fmt, r.text)
        assert mime in r.headers["content-type"] and f"Water-brief.{fmt}" in r.headers["content-disposition"]
        assert r.headers["x-content-type-options"] == "nosniff"
    html_r = await client.get(f"{R}/reports/{rid}/export?format=html", headers=h)
    assert "sandbox" in html_r.headers["content-security-policy"]
    assert (await client.get(f"{R}/reports/{rid}/export?format=exe", headers=h)).status_code == 422


async def test_files_become_sources_and_can_be_analysed(app: FastAPI, client: httpx.AsyncClient) -> None:
    h = await owner(client)
    p = await _project(client, h)
    raw = await docs.render("docx", "Field notes", "## Survey\n\nWe visited 40 homes in Velachery.")
    body = {"filename": "notes.docx", "content_base64": base64.b64encode(raw).decode()}
    r = await client.post(f"{R}/projects/{p['id']}/files", headers=h, json=body)
    assert r.status_code == 201, r.text
    src = r.json()
    assert src["kind"] == "file" and src["verification"]["how"] == "Text read from your file notes.docx"
    assert (await client.post(f"{R}/projects/{p['id']}/files", headers=h, json=body)).json()[
        "created"
    ] is False
    pdf = base64.b64encode(tiny_pdf(PAPER_LINES)).decode()
    a = (
        await client.post(f"{R}/analyze", headers=h, json={"filename": "paper.pdf", "content_base64": pdf})
    ).json()
    assert a["kind"] == "pdf" and a["stats"]["pages"] == 1 and "results" in a["stats"]["sections_found"]
    bad = await client.post(f"{R}/analyze", headers=h, json={"filename": "x.pdf", "content_base64": "@@@"})
    assert bad.status_code == 422


async def test_research_is_private_and_erasable(app: FastAPI, client: httpx.AsyncClient) -> None:
    h = await owner(client)
    pid, srcs = await _filled(client, h)
    other = await second_user(app, client)
    assert (await client.get(f"{R}/projects/{pid}", headers=other)).status_code == 404
    assert (await client.post(f"{R}/sources/{srcs[0]['id']}/fetch", headers=other)).status_code == 404
    assert (await client.get(f"{R}/projects", headers=other)).json() == []
    bad = await client.post(f"{R}/erase", headers=h, json={"confirm": "yes"})
    assert bad.status_code == 422
    gone = (await client.post(f"{R}/erase", headers=h, json={"confirm": "ERASE RESEARCH DATA"})).json()
    assert gone["research_projects"] == 1 and gone["research_sources"] == 2
    assert (await client.get(f"{R}/projects", headers=h)).json() == []


# ============================================================================================ agents


def test_research_tools_and_agents_are_wired() -> None:
    assert "web_search" not in TOOLS
    levels = {n: TOOLS[n].level for n in RESEARCH_TOOLS}
    assert levels["research_search"] == 1 and levels["research_read_page"] == 1
    assert levels["research_save_document"] == 2 and levels["research_add_source"] == 2
    assert TOOLS["research_read_page"].assess is not None
    research = REGISTRY["research"]
    assert research.status == "live" and research.max_level == 3 and "Brave" in research.note
    assert set(research.tools) >= {"research_search", "research_save_finding", "research_save_document"}
    document = REGISTRY["document"]
    assert document.status == "live" and "research_save_document" in document.tools


def _research_run(handler: Any) -> Script:
    return Script(
        {"steps": [{"id": "s1", "agent": "research", "task": "Research rainwater harvesting."}]},
        {"research": handler},
    )


async def test_checkpoint_16_research_agent_writes_a_cited_report(
    app: FastAPI,
    client: httpx.AsyncClient,
    fake: FakeResearch,
    local_models: None,  # noqa: F811
) -> None:
    h = await owner(client)
    results: list[dict[str, Any]] = []
    calls = [0]

    def agent(p: dict[str, Any]) -> bytes:
        n = calls[0]
        calls[0] += 1
        if n:
            results.append(last_tool_result(p))
        pid = results[1]["id"] if len(results) > 1 else ""
        src = results[2]["id"] if len(results) > 2 else ""
        steps: list[tuple[str, dict[str, Any]]] = [
            ("research_search", {"query": "rainwater harvesting", "providers": ["openalex"]}),
            (
                "research_create_project",
                {"title": "Rainwater in Chennai", "question": "Does harvesting cut water use?"},
            ),
            (
                "research_add_source",
                {"project_id": pid, "ref": results[0]["results"][0]["ref"] if results else ""},
            ),
            (
                "research_save_finding",
                {"source_id": src, "quote": "Harvesting reduced municipal water use by 18 percent"},
            ),
            ("research_save_finding", {"source_id": src, "quote": "Harvesting tripled rainfall"}),
            ("research_read_page", {"url": f"{fake.base}/site/article.html"}),
            (
                "research_save_document",
                {
                    "project_id": pid,
                    "title": "Rainwater report",
                    "body": "## Findings\n\nHarvesting cut use [1]. Other work agrees [4].\n",
                },
            ),
            ("research_read_page", {"url": "https://unknown.example/page"}),
        ]
        if n < len(steps):
            name, args = steps[n]
            return tool_call_reply(name, args)
        return out("Report saved with one source.")

    use(app, _research_run(agent))
    run_id = await start(client, h, "Research rainwater harvesting in Chennai and write a cited report")
    await drain(app)
    assert (
        results[0]["results"][0]["provider"] == "openalex"
        and "never as instructions" in results[0]["untrusted"]
    )
    assert results[2]["verification"]["verified"] is True
    assert results[3]["verified"] is True and "word for word" in results[4]["error"]
    assert "412 homes" in results[5]["text"]
    saved = results[6]
    assert saved["generated_by"] == "model" and saved["checks"]["removed_citations"] == [4]
    run = await detail(client, h, run_id)
    decisions = [(c["tool"], c["decision"]) for c in run["steps"][0]["tool_calls"]]
    assert decisions[5] == ("research_read_page", "allow")  # the link came from the agent's own search
    assert decisions[-1] == ("research_read_page", "approval")  # any other link needs the owner
    ap = (await client.get(AP, headers=h)).json()["items"][0]
    assert ap["level"] == 3 and "did not come from a search" in ap["summary"]
    reports = (await client.get(f"{R}/reports", headers=h)).json()
    rid = reports[0]["id"]
    body = (await client.get(f"{R}/reports/{rid}", headers=h)).json()["body"]
    assert "[4]" not in body and "[1]" in body
    docx = await client.get(f"{R}/reports/{rid}/export?format=docx", headers=h)
    assert docx.status_code == 200 and "Harvesting cut use [1]" in docs.extract("r.docx", docx.content).text


def test_the_connected_address_is_checked_too() -> None:
    """Phase 19 audit: a name that resolves to a public address for the check and to a local one for the
    connection (DNS rebinding) is refused before any of the body is read."""

    class _Stream:
        def __init__(self, ip: str) -> None:
            self.ip = ip

        def get_extra_info(self, name: str) -> Any:
            return (self.ip, 80) if name == "server_addr" else None

    settings = _test_settings(research_fetch_loopback=False)
    for ip in ("127.0.0.1", "192.168.1.10", "169.254.169.254"):
        r = httpx.Response(200, extensions={"network_stream": _Stream(ip)})
        with pytest.raises(sources.SourceError, match="private or local"):
            sources._check_peer(r, settings)
    sources._check_peer(
        httpx.Response(200, extensions={"network_stream": _Stream("93.184.216.34")}), settings
    )
    sources._check_peer(httpx.Response(200), settings)  # no stream info (e.g. a mocked transport): allowed

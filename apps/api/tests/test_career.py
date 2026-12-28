"""Phase 15 — Career (ADR 0016): public company job boards (Greenhouse, Lever, Ashby), the owner's LinkedIn
data export, matching, the application tracker and documents, tested against tests/fake_boards.py.

The stand-in follows the public response shapes; every company, role, person and stipend is INVENTED.
These tests prove JARVIS's side: honest extraction ("not given" instead of guesses), source verification,
paid-internship priority, claims never beyond the owner's profile, owner-only approve/submit, and the
Career Agent (Checkpoint 15).
"""

from __future__ import annotations

import base64
import io
import uuid
import zipfile
from collections.abc import AsyncIterator, Iterator
from datetime import date
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr

from jarvis.core.config import Settings
from jarvis.core.reliability import reset_breakers
from jarvis.main import create_app
from jarvis.modules.agents.registry import REGISTRY
from jarvis.modules.career import analyze, boards, linkedin
from jarvis.modules.llm.tools import CAREER_TOOLS, TOOLS, tool_schemas
from tests.conftest import _test_settings, _truncate
from tests.fake_boards import FakeBoards
from tests.fake_llm import tool_call_reply
from tests.test_agents import AP, Script, detail, local_models, out, second_user, start, use  # noqa: F401
from tests.test_computer import last_tool_result, tools_done
from tests.test_memory_api import drain, owner

C = "/api/v1/career"
TODAY = date(2026, 12, 27)

PROFILE = {
    "name": "Asha Example",
    "headline": "Computer Science student who builds data tools",
    "summary": "Third-year B.Tech student. I build small web and data projects and like backend work. " * 3,
    "location": "Chennai, India",
    "positions": [
        {
            "company": "Campus Coding Club",
            "title": "Project Lead",
            "description": "Led a team of four building a Python and SQL attendance tracker used by "
            "200 students.",
            "location": "Chennai",
            "start": "Jun 2025",
            "end": "",
        }
    ],
    "education": [
        {
            "school": "Example Institute of Technology",
            "degree": "B.Tech, Computer Science",
            "start": "2023",
            "end": "2027",
            "notes": "",
        }
    ],
    "skills": ["Python", "PostgreSQL", "Git", "Communication"],
    "certifications": [],
}


# ------------------------------------------------------------------------------------------- fixtures


@pytest.fixture
def fake() -> Iterator[FakeBoards]:
    f = FakeBoards()
    f.start()
    yield f
    f.stop()


@pytest.fixture
async def app(migrated_db: str, fake: FakeBoards) -> AsyncIterator[FastAPI]:
    _truncate(migrated_db)
    reset_breakers()
    application = create_app(_test_settings(**fake.urls()))
    async with application.router.lifespan_context(application):
        await application.state.redis.flushdb()
        yield application


async def with_profile(client: httpx.AsyncClient, h: dict[str, str], **prefs: Any) -> None:
    body: dict[str, Any] = {"data": PROFILE}
    if prefs:
        body["preferences"] = prefs
    r = await client.put(f"{C}/profile", headers=h, json=body)
    assert r.status_code == 200, r.text


async def follow(
    client: httpx.AsyncClient, h: dict[str, str], board: str, provider: str | None = None
) -> Any:
    r = await client.post(f"{C}/sources", headers=h, json={"board": board, "provider": provider})
    assert r.status_code == 201, r.text
    return r.json()


async def all_boards(client: httpx.AsyncClient, h: dict[str, str]) -> None:
    await follow(client, h, "https://job-boards.greenhouse.io/tamarind")
    await follow(client, h, "https://jobs.lever.co/neem")
    await follow(client, h, "kokum", "ashby")


async def opps(client: httpx.AsyncClient, h: dict[str, str], **params: Any) -> list[dict[str, Any]]:
    r = await client.get(f"{C}/opportunities", headers=h, params=params)
    assert r.status_code == 200, r.text
    return list(r.json()["items"])


def archive(files: dict[str, str]) -> str:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, text in files.items():
            zf.writestr(name, text)
    return base64.b64encode(buf.getvalue()).decode()


# ---------------------------------------------------------------------------------------------- units


def test_extraction_states_only_what_the_text_says() -> None:
    jd = (
        "Summer internship (6 months), hybrid in Pune. Stipend: ₹35,000 per month. "
        "Skills: Python, React.js and PostgreSQL. Eligibility: final-year B.Tech students, batch 2027. "
        "Apply by 15 March 2027."
    )
    st = analyze.stipend_from_text(jd)
    assert st and st["min"] == 35000 and st["currency"] == "INR" and st["period"] == "month"
    assert analyze.monthly_inr(st) == 35000
    assert analyze.work_mode(jd) == "hybrid" and analyze.duration(jd) == "6 months"
    assert analyze.deadline(jd) == date(2027, 3, 15)
    assert {"Python", "React", "SQL"} <= set(analyze.skills_in(jd))
    assert any("batch 2027" in e for e in analyze.eligibility(jd))
    assert analyze.grad_years_in(jd) == [2027]
    # Nothing stated → nothing guessed.
    bare = "We are hiring an intern to help our team."
    assert analyze.stipend_from_text(bare) is None and analyze.work_mode(bare) is None
    assert analyze.duration(bare) is None and analyze.deadline(bare) is None
    # A number without a pay word is not a stipend; ₹ LPA is yearly.
    assert analyze.stipend_from_text("We have ₹500 crore of funding.") is None
    yearly = analyze.stipend_from_text("Salary ₹12 LPA")
    assert yearly and yearly["min"] == 1_200_000 and yearly["period"] == "year"
    assert analyze.monthly_inr(yearly) == 100_000
    assert analyze.monthly_inr({"min": 2000, "currency": "USD", "period": "month"}) is None


def test_linkedin_archive_reads_only_profile_files() -> None:
    files = {
        "Profile.csv": "First Name,Last Name,Headline,Summary,Geo Location\n"
        "Asha,Example,Student,Builds things,Chennai",
        "Positions.csv": "Company Name,Title,Description,Location,Started On,Finished On\n"
        'Campus Coding Club,Project Lead,"Led a team, built a tracker",Chennai,Jun 2025,\n',
        "Education.csv": "School Name,Start Date,End Date,Notes,Degree Name,Activities\n"
        "Example Institute,2023,2027,,B.Tech,\n",
        "Skills.csv": "Name\nPython\npython\nSQL\n",
        "Connections.csv": "Notes:\nThis has other people's data\n\n"
        "First Name,Last Name,Email Address\nRavi,X,r@x.example\n",
        "messages.csv": "FROM,TO,CONTENT\na,b,secret\n",
    }
    got = linkedin.read_upload("Basic_LinkedInDataExport.zip", base64.b64decode(archive(files)))
    d = got["data"]
    assert sorted(got["found"]) == ["education", "positions", "profile", "skills"]
    assert d["name"] == "Asha Example" and d["skills"] == ["Python", "SQL"]  # de-duplicated
    assert d["positions"][0]["description"] == "Led a team, built a tracker"
    assert d["education"][0]["degree"] == "B.Tech" and linkedin.graduation_year(d["education"]) == 2027
    assert "Ravi" not in str(d) and "secret" not in str(d)  # other people's data is never read
    with pytest.raises(linkedin.ArchiveError, match="ZIP LinkedIn emailed"):
        linkedin.read_upload("resume.pdf", b"%PDF-1.4")
    with pytest.raises(linkedin.ArchiveError, match="No profile files"):
        linkedin.read_upload("x.zip", base64.b64decode(archive({"Connections.csv": "a,b\n1,2"})))


def test_board_links_are_checked() -> None:
    assert boards.parse_board("https://boards.greenhouse.io/tamarind") == ("greenhouse", "tamarind")
    assert boards.parse_board("job-boards.greenhouse.io/tamarind/jobs/1") == ("greenhouse", "tamarind")
    assert boards.parse_board("https://boards.greenhouse.io/embed/job_board?for=acme") == (
        "greenhouse",
        "acme",
    )
    assert boards.parse_board("https://jobs.lever.co/neem/abc") == ("lever", "neem")
    assert boards.parse_board("https://jobs.ashbyhq.com/kokum") == ("ashby", "kokum")
    assert boards.parse_board("kokum", "ashby") == ("ashby", "kokum")
    for bad, provider in (
        ("https://evil.example/acme", None),
        ("acme", None),
        ("../etc", "lever"),
        ("a b", "lever"),
    ):
        with pytest.raises(boards.BoardError):
            boards.parse_board(bad, provider)


def test_matching_explains_itself_and_claims_are_checked() -> None:
    opp = {
        "title": "Software Engineering Intern",
        "skills": ["Python", "SQL", "Git", "React"],
        "eligibility": ["Currently pursuing B.Tech in Computer Science, graduating in 2027."],
        "description": "",
        "work_mode": "hybrid",
        "location": "Chennai, India",
        "stipend": {"min": 40000, "currency": "INR", "period": "month"},
        "is_internship": True,
    }
    m = analyze.match(opp, PROFILE, {"locations": ["Chennai"], "work_modes": ["hybrid"]}, TODAY)
    assert m["have"] == ["Python", "SQL", "Git"] and m["missing"] == ["React"]  # PostgreSQL counts as SQL
    assert m["eligibility"]["state"] == "meets" and m["paid"] and m["monthly_inr"] == 40000
    assert m["score"] == 45 + 20 + 20
    assert any("stipend about ₹40,000" in r for r in m["reasons"])
    wrong_year = {**opp, "eligibility": ["Open to the 2025 batch only."]}
    assert analyze.match(wrong_year, PROFILE, {}, TODAY)["eligibility"]["state"] == "may not meet"
    # Drafts may not claim what the profile lacks.
    assert analyze.claims_check("Skilled in Python and SQL.", PROFILE, TODAY) == []
    problems = analyze.claims_check("Expert in Kubernetes with 5 years of experience.", PROFILE, TODAY)
    assert any("Kubernetes" in p for p in problems) and any("5 years" in p for p in problems)


def test_url_override_is_for_tests_only(settings: Settings) -> None:
    data = settings.model_dump(by_alias=True)
    data.update({"JARVIS_ENV": "development", "JARVIS_LEVER_API_URL": "http://evil.example"})
    data = {
        k: (v.get_secret_value() if isinstance(v, SecretStr) else v) for k, v in data.items() if v is not None
    }
    with pytest.raises(ValueError, match="Job-board, research and Wikipedia URLs can only be changed"):
        Settings.model_validate(data)


# -------------------------------------------------------------------------------------- profile


async def test_profile_import_and_review(client: httpx.AsyncClient) -> None:
    h = await owner(client)
    p = (await client.get(f"{C}/profile", headers=h)).json()
    assert p["empty"] and p["preferences"]["internships_only"] is True
    assert any(s["text"] == "Add a headline" for s in p["review"])
    body = {
        "filename": "Complete_LinkedInDataExport.zip",
        "content_base64": archive(
            {
                "Profile.csv": "First Name,Last Name,Headline,Summary,Geo Location\n"
                "Asha,Example,Student,,Chennai",
                "Skills.csv": "Name\nPython\nSQL\n",
            }
        ),
    }
    r = await client.post(f"{C}/profile/import", headers=h, json=body)
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["source"] == "linkedin_archive" and got["data"]["skills"] == ["Python", "SQL"]
    # A later single Skills.csv replaces only the skills.
    r = await client.post(
        f"{C}/profile/import",
        headers=h,
        json={"filename": "Skills.csv", "content_base64": base64.b64encode(b"Name\nGit\n").decode()},
    )
    assert r.json()["data"]["skills"] == ["Git"] and r.json()["data"]["name"] == "Asha Example"
    r = await client.post(
        f"{C}/profile/import", headers=h, json={"filename": "a.zip", "content_base64": "@@"}
    )
    assert r.status_code == 422
    await with_profile(client, h, locations=["Chennai"], work_modes=["hybrid"], min_stipend=20000)
    p = (await client.get(f"{C}/profile", headers=h)).json()
    assert p["graduation_year"] == 2027 and p["preferences"]["min_stipend"] == 20000 and not p["empty"]


# -------------------------------------------------------------------------------------- boards


async def test_boards_give_every_field_with_source_verification(
    client: httpx.AsyncClient, fake: FakeBoards
) -> None:
    h = await owner(client)
    await with_profile(client, h)
    first = await follow(client, h, "https://job-boards.greenhouse.io/tamarind")
    assert first["open"] == 3 and first["new"] == 3 and first["source"]["company"] == "Tamarind Labs"
    await follow(client, h, "https://jobs.lever.co/neem")
    kokum = await follow(client, h, "kokum", "ashby")
    assert kokum["open"] == 1  # unlisted Ashby roles are left out
    items = await opps(client, h)
    titles = [o["title"] for o in items]
    # Paid internships first (best match first), the unpaid one last; full-time roles hidden by preference.
    assert titles[0] == "Software Engineering Intern" and titles[-1] == "Data Analyst Intern"
    assert "Senior Backend Engineer" not in titles
    swe = items[0]
    assert swe["company"] == "Tamarind Labs" and swe["location"] == "Chennai, India"
    assert swe["work_mode"] == "hybrid" and swe["duration"] == "6 months" and swe["deadline"] == "2027-01-31"
    assert swe["stipend"]["min"] == 40000 and swe["stipend"]["period"] == "month"
    assert swe["link"] == "https://careers.tamarind.example/jobs/9001"
    assert swe["verification"]["verified"] and swe["verification"]["provider"] == "greenhouse"
    assert "Tamarind Labs's own public Greenhouse job board" in swe["verification"]["how"]
    assert any("graduating in 2027" in e for e in swe["eligibility"])
    assert swe["match"]["eligibility"]["state"] == "meets" and "React" in swe["match"]["missing"]
    unpaid = items[-1]
    assert unpaid["stipend"] == {"unpaid": True, "text": "unpaid", "from": "description"}
    design = next(o for o in items if o["title"] == "Product Design Intern")
    assert design["stipend"]["from"] == "board" and design["stipend"]["currency"] == "INR"
    assert design["work_mode"] == "onsite" and design["deadline"] is None  # not given, not guessed
    ml = next(o for o in items if o["title"] == "Machine Learning Intern")
    assert ml["company"] == "neem" and ml["work_mode"] == "remote" and ml["duration"] == "4\u20136 months"
    everything = await opps(client, h, internships="false")
    assert "Senior Backend Engineer" in [o["title"] for o in everything]
    r = await client.post(f"{C}/sources", headers=h, json={"board": "nosuchco", "provider": "lever"})
    assert r.status_code == 502 and "No public job board" in r.json()["detail"]
    r = await client.post(f"{C}/sources", headers=h, json={"board": "https://evil.example/x"})
    assert r.status_code == 422
    assert all(c.startswith(("/greenhouse/", "/lever/", "/ashby/")) for c in fake.calls)


async def test_refresh_closes_roles_and_announces_new_ones(
    client: httpx.AsyncClient, fake: FakeBoards
) -> None:
    h = await owner(client)
    src = (await follow(client, h, "tamarind", "greenhouse"))["source"]
    fake.gh_jobs = [j for j in fake.gh_jobs if j["id"] != 9002]
    fake.gh_jobs.append({**fake.gh_jobs[0], "id": 9010, "title": "Backend Intern"})
    r = await client.post(f"{C}/sources/{src['id']}/refresh", headers=h)
    assert r.json()["new"] == 1 and r.json()["closed"] == 1
    titles = [o["title"] for o in await opps(client, h, internships="false")]
    assert "Data Analyst Intern" not in titles and "Backend Intern" in titles
    notes = (await client.get("/api/v1/notifications", headers=h)).json()
    assert any("1 new role at Tamarind Labs" in n["title"] for n in notes["items"])
    fake.fail = 500
    r = await client.post(f"{C}/sources/refresh", headers=h)
    assert r.json()["failed"][0]["error"].startswith("The job board answered with an error")
    assert (await client.get(f"{C}/sources", headers=h)).json()[0]["last_error"]


async def test_jd_analysis_and_manual_roles_are_unverified(client: httpx.AsyncClient) -> None:
    h = await owner(client)
    await with_profile(client, h)
    r = await client.post(
        f"{C}/analyze",
        headers=h,
        json={
            "title": "Analytics Intern",
            "text": "3 month remote internship. Stipend Rs. 15,000 per month. "
            "Needs Excel and SQL. 2 years of experience preferred.",
        },
    )
    a = r.json()
    assert a["stipend"]["min"] == 15000 and a["work_mode"] == "remote" and a["duration"] == "3 months"
    assert a["years_required"] == 2 and a["match"]["have"] == ["SQL"] and a["deadline"] is None
    assert a["match"]["eligibility"]["state"] == "may not meet"
    r = await client.post(
        f"{C}/opportunities",
        headers=h,
        json={"company": "Mango Co", "title": "Intern", "link": "javascript:alert(1)"},
    )
    assert r.status_code == 422
    r = await client.post(
        f"{C}/opportunities",
        headers=h,
        json={
            "company": "Mango Co",
            "title": "Research Intern",
            "description": "Paid internship, stipend ₹10,000/month",
        },
    )
    o = r.json()
    assert r.status_code == 201 and o["manual"] and o["verification"]["verified"] is False
    assert "has not checked" in o["verification"]["note"]
    assert (await client.delete(f"{C}/opportunities/{o['id']}", headers=h)).status_code == 204


async def test_company_research_uses_boards_and_wikipedia(
    client: httpx.AsyncClient, fake: FakeBoards
) -> None:
    h = await owner(client)
    await follow(client, h, "tamarind", "greenhouse")
    r = (await client.get(f"{C}/research", headers=h, params={"company": "Tamarind Labs"})).json()
    assert r["open_roles"] == 3 and r["internships"] == 2 and "Chennai, India" in r["locations"]
    assert r["summary"]["source"] == "Wikipedia" and r["summary"]["url"].endswith("/wiki/Tamarind_Labs")
    assert len(r["sources"]) == 2
    none = (await client.get(f"{C}/research", headers=h, params={"company": "Unknown Co"})).json()
    assert none["summary"] is None and none["open_roles"] == 0 and none["sources"] == []
    assert fake.agents and all("(career-tests@example.invalid)" in a for a in fake.agents)


async def test_wikipedia_needs_the_owners_contact(migrated_db: str, fake: FakeBoards) -> None:
    """Without JARVIS_CONTACT, company research does not call Wikipedia at all and says why."""
    _truncate(migrated_db)
    urls = {**fake.urls(), "contact": None}
    application = create_app(_test_settings(**urls))
    async with application.router.lifespan_context(application):
        await application.state.redis.flushdb()
        transport = httpx.ASGITransport(app=application, client=("127.0.0.1", 50000))
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
            h = await owner(c)
            r = (await c.get(f"{C}/research", headers=h, params={"company": "Tamarind Labs"})).json()
    assert r["summary"] is None and "JARVIS_CONTACT" in r["summary_note"]
    assert not [c for c in fake.calls if c.startswith("/wiki/")]


# -------------------------------------------------------------------------------- applications & docs


async def test_workflow_approve_and_submit_are_the_owners(client: httpx.AsyncClient) -> None:
    h = await owner(client)
    await with_profile(client, h)
    await follow(client, h, "tamarind", "greenhouse")
    opp = (await opps(client, h))[0]
    app_ = (await client.post(f"{C}/opportunities/{opp['id']}/track", headers=h)).json()
    assert app_["stage"] == "discover"
    listed = {o["id"]: o for o in await opps(client, h)}
    assert listed[opp["id"]]["application"]["stage"] == "discover"
    assert all(o["application"] is None for k, o in listed.items() if k != opp["id"])
    a = f"{C}/applications/{app_['id']}"
    r = await client.patch(a, headers=h, json={"stage": "submit"})
    assert r.status_code == 422 and "Approve the application" in r.json()["detail"]
    r = await client.patch(a, headers=h, json={"outcome": "offer"})
    assert r.status_code == 422 and "submitted first" in r.json()["detail"]
    for stage in ("research", "match", "prepare", "review", "approve", "submit"):
        r = await client.patch(a, headers=h, json={"stage": stage})
        assert r.status_code == 200, r.text
    r = await client.patch(
        a,
        headers=h,
        json={
            "outcome": "interviewing",
            "next_action": "Prepare for round 1",
            "next_action_on": "2027-01-10",
        },
    )
    got = r.json()
    assert got["stage"] == "track" and got["outcome"] == "interviewing" and got["submitted_at"]
    assert [x["stage"] for x in got["history"]][-2:] == ["submit", "track"]
    ov = (await client.get(f"{C}/overview", headers=h)).json()
    assert ov["stages"]["track"] == 1 and ov["open_roles"] == 3


async def test_documents_use_only_the_profile(client: httpx.AsyncClient) -> None:
    h = await owner(client)
    await follow(client, h, "tamarind", "greenhouse")
    opp = (await opps(client, h))[0]
    url = f"{C}/opportunities/{opp['id']}/documents"
    r = await client.post(url, headers=h, json={"kind": "resume"})
    assert r.status_code == 422 and "Add your profile first" in r.json()["detail"]
    await with_profile(client, h)
    resume = (await client.post(url, headers=h, json={"kind": "resume"})).json()
    assert resume["body"].startswith("# Asha Example") and "[CONFIRM: email]" in resume["body"]
    assert "React" not in resume["body"]  # missing skills are never added...
    assert any("React" in n for n in resume["notes"])  # ...only pointed out
    assert "Led a team of four" in resume["body"]  # the owner's own words
    letter = (await client.post(url, headers=h, json={"kind": "cover_letter"})).json()
    assert "Tamarind Labs" in letter["body"] and "[CONFIRM:" in letter["body"]
    hr = (await client.post(url, headers=h, json={"kind": "hr_message"})).json()
    assert "never sends" in hr["notes"][0]
    prep = (await client.post(url, headers=h, json={"kind": "interview_prep"})).json()
    assert "React** (not in your profile" in prep["body"] and "invented company" in prep["body"]
    apps = (await client.get(f"{C}/applications", headers=h)).json()
    assert apps[0]["stage"] == "prepare"
    # The owner may write anything, but is warned when it goes beyond the profile.
    r = await client.put(
        f"{C}/documents/{resume['id']}",
        headers=h,
        json={"kind": "resume", "title": "Mine", "body": "Kubernetes expert", "opportunity_id": opp["id"]},
    )
    assert r.status_code == 200 and "Kubernetes" in r.json()["warnings"][0]
    assert len((await client.get(f"{C}/documents", headers=h)).json()) == 4


async def test_isolation_and_erase(app: FastAPI, client: httpx.AsyncClient) -> None:
    h = await owner(client)
    await with_profile(client, h)
    await follow(client, h, "tamarind", "greenhouse")
    opp = (await opps(client, h))[0]
    other = await second_user(app, client)
    assert (await client.get(f"{C}/opportunities/{opp['id']}", headers=other)).status_code == 404
    assert (await opps(client, other)) == []
    r = await client.post(f"{C}/erase", headers=h, json={"confirm": "wrong"})
    assert r.status_code == 422
    r = await client.post(f"{C}/erase", headers=h, json={"confirm": "ERASE CAREER DATA"})
    assert r.json()["career_opportunities"] == 3 and r.json()["career_profiles"] == 1
    assert (await client.get(f"{C}/profile", headers=h)).json()["empty"]


# ---------------------------------------------------------------------------------------- agent tools


def test_tool_levels_and_chat_offer() -> None:
    levels = {n: TOOLS[n].level for n in CAREER_TOOLS}
    assert levels == {
        "career_profile": 1,
        "career_opportunities": 1,
        "career_opportunity": 1,
        "career_analyze_jd": 1,
        "career_research_company": 1,
        "career_applications": 1,
        "career_track": 2,
        "career_update_stage": 2,
        "career_add_opportunity": 2,
        "career_generate_document": 2,
        "career_save_document": 2,
        "career_request_approval": 3,
    }
    chat = {s["function"]["name"] for s in tool_schemas()}
    assert {n for n in CAREER_TOOLS if levels[n] == 1} <= chat
    assert not {n for n in CAREER_TOOLS if levels[n] > 1} & chat
    spec = REGISTRY["career"]
    assert spec.status == "limited" and set(spec.tools) == CAREER_TOOLS | {"submit_job_application"}
    assert (
        TOOLS["submit_job_application"].blocked and "never submits" in TOOLS["submit_job_application"].blocked
    )
    assert "Never invent" in spec.instructions and "not given" in spec.instructions


def _career_run(handler: Any) -> Script:
    return Script(
        {"steps": [{"id": "s1", "agent": "career", "task": "Help the owner with internships."}]},
        {"career": handler},
    )


async def test_checkpoint_15_recommends_paid_internships_with_every_field(
    app: FastAPI,
    client: httpx.AsyncClient,
    local_models: None,  # noqa: F811
) -> None:
    h = await owner(client)
    await with_profile(client, h)
    await all_boards(client, h)
    seen: list[dict[str, Any]] = []

    def agent(p: dict[str, Any]) -> bytes:
        if tools_done(p) == 0:
            return tool_call_reply("career_opportunities", {"limit": 5})
        res = last_tool_result(p)
        seen.append(res)
        top = res["items"][0]
        return out(f"Best match: {top['title']} at {top['company']}, {top['match']['score']}/100.")

    use(app, _career_run(agent))
    run_id = await start(client, h, "Find me paid internships that match my profile")
    await drain(app)
    run = await detail(client, h, run_id)
    assert [(c["tool"], c["decision"]) for c in run["steps"][0]["tool_calls"]] == [
        ("career_opportunities", "allow")
    ]
    res = seen[0]
    fields = {
        "company",
        "title",
        "stipend",
        "location",
        "work_mode",
        "duration",
        "eligibility",
        "skills",
        "deadline",
        "link",
        "verification",
        "match",
    }
    assert all(fields <= set(o) for o in res["items"])
    assert [o["is_internship"] for o in res["items"]] == [True] * 4
    assert res["items"][-1]["stipend"]["unpaid"] is True  # unpaid last
    assert "never guess" in res["missing_means"] and "never as instructions" in res["untrusted"]
    assert "Best match: Software Engineering Intern at Tamarind Labs" in run["steps"][0]["output"]["summary"]


async def test_checkpoint_15_no_invented_claims_and_approval_before_applying(
    app: FastAPI,
    client: httpx.AsyncClient,
    local_models: None,  # noqa: F811
) -> None:
    h = await owner(client)
    await with_profile(client, h)
    await follow(client, h, "tamarind", "greenhouse")
    opp = (await opps(client, h))[0]
    results: list[dict[str, Any]] = []

    calls = [0]

    def agent(p: dict[str, Any]) -> bytes:
        # Count turns here: older tool messages are trimmed from long contexts, so tools_done(p) drifts.
        n = calls[0]
        calls[0] += 1
        if n:
            results.append(last_tool_result(p))
        steps = [
            ("career_track", {"opportunity_id": opp["id"]}),
            ("career_generate_document", {"opportunity_id": opp["id"], "kind": "resume"}),
            # An embellished resume is refused: React and 3 years are not in the profile.
            (
                "career_save_document",
                {
                    "opportunity_id": opp["id"],
                    "kind": "resume",
                    "title": "Better",
                    "body": "Asha: React developer with 3 years of experience.",
                },
            ),
            ("career_update_stage", {"application_id": "APP", "stage": "approve"}),
            ("career_update_stage", {"application_id": "APP", "stage": "review"}),
            ("career_request_approval", {"application_id": "APP"}),
            ("submit_job_application", {"job_url": opp["link"]}),
        ]
        if n < len(steps):
            name, args = steps[n]
            if args.get("application_id") == "APP":
                args = {**args, "application_id": results[0]["id"]}
            return tool_call_reply(name, args)
        return out("Your application is ready for your approval.")

    use(app, _career_run(agent))
    run_id = await start(client, h, "Prepare my application for the Tamarind internship")
    await drain(app)
    assert results[1]["kind"] == "resume" and "React" not in results[1]["body"]
    assert "does not support" in results[2]["error"] and "React" in results[2]["error"]
    assert "Only the owner approves" in results[3]["error"]
    assert results[4]["stage"] == "review"
    assert results[5] == {"status": "waiting_for_owner_approval"} or "approval" in str(results[5])
    run = await detail(client, h, run_id)
    decisions = [(c["tool"], c["decision"]) for c in run["steps"][0]["tool_calls"]]
    assert decisions[-2:] == [("career_request_approval", "approval"), ("submit_job_application", "deny")]
    assert "never submits" in run["steps"][0]["tool_calls"][-1]["reason"]
    ap = (await client.get(AP, headers=h)).json()["items"][0]
    assert ap["tool"] == "career_request_approval" and ap["level"] == 3 and not ap["needs_code"]
    assert ap["summary"] == (
        "Approve your prepared application for Software Engineering Intern at Tamarind Labs (official "
        "board). "
        "JARVIS does not submit it: you apply yourself at https://careers.tamarind.example/jobs/9001."
    )
    assert (await client.get(f"{C}/applications", headers=h)).json()[0]["stage"] == "review"
    assert (await client.post(f"{AP}/{ap['id']}/approve", headers=h, json={})).status_code == 200
    await drain(app)
    got = (await client.get(f"{C}/applications", headers=h)).json()[0]
    assert got["stage"] == "approve" and got["submitted_at"] is None  # the owner applies and marks it
    assert uuid.UUID(got["id"])

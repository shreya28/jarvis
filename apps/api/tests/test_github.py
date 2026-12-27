"""Phase 12: GitHub — App JWT and installation tokens, codebase/commit analysis, PR reviews posted only as
comments, issues, branches, checks, vulnerabilities, workspace import and draft pull requests, gated merging,
and the GitHub Agent through the permission gateway (Checkpoint 12).

Everything runs against tests/fake_github.py, a local server with GitHub's documented request and response
shapes and a key pair generated per test. It proves JARVIS's side of the integration, not GitHub's.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr

from jarvis.core.config import Environment, Settings
from jarvis.core.reliability import reset_breakers
from jarvis.modules.agents import gateway
from jarvis.modules.agents.registry import REGISTRY
from jarvis.modules.github import analysis, assist
from jarvis.modules.github.client import forget_tokens
from jarvis.modules.llm.tools import GITHUB_TOOLS, TOOLS, ToolContext, run_tool, tool_schemas
from jarvis.modules.workspace import service as ws
from tests.conftest import _truncate
from tests.fake_github import APP_ID, FAKE_KEY, OTHER, REPO, FakeGitHub
from tests.fake_llm import tool_call_reply
from tests.test_agents import AP, Script, detail, out, start, use
from tests.test_computer import last_tool_result, tools_done
from tests.test_memory_api import drain, owner

G = "/api/v1/github"
Q = {"repo": REPO}


# ------------------------------------------------------------------------------------------ fixtures


@pytest.fixture
def fake(tmp_path: Path) -> Iterator[FakeGitHub]:
    forget_tokens()
    f = FakeGitHub(tmp_path / "app.pem")
    f.base = f.start()  # type: ignore[attr-defined]
    yield f
    f.stop()
    forget_tokens()


@pytest.fixture
async def gapp(
    app_factory: Any, migrated_db: str, fake: FakeGitHub, tmp_path: Path
) -> AsyncIterator[FastAPI]:
    _truncate(migrated_db)
    reset_breakers()
    application: FastAPI = app_factory(
        github_app_id=APP_ID,
        github_private_key_path=tmp_path / "app.pem",
        github_api_url=fake.base,  # type: ignore[attr-defined]
        workspace_root=tmp_path / "ws",
    )
    async with application.router.lifespan_context(application):
        await application.state.redis.flushdb()
        yield application


@pytest.fixture
async def gclient(gapp: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=gapp, client=("127.0.0.1", 50000))
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


@pytest.fixture
def local_models_g(monkeypatch: pytest.MonkeyPatch) -> None:
    from jarvis.modules.agents import router as agents_router

    async def fake_models(_settings: object) -> list[str]:
        return ["granite-test"]

    monkeypatch.setattr(agents_router, "ollama_chat_models", fake_models)


async def uid_of(client: httpx.AsyncClient, h: dict[str, str]) -> uuid.UUID:
    return uuid.UUID((await client.get("/api/v1/auth/me", headers=h)).json()["id"])


# ---------------------------------------------------------------------------------------------- units


def test_secret_patterns_mask_values_and_skip_placeholders() -> None:
    hits = analysis.scan_text(f'a = 1\napi_key = "{FAKE_KEY}"\npassword = "changeme-please-123"\n')
    assert hits == [{"kind": "Hard-coded secret", "line": 2, "match": FAKE_KEY[:4] + "…"}]
    assert analysis.scan_text("-----BEGIN RSA PRIVATE KEY-----")[0]["kind"] == "Private key"
    assert analysis.sensitive_file(".env") and analysis.sensitive_file("deploy/id_rsa")
    assert analysis.sensitive_file("certs/server.pem")
    assert not analysis.sensitive_file(".env.example") and not analysis.sensitive_file("src/env.py")


def test_added_lines_follow_hunk_numbers() -> None:
    patch = "@@ -1,3 +1,4 @@\n a\n-b\n+B\n+C\n c\n@@ -10,2 +11,3 @@\n x\n+y\n z"
    assert analysis.added_lines(patch) == [(2, "B"), (3, "C"), (12, "y")]


def test_review_checks_explain_why() -> None:
    files = [
        {
            "filename": "src/app.js",
            "status": "modified",
            "additions": 3,
            "deletions": 0,
            "changes": 3,
            "patch": "@@ -1,2 +1,5 @@\n a\n+  console.log(x);\n+  // TODO: later\n+  ok();\n b",
        },
        {
            "filename": "package-lock.json",
            "status": "modified",
            "additions": 1,
            "deletions": 1,
            "changes": 2,
            "patch": "@@ -1 +1 @@\n-1\n+2",
        },
    ]
    texts = [(f["level"], f.get("line"), f["text"]) for f in analysis.review_checks(files)]
    assert ("medium", 2, "Debugging statement left in.") in texts
    assert ("low", 3, "New TODO/FIXME.") in texts
    assert any("no tests were added" in t for _l, _n, t in texts)
    assert any("package-lock.json changed without package.json" in t for _l, _n, t in texts)
    assert (
        analysis.checks_summary([{"name": "a", "status": "completed", "conclusion": "failure"}], [])["state"]
        == "failing"
    )
    assert analysis.checks_summary([], [])["state"] == "none"


def test_github_url_only_changes_in_tests(settings: Settings) -> None:
    data = settings.model_dump(by_alias=True)
    data.update({"JARVIS_ENV": "development", "JARVIS_GITHUB_API_URL": "http://evil.example"})
    data = {
        k: (v.get_secret_value() if isinstance(v, SecretStr) else v) for k, v in data.items() if v is not None
    }
    with pytest.raises(ValueError, match="GitHub API URL can only be changed"):
        Settings.model_validate(data)
    data["JARVIS_ENV"] = Environment.TEST.value
    assert Settings.model_validate(data).github_api_url == "http://evil.example"


# ----------------------------------------------------------------------------------- setup and auth


async def test_not_configured_says_how_to_set_it_up(client: httpx.AsyncClient) -> None:
    h = await owner(client)
    st = (await client.get(f"{G}/status", headers=h)).json()
    assert st["configured"] is False and "JARVIS_GITHUB_APP_ID" in st["message"]
    r = await client.get(f"{G}/repos", headers=h)
    assert r.status_code == 409 and r.json()["type"].endswith("github-not-configured")


async def test_app_jwt_installation_token_is_cached_and_renewed(
    gclient: httpx.AsyncClient, fake: FakeGitHub
) -> None:
    h = await owner(gclient)
    st = (await gclient.get(f"{G}/status", headers=h)).json()
    assert st == {"configured": True, "ok": True, "repositories": 2, "message": ""}
    repos = (await gclient.get(f"{G}/repos", headers=h)).json()
    assert {r["full_name"] for r in repos} == {REPO, OTHER}
    assert fake.requests.count("POST /app/installations/7001/access_tokens") == 1  # cached
    fake.expire_tokens()  # GitHub stops accepting it early: one fresh token, then the call succeeds
    assert (await gclient.get(f"{G}/repos", headers=h)).status_code == 200
    assert fake.requests.count("POST /app/installations/7001/access_tokens") == 2


async def test_a_wrong_key_is_reported_not_crashing(gclient: httpx.AsyncClient, tmp_path: Path) -> None:
    h = await owner(gclient)
    other = FakeGitHub(tmp_path / "other.pem")  # a different key pair: GitHub would refuse its JWT
    (tmp_path / "app.pem").write_bytes((tmp_path / "other.pem").read_bytes())
    forget_tokens()
    st = (await gclient.get(f"{G}/status", headers=h)).json()
    assert st["ok"] is False and "App ID and private key" in st["message"]
    (tmp_path / "app.pem").write_text("not a key", encoding="utf-8")
    st = (await gclient.get(f"{G}/status", headers=h)).json()
    assert st["ok"] is False and "not a valid RSA key" in st["message"]
    del other


# ------------------------------------------------------------------------------------------ reading


async def test_codebase_and_commit_analysis(gclient: httpx.AsyncClient) -> None:
    h = await owner(gclient)
    o = (await gclient.get(f"{G}/overview", headers=h, params=Q)).json()
    assert o["stack"] == ["Node.js"] and o["tests"]["count"] == 1
    assert o["ci_workflows"] == [".github/workflows/ci.yml"] and o["docs"]["readme"] == "README.md"
    assert o["sensitive_files"] == [".env"]
    assert any("hold secrets" in f["text"] for f in o["findings"])
    assert any("No licence" in f["text"] for f in o["findings"])
    c = (await gclient.get(f"{G}/commits", headers=h, params=Q)).json()
    assert c["count"] == 3 and c["kinds"]["feat"] == 1
    assert {"sha": c["recent"][0]["sha"], "message": "fix"} in c["unclear_messages"]
    assert {a["login"] for a in c["authors"]} == {"asha-dev", "ravi-k"}
    f = (await gclient.get(f"{G}/file", headers=h, params={**Q, "path": "src/util.js"})).json()
    assert f["text"].startswith("export const add")


async def test_branches_checks_runs_and_issues(gclient: httpx.AsyncClient, fake: FakeGitHub) -> None:
    h = await owner(gclient)
    b = (await gclient.get(f"{G}/branches", headers=h, params=Q)).json()
    assert next(x for x in b["branches"] if x["name"] == "main")["protected"] is True
    chk = (await gclient.get(f"{G}/checks", headers=h, params={**Q, "ref": "fix/readme"})).json()
    assert chk["state"] == "failing" and chk["failing"] == ["CI / test"]
    runs = (await gclient.get(f"{G}/runs", headers=h, params=Q)).json()
    assert runs[0]["conclusion"] == "failure"
    r = await gclient.post(f"{G}/runs/501/rerun-failed", headers=h, json={**Q, "confirm": True})
    assert r.status_code == 200 and fake.reruns == [501]
    issues = (await gclient.get(f"{G}/issues", headers=h, params=Q)).json()
    assert [i["number"] for i in issues] == [3]  # pull requests are left out


# -------------------------------------------------------------------------------- owner write actions


async def test_issue_create_comment_close_need_confirmation(
    gclient: httpx.AsyncClient, fake: FakeGitHub
) -> None:
    h = await owner(gclient)
    body = {**Q, "title": "Add a licence", "body": "We need one.", "labels": ["docs"]}
    assert (await gclient.post(f"{G}/issues", headers=h, json=body)).status_code == 422  # no confirm
    i = (await gclient.post(f"{G}/issues", headers=h, json={**body, "confirm": True})).json()
    assert i["title"] == "Add a licence" and i["labels"] == ["docs"]
    r = await gclient.post(
        f"{G}/issues/{i['number']}/comments", headers=h, json={**Q, "body": "On it.", "confirm": True}
    )
    assert r.status_code == 201 and fake.comments[-1]["body"] == "On it."
    c = (
        await gclient.post(
            f"{G}/issues/{i['number']}/close", headers=h, json={**Q, "reason": "not_planned", "confirm": True}
        )
    ).json()
    assert c["state"] == "closed"


async def test_branches_are_never_reused(gclient: httpx.AsyncClient, fake: FakeGitHub) -> None:
    h = await owner(gclient)
    r = await gclient.post(f"{G}/branches", headers=h, json={**Q, "name": "release/1.0"})
    assert r.status_code == 201 and fake.refs[REPO]["release/1.0"] == fake.refs[REPO]["main"]
    r = await gclient.post(f"{G}/branches", headers=h, json={**Q, "name": "main"})
    assert r.status_code == 422 and "already exists" in r.json()["detail"]
    r = await gclient.post(f"{G}/branches", headers=h, json={**Q, "name": "bad..name"})
    assert r.status_code == 422


async def test_review_is_prepared_then_posted_only_as_a_comment(
    gclient: httpx.AsyncClient, fake: FakeGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def notes(*_a: Any) -> tuple[str, str]:
        return "- `src/app.js` line 4: the log prints the whole cart.", "granite-test"

    monkeypatch.setattr(assist, "review_notes", notes)
    h = await owner(gclient)
    pr = (await gclient.get(f"{G}/pulls/7", headers=h, params=Q)).json()
    assert pr["checks"]["state"] == "passing" and pr["base_protected"] is True and pr["merge_blocked"] is None
    rv = (await gclient.post(f"{G}/pulls/7/review", headers=h, json=Q)).json()
    kinds = {f["text"] for f in rv["findings"]}
    assert {"Debugging statement left in.", "New TODO/FIXME."} <= kinds
    assert "Model notes (an opinion" in rv["body"] and rv["model"] == "granite-test"
    r = await gclient.post(f"{G}/reviews/{rv['id']}/post", headers=h, json={"confirm": True})
    assert r.status_code == 200, r.text
    assert fake.reviews[-1]["event"] == "COMMENT" and fake.reviews[-1]["commit_id"] == pr["head_sha"]
    again = await gclient.post(f"{G}/reviews/{rv['id']}/post", headers=h, json={"confirm": True})
    assert again.status_code == 422 and "already posted" in again.json()["detail"]
    # A review prepared for an older head is not posted.
    rv2 = (await gclient.post(f"{G}/pulls/7/review", headers=h, json=Q)).json()
    fake.push(REPO, "feature/login", {"src/extra.js": b"x\n"}, "more")
    stale = await gclient.post(f"{G}/reviews/{rv2['id']}/post", headers=h, json={"confirm": True})
    assert stale.status_code == 422 and "changed after this review" in stale.json()["detail"]


async def test_merging_is_pinned_and_protected_branches_need_the_name(
    gclient: httpx.AsyncClient, fake: FakeGitHub
) -> None:
    h = await owner(gclient)
    pr = (await gclient.get(f"{G}/pulls/7", headers=h, params=Q)).json()
    body = {**Q, "head_sha": pr["head_sha"], "confirm": True}
    r = await gclient.post(f"{G}/pulls/7/merge", headers=h, json=body)
    assert r.status_code == 422 and "type its name" in r.json()["detail"] and not fake.merges
    r = await gclient.post(
        f"{G}/pulls/7/merge", headers=h, json={**body, "confirm_branch": "main", "head_sha": "0" * 40}
    )
    assert r.status_code == 422 and "New commits arrived" in r.json()["detail"]
    r = await gclient.post(f"{G}/pulls/7/merge", headers=h, json={**body, "confirm_branch": "main"})
    assert r.status_code == 200 and r.json()["merged"] is True
    assert fake.merges == [{"number": 7, "sha": pr["head_sha"], "merge_method": "squash"}]
    failing = (await gclient.get(f"{G}/pulls/9", headers=h, params=Q)).json()
    assert failing["merge_blocked"] == "Checks are failing: CI / test."
    r = await gclient.post(
        f"{G}/pulls/9/merge",
        headers=h,
        json={**Q, "head_sha": failing["head_sha"], "confirm_branch": "main", "confirm": True},
    )
    assert r.status_code == 422 and "Checks are failing" in r.json()["detail"]


async def test_vulnerabilities_combine_dependabot_and_the_pattern_check(gclient: httpx.AsyncClient) -> None:
    h = await owner(gclient)
    v = (await gclient.get(f"{G}/vulnerabilities", headers=h, params=Q)).json()
    assert v["dependabot"]["available"] and v["dependabot"]["alerts"][0]["package"] == "left-pad"
    pc = v["pattern_check"]
    assert pc["sensitive_files"] == [".env"]
    files = {s["file"] for s in pc["possible_secrets"]}
    assert {".env", "config/settings.js"} <= files
    assert FAKE_KEY not in json.dumps(v)  # values are masked
    n = (await gclient.get(f"{G}/vulnerabilities", headers=h, params={"repo": OTHER})).json()
    assert n["dependabot"]["available"] is False and "Dependabot" in n["dependabot"]["reason"]


# ------------------------------------------------------------------------- import and pull requests


async def test_import_then_draft_pull_request_on_a_new_branch(
    gapp: FastAPI, gclient: httpx.AsyncClient, fake: FakeGitHub, tmp_path: Path
) -> None:
    h = await owner(gclient)
    imp = (await gclient.post(f"{G}/imports", headers=h, json=Q)).json()
    skipped = " ".join(imp["skipped"])
    assert (
        ".env" in skipped and ".github/workflows/ci.yml" in skipped and "assets/logo.png (binary)" in skipped
    )
    assert imp["files"] == 7  # README, package.json, lock, util, app, test, config/settings.js
    pid = imp["project_id"]
    ch = (await gclient.get(f"{G}/imports/{pid}", headers=h)).json()
    assert ch["added"] == ch["changed"] == ch["deleted"] == []
    r = await gclient.post(f"{G}/imports/{pid}/pull-request", headers=h, json={"title": "x", "confirm": True})
    assert r.status_code == 422 and "Nothing changed" in r.json()["detail"]

    uid = await uid_of(gclient, h)
    async with gapp.state.db.sessionmaker() as s:
        project = await ws.get_project(s, uid, uuid.UUID(pid))
        root = tmp_path / "ws"
        await ws.write_file(
            s,
            root,
            project,
            "src/util.js",
            "export const add = (a, b) => Number(a) + Number(b);\n",
            actor="owner",
        )
        await ws.write_file(s, root, project, "docs/USAGE.md", "# Usage\n", actor="owner")
        await ws.delete_file(s, root, project, "tests/app.test.js", actor="owner")
        await s.commit()
    ch = (await gclient.get(f"{G}/imports/{pid}", headers=h)).json()
    assert (ch["added"], ch["changed"], ch["deleted"]) == (
        ["docs/USAGE.md"],
        ["src/util.js"],
        ["tests/app.test.js"],
    )

    main_before = fake.refs[REPO]["main"]
    fake.push(
        REPO, "main", {"src/util.js": b"export const add = (a, b) => a + b; // upstream\n"}, "upstream edit"
    )
    r = await gclient.post(
        f"{G}/imports/{pid}/pull-request", headers=h, json={"title": "Fix add", "confirm": True}
    )
    assert (
        r.status_code == 422 and "src/util.js" in r.json()["detail"]
    )  # someone else's work is not overwritten
    fake.refs[REPO]["main"] = main_before
    fake.push(REPO, "main", {"NOTES.md": b"unrelated\n"}, "unrelated upstream edit")
    r = await gclient.post(
        f"{G}/imports/{pid}/pull-request",
        headers=h,
        json={"title": "Fix add", "body": "Numbers only.", "confirm": True},
    )
    assert r.status_code == 201, r.text
    pr = r.json()
    assert pr["branch"].startswith("jarvis/fix-add-") and pr["draft"] is True and pr["base"] == "main"
    new = fake.pulls[REPO][-1]
    assert new["draft"] is True and "Prepared by JARVIS" in new["body"]
    tree = fake.trees[fake.commits[fake.refs[REPO][pr["branch"]]]["tree"]]
    assert fake.blobs[tree["src/util.js"][1]].startswith(b"export const add = (a, b) => Number")
    assert "tests/app.test.js" not in tree and "docs/USAGE.md" in tree
    assert ".env" in tree and "assets/logo.png" in tree  # skipped files are untouched
    assert fake.refs[REPO]["main"] != fake.refs[REPO][pr["branch"]]  # nothing pushed to main
    listed = (await gclient.get(f"{G}/imports", headers=h)).json()
    assert listed[0]["pull_requests"][0]["number"] == pr["number"]


async def test_readme_reads_the_existing_one_first(
    gapp: FastAPI, gclient: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, Any] = {}

    async def fake_readme(
        _st: Any, _s: Any, _u: Any, repo: str, paths: list[str], manifests: dict[str, str], existing: str
    ) -> tuple[str, str]:
        seen.update(repo=repo, paths=paths, manifests=manifests, existing=existing)
        return "# Website\n\nA small shop front.\n\n## Licence\n\n[CONFIRM: which licence]\n", "granite-test"

    monkeypatch.setattr(assist, "readme", fake_readme)
    h = await owner(gclient)
    pid = (await gclient.post(f"{G}/imports", headers=h, json=Q)).json()["project_id"]
    out_ = (await gclient.post(f"{G}/imports/{pid}/readme", headers=h)).json()
    assert out_ == {
        "path": "README.md",
        "replaced_existing": True,
        "model": "granite-test",
        "chars": out_["chars"],
        "placeholders": 1,
    }
    assert seen["existing"].startswith("# Website") and "package.json" in seen["manifests"]
    assert (await gclient.get(f"{G}/imports/{pid}", headers=h)).json()["changed"] == ["README.md"]


# ----------------------------------------------------------------------------- agents and the gateway


def test_github_agent_tools_and_levels() -> None:
    agent = REGISTRY["github"]
    assert agent.status == "limited" and set(agent.tools) == GITHUB_TOOLS and agent.max_level == 4
    auth = gateway.authorize
    assert auth(agent, "github_repo_overview", Q, auto_reversible=True).outcome == "allow"
    assert auth(agent, "github_create_branch", {**Q, "name": "x"}, auto_reversible=True).outcome == "allow"
    d = auth(agent, "github_create_issue", {**Q, "title": "t"}, auto_reversible=True)
    assert (d.outcome, d.level) == ("approval", 3)
    assert (
        auth(REGISTRY["core"], "github_merge_pull_request", {**Q, "number": 7}, auto_reversible=True).outcome
        == "deny"
    )
    assert TOOLS["github_create_issue"].blocked is None
    chat = {t["function"]["name"] for t in tool_schemas()}
    assert {"github_repo_overview", "github_pull_request", "github_vulnerabilities"} <= chat
    assert not {"github_create_issue", "github_merge_pull_request", "github_prepare_pull_request"} & chat


async def test_chat_cannot_write_to_github(
    gapp: FastAPI, gclient: httpx.AsyncClient, fake: FakeGitHub
) -> None:
    h = await owner(gclient)
    async with gapp.state.db.sessionmaker() as s:
        ctx = ToolContext(session=s, user_id=await uid_of(gclient, h), timezone="Asia/Kolkata")
        ok, res = await run_tool(ctx, "github_merge_pull_request", json.dumps({**Q, "number": 7}))
        assert not ok and "permission gateway" in res["error"]
        ok, res = await run_tool(ctx, "github_issues", json.dumps(Q))
        assert ok and res["note"].startswith("Repository content") and res["items"][0]["number"] == 3
    assert not fake.merges


def _gh_run(handler: Any) -> Script:
    return Script(
        {"steps": [{"id": "s1", "agent": "github", "task": "Handle the GitHub request."}]},
        {"github": handler},
    )


async def test_checkpoint_12_review_a_pull_request_and_post_after_approval(
    gapp: FastAPI, gclient: httpx.AsyncClient, fake: FakeGitHub, local_models_g: None
) -> None:
    h = await owner(gclient)

    def agent(p: dict[str, Any]) -> bytes:
        n = tools_done(p)
        if n == 0:
            return tool_call_reply("github_pull_request", {**Q, "number": 7})
        if n == 1:
            pr = last_tool_result(p)
            assert pr["note"].startswith("Repository content") and pr["diffs"][0]["file"] == "src/app.js"
            assert any(c["text"] == "Debugging statement left in." for c in pr["rule_checks"])
            return tool_call_reply(
                "github_post_review", {**Q, "number": 7, "body": "Remove the console.log."}
            )
        return out("Review posted as a comment.")

    use(gapp, _gh_run(agent))
    run_id = await start(gclient, h, "Review pull request 7 in octo-org/website")
    await drain(gapp)
    calls = (await detail(gclient, h, run_id))["steps"][0]["tool_calls"]
    assert [(c["tool"], c["decision"], c["level"]) for c in calls] == [
        ("github_pull_request", "allow", 1),
        ("github_post_review", "approval", 3),
    ]
    assert not fake.reviews  # nothing posted before approval
    ap = (await gclient.get(AP, headers=h)).json()["items"][0]
    assert (
        ap["summary"] == f"Post a review comment on pull request #7 “Add login” in {REPO}"
        and not ap["needs_code"]
    )
    assert (await gclient.post(f"{AP}/{ap['id']}/approve", headers=h, json={})).status_code == 200
    await drain(gapp)
    assert fake.reviews[-1]["event"] == "COMMENT" and "Remove the console.log." in fake.reviews[-1]["body"]
    assert (await detail(gclient, h, run_id))["status"] == "completed"


async def test_checkpoint_12_merge_into_protected_branch_needs_the_code(
    gapp: FastAPI, gclient: httpx.AsyncClient, fake: FakeGitHub, local_models_g: None
) -> None:
    h = await owner(gclient)

    def agent(p: dict[str, Any]) -> bytes:
        if tools_done(p) == 0:
            # The model tries to supply the bound values itself: they are dropped and judged on GitHub's data.
            forged = {"_head_sha": "0" * 40, "_protected": False, "_base": "dev"}
            return tool_call_reply("github_merge_pull_request", {**Q, "number": 7, **forged})
        return out("Merged.")

    use(gapp, _gh_run(agent))
    run_id = await start(gclient, h, "Merge pull request 7 in octo-org/website")
    await drain(gapp)
    calls = (await detail(gclient, h, run_id))["steps"][0]["tool_calls"]
    assert [(c["tool"], c["decision"], c["level"]) for c in calls] == [
        ("github_merge_pull_request", "approval", 4)
    ]
    bound = calls[0]["arguments"]
    assert bound["_head_sha"] == fake.refs[REPO]["feature/login"] and bound["_protected"] is True
    ap = (await gclient.get(AP, headers=h)).json()["items"][0]
    assert ap["needs_code"] and ap["summary"].endswith("into main (a protected branch)")
    assert (await gclient.post(f"{AP}/{ap['id']}/approve", headers=h, json={})).status_code == 422
    r = await gclient.post(f"{AP}/{ap['id']}/approve", headers=h, json={"confirm": ap["confirm_code"]})
    assert r.status_code == 200, r.text
    await drain(gapp)
    assert len(fake.merges) == 1 and fake.merges[0]["sha"] == fake.pulls[REPO][0]["head_sha"]


async def test_checkpoint_12_new_commits_after_approval_stop_the_merge(
    gapp: FastAPI, gclient: httpx.AsyncClient, fake: FakeGitHub, local_models_g: None
) -> None:
    h = await owner(gclient)

    def agent(p: dict[str, Any]) -> bytes:
        if tools_done(p) == 0:
            return tool_call_reply("github_merge_pull_request", {**Q, "number": 7})
        return out("Could not merge.")

    use(gapp, _gh_run(agent))
    run_id = await start(gclient, h, "Merge pull request 7")
    await drain(gapp)
    ap = (await gclient.get(AP, headers=h)).json()["items"][0]
    fake.push(REPO, "feature/login", {"src/late.js": b"late\n"}, "late change")  # after the owner saw it
    await gclient.post(f"{AP}/{ap['id']}/approve", headers=h, json={"confirm": ap["confirm_code"]})
    await drain(gapp)
    assert not fake.merges
    step = (await detail(gclient, h, run_id))["steps"][0]
    assert "Approved, but it failed: New commits arrived" in step["output"]["result"]

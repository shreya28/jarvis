"""Phase 8: the collaborative workspace (ADR 0009).

Covers safe paths, the three-way merge, versioned file operations with conflict detection, edits made
outside JARVIS, the allow-listed command runner (isolation from the JARVIS repo and its secrets, timeouts),
the sandboxed preview, the live project socket, and agents working on project files through the gateway.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from jarvis.modules.agents import router as agents_router
from jarvis.modules.workspace.commands import CommandRefused, RunnerConfig, minimal_env, parse
from jarvis.modules.workspace.merge import merge3
from jarvis.modules.workspace.paths import PathError, clean_path, resolve
from tests.conftest import STRONG_PASSWORD, _test_settings
from tests.fake_llm import tool_call_reply
from tests.test_agents import Script, detail, out, second_user, use, used_tool
from tests.test_memory_api import bearer, drain, owner, problem

W = "/api/v1/workspace"


@pytest.fixture
def local_models(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake(_settings: object) -> list[str]:
        return ["granite-test"]

    monkeypatch.setattr(agents_router, "ollama_chat_models", fake)


async def project(
    client: httpx.AsyncClient, h: dict[str, str], template: str = "blank", name: str = "Demo"
) -> str:
    r = await client.post(f"{W}/projects", headers=h, json={"name": name, "template": template})
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


async def save(
    client: httpx.AsyncClient,
    h: dict[str, str],
    pid: str,
    path: str,
    content: str,
    base: int | None = None,
    **kw: Any,
) -> httpx.Response:
    return await client.put(
        f"{W}/projects/{pid}/file",
        headers=h,
        json={"path": path, "content": content, "base_version": base, **kw},
    )


async def read(client: httpx.AsyncClient, h: dict[str, str], pid: str, path: str) -> dict[str, Any]:
    r = await client.get(f"{W}/projects/{pid}/file", headers=h, params={"path": path})
    assert r.status_code == 200, r.text
    return r.json()  # type: ignore[no-any-return]


def folder(app: FastAPI, pid: str) -> Path:
    return Path(app.state.settings.effective_workspace_root) / pid


async def run(
    client: httpx.AsyncClient, h: dict[str, str], pid: str, command: str, app: FastAPI
) -> dict[str, Any]:
    r = await client.post(f"{W}/projects/{pid}/commands", headers=h, json={"command": command})
    assert r.status_code == 202, r.text
    await drain(app)
    r = await client.get(f"{W}/projects/{pid}/commands/{r.json()['id']}", headers=h)
    return r.json()  # type: ignore[no-any-return]


# ------------------------------------------------------------------------------------------ paths


@pytest.mark.parametrize("good", ["a.py", "src/app.py", "docs\\guide.md", "./notes/x y (1).txt"])
def test_clean_path_accepts_normal_paths(good: str) -> None:
    assert "/" not in clean_path(good) or not clean_path(good).startswith("/")


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "/etc/passwd",
        "C:\\Windows\\win.ini",
        "../x",
        "a/../../x",
        "~/x",
        ".env",
        "src/.git/config",
        "node_modules/x.js",
        "CON.txt",
        "nul",
        "a|b",
        "a:b",
        "x" * 401,
    ],
)
def test_clean_path_refuses_escapes_and_reserved_names(bad: str) -> None:
    with pytest.raises(PathError):
        clean_path(bad)


def test_resolve_refuses_links(tmp_path: Path) -> None:
    base = tmp_path / "p"
    base.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        (base / "link").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("creating symlinks needs extra rights on this Windows account")
    with pytest.raises(PathError):
        resolve(base, "link/secret.txt")


# ------------------------------------------------------------------------------------------ merge


def test_merge_takes_both_sides_when_they_do_not_overlap() -> None:
    base = "a\nb\nc\nd\ne\n"
    result = merge3(base, "A\nb\nc\nd\ne\n", "a\nb\nc\nd\nE\n")
    assert result.clean and result.text == "A\nb\nc\nd\nE\n"


def test_merge_marks_overlapping_changes() -> None:
    result = merge3("a\nb\nc\n", "a\nX\nc\n", "a\nY\nc\n", theirs_label="coding")
    assert result.conflicts == 1
    assert result.text == "a\n<<<<<<< yours\nX\n=======\nY\n>>>>>>> coding\nc\n"


def test_merge_shortcuts() -> None:
    assert merge3("a\n", "a\n", "b\n").text == "b\n"
    assert merge3("a\n", "b\n", "a\n").text == "b\n"
    assert merge3("a\n", "b\n", "b\n").text == "b\n"
    assert merge3("x\n", "x\ny\n", "w\nx\n").text == "w\nx\ny\n"


# ------------------------------------------------------------------------------------------ files


async def test_templates_files_versions_and_history(app: FastAPI, client: httpx.AsyncClient) -> None:
    h = await owner(client)
    pid = await project(client, h, "python")
    files = (await client.get(f"{W}/projects/{pid}/files", headers=h)).json()
    assert sorted(f["path"] for f in files) == ["README.md", "app.py", "test_app.py"]
    assert all(f["version"] == 1 and f["text"] for f in files)
    app_py = await read(client, h, pid, "app.py")
    assert app_py["language"] == "python" and "Hello from Demo" in app_py["content"]

    r = await save(client, h, pid, "app.py", app_py["content"] + "# edited\n", base=1)
    assert r.status_code == 200 and r.json() == {"path": "app.py", "version": 2, "operation": "edited"}
    hist = (await client.get(f"{W}/projects/{pid}/history", headers=h, params={"path": "app.py"})).json()
    assert [v["version"] for v in hist] == [2, 1] and hist[0]["actor"] == "owner"
    d = (
        await client.get(f"{W}/projects/{pid}/diff", headers=h, params={"path": "app.py", "version": 2})
    ).json()
    assert d["added"] == 1 and d["removed"] == 0 and "+# edited" in d["diff"]

    # Saving identical content makes no new version.
    same = await save(client, h, pid, "app.py", app_py["content"] + "# edited\n", base=2)
    assert same.json()["version"] == 2


async def test_concurrent_edit_returns_a_merge(app: FastAPI, client: httpx.AsyncClient) -> None:
    h = await owner(client)
    pid = await project(client, h)
    assert (
        await save(client, h, pid, "plan.md", "# Plan\nstep one\nstep two\nstep three\n")
    ).status_code == 200
    # Another device saves first (based on v1)...
    assert (
        await save(client, h, pid, "plan.md", "# Plan\nstep one\nstep two\nstep 3\n", base=1)
    ).status_code == 200
    # ...then this editor, also based on v1, changes a different line: a clean merge is offered.
    r = await save(client, h, pid, "plan.md", "# Big plan\nstep one\nstep two\nstep three\n", base=1)
    assert r.status_code == 409
    body = r.json()
    assert body["code"] == "edit-conflict" and body["conflicts"] == 0 and body["current_version"] == 2
    assert body["merged"] == "# Big plan\nstep one\nstep two\nstep 3\n"
    assert (
        await save(client, h, pid, "plan.md", body["merged"], base=body["current_version"])
    ).status_code == 200
    # Same line changed on both sides: a conflict with markers, nothing saved.
    r = await save(client, h, pid, "plan.md", "# Huge plan\nstep one\nstep two\nstep 3\n", base=2)
    assert r.status_code == 409 and r.json()["conflicts"] == 1 and "<<<<<<< yours" in r.json()["merged"]
    assert (await read(client, h, pid, "plan.md"))["version"] == 3


async def test_create_rename_delete_restore(app: FastAPI, client: httpx.AsyncClient) -> None:
    h = await owner(client)
    pid = await project(client, h)
    assert (await save(client, h, pid, "a.txt", "hello\n", create=True)).status_code == 200
    assert (await save(client, h, pid, "a.txt", "again\n", create=True)).status_code == 409
    r = await client.post(f"{W}/projects/{pid}/rename", headers=h, json={"from": "a.txt", "to": "docs/b.txt"})
    assert r.status_code == 200, r.text
    assert not (folder(app, pid) / "a.txt").exists() and (folder(app, pid) / "docs" / "b.txt").is_file()

    r = await client.delete(f"{W}/projects/{pid}/file", headers=h, params={"path": "docs/b.txt"})
    assert r.status_code == 200 and r.json()["operation"] == "deleted"
    assert not (folder(app, pid) / "docs").exists()  # empty folders are tidied up
    r = await client.post(f"{W}/projects/{pid}/restore", headers=h, json={"path": "docs/b.txt", "version": 1})
    assert r.status_code == 200 and r.json()["operation"] == "restored"
    assert (await read(client, h, pid, "docs/b.txt"))["content"] == "hello\n"

    timeline = (await client.get(f"{W}/projects/{pid}/timeline", headers=h)).json()["items"]
    ops = [(i["path"], i["operation"]) for i in timeline if i["kind"] == "file"]
    assert (
        ("docs/b.txt", "restored") in ops and ("a.txt", "deleted") in ops and ("docs/b.txt", "deleted") in ops
    )


async def test_edits_outside_jarvis_are_recorded_not_lost(app: FastAPI, client: httpx.AsyncClient) -> None:
    h = await owner(client)
    pid = await project(client, h)
    await save(client, h, pid, "n.md", "one\n")
    (folder(app, pid) / "n.md").write_text("one\ntwo (typed in Notepad)\n", encoding="utf-8")
    (folder(app, pid) / "extra.md").write_text("new\n", encoding="utf-8")
    # The editor still thinks v1 is current: its save becomes a merge instead of overwriting the outside edit.
    r = await save(client, h, pid, "n.md", "zero\none\n", base=1)
    assert r.status_code == 409 and r.json()["changed_by"] == "external"
    # Notepad-style CRLF line endings do not turn the merge into a conflict; the file keeps its style.
    assert r.json()["conflicts"] == 0
    assert r.json()["merged"].replace("\r\n", "\n") == "zero\none\ntwo (typed in Notepad)\n"
    changed = (await client.post(f"{W}/projects/{pid}/rescan", headers=h)).json()["changed"]
    assert changed == [{"path": "extra.md", "operation": "created", "version": 1}]


async def test_paths_limits_and_ownership(app: FastAPI, client: httpx.AsyncClient) -> None:
    h = await owner(client)
    pid = await project(client, h)
    for bad in ("../escape.txt", "/abs.txt", ".env", "C:/x.txt"):
        r = await save(client, h, pid, bad, "x")
        assert r.status_code == 400 and problem(r) == "workspace-error", bad
    assert not (folder(app, pid).parent / "escape.txt").exists()
    big = await save(client, h, pid, "big.txt", "x" * (1024 * 1024 + 1))
    assert big.status_code in (400, 422)
    (folder(app, pid) / "bin.dat").write_bytes(b"\x00\x01\x02")
    r = await client.get(f"{W}/projects/{pid}/file", headers=h, params={"path": "bin.dat"})
    assert r.status_code == 400 and "not a text file" in r.json()["detail"]

    other = await second_user(app, client)
    assert (await client.get(f"{W}/projects/{pid}/files", headers=other)).status_code == 404
    assert (await save(client, other, pid, "x.txt", "x")).status_code == 404
    assert (await client.get(f"{W}/projects", headers=other)).json() == []


async def test_search_and_delete_project(app: FastAPI, client: httpx.AsyncClient) -> None:
    h = await owner(client)
    pid = await project(client, h, "python")
    hits = (await client.get(f"{W}/projects/{pid}/search", headers=h, params={"q": "hello from"})).json()[
        "matches"
    ]
    assert hits == [{"path": "app.py", "line": 2, "text": 'print("Hello from Demo")'}]
    assert (await client.delete(f"{W}/projects/{pid}", headers=h)).status_code == 204
    assert not folder(app, pid).exists()
    assert (await client.get(f"{W}/projects/{pid}", headers=h)).status_code == 404


# --------------------------------------------------------------------------------------- commands


CFG = RunnerConfig(root=Path("."), python="python")


@pytest.mark.parametrize(
    "command",
    [
        "rm -rf .",
        "del x",
        "powershell -c x",
        "cmd /c dir",
        "python a.py | more",
        "python a.py > out.txt",
        "pytest && git push",
        "echo $HOME",
        "npm install left-pad",
        "npx something",
        "git push",
        "git clone x",
        "git -c core.pager=x log",
        "git log --output=../x",
        "python C:/Windows/x.py",
        "python ../other.py",
        "curl http://example.com",
    ],
)
def test_command_allow_list_refuses(command: str) -> None:
    with pytest.raises(CommandRefused):
        parse(command, CFG)


def test_command_allow_list_maps_programs() -> None:
    assert parse("pytest -q", CFG).argv == ["python", "-m", "pytest", "-q"]
    assert parse("python app.py --name 'A B'", CFG).argv == ["python", "app.py", "--name", "A B"]
    assert parse("ls src", CFG).builtin == "ls"
    assert parse("type a.txt", CFG).builtin == "cat"


def test_command_environment_has_no_secrets(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("JARVIS_SECRET_KEY", "s3cret")
    monkeypatch.setenv("GEMINI_API_KEY", "key")
    monkeypatch.setenv("GITHUB_TOKEN", "tok")
    env = minimal_env(RunnerConfig(root=tmp_path))
    assert not [k for k in env if "JARVIS" in k or "KEY" in k or "TOKEN" in k or "SECRET" in k]
    assert env["GIT_CEILING_DIRECTORIES"] == str(tmp_path.resolve())


async def test_commands_run_stream_and_record_changes(app: FastAPI, client: httpx.AsyncClient) -> None:
    h = await owner(client)
    pid = await project(client, h, "python")
    result = await run(client, h, pid, "pytest -q -p no:cacheprovider", app)
    assert result["status"] == "succeeded" and result["exit_code"] == 0, result["output"]
    assert "1 passed" in result["output"]

    await save(client, h, pid, "make.py", "open('made.txt', 'w').write('made by a command')\n")
    result = await run(client, h, pid, "python make.py", app)
    assert result["status"] == "succeeded", result["output"]
    timeline = (await client.get(f"{W}/projects/{pid}/timeline", headers=h)).json()["items"]
    made = [i for i in timeline if i["kind"] == "file" and i["path"] == "made.txt"]
    assert made and made[0]["actor"] == "command" and made[0]["command_id"] == result["id"]

    await save(
        client,
        h,
        pid,
        "env.py",
        "import os\nprint(sorted(k for k in os.environ if 'JARVIS' in k or 'KEY' in k))\n",
    )
    result = await run(client, h, pid, "python env.py", app)
    assert result["output"].strip() == "[]"  # no JARVIS settings or API keys reach project code

    refused = await run(client, h, pid, "python app.py && del app.py", app)
    assert refused["status"] == "refused" and "chaining" in refused["output"]
    ls = await run(client, h, pid, "ls", app)
    assert ls["status"] == "succeeded" and "app.py" in ls["output"]


async def test_git_never_reaches_the_jarvis_repository(app: FastAPI, client: httpx.AsyncClient) -> None:
    h = await owner(client)
    pid = await project(client, h, "python")
    status = await run(client, h, pid, "git status", app)
    if "not installed" in status["output"]:
        pytest.skip("git is not installed")
    assert status["status"] == "failed" and "not a git repository" in status["output"].lower()
    assert (await run(client, h, pid, "git init", app))["status"] == "succeeded"
    assert (await run(client, h, pid, "git add app.py", app))["status"] == "succeeded"
    committed = await run(client, h, pid, "git commit -m first", app)
    assert committed["status"] == "succeeded", committed["output"]
    files = [f["path"] for f in (await client.get(f"{W}/projects/{pid}/files", headers=h)).json()]
    assert not any(f.startswith(".git") for f in files)


async def test_commands_time_out_and_are_killed(app: FastAPI, client: httpx.AsyncClient) -> None:
    app.state.settings = app.state.settings.model_copy(update={"workspace_command_timeout": 5})
    h = await owner(client)
    pid = await project(client, h)
    await save(client, h, pid, "sleep.py", "import time\nprint('start', flush=True)\ntime.sleep(60)\n")
    result = await run(client, h, pid, "python sleep.py", app)
    assert result["status"] == "timed_out" and result["exit_code"] is None
    assert "start" in result["output"] and "Stopped after 5 s" in result["output"]
    assert result["duration_ms"] < 30_000


# ---------------------------------------------------------------------------------------- preview


async def test_preview_is_sandboxed_and_scoped(app: FastAPI, client: httpx.AsyncClient) -> None:
    h = await owner(client)
    pid = await project(client, h, "web")
    base = (await client.post(f"{W}/projects/{pid}/preview-token", headers=h)).json()["base"]
    r = await client.get(base + "index.html")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    assert r.headers["x-frame-options"] == "SAMEORIGIN"  # framable by the JARVIS page only
    csp = r.headers["content-security-policy"]
    assert (
        csp.startswith("sandbox allow-scripts")
        and "connect-src 'none'" in csp
        and "allow-same-origin" not in csp
    )
    assert (
        (await client.get(base + "app.js"))
        .headers["content-type"]
        .startswith(("application/javascript", "text/javascript"))
    )
    assert (await client.get(base + "../../../pyproject.toml")).status_code == 404
    assert (
        await client.get(base.replace(base.split("/")[-2], "bad-token") + "index.html")
    ).status_code == 401
    # An access token is not a preview token.
    access = h["Authorization"].split()[1]
    assert (await client.get(f"{W}/preview/{access}/index.html")).status_code == 401


def test_preview_token_is_not_logged() -> None:
    from jarvis.core.middleware import loggable_path

    assert loggable_path("/api/v1/workspace/preview/eyJhbGciOi.x.y/site/index.html") == (
        "/api/v1/workspace/preview/<token>/site/index.html"
    )
    assert loggable_path("/api/v1/agents/runs") == "/api/v1/agents/runs"


# ---------------------------------------------------------------------------------------- live socket


def test_live_socket_pushes_changes_and_presence(migrated_db: str) -> None:
    from jarvis.main import create_app
    from tests.conftest import _truncate

    _truncate(migrated_db)
    application = create_app(_test_settings(allow_registration=True, cors_origins=["http://127.0.0.1:3040"]))
    with TestClient(application, base_url="http://testserver", client=("127.0.0.1", 50000)) as tc:
        tc.portal.call(application.state.redis.flushdb)  # type: ignore[union-attr]
        r = tc.post(
            "/api/v1/auth/register",
            json={"email": "owner@example.com", "display_name": "Owner", "password": STRONG_PASSWORD},
        )
        token = r.json()["access_token"]
        h = bearer(token)
        pid = tc.post(f"{W}/projects", headers=h, json={"name": "Live"}).json()["id"]
        with tc.websocket_connect(
            f"{W}/projects/{pid}/live", headers={"Origin": "http://127.0.0.1:3040"}
        ) as ws:
            ws.send_json({"type": "auth", "token": token})
            assert ws.receive_json()["type"] == "ready"
            assert ws.receive_json()["type"] == "presence"
            ws.send_json({"type": "presence", "path": "notes.md", "label": "Chrome on Windows"})
            presence = ws.receive_json()
            assert presence["presence"][0]["path"] == "notes.md"
            tc.put(f"{W}/projects/{pid}/file", headers=h, json={"path": "notes.md", "content": "hi\n"})
            event = ws.receive_json()
            assert event == {
                "type": "file_changed",
                "path": "notes.md",
                "version": 1,
                "actor": "owner",
                "operation": "created",
            }
        other = str(uuid.uuid4())
        with tc.websocket_connect(f"{W}/projects/{other}/live") as ws:
            ws.send_json({"type": "auth", "token": token})
            with pytest.raises(Exception):  # noqa: B017 - closed with 4404
                ws.receive_json()


# ------------------------------------------------------------------------------------ agents in a project


async def test_agents_build_and_test_code_in_a_project(
    app: FastAPI, client: httpx.AsyncClient, local_models: None
) -> None:
    """Checkpoint 8 (API level): a document and code workflow with agents, approvals, tests, QA evidence."""
    h = await owner(client)
    pid = await project(client, h, "blank", name="Calculator")
    await save(client, h, pid, "SPEC.md", "# Calculator\nadd(a, b) returns the sum.\n")
    plan = {
        "steps": [
            {
                "id": "s1",
                "agent": "coding",
                "task": "Implement add() in calc.py with a test, and run the tests.",
            },
            {"id": "s2", "agent": "document", "task": "Write README.md.", "depends_on": ["s1"]},
        ]
    }
    code = "def add(a: int, b: int) -> int:\n    return a + b\n"
    test = "from calc import add\n\n\ndef test_add() -> None:\n    assert add(2, 3) == 5\n"

    def coding(p: dict[str, Any]) -> bytes:
        tools_done = sum(1 for m in p["messages"] if m.get("role") == "tool")
        if tools_done == 0:
            return tool_call_reply("read_file", {"path": "SPEC.md"})
        if tools_done == 1:
            return tool_call_reply("write_file", {"path": "calc.py", "content": code})
        if tools_done == 2:
            return tool_call_reply("write_file", {"path": "test_calc.py", "content": test})
        if tools_done == 3:
            return tool_call_reply("run_command", {"command": "pytest -q -p no:cacheprovider"})
        return out("calc.py and its test are written; the test run needs the owner's approval.")

    def document(p: dict[str, Any]) -> bytes:
        if used_tool(p):
            return out("README written.")
        return tool_call_reply(
            "write_file", {"path": "README.md", "content": "# Calculator\n\n`add(a, b)`.\n"}
        )

    script = Script(plan, {"coding": coding, "document": document})
    use(app, script)
    r = await client.post(
        "/api/v1/agents/runs", headers=h, json={"goal": "Build the calculator", "project_id": pid}
    )
    assert r.status_code == 202, r.text
    run_id = r.json()["id"]
    await drain(app)

    # The planner and the agents were told which project and files they work on.
    planner = next(p for who, p in script.seen if who == "planner")
    assert "Workspace project “Calculator”" in planner["messages"][1]["content"]
    assert "SPEC.md" in planner["messages"][1]["content"]

    files = {f["path"]: f for f in (await client.get(f"{W}/projects/{pid}/files", headers=h)).json()}
    assert set(files) == {"SPEC.md", "calc.py", "test_calc.py"}  # L2 writes were auto-allowed
    hist = (await client.get(f"{W}/projects/{pid}/history", headers=h, params={"path": "calc.py"})).json()
    assert hist[0]["actor"] == "coding" and hist[0]["run_id"] == run_id

    # Running a command is L3: it waits for the owner and nothing has run yet.
    approvals = (await client.get("/api/v1/approvals", headers=h)).json()["items"]
    pending = [a for a in approvals if a["status"] == "pending"]
    assert len(pending) == 1 and pending[0]["tool"] == "run_command"
    assert "pytest -q" in pending[0]["summary"]
    # The approval shows (and is bound to) the files the agents changed that the command will run.
    assert "calc.py" in pending[0]["summary"] and "test_calc.py" in pending[0]["summary"]
    assert (await client.get(f"{W}/projects/{pid}/commands", headers=h)).json() == []

    r = await client.post(f"/api/v1/approvals/{pending[0]['id']}/approve", headers=h, json={})
    assert r.status_code == 200, r.text
    await drain(app)
    commands = (await client.get(f"{W}/projects/{pid}/commands", headers=h)).json()
    assert len(commands) == 1 and commands[0]["actor"] == "coding" and commands[0]["status"] == "succeeded"
    assert "1 passed" in commands[0]["output"] and commands[0]["run_id"] == run_id
    # The Document Agent's step depended on the coding step, so it ran only after the approval.
    files = {f["path"] for f in (await client.get(f"{W}/projects/{pid}/files", headers=h)).json()}
    assert "README.md" in files

    final = await detail(client, h, run_id)
    assert final["project_id"] == pid
    assert final["status"] in ("completed", "running", "waiting_approval"), final
    # QA saw the real files and the real test output, not just the agents' claims.
    reviews = [p for who, p in script.seen if who == "review"]
    assert reviews, "QA review did not run"
    evidence = reviews[-1]["messages"][1]["content"]
    assert "Evidence from the workspace" in evidence and "def add(a: int, b: int)" in evidence
    timeline = (await client.get(f"{W}/projects/{pid}/timeline", headers=h)).json()["items"]
    assert {i["kind"] for i in timeline} == {"file", "command", "run"}


async def test_workspace_tools_refuse_outside_a_project(app: FastAPI, client: httpx.AsyncClient) -> None:
    from jarvis.modules.llm.tools import ToolContext, run_tool

    h = await owner(client)
    me = (await client.get("/api/v1/auth/me", headers=h)).json()
    async with app.state.db.sessionmaker() as session:
        ctx = ToolContext(session=session, user_id=uuid.UUID(me["id"]), timezone="UTC", actor="coding")
        result = await run_tool(ctx, "list_files", "{}", cleared_level=1)
    assert "not started from a workspace project" in json.dumps(result)

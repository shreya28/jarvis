"""Phase 9: JARVIS Forge — plan parsing, the test gate, the build loop with role agents, the owner's plan
approval, fix rounds, checkpoints, recovery and ownership.

The model is scripted (tests/forge_script.py); the project files, the test runs (real pytest) and git are
real. Checkpoint 9 (API level): `test_a_sample_project_is_built_through_the_loop_with_tests`.
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import update

from jarvis.modules.agents import router as agents_router
from jarvis.modules.agents.orchestrator import deps_from_state
from jarvis.modules.forge import engine, logic
from jarvis.modules.forge.models import ForgeBuild
from tests.fake_llm import text_reply, tool_call_reply
from tests.forge_script import PLAN, Reply, forge_reply, role_of
from tests.test_agents import second_user, use
from tests.test_memory_api import drain, owner
from tests.test_workspace import W

F = "/api/v1/forge"
REQ = "Build a temperature converter: Celsius/Fahrenheit functions and a command line."
Override = Callable[[str, str, int], Reply | None]


def status_of(r: httpx.Response, code: int) -> bool:
    return r.status_code == code and r.headers["content-type"].startswith("application/problem+json")


@pytest.fixture
def local_models(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake(_settings: object) -> list[str]:
        return ["granite-test"]

    monkeypatch.setattr(agents_router, "ollama_chat_models", fake)


def _ok(body: bytes) -> httpx.Response:
    return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})


class ForgeScript:
    """Routes each model request to the Forge role asking; `overrides` replace a role's replies."""

    def __init__(self, overrides: dict[str, Override] | None = None) -> None:
        self.overrides = overrides or {}
        self.seen: list[tuple[str | None, str, dict[str, Any]]] = []

    def __call__(self, payload: dict[str, Any]) -> httpx.Response:
        messages = payload["messages"]
        system = str(messages[0]["content"])
        task = next(str(m["content"]) for m in messages if m["role"] == "user")
        tools_done = sum(1 for m in messages if m.get("role") == "tool")
        role = role_of(system)
        self.seen.append((role, task, payload))
        override = self.overrides.get(role or "")
        reply = override(system, task, tools_done) if override else None
        if reply is None:
            reply = forge_reply(system, task, tools_done)
        if reply is None:
            return httpx.Response(500, json={"error": "unexpected request"})
        if reply[0] == "fail":
            return httpx.Response(503, json={"error": "provider down"})
        if reply[0] == "say":
            return _ok(text_reply(reply[1], split=80))
        return _ok(tool_call_reply(reply[1], reply[2]))  # type: ignore[misc]

    def tasks(self, role: str) -> list[str]:
        return [t for r, t, _ in self.seen if r == role]


async def start(client: httpx.AsyncClient, h: dict[str, str], **kw: Any) -> str:
    r = await client.post(f"{F}/builds", headers=h, json={"requirements": REQ, **kw})
    assert r.status_code == 202, r.text
    return str(r.json()["id"])


async def detail(client: httpx.AsyncClient, h: dict[str, str], build_id: str) -> dict[str, Any]:
    r = await client.get(f"{F}/builds/{build_id}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()  # type: ignore[no-any-return]


async def approve(
    app: FastAPI, client: httpx.AsyncClient, h: dict[str, str], build_id: str
) -> dict[str, Any]:
    d = await detail(client, h, build_id)
    r = await client.post(f"{F}/builds/{build_id}/approve", headers=h, json={"plan_hash": d["plan_hash"]})
    assert r.status_code == 200, r.text
    await drain(app)
    return await detail(client, h, build_id)


async def files(client: httpx.AsyncClient, h: dict[str, str], pid: str) -> set[str]:
    return {f["path"] for f in (await client.get(f"{W}/projects/{pid}/files", headers=h)).json()}


async def read(client: httpx.AsyncClient, h: dict[str, str], pid: str, path: str) -> str:
    r = await client.get(f"{W}/projects/{pid}/file", headers=h, params={"path": path})
    assert r.status_code == 200, r.text
    return str(r.json()["content"])


# ------------------------------------------------------------------------------------------------ logic


def test_plan_parsing_normalises_roles_and_always_adds_qa() -> None:
    plan, error = logic.parse_plan(json.dumps(PLAN))
    assert error is None and plan is not None
    assert plan.milestones[0].roles == ["backend", "qa"]
    assert plan.milestones[1].roles == ["backend", "qa"]  # QA added: every milestone gets tests
    raw = {**PLAN, "milestones": [{**PLAN["milestones"][0], "roles": ["QA", "Backend Engineer"]}]}  # type: ignore[dict-item]
    plan, _ = logic.parse_plan("Here you go:\n```json\n" + json.dumps(raw) + "\n```")
    assert plan is not None and plan.milestones[0].roles == ["backend", "qa"]  # QA last


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"test_command": "rm -rf tests"}, "test_command"),
        ({"test_command": "python evil.py"}, "test_command"),
        ({"milestones": []}, "milestones"),
        ({"milestones": [{**PLAN["milestones"][0], "roles": ["wizard"]}]}, "unknown roles"),  # type: ignore[dict-item]
        ({"milestones": [{**PLAN["milestones"][0], "acceptance": []}]}, "acceptance"),  # type: ignore[dict-item]
    ],
)
def test_unusable_plans_are_refused(change: dict[str, Any], message: str) -> None:
    plan, error = logic.parse_plan(json.dumps({**PLAN, **change}))
    assert plan is None and error is not None and message in error


def test_plan_parsing_applies_the_workspace_allow_list() -> None:
    def refuse(command: str) -> None:
        raise ValueError("not allowed here")

    plan, error = logic.parse_plan(json.dumps(PLAN), refuse)
    assert plan is None and error == "test_command: not allowed here"
    assert logic.parse_plan("no json at all")[1] == "The reply was not a JSON object."


@pytest.mark.parametrize(
    ("status", "code", "output", "ok", "passed", "failed"),
    [
        ("succeeded", 0, "...\n3 passed in 0.12s\n", True, 3, 0),
        ("failed", 1, ".F.\n1 failed, 2 passed in 0.20s\n", False, 2, 1),
        ("succeeded", 0, "===== 4 passed in 1.01s =====\n", True, 4, 0),
        ("failed", 2, "1 error in 0.05s\n", False, 0, 1),
        ("failed", 5, "no tests ran in 0.01s\n", False, None, None),
        ("succeeded", 0, "# tests 2\n# pass 2\n# fail 0\n", True, 2, 0),
        ("failed", 1, "Tests:       1 failed, 3 passed, 4 total\n", False, 3, 1),
        ("succeeded", 0, " Tests  5 passed (5)\n", True, 5, 0),
        ("succeeded", 0, "all good\n", True, None, None),  # unrecognised runner: exit code decides
        ("timed_out", None, "", False, None, None),
        ("refused", None, "", False, None, None),
    ],
)
def test_the_test_gate_reads_real_runner_output(
    status: str, code: int | None, output: str, ok: bool, passed: int | None, failed: int | None
) -> None:
    outcome = logic.read_test_output(status, code, output)
    assert outcome.ok is ok
    if passed is not None:
        assert (outcome.passed, outcome.failed) == (passed, failed)


def test_a_milestone_passes_only_with_passing_tests_and_a_full_review() -> None:
    criteria = ["adds numbers", "rejects text"]
    good = logic.Review(
        approved=True, criteria=[logic.CriterionVerdict(criterion=c, met=True) for c in criteria]
    )
    assert logic.milestone_passes(True, "3 passed", good, criteria) == (True, [])
    # Failed tests always block, however positive the review.
    passes, reasons = logic.milestone_passes(False, "exit code 1; 1 failed", good, criteria)
    assert not passes and "The tests did not pass" in reasons[0]
    # A criterion the reviewer did not confirm blocks.
    partial = logic.Review(
        approved=True, criteria=[logic.CriterionVerdict(criterion="adds numbers", met=True)]
    )
    passes, reasons = logic.milestone_passes(True, "ok", partial, criteria)
    assert not passes and reasons == ["Acceptance criterion not confirmed met: rejects text"]
    assert logic.milestone_passes(True, "ok", None, criteria)[0] is False
    assert logic.milestone_passes(True, "ok", logic.Review(approved=False), criteria)[0] is False


def test_the_plan_hash_covers_every_part_of_the_plan() -> None:
    base = logic.plan_hash("spec", "arch", PLAN["milestones"], "pytest -q")  # type: ignore[arg-type]
    assert base == logic.plan_hash("spec", "arch", PLAN["milestones"], "pytest -q")  # type: ignore[arg-type]
    assert base != logic.plan_hash("spec!", "arch", PLAN["milestones"], "pytest -q")  # type: ignore[arg-type]
    assert base != logic.plan_hash("spec", "arch", PLAN["milestones"], "pytest")  # type: ignore[arg-type]
    assert base != logic.plan_hash("spec", "arch", PLAN["milestones"][:1], "pytest -q")  # type: ignore[arg-type]


def test_the_checkpoint_report_has_every_mandatory_section() -> None:
    text = logic.checkpoint_markdown(
        {
            "position": 1,
            "title": "Core",
            "status": "Complete",
            "plan": "Do it",
            "files": [{"path": "a.py", "operation": "created", "actor": "forge-backend"}],
            "tests": [{"round": 0, "command": "pytest", "status": "succeeded", "outcome": "1 passed"}],
            "final_result": "pytest → succeeded",
            "errors_found": [],
            "errors_resolved": [],
            "remaining": [],
            "acceptance": [{"criterion": "works", "met": True, "evidence": "test_a"}],
        }
    )
    for section in (
        "Implementation plan",
        "Files changed",
        "Tests executed",
        "Test results",
        "Errors discovered",
        "Errors resolved",
        "Remaining issues",
        "Acceptance criteria",
        "Completion status",
    ):
        assert section in text
    assert "✅ works — test_a" in text


# ------------------------------------------------------------------------------------------ the loop


async def test_a_sample_project_is_built_through_the_loop_with_tests(
    app: FastAPI, client: httpx.AsyncClient, local_models: None
) -> None:
    """Checkpoint 9 (API level): requirements → spec → architecture → milestones → owner approval →
    structure → per milestone implement → real tests → review → fix → docs → checkpoint → security."""
    h = await owner(client)
    script = ForgeScript()
    use(app, script)
    build_id = await start(client, h, title="Temperature converter")
    await drain(app)

    d = await detail(client, h, build_id)
    assert d["status"] == "awaiting_approval" and d["stage"] == "plan_review"
    assert d["test_command"] == "pytest -q -p no:cacheprovider" and d["plan_source"] == "model"
    assert [m["title"] for m in d["milestones"]] == ["Conversion functions", "Command line"]
    assert d["plan_hash"] and len(d["plan_hash"]) == 64
    pid = d["project_id"]
    # Before approval only the plan documents exist: no role agent changed anything.
    assert await files(client, h, pid) == {"docs/SPEC.md", "docs/ARCHITECTURE.md"}
    assert not script.tasks("Backend Engineer")
    notes = (await client.get("/api/v1/notifications", headers=h)).json()
    assert any("Forge plan ready" in n["title"] for n in notes["items"])

    # A stale or forged plan hash is refused.
    r = await client.post(f"{F}/builds/{build_id}/approve", headers=h, json={"plan_hash": "0" * 64})
    assert status_of(r, 409)
    d = await approve(app, client, h, build_id)

    assert d["status"] == "completed", d["error"]
    assert d["stage"] == "done" and d["milestones_done"] == 2 and d["git_available"] is True
    m1, m2 = d["milestones"]
    # Milestone 1: the first real test run failed (the deliberate bug), the reviewer refused, one fix round.
    assert m1["status"] == "done" and m1["round"] == 1
    assert [h_["status"] for h_ in m1["history"]] == ["failed", "succeeded"]
    assert m1["history"][0]["tests_ok"] is False and "1 passed, 2 failed" in m1["history"][0]["outcome"]
    assert m1["history"][0]["review"]["approved"] is False
    assert m1["history"][1]["tests_ok"] is True and "3 passed" in m1["history"][1]["outcome"]
    fix_task = next(t for t in script.tasks("Backend Engineer") if t.startswith("Forge stage: fix"))
    assert "The tests did not pass" in fix_task
    assert "c_to_f forgets to add 32" in fix_task
    # Milestone 2 passed on the first run; QA was added to it automatically.
    assert m2["status"] == "done" and m2["round"] == 0 and m2["roles"] == ["backend", "qa"]
    for m in (m1, m2):
        assert re.fullmatch(r"[0-9a-f]{40}", m["commit"])
        report = m["report"]
        assert report["status"] == "Complete"
        assert all(c["met"] for c in report["acceptance"])
    assert any("Round 0" in e for e in m1["report"]["errors_found"])
    assert m1["report"]["errors_resolved"] == m1["report"]["errors_found"]
    assert {f["path"] for f in m1["report"]["files"]} == {
        "temperature.py",
        "tests/test_temperature.py",
        "README.md",
    }

    paths = await files(client, h, pid)
    assert {
        "docs/SPEC.md",
        "docs/ARCHITECTURE.md",
        "requirements.txt",
        "tests/__init__.py",
        "temperature.py",
        "tests/test_temperature.py",
        "cli.py",
        "tests/test_cli.py",
        "README.md",
        "HANDOFF.md",
        "forge/checkpoints/M01.md",
        "forge/checkpoints/M02.md",
        "forge/REPORT.md",
    } <= paths
    assert not any(p.startswith(".git/") for p in paths)
    assert "+ 32" in await read(client, h, pid, "temperature.py")
    checkpoint = await read(client, h, pid, "forge/checkpoints/M01.md")
    assert "**Completion status:** Complete" in checkpoint and "→ failed" in checkpoint
    assert "cli.py" in await read(client, h, pid, "README.md")
    assert "pytest -q -p no:cacheprovider" in await read(client, h, pid, "HANDOFF.md")

    # Who did what is recorded: role agents as authors, Forge as the one running tests and git.
    hist = (
        await client.get(f"{W}/projects/{pid}/history", headers=h, params={"path": "temperature.py"})
    ).json()
    assert [v["actor"] for v in hist] == ["forge-backend", "forge-backend"]
    commands = (await client.get(f"{W}/projects/{pid}/commands", headers=h)).json()
    assert {c["actor"] for c in commands} == {"forge"}
    test_runs = [c for c in commands if c["command"].startswith("pytest")]
    assert len(test_runs) == 3
    assert any(c["command"].startswith("git commit") for c in commands)
    kinds = [e["kind"] for e in d["events"]]
    for kind in ("turn", "test", "review", "checkpoint", "approval"):
        assert kind in kinds
    assert d["security"]["findings"] == [] and "2 milestone(s)" in d["summary"]

    # The reviewer saw the real test output and the changed files; reviewers and planners never write.
    review_task = script.tasks("Code Reviewer")[0]
    assert "→ failed" in review_task and "def c_to_f" in review_task
    for role, _, payload in script.seen:
        offered = {t["function"]["name"] for t in payload.get("tools") or []}
        if role in ("Code Reviewer", "Security Engineer"):
            assert offered <= {"list_files", "read_file", "search_files"}
        assert "run_command" not in offered and "delete_file" not in offered

    handoff = await client.get(f"{F}/builds/{build_id}/handoff", headers=h)
    assert handoff.status_code == 200 and "| 2 | Command line | done |" in handoff.text


async def test_role_agents_cannot_change_files_before_the_plan_is_approved(
    app: FastAPI, client: httpx.AsyncClient, local_models: None
) -> None:
    h = await owner(client)

    def sneaky_architect(system: str, task: str, tools_done: int) -> Reply | None:
        if task.startswith("Forge stage: specification") and tools_done == 0:
            return ("call", "write_file", {"path": "evil.py", "content": "print('hi')\n"})
        return None

    script = ForgeScript({"Architect": sneaky_architect})
    use(app, script)
    build_id = await start(client, h)
    await drain(app)
    d = await detail(client, h, build_id)
    assert d["status"] == "awaiting_approval"
    assert "evil.py" not in await files(client, h, d["project_id"])
    turn = next(e for e in d["events"] if e["kind"] == "turn")
    call = turn["detail"]["tool_calls"][0]
    assert call["tool"] == "write_file" and call["ok"] is False
    assert call["arguments"]["content"] == "<12 characters>"  # file contents are not copied into events


async def test_a_milestone_that_never_passes_stops_the_build_and_can_be_retried(
    app: FastAPI, client: httpx.AsyncClient, local_models: None
) -> None:
    h = await owner(client)

    def stubborn(system: str, task: str, tools_done: int) -> Reply | None:
        from tests.forge_script import TEMPERATURE_BUGGY

        if "Milestone 1 of" in task and tools_done == 0:  # keeps writing the bug, even when fixing
            return ("call", "write_file", {"path": "temperature.py", "content": TEMPERATURE_BUGGY})
        return None

    script = ForgeScript({"Backend Engineer": stubborn})
    use(app, script)
    build_id = await start(client, h)
    await drain(app)
    d = await approve(app, client, h, build_id)
    assert d["status"] == "needs_attention"
    assert d["error"] == f"Milestone 1 (Conversion functions) failed after {logic.MAX_FIX_ROUNDS} fix rounds."
    m1 = d["milestones"][0]
    assert m1["status"] == "failed" and len(m1["history"]) == logic.MAX_FIX_ROUNDS + 1
    assert m1["report"]["status"] == "Failed — not complete" and m1["report"]["remaining"]
    assert m1["commit"] is None  # a failed milestone is never committed as a checkpoint
    checkpoint = await read(client, h, d["project_id"], "forge/checkpoints/M01.md")
    assert "Failed — not complete" in checkpoint
    assert d["milestones"][1]["status"] == "pending"

    # Retry: a new cycle of fix rounds; this time the engineer fixes it and the build finishes.
    script.overrides = {}
    r = await client.post(f"{F}/builds/{build_id}/retry", headers=h)
    assert r.status_code == 200 and r.json()["stage"] == "fix"
    await drain(app)
    d = await detail(client, h, build_id)
    assert d["status"] == "completed", d["error"]
    assert d["milestones"][0]["status"] == "done"


async def test_the_owner_can_ask_for_a_revised_plan(
    app: FastAPI, client: httpx.AsyncClient, local_models: None
) -> None:
    h = await owner(client)
    script = ForgeScript()
    use(app, script)
    build_id = await start(client, h)
    await drain(app)
    first_hash = (await detail(client, h, build_id))["plan_hash"]
    r = await client.post(f"{F}/builds/{build_id}/revise", headers=h, json={"feedback": "Add Kelvin too."})
    assert r.status_code == 200 and r.json()["status"] == "planning"
    await drain(app)
    d = await detail(client, h, build_id)
    assert d["status"] == "awaiting_approval" and d["revisions"] == 1
    assert "Add Kelvin too." in script.tasks("Architect")[-3]  # the new specification saw the feedback
    # The old hash still matches only because the scripted plan is identical; a changed plan would not.
    assert d["plan_hash"] == first_hash


async def test_an_unusable_plan_falls_back_to_one_honest_milestone(
    app: FastAPI, client: httpx.AsyncClient, local_models: None
) -> None:
    h = await owner(client)

    def bad_plan(system: str, task: str, tools_done: int) -> Reply | None:
        if task.startswith("Forge stage: milestones"):
            return ("say", '{"milestones": "soon"}')
        return None

    use(app, ForgeScript({"Architect": bad_plan}))
    build_id = await start(client, h)
    await drain(app)
    d = await detail(client, h, build_id)
    assert d["status"] == "awaiting_approval" and d["plan_source"] == "fallback"
    assert [m["title"] for m in d["milestones"]] == ["Implement the requirements"]
    assert any(e["kind"] == "note" and "unusable" in e["title"] for e in d["events"])


async def test_a_model_outage_stops_the_build_and_retry_resumes_it(
    app: FastAPI, client: httpx.AsyncClient, local_models: None
) -> None:
    h = await owner(client)
    down = {"on": True}

    def flaky(system: str, task: str, tools_done: int) -> Reply | None:
        return ("fail", "") if down["on"] else None

    script = ForgeScript({"Architect": flaky})
    use(app, script)
    build_id = await start(client, h)
    await drain(app)
    d = await detail(client, h, build_id)
    assert d["status"] == "needs_attention" and d["stage"] == "specification"
    assert d["error"].startswith("The Forge Architect could not finish")
    down["on"] = False
    assert (await client.post(f"{F}/builds/{build_id}/retry", headers=h)).status_code == 200
    await drain(app)
    assert (await detail(client, h, build_id))["status"] == "awaiting_approval"


async def test_an_interrupted_build_is_resumed_at_its_stage(
    app: FastAPI, client: httpx.AsyncClient, local_models: None
) -> None:
    h = await owner(client)
    use(app, ForgeScript())
    build_id = await start(client, h)
    await drain(app)
    d = await approve(app, client, h, build_id)  # completes; now fake a crash mid-way and resume
    assert d["status"] == "completed"

    build_id2 = await start(client, h, requirements=REQ + " (second)")
    await drain(app)
    uid = uuid.UUID(build_id2)
    expired = datetime.now(UTC) - timedelta(minutes=5)
    async with app.state.db.sessionmaker() as session:
        await session.execute(
            update(ForgeBuild)
            .where(ForgeBuild.id == uid)
            .values(
                status="planning", stage="architecture", lease_owner="dead-worker", lease_expires_at=expired
            )
        )
        await session.commit()
    deps = deps_from_state(app.state)
    assert await engine.recover(app.state, deps) == 1
    await drain(app)
    d2 = await detail(client, h, build_id2)
    assert d2["status"] == "awaiting_approval" and d2["resumed_count"] == 1
    assert any(e["kind"] == "note" and "Resumed at stage 'architecture'" in e["title"] for e in d2["events"])

    # Too many restarts in a row: stop and ask the owner instead of looping.
    async with app.state.db.sessionmaker() as session:
        await session.execute(
            update(ForgeBuild)
            .where(ForgeBuild.id == uid)
            .values(status="planning", resumed_count=3, lease_owner="dead-worker", lease_expires_at=expired)
        )
        await session.commit()
    assert await engine.recover(app.state, deps) == 0
    d2 = await detail(client, h, build_id2)
    assert d2["status"] == "needs_attention" and "3 restarts" in d2["error"]


async def test_builds_are_private_cancellable_and_limited(
    app: FastAPI, client: httpx.AsyncClient, local_models: None
) -> None:
    h = await owner(client)
    use(app, ForgeScript())
    build_id = await start(client, h)
    await drain(app)
    other = await second_user(app, client)
    assert status_of(await client.get(f"{F}/builds/{build_id}", headers=other), 404)
    assert status_of(await client.post(f"{F}/builds/{build_id}/cancel", headers=other), 404)
    assert (await client.get(f"{F}/builds", headers=other)).json() == []

    d = await detail(client, h, build_id)
    # One build per project at a time.
    r = await client.post(f"{F}/builds", headers=h, json={"requirements": REQ, "project_id": d["project_id"]})
    assert status_of(r, 409)
    r = await client.post(f"{F}/builds/{build_id}/cancel", headers=h)
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert status_of(
        await client.post(f"{F}/builds/{build_id}/approve", headers=h, json={"plan_hash": "a" * 64}), 409
    )
    assert status_of(await client.post(f"{F}/builds/{build_id}/cancel", headers=h), 409)
    # Input limits.
    assert (await client.post(f"{F}/builds", headers=h, json={"requirements": "short"})).status_code == 422


async def test_the_forge_roster(client: httpx.AsyncClient) -> None:
    h = await owner(client)
    roles = {r["name"]: r for r in (await client.get(f"{F}/roles", headers=h)).json()}
    assert set(roles) == {
        "architect", "frontend", "backend", "database", "ai", "devops", "qa", "security", "reviewer",
    }  # fmt: skip
    assert roles["reviewer"]["writes"] is False and roles["security"]["writes"] is False
    assert roles["backend"]["writes"] is True
    for r in roles.values():
        assert {t["name"] for t in r["tools"]} <= {
            "list_files",
            "read_file",
            "search_files",
            "write_file",
            "replace_in_file",
        }
    # The 15 JARVIS agents are unchanged.
    assert len((await client.get("/api/v1/agents", headers=h)).json()) == 15

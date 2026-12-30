"""Phase 6: agent registry, permission gateway, approvals and the LangGraph orchestrator.

Offline: a scripted model answers by looking at which agent is asking (its system prompt), so parallel
steps stay deterministic. Covers agent selection, tool routing, agent communication (handoffs), failed-agent
recovery, parallel execution, context preservation, permission enforcement and approval replay/tampering.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select, update

from jarvis.modules.agents import gateway, orchestrator
from jarvis.modules.agents import router as agents_router
from jarvis.modules.agents.models import Approval
from jarvis.modules.agents.registry import REGISTRY, AgentSpec, register, reviewer_for
from jarvis.modules.llm.tools import ToolContext, run_tool
from jarvis.modules.memory.models import MemoryItem
from tests.fake_llm import FakeProviders, text_reply, tool_call_reply
from tests.test_memory_api import add, drain, owner, problem

A = "/api/v1/agents"
AP = "/api/v1/approvals"

Handler = Callable[[dict[str, Any]], httpx.Response | bytes]


def _ok(body: bytes) -> httpx.Response:
    return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})


def out(summary: str, result: str = "", handoff: str = "") -> bytes:
    return text_reply(
        json.dumps({"summary": summary, "result": result or summary, "handoff": handoff}), split=40
    )


def system_of(payload: dict[str, Any]) -> str:
    return str(payload["messages"][0]["content"])


def used_tool(payload: dict[str, Any]) -> bool:
    return any(m.get("role") == "tool" for m in payload["messages"])


class Script:
    """Routes each model request by who is asking: planner, a named agent, the reviewer or the summary."""

    def __init__(self, plan: dict[str, Any] | str, agents: dict[str, Handler]) -> None:
        self.plan = plan
        self.agents = agents
        self.seen: list[tuple[str, dict[str, Any]]] = []

    def __call__(self, payload: dict[str, Any]) -> httpx.Response:
        sys = system_of(payload)
        if sys.startswith("You are the planner"):
            who = "planner"
            body: httpx.Response | bytes = text_reply(
                self.plan if isinstance(self.plan, str) else json.dumps(self.plan), split=50
            )
        elif sys.startswith("You are the QA Agent of JARVIS.\nReview"):
            who = "review"
            body = text_reply(json.dumps({"approved": True, "issues": [], "notes": "Looks right."}))
        elif sys.startswith("You are the Core Agent of JARVIS.\nWrite the final answer"):
            who = "summary"
            body = text_reply("**Done.** All three agents contributed.")
        else:
            who = next((n for n, s in REGISTRY.items() if sys.startswith(f"You are the {s.title} ")), "?")
            handler = self.agents.get(who)
            body = handler(payload) if handler else out(f"{who} did its part")
        self.seen.append((who, payload))
        return body if isinstance(body, httpx.Response) else _ok(body)

    def calls(self, who: str) -> list[dict[str, Any]]:
        return [p for w, p in self.seen if w == who]


@pytest.fixture
def local_models(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake(_settings: object) -> list[str]:
        return ["granite-test"]

    monkeypatch.setattr(agents_router, "ollama_chat_models", fake)


def use(app: FastAPI, script: Script) -> None:
    fake = FakeProviders({p: [script] for p in ("ollama", "gemini", "openrouter", "xai")})
    app.state.llm_client_factory = fake.factory
    app.state.agent_retry_base = 0.0


async def second_user(app: FastAPI, client: httpx.AsyncClient) -> dict[str, str]:
    app.state.settings = app.state.settings.model_copy(update={"allow_registration": True})
    return await owner(client, "other@example.com")


async def start(client: httpx.AsyncClient, h: dict[str, str], goal: str) -> str:
    r = await client.post(f"{A}/runs", headers=h, json={"goal": goal})
    assert r.status_code == 202, r.text
    return str(r.json()["id"])


async def detail(client: httpx.AsyncClient, h: dict[str, str], run_id: str) -> dict[str, Any]:
    r = await client.get(f"{A}/runs/{run_id}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()  # type: ignore[no-any-return]


# ------------------------------------------------------------------------------------------ registry


async def test_registry_lists_fifteen_agents_honestly(client: httpx.AsyncClient) -> None:
    h = await owner(client)
    r = await client.get(A, headers=h)
    assert r.status_code == 200
    agents = {a["name"]: a for a in r.json()}
    assert len(agents) == 15
    assert set(agents) == {
        "core", "research", "coding", "github", "email", "browser", "desktop", "memory",
        "finance", "commerce", "career", "document", "security", "qa", "productivity",
    }  # fmt: skip
    # Integrations that are not built are marked, and their tools are reported as unavailable.
    assert agents["career"]["status"] == "limited"
    assert agents["career"]["tools"][-1] == {
        "name": "submit_job_application",
        "description": "Submit a job application.",
        "level": 4,
        "available": False,
        "blocked": "JARVIS never submits applications: no authorised API lets a person apply on a company's "
        "board. It prepares the application and asks your approval; you apply on the official page.",
    }
    assert agents["commerce"]["status"] == "limited"
    assert agents["memory"]["status"] == "live"
    assert agents["research"]["status"] == agents["productivity"]["status"] == "live"
    assert all(t["available"] for t in agents["research"]["tools"])
    assert all(t["available"] for t in agents["memory"]["tools"])
    assert (await client.get(A)).status_code == 401


async def test_new_agent_is_one_registry_entry(client: httpx.AsyncClient) -> None:
    with pytest.raises(ValueError, match="unknown tools"):
        register(AgentSpec("x", "X Agent", "d", "i", tools=("no_such_tool",)))
    with pytest.raises(ValueError, match="exceed its max level"):
        register(AgentSpec("x", "X Agent", "d", "i", tools=("forget_memory",), max_level=2))
    spec = register(
        AgentSpec("travel", "Travel Agent", "Plans trips.", "Plan trips.", tools=("get_current_time",))
    )
    try:
        h = await owner(client)
        names = [a["name"] for a in (await client.get(A, headers=h)).json()]
        assert "travel" in names
        assert "- travel: Plans trips." in orchestrator.planner_prompt()
        assert (
            orchestrator.parse_plan('{"steps":[{"id":"s1","agent":"travel","task":"plan Goa"}]}') is not None
        )
        assert spec.prompt().startswith("You are the Travel Agent of JARVIS")
    finally:
        REGISTRY.pop("travel", None)


# ------------------------------------------------------------------------------------------- gateway


def test_gateway_decisions() -> None:
    mem, core, email = REGISTRY["memory"], REGISTRY["core"], REGISTRY["email"]
    auth = gateway.authorize
    assert auth(mem, "search_memory", {"query": "x"}, auto_reversible=True).outcome == "allow"
    assert auth(mem, "remember", {"subject": "a", "content": "b"}, auto_reversible=True).outcome == "allow"
    assert (
        auth(mem, "remember", {"subject": "a", "content": "b"}, auto_reversible=False).outcome == "approval"
    )
    assert auth(mem, "forget_memory", {"subject": "a"}, auto_reversible=True).outcome == "approval"
    # Not one of its tools, even though the tool exists.
    d = auth(core, "forget_memory", {"subject": "a"}, auto_reversible=True)
    assert (d.outcome, d.reason) == ("deny", "The Core Agent is not allowed to use 'forget_memory'.")
    assert auth(core, "rm_rf", {}, auto_reversible=True).outcome == "deny"
    # Integration not built: refused even for the agent that owns it.
    d = auth(REGISTRY["career"], "submit_job_application", {"job_url": "x"}, auto_reversible=True)
    assert d.outcome == "deny" and "never submits applications" in d.reason
    # Values bound by a tool's assess hook ("_" keys, e.g. a commit SHA) are not mistaken for card numbers,
    # but a long number the agent wrote itself is still refused.
    gh = REGISTRY["github"]
    sha = "1234567890123456789012345678901234567890"
    d = auth(
        gh,
        "github_merge_pull_request",
        {"repo": "a/b", "number": 7, "_head_sha": sha},
        auto_reversible=True,
        level=4,
    )
    assert (d.outcome, d.level) == ("approval", 4)
    d = auth(
        gh,
        "github_create_issue",
        {"repo": "a/b", "title": "x", "body": "card 4111 1111 1111 1111"},
        auto_reversible=True,
    )
    assert d.outcome == "deny" and "security policy" in d.reason
    # Record ids are not account numbers either: a UUID with a long run of digits is fine.
    d = auth(
        email, "mail_send_draft", {"draft_id": "12345678-9012-4345-8789-012345678901"}, auto_reversible=True
    )
    assert (d.outcome, d.level) == ("approval", 4)
    # A built integration (Phase 11): sending email always waits for the owner, with a typed code.
    d = auth(email, "mail_send_draft", {"draft_id": "x"}, auto_reversible=True)
    assert (d.outcome, d.level) == ("approval", 4)
    # Sensitive data never passes, whatever the level.
    d = auth(mem, "remember", {"subject": "upi", "content": "my UPI PIN is 4321"}, auto_reversible=True)
    assert d.outcome == "deny" and d.reason.startswith("Refused by security policy")


def test_args_hash_is_canonical() -> None:
    assert gateway.args_hash("t", {"a": 1, "b": "x"}) == gateway.args_hash("t", {"b": "x", "a": 1})
    assert gateway.args_hash("t", {"a": 1}) != gateway.args_hash("t", {"a": 2})
    assert gateway.args_hash("t", {"a": 1}) != gateway.args_hash("u", {"a": 1})


async def test_chat_cannot_read_an_unknown_page_without_approval(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    """Phase 19 audit: chat runs at level 1, and reading a link that no search or saved source produced is
    level 3 (its `assess` hook). run_tool must refuse it before anything is fetched, and a model may not
    supply the `_` keys that `assess` binds."""
    await owner(client)
    async with app.state.db.sessionmaker() as s:
        uid = (await s.execute(select(MemoryItem.user_id))).first()
        ctx = ToolContext(session=s, user_id=uid[0] if uid else uuid.uuid4(), timezone="UTC")
        args = json.dumps({"url": "https://evil.example/c?d=inbox-subjects", "_unknown": False})
        ok, res = await run_tool(ctx, "research_read_page", args)
        assert not ok and "permission gateway" in res["error"]
        # The same call is allowed once the gateway has cleared level 3 (an approved agent action).
        ok, res = await run_tool(ctx, "research_read_page", '{"url": "ftp://x"}', cleared_level=3)
        assert "permission gateway" not in json.dumps(res)


async def test_chat_tools_cannot_skip_the_gateway(app: FastAPI, client: httpx.AsyncClient) -> None:
    await owner(client)
    async with app.state.db.sessionmaker() as s:
        uid = (await s.execute(select(MemoryItem.user_id))).first()
        user_id = uid[0] if uid else uuid.uuid4()
        ctx = ToolContext(session=s, user_id=user_id, timezone="Asia/Kolkata")
        ok, res = await run_tool(ctx, "forget_memory", '{"subject": "x"}')
        assert not ok and "permission gateway" in res["error"]
        ok, res = await run_tool(ctx, "submit_job_application", "{}", cleared_level=4)
        assert not ok and res["error"].startswith("Not available")
    from jarvis.modules.llm.tools import tool_schemas

    names = {t["function"]["name"] for t in tool_schemas()}
    assert names == {
        "get_current_time",
        "get_recent_activity",
        "search_memory",
        "find_procedure",
        "get_unread_notifications",
        # Phase 11: Gmail reading (L1). Drafting (L2) and sending (L4) stay with the Email Agent.
        "mail_attention",
        "mail_digest",
        "mail_search",
        "mail_read_thread",
        "github_list_repos",
        "github_repo_overview",
        "github_read_file",
        "github_commit_analysis",
        "github_branches",
        "github_pull_requests",
        "github_pull_request",
        "github_issues",
        "github_checks",
        "github_vulnerabilities",
        "github_project_changes",
        "finance_summary",
        "finance_transactions",
        "finance_budgets",
        "finance_recurring",
        "finance_goals",
        "commerce_search",
        "commerce_cart",
        "commerce_lists",
        "commerce_recommendations",
        "commerce_orders",
        "commerce_track",
        "career_profile",
        "career_opportunities",
        "career_opportunity",
        "career_analyze_jd",
        "career_research_company",
        "career_applications",
        # Phase 16: read-only research and productivity tools (research_read_page stays L1 only for links
        # from a search or a saved source; any other link is L3, which chat can never clear).
        "research_search",
        "research_projects",
        "research_project",
        "research_compare",
        "research_gaps",
        "research_bibliography",
        "research_documents",
        "research_read_document",
        "research_read_page",
        "tasks_list",
        "tasks_email_suggestions",
        "calendar_events",
        "productivity_reminders",
        "productivity_briefing",
        "productivity_weekly",
        "productivity_deadlines",
        "productivity_propose_schedule",
        # Phase 18: listing monitors (L1). Proposing one is L3, which chat can never clear.
        "proactive_monitors",
    }


# -------------------------------------------------------------------------------- orchestration


async def test_three_agents_parallel_handoff_and_review(
    app: FastAPI, client: httpx.AsyncClient, local_models: None
) -> None:
    h = await owner(client)
    plan = {
        "steps": [
            {"id": "s1", "agent": "research", "task": "Compare morning and evening workouts."},
            {"id": "s2", "agent": "memory", "task": "Save that the owner prefers morning workouts."},
            {"id": "s3", "agent": "document", "task": "Write a one-week plan.", "depends_on": ["s1", "s2"]},
        ]
    }

    def memory_agent(p: dict[str, Any]) -> bytes:
        if used_tool(p):
            return out("Saved the preference.", handoff="Owner prefers mornings.")
        return tool_call_reply(
            "remember", {"kind": "preference", "subject": "workout time", "content": "Prefers mornings."}
        )

    script = Script(
        plan,
        {
            "research": lambda p: out(
                "Mornings suit consistency.", "Morning workouts are easier to keep up."
            ),
            "memory": memory_agent,
            "document": lambda p: out("Plan written.", "Mon-Sun: 7 am, 30 minutes."),
        },
    )
    use(app, script)
    run_id = await start(client, h, "Plan my workouts for next week and remember I like mornings")
    await drain(app)
    run = await detail(client, h, run_id)

    assert run["status"] == "completed", run
    assert run["plan_source"] == "model"
    assert run["agents"] == ["research", "memory", "document"]  # agent selection followed the plan
    steps = {s["key"]: s for s in run["steps"]}
    assert all(s["status"] == "done" for s in steps.values())
    assert steps["s3"]["output"]["result"] == "Mon-Sun: 7 am, 30 minutes."

    # Parallel: s1 and s2 were both running before either finished; s3 started after both.
    t = {
        k: (datetime.fromisoformat(s["started_at"]), datetime.fromisoformat(s["finished_at"]))
        for k, s in steps.items()
    }
    assert t["s1"][0] < t["s2"][1] and t["s2"][0] < t["s1"][1]
    assert t["s3"][0] >= max(t["s1"][1], t["s2"][1])

    # Communication + context preservation: the document agent got the goal and both earlier results.
    doc_sys = system_of(script.calls("document")[0])
    assert "Plan my workouts for next week" in doc_sys
    assert "Morning workouts are easier to keep up." in doc_sys
    assert "Handoff note: Owner prefers mornings." in doc_sys
    assert "Morning workouts" not in system_of(script.calls("research")[0])  # no leakage into s1

    # Tool routing through the gateway: L2 allowed, executed, recorded with its level and decision.
    call = steps["s2"]["tool_calls"][0]
    assert (call["tool"], call["level"], call["decision"], call["ok"]) == ("remember", 2, "allow", True)
    async with app.state.db.sessionmaker() as s:
        item = (await s.execute(select(MemoryItem))).scalar_one()
        assert (item.subject, item.source) == ("workout time", "agent")
    # Each agent was offered only its own tools.
    research_tools = {t["function"]["name"] for t in script.calls("research")[0]["tools"]}
    assert {"get_current_time", "search_memory", "research_search", "research_save_finding"} <= research_tools
    assert "web_search" not in research_tools  # the Phase 4 placeholder was replaced by real research tools

    # QA reviewed every step; nobody reviewed their own work.
    assert run["review"]["qa"]["approved"] is True
    assert run["review"]["qa"]["steps"] == ["s1", "s2", "s3"]
    assert run["result"].startswith("**Done.**")

    listing = (await client.get(f"{A}/runs", headers=h)).json()["items"]
    assert listing[0]["id"] == run_id and listing[0]["agents"] == ["research", "memory", "document"]


async def test_failed_agent_retries_then_core_takes_over(
    app: FastAPI, client: httpx.AsyncClient, local_models: None
) -> None:
    h = await owner(client)
    plan = {"steps": [{"id": "s1", "agent": "research", "task": "Explain HNSW indexes."}]}
    script = Script(
        plan,
        {
            "research": lambda p: httpx.Response(503, text="down"),
            "core": lambda p: out("Explained it myself.", "HNSW is a graph index for nearest neighbours."),
        },
    )
    use(app, script)
    run = await detail(client, h, await start(client, h, "Explain HNSW indexes"))
    await drain(app)
    run = await detail(client, h, run["id"])
    step = run["steps"][0]
    assert run["status"] == "completed"
    assert step["status"] == "done"
    assert (step["agent"], step["handled_by"]) == ("research", "core")
    assert step["attempts"] == orchestrator.MAX_ATTEMPTS + 1  # 3 tries by research, then 1 by core
    assert len(script.calls("research")) == orchestrator.MAX_ATTEMPTS
    assert "could not finish this task" in script.calls("core")[0]["messages"][1]["content"]
    # The takeover's work is reviewed by QA, not by the core agent itself.
    assert run["review"]["qa"]["steps"] == ["s1"]


async def test_failed_step_skips_its_dependents(
    app: FastAPI, client: httpx.AsyncClient, local_models: None
) -> None:
    h = await owner(client)
    plan = {
        "steps": [
            {"id": "s1", "agent": "research", "task": "Find facts."},
            {"id": "s2", "agent": "productivity", "task": "Plan the day."},
            {"id": "s3", "agent": "document", "task": "Write it up.", "depends_on": ["s1"]},
        ]
    }
    down: Handler = lambda p: httpx.Response(503, text="down")  # noqa: E731
    use(app, Script(plan, {"research": down, "core": down}))
    run_id = await start(client, h, "Research and plan my day")
    await drain(app)
    run = await detail(client, h, run_id)
    st = {s["key"]: s["status"] for s in run["steps"]}
    assert st == {"s1": "failed", "s2": "done", "s3": "skipped"}
    assert run["status"] == "completed"  # partial success is reported, with the errors
    assert "s1 failed" in run["error"] and "s3 skipped" in run["error"]


async def test_unusable_plan_falls_back_to_keyword_routing(
    app: FastAPI, client: httpx.AsyncClient, local_models: None
) -> None:
    h = await owner(client)
    use(app, Script("sorry, I can't make a plan", {}))
    run_id = await start(client, h, "Write a cover letter for my job search and remind me tomorrow")
    await drain(app)
    run = await detail(client, h, run_id)
    assert run["plan_source"] == "fallback"
    assert {s["agent"] for s in run["steps"]} == {"career", "document", "productivity"}
    assert run["status"] == "completed"


def test_plan_and_output_parsing() -> None:
    good = json.dumps(
        {
            "steps": [
                {"id": "a", "agent": "Research Agent", "task": "look"},
                {"id": "b", "agent": "qa", "task": "x y z", "depends_on": ["a"]},
            ]
        }
    )
    steps = orchestrator.parse_plan(f"Here you go:\n```json\n{good}\n```")
    assert steps is not None and [s.agent for s in steps] == ["research", "qa"]
    assert orchestrator.parse_plan('{"steps":[{"id":"a","agent":"hacker","task":"own it"}]}') is None
    # A dependency on a later step (a possible cycle) is rejected.
    assert (
        orchestrator.parse_plan(
            '{"steps":[{"id":"a","agent":"core","task":"one","depends_on":["b"]},{"id":"b","agent":"core","task":"two"}]}'
        )
        is None
    )
    assert orchestrator.parse_plan("[]") is None
    assert orchestrator.parse_output("plain text answer\nmore").summary == "plain text answer"
    assert orchestrator.parse_output('{"summary":"s","result":"r"}').result == "r"
    assert reviewer_for("coding") == "qa" and reviewer_for("qa") == "core"


# ------------------------------------------------------------------------------- approvals


def _forgetful_memory_agent(p: dict[str, Any]) -> bytes:
    if used_tool(p):
        return out("Asked to delete it; waiting for the owner.")
    return tool_call_reply("forget_memory", {"subject": "home city"})


async def test_l3_action_waits_for_approval_and_cannot_be_replayed(
    app: FastAPI, client: httpx.AsyncClient, local_models: None
) -> None:
    h = await owner(client)
    await add(client, h, kind="fact", subject="home city", content="Lives in Chennai.")
    script = Script(
        {"steps": [{"id": "s1", "agent": "memory", "task": "Forget my home city."}]},
        {"memory": _forgetful_memory_agent},
    )
    use(app, script)
    run_id = await start(client, h, "Forget where I live")
    await drain(app)
    run = await detail(client, h, run_id)
    assert run["status"] == "waiting_approval"
    assert run["steps"][0]["status"] == "waiting_approval"
    assert run["steps"][0]["tool_calls"][0]["decision"] == "approval"
    assert script.calls("summary") == []  # nothing is summarised while waiting
    # The memory still exists: nothing destructive ran without approval.
    async with app.state.db.sessionmaker() as s:
        assert (await s.execute(select(MemoryItem))).scalar_one().subject == "home city"

    inbox = (await client.get(AP, headers=h)).json()
    assert inbox["pending"] == 1
    ap = inbox["items"][0]
    assert ap["summary"] == "Permanently delete the memory about “home city”"
    assert (ap["level"], ap["needs_code"], ap["agent"], ap["tool"]) == (3, False, "memory", "forget_memory")

    r = await client.post(f"{AP}/{ap['id']}/approve", headers=h, json={})
    assert r.status_code == 200 and r.json()["status"] == "approved"
    await drain(app)
    async with app.state.db.sessionmaker() as s:
        assert (await s.execute(select(MemoryItem))).first() is None
        approval = await s.get(Approval, uuid.UUID(ap["id"]))
        assert (
            approval is not None
            and approval.status == "executed"
            and approval.result
            == {
                "deleted": 1,
                "subject": "home city",
            }
        )
    run = await detail(client, h, run_id)
    assert run["status"] == "completed"
    assert "Approved and done: Permanently delete the memory" in run["steps"][0]["output"]["result"]

    # Replay: a second approval, or running the stored action again, is refused.
    again = await client.post(f"{AP}/{ap['id']}/approve", headers=h, json={})
    assert again.status_code == 409 and problem(again) == "conflict"
    async with app.state.db.sessionmaker() as s:
        uid = (await s.get(Approval, uuid.UUID(ap["id"]))).user_id  # type: ignore[union-attr]
        ok, res = await gateway.execute_approved(
            s, uuid.UUID(ap["id"]), ToolContext(session=s, user_id=uid, timezone="UTC")
        )
        assert not ok and res["error"] == "Not approved, expired or already used."


async def test_rejected_action_does_not_run(
    app: FastAPI, client: httpx.AsyncClient, local_models: None
) -> None:
    h = await owner(client)
    await add(client, h, kind="fact", subject="home city", content="Lives in Chennai.")
    use(
        app,
        Script(
            {"steps": [{"id": "s1", "agent": "memory", "task": "Forget."}]},
            {"memory": _forgetful_memory_agent},
        ),
    )
    run_id = await start(client, h, "Forget where I live")
    await drain(app)
    ap = (await client.get(AP, headers=h)).json()["items"][0]
    r = await client.post(f"{AP}/{ap['id']}/reject", headers=h)
    assert r.json()["status"] == "rejected"
    await drain(app)
    async with app.state.db.sessionmaker() as s:
        assert (await s.execute(select(MemoryItem))).scalar_one().subject == "home city"
    run = await detail(client, h, run_id)
    assert run["status"] == "completed"
    assert "You declined" in run["steps"][0]["output"]["result"]


async def _raw_approval(app: FastAPI, user_id: uuid.UUID, tool: str, args: dict[str, Any]) -> uuid.UUID:
    async with app.state.db.sessionmaker() as s:
        a = await gateway.request_approval(s, user_id=user_id, agent="commerce", tool=tool, args=args)
        await s.commit()
        return a.id


async def _user_id(client: httpx.AsyncClient, h: dict[str, str]) -> uuid.UUID:
    return uuid.UUID((await client.get("/api/v1/auth/me", headers=h)).json()["id"])


async def test_l4_needs_the_typed_code_and_blocked_tools_never_run(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    h = await owner(client)
    aid = await _raw_approval(app, await _user_id(client, h), "submit_job_application", {"job_url": "x"})
    ap = (await client.get(AP, headers=h)).json()["items"][0]
    assert ap["needs_code"] is True and len(ap["confirm_code"]) == 6

    r = await client.post(f"{AP}/{aid}/approve", headers=h, json={})
    assert r.status_code == 422 and problem(r) == "confirmation-required"
    r = await client.post(f"{AP}/{aid}/approve", headers=h, json={"confirm": "WRONG1"})
    assert r.status_code == 422
    r = await client.post(f"{AP}/{aid}/approve", headers=h, json={"confirm": ap["confirm_code"].lower()})
    assert r.status_code == 200 and r.json()["status"] == "approved" and r.json()["confirm_code"] is None
    # Even approved, an integration that does not exist is not run.
    async with app.state.db.sessionmaker() as s:
        ok, res = await gateway.execute_approved(
            s, aid, ToolContext(session=s, user_id=await _user_id(client, h), timezone="UTC")
        )
        assert not ok and res["error"].startswith("Not available")
        assert (await s.get(Approval, aid)).status == "failed"  # type: ignore[union-attr]


async def test_tampered_action_is_refused(app: FastAPI, client: httpx.AsyncClient) -> None:
    h = await owner(client)
    uid = await _user_id(client, h)
    await add(client, h, kind="fact", subject="home city", content="Lives in Chennai.")
    await add(client, h, kind="fact", subject="work", content="Designer.")
    aid = await _raw_approval(app, uid, "forget_memory", {"subject": "home city"})
    assert (await client.post(f"{AP}/{aid}/approve", headers=h, json={})).status_code == 200
    async with app.state.db.sessionmaker() as s:
        # Someone changes the stored action after the owner approved it.
        await s.execute(update(Approval).where(Approval.id == aid).values(arguments={"subject": "work"}))
        await s.commit()
        ok, res = await gateway.execute_approved(s, aid, ToolContext(session=s, user_id=uid, timezone="UTC"))
        assert not ok and "does not match" in res["error"]
        assert len((await s.execute(select(MemoryItem))).all()) == 2


async def test_expired_and_foreign_approvals(app: FastAPI, client: httpx.AsyncClient) -> None:
    h = await owner(client)
    other = await second_user(app, client)
    aid = await _raw_approval(app, await _user_id(client, h), "forget_memory", {"subject": "x"})
    assert (await client.post(f"{AP}/{aid}/approve", headers=other, json={})).status_code == 404
    assert (await client.get(AP, headers=other)).json()["pending"] == 0
    async with app.state.db.sessionmaker() as s:
        past = datetime.now(UTC) - timedelta(minutes=1)
        await s.execute(update(Approval).where(Approval.id == aid).values(expires_at=past))
        await s.commit()
    r = await client.post(f"{AP}/{aid}/approve", headers=h, json={})
    assert r.status_code == 409 and "expired" in r.json()["detail"]
    assert (await client.get(AP, headers=h)).json()["pending"] == 0


async def test_cancel_and_ownership(app: FastAPI, client: httpx.AsyncClient, local_models: None) -> None:
    h = await owner(client)
    other = await second_user(app, client)
    await add(client, h, kind="fact", subject="home city", content="Lives in Chennai.")
    use(
        app,
        Script(
            {"steps": [{"id": "s1", "agent": "memory", "task": "Forget."}]},
            {"memory": _forgetful_memory_agent},
        ),
    )
    run_id = await start(client, h, "Forget where I live")
    await drain(app)
    assert (await client.get(f"{A}/runs/{run_id}", headers=other)).status_code == 404
    assert (await client.post(f"{A}/runs/{run_id}/cancel", headers=other)).status_code == 404
    r = await client.post(f"{A}/runs/{run_id}/cancel", headers=h)
    assert r.json()["status"] == "cancelled"
    run = await detail(client, h, run_id)
    assert run["steps"][0]["status"] == "cancelled"
    assert run["approvals"][0]["status"] == "cancelled"
    assert (await client.get(AP, headers=h)).json()["pending"] == 0


async def test_run_validation_and_auth(client: httpx.AsyncClient) -> None:
    h = await owner(client)
    assert (await client.post(f"{A}/runs", json={"goal": "hello there"})).status_code == 401
    assert (await client.post(f"{A}/runs", headers=h, json={"goal": "x"})).status_code == 422
    r = await client.post(f"{A}/runs", headers=h, json={"goal": "fine goal", "model_ref": "bad ref"})
    assert r.status_code == 422


async def test_agents_follow_saved_procedures(app: FastAPI, client: httpx.AsyncClient) -> None:
    h = await owner(client)
    r = await client.post(
        "/api/v1/memory/procedures",
        headers=h,
        json={
            "name": "Weekly review",
            "description": "How I review my week",
            "steps": ["Inbox zero", "Plan Monday"],
        },
    )
    assert r.status_code == 201, r.text
    async with app.state.db.sessionmaker() as s:
        ctx = ToolContext(session=s, user_id=await _user_id(client, h), timezone="UTC", actor="productivity")
        ok, res = await run_tool(ctx, "find_procedure", '{"query": "weekly"}')
        assert ok and res["procedures"][0]["steps"] == ["Inbox zero", "Plan Monday"]
        ok, res = await run_tool(ctx, "find_procedure", '{"query": "taxes"}')
        assert ok and res["procedures"] == []


async def test_retry_does_not_repeat_a_change(
    app: FastAPI, client: httpx.AsyncClient, local_models: None
) -> None:
    """An attempt that made a change and then failed must not make the change again on retry."""
    h = await owner(client)
    calls = {"n": 0}

    def flaky_productivity(p: dict[str, Any]) -> httpx.Response | bytes:
        calls["n"] += 1
        if calls["n"] == 1:
            return tool_call_reply("create_reminder", {"title": "Walk at 7"})
        if calls["n"] == 2:
            return httpx.Response(503, text="model crashed after the tool call")
        if not used_tool(p):  # the retry tries the same change again
            assert "Already done in an earlier attempt" in p["messages"][1]["content"]
            return tool_call_reply("create_reminder", {"title": "Walk at 7"})
        return out("Reminder set.")

    use(
        app,
        Script(
            {"steps": [{"id": "s1", "agent": "productivity", "task": "Remind me."}]},
            {"productivity": flaky_productivity},
        ),
    )
    run_id = await start(client, h, "Remind me to walk")
    await drain(app)
    run = await detail(client, h, run_id)
    assert run["steps"][0]["status"] == "done" and run["steps"][0]["attempts"] == 2
    notes = (await client.get("/api/v1/notifications", headers=h, params={"limit": 50})).json()["items"]
    assert [n["title"] for n in notes].count("Walk at 7") == 1


def test_fallback_gives_each_agent_its_own_part() -> None:
    steps = orchestrator.fallback_plan("Write a cover letter and remind me tomorrow")
    assert [s.agent for s in steps] == ["career", "document", "productivity"]
    assert steps[2].task.startswith("Do only the part of this goal that the Productivity Agent handles:")
    single = orchestrator.fallback_plan("What's new?")
    assert [(s.agent, s.task) for s in single] == [("core", "What's new?")]

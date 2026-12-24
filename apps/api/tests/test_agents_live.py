"""Checkpoint 6, live: a real local model runs a multi-agent task with at least three specialised agents.

Runs against the TEST database with the real Ollama model (no scripted provider). Skipped when Ollama is
not running. Prints the run so the result can be read, not just asserted.
"""

from __future__ import annotations

import json

import httpx
import pytest
from fastapi import FastAPI

from jarvis.core.config import get_settings
from jarvis.modules.llm.router import ollama_chat_models
from tests.conftest import STRONG_PASSWORD
from tests.test_memory_api import bearer, drain, owner

pytestmark = pytest.mark.live

GOAL = (
    "Research the benefits of a morning walk, set a reminder to walk at 7 am tomorrow, "
    "and write a short one-week walking plan document."
)


async def test_checkpoint_three_agents_with_the_local_model(app: FastAPI, client: httpx.AsyncClient) -> None:
    try:
        models = await ollama_chat_models(get_settings())
    except httpx.HTTPError:
        models = []
    if not models:
        pytest.skip("Ollama is not running or has no chat model")
    app.state.agent_retry_base = 2.0
    # Test settings deliberately point away from real models; this one test uses the real local Ollama.
    app.state.settings = app.state.settings.model_copy(
        update={"ollama_base_url": get_settings().ollama_base_url}
    )
    h = await owner(client)
    r = await client.post(
        "/api/v1/agents/runs", headers=h, json={"goal": GOAL, "model_ref": f"ollama:{models[0]}"}
    )
    assert r.status_code == 202, r.text
    run_id = r.json()["id"]
    await drain(app)
    # A slow local model can outlast the 15-minute access token: sign in again before reading the result.
    login = await client.post(
        "/api/v1/auth/login", json={"email": "owner@example.com", "password": STRONG_PASSWORD}
    )
    assert login.status_code == 200, login.text
    h = bearer(login.json()["access_token"])
    run = (await client.get(f"/api/v1/agents/runs/{run_id}", headers=h)).json()

    report = {
        "model": models[0],
        "status": run["status"],
        "plan_source": run["plan_source"],
        "agents": run["agents"],
        "steps": [
            {
                "key": s["key"],
                "agent": s["agent"],
                "handled_by": s["handled_by"],
                "status": s["status"],
                "attempts": s["attempts"],
                "depends_on": s["depends_on"],
                "tools": [(c["tool"], c["decision"], c["ok"]) for c in s["tool_calls"]],
                "summary": (s["output"] or {}).get("summary"),
                "seconds": s["started_at"]
                and s["finished_at"]
                and f"{s['started_at']} -> {s['finished_at']}",
            }
            for s in run["steps"]
        ],
        "review": run["review"],
        "result": run["result"],
        "error": run["error"],
    }
    print("\nCHECKPOINT-6 " + json.dumps(report, indent=2))

    assert run["status"] == "completed", report
    assert len(set(run["agents"]) - {"core", "qa"}) >= 3, report
    assert run["result"], report

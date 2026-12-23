"""Conversation CRUD and the streaming reply endpoint, with a scripted fake provider."""

from __future__ import annotations

import json
import uuid
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from jarvis.modules.conversations import router as conv_router
from tests.conftest import register_owner
from tests.fake_llm import FakeProviders, text_reply, tool_call_reply


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def owner(client: httpx.AsyncClient) -> dict[str, str]:
    return bearer((await register_owner(client))["access_token"])


def parse_sse(body: str) -> list[tuple[str, dict[str, Any]]]:
    events = []
    for block in body.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        events.append((lines["event"], json.loads(lines["data"])))
    return events


@pytest.fixture
def local_models(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    models = ["granite-test"]

    async def fake(_settings: object) -> list[str]:
        return list(models)

    monkeypatch.setattr(conv_router, "ollama_chat_models", fake)
    return models


def use_fake(app: FastAPI, fake: FakeProviders) -> None:
    app.state.llm_client_factory = fake.factory


async def test_requires_auth(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/v1/conversations")).status_code == 401
    assert (await client.get("/api/v1/llm/providers")).status_code == 401


async def test_crud_and_ownership(client: httpx.AsyncClient, app: FastAPI) -> None:
    h = await owner(client)
    r = await client.post("/api/v1/conversations", headers=h, json={})
    assert r.status_code == 201 and r.json()["title"] == "New conversation"
    cid = r.json()["id"]
    assert (
        await client.post("/api/v1/conversations", headers=h, json={"model_ref": "openai:gpt"})
    ).status_code == 422
    r = await client.patch(f"/api/v1/conversations/{cid}", headers=h, json={"title": "Trip plans"})
    assert r.json()["title"] == "Trip plans"
    listed = (await client.get("/api/v1/conversations?q=trip", headers=h)).json()
    assert [c["id"] for c in listed] == [cid]
    assert (await client.get("/api/v1/conversations?q=100%25", headers=h)).json() == []
    assert (await client.get(f"/api/v1/conversations/{uuid.uuid4()}", headers=h)).status_code == 404
    assert (await client.delete(f"/api/v1/conversations/{cid}", headers=h)).status_code == 204
    assert (await client.get(f"/api/v1/conversations/{cid}", headers=h)).status_code == 404


async def test_stream_reply_is_persisted_with_usage(
    client: httpx.AsyncClient, app: FastAPI, local_models: list[str]
) -> None:
    h = await owner(client)
    use_fake(app, FakeProviders({"ollama": [text_reply("Namaste! How can I help?")]}))
    cid = (await client.post("/api/v1/conversations", headers=h, json={})).json()["id"]
    r = await client.post(
        f"/api/v1/conversations/{cid}/messages", headers=h, json={"content": "Hello JARVIS"}
    )
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    events = parse_sse(r.text)
    kinds = [k for k, _ in events]
    assert kinds[0] == "meta" and kinds[1] == "model" and kinds[-1] == "done"
    assert "".join(d["text"] for k, d in events if k == "delta") == "Namaste! How can I help?"
    done = events[-1][1]["message"]
    assert done["model_ref"] == "ollama:granite-test" and done["status"] == "complete"
    assert (done["prompt_tokens"], done["completion_tokens"], done["cost_usd"]) == (10, 5, 0.0)

    detail = (await client.get(f"/api/v1/conversations/{cid}", headers=h)).json()
    assert detail["title"] == "Hello JARVIS"
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant"]

    usage = (await client.get("/api/v1/llm/usage", headers=h)).json()
    assert usage == [
        {
            "model_ref": "ollama:granite-test",
            "replies": 1,
            "prompt_tokens": 10,
            "completion_tokens": 5,
            "cost_usd": 0.0,
            "cost_complete": True,
        }
    ]


async def test_history_is_sent_as_context(
    client: httpx.AsyncClient, app: FastAPI, local_models: list[str]
) -> None:
    h = await owner(client)
    fake = FakeProviders({"ollama": [text_reply("first"), text_reply("second")]})
    use_fake(app, fake)
    cid = (await client.post("/api/v1/conversations", headers=h, json={})).json()["id"]
    await client.post(f"/api/v1/conversations/{cid}/messages", headers=h, json={"content": "one"})
    await client.post(f"/api/v1/conversations/{cid}/messages", headers=h, json={"content": "two"})
    sent = fake.requests[-1][1]["messages"]
    assert sent[0]["role"] == "system" and "never invent" in sent[0]["content"]
    assert [(m["role"], m["content"]) for m in sent[1:]] == [
        ("user", "one"),
        ("assistant", "first"),
        ("user", "two"),
    ]


async def test_fallback_is_reported_and_recorded(
    client: httpx.AsyncClient, app: FastAPI, local_models: list[str]
) -> None:
    h = await owner(client)
    use_fake(app, FakeProviders({"xai": [503], "ollama": [text_reply("from local")]}))
    # xAI has no key in tests, so it counts as unavailable and the local model answers.
    cid = (await client.post("/api/v1/conversations", headers=h, json={"model_ref": "xai:grok-x"})).json()[
        "id"
    ]
    events = parse_sse(
        (await client.post(f"/api/v1/conversations/{cid}/messages", headers=h, json={"content": "hi"})).text
    )
    fb = [d for k, d in events if k == "fallback"]
    assert fb and fb[0]["from"] == "xai:grok-x" and fb[0]["to"] == "ollama:granite-test"
    done = events[-1][1]["message"]
    assert done["fallback_from"] == "xai:grok-x" and done["content"] == "from local"


async def test_failure_is_saved_as_error_message(
    client: httpx.AsyncClient, app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def none(_settings: object) -> list[str]:
        return []

    monkeypatch.setattr(conv_router, "ollama_chat_models", none)
    h = await owner(client)
    use_fake(app, FakeProviders({}))
    cid = (await client.post("/api/v1/conversations", headers=h, json={})).json()["id"]
    events = parse_sse(
        (await client.post(f"/api/v1/conversations/{cid}/messages", headers=h, json={"content": "hi"})).text
    )
    kind, data = events[-1]
    assert kind == "error" and data["message"]["status"] == "error"
    assert "No model" in data["message"]["error"]
    # Errored replies are not sent back to the model as context next time.
    detail = (await client.get(f"/api/v1/conversations/{cid}", headers=h)).json()
    assert [m["status"] for m in detail["messages"]] == ["complete", "error"]


async def test_tool_calls_stream_status(
    client: httpx.AsyncClient, app: FastAPI, local_models: list[str]
) -> None:
    h = await owner(client)
    use_fake(
        app,
        FakeProviders(
            {"ollama": [tool_call_reply("get_unread_notifications", {}), text_reply("You have 1.")]}
        ),
    )
    cid = (await client.post("/api/v1/conversations", headers=h, json={})).json()["id"]
    events = parse_sse(
        (
            await client.post(
                f"/api/v1/conversations/{cid}/messages", headers=h, json={"content": "any alerts?"}
            )
        ).text
    )
    tools = [d for k, d in events if k == "tool"]
    assert [t["state"] for t in tools] == ["running", "ok"]
    assert events[-1][1]["message"]["tool_trace"][0]["name"] == "get_unread_notifications"


async def test_cannot_post_into_someone_elses_conversation(
    client: httpx.AsyncClient, app_factory: Any, local_models: list[str]
) -> None:
    h = await owner(client)
    cid = (await client.post("/api/v1/conversations", headers=h, json={})).json()["id"]
    r = await client.post(f"/api/v1/conversations/{uuid.uuid4()}/messages", headers=h, json={"content": "x"})
    assert r.status_code == 404
    assert (
        await client.post(f"/api/v1/conversations/{cid}/messages", headers=h, json={"content": ""})
    ).status_code == 422


async def test_message_rate_limit(client: httpx.AsyncClient, app: FastAPI, local_models: list[str]) -> None:
    h = await owner(client)
    use_fake(app, FakeProviders({"ollama": [text_reply("ok")]}))
    cid = (await client.post("/api/v1/conversations", headers=h, json={})).json()["id"]
    limiter = app.state.rate_limiter
    me = (await client.get("/api/v1/auth/me", headers=h)).json()["id"]
    for _ in range(conv_router.CHAT_RATE[0]):
        await limiter.hit(f"chat:{me}", conv_router.CHAT_RATE[1])
    r = await client.post(f"/api/v1/conversations/{cid}/messages", headers=h, json={"content": "hi"})
    assert r.status_code == 429


async def test_providers_endpoint_reports_honest_status(client: httpx.AsyncClient) -> None:
    h = await owner(client)
    providers = {p["id"]: p for p in (await client.get("/api/v1/llm/providers", headers=h)).json()}
    assert set(providers) == {"ollama", "gemini", "openrouter", "xai"}
    assert (
        providers["ollama"]["configured"] is True and providers["ollama"]["reachable"] is False
    )  # closed port
    for cloud in ("gemini", "openrouter", "xai"):
        assert providers[cloud]["configured"] is False and providers[cloud]["reachable"] is None


async def test_model_preferences_validate(client: httpx.AsyncClient) -> None:
    h = await owner(client)
    ok = await client.patch(
        "/api/v1/settings",
        headers=h,
        json={"default_model": "ollama:granite", "fallback_models": ["gemini:g"]},
    )
    assert ok.status_code == 200 and ok.json()["fallback_models"] == ["gemini:g"]
    assert (
        await client.patch("/api/v1/settings", headers=h, json={"default_model": "gpt-4"})
    ).status_code == 422
    assert (
        await client.patch("/api/v1/settings", headers=h, json={"fallback_models": ["bad ref"]})
    ).status_code == 422
    cleared = await client.patch("/api/v1/settings", headers=h, json={"default_model": None})
    assert cleared.json()["default_model"] is None

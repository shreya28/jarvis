"""Client parsing, error classification and the engine's fallback / tool loop (no network)."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest

from jarvis.core.config import Settings
from jarvis.modules.llm import engine
from jarvis.modules.llm.client import (
    Finish,
    OpenAICompatClient,
    ProviderRejected,
    ProviderUnavailable,
    TextDelta,
    Usage,
)
from jarvis.modules.llm.providers import estimate_cost, parse_model_ref, provider_specs
from tests.fake_llm import FakeProviders, sse, text_reply, tool_call_reply


def client_for(response: httpx.Response | Exception) -> OpenAICompatClient:
    def handler(_: httpx.Request) -> httpx.Response:
        if isinstance(response, Exception):
            raise response
        return response

    return OpenAICompatClient("http://fake/v1", None, transport=httpx.MockTransport(handler))


async def collect(client: OpenAICompatClient) -> list[Any]:
    try:
        return [ev async for ev in client.stream_chat("m", [{"role": "user", "content": "hi"}])]
    finally:
        await client.aclose()


async def test_streams_text_usage_and_finish() -> None:
    events = await collect(client_for(httpx.Response(200, content=text_reply("Hello there", split=4))))
    text = "".join(e.text for e in events if isinstance(e, TextDelta))
    assert text == "Hello there"
    usage = next(e for e in events if isinstance(e, Usage))
    assert (usage.prompt_tokens, usage.completion_tokens, usage.cost_usd) == (10, 5, None)
    assert isinstance(events[-1], Finish) and events[-1].reason == "stop"


async def test_accumulates_streamed_tool_call_arguments() -> None:
    events = await collect(
        client_for(
            httpx.Response(200, content=tool_call_reply("get_current_time", {"timezone": "Asia/Kolkata"}))
        )
    )
    finish = events[-1]
    assert isinstance(finish, Finish) and finish.reason == "tool_calls"
    assert finish.tool_calls[0].name == "get_current_time"
    assert finish.tool_calls[0].arguments == '{"timezone": "Asia/Kolkata"}'


async def test_provider_reported_cost_is_kept() -> None:
    body = sse(
        {"choices": [{"index": 0, "delta": {"content": "x"}, "finish_reason": "stop"}]},
        {"choices": [], "usage": {"prompt_tokens": 1, "completion_tokens": 1, "cost": 0.00042}},
    )
    events = await collect(client_for(httpx.Response(200, content=body)))
    assert next(e for e in events if isinstance(e, Usage)).cost_usd == pytest.approx(0.00042)


@pytest.mark.parametrize(
    ("response", "kind"),
    [
        (httpx.Response(503, text="down"), ProviderUnavailable),
        (httpx.Response(429, text="slow down"), ProviderUnavailable),
        (httpx.ConnectError("refused"), ProviderUnavailable),
        (httpx.ReadTimeout("slow"), ProviderUnavailable),
        (httpx.Response(401, text="bad key"), ProviderRejected),
        (httpx.Response(404, text="no such model"), ProviderRejected),
    ],
)
async def test_errors_are_classified(response: httpx.Response | Exception, kind: type[Exception]) -> None:
    with pytest.raises(kind):
        await collect(client_for(response))


async def test_in_stream_error_object_is_rejected() -> None:
    body = sse({"error": {"message": "model overloaded"}})
    with pytest.raises(ProviderRejected, match="overloaded"):
        await collect(client_for(httpx.Response(200, content=body)))


def test_model_refs_and_cost(settings: Settings) -> None:
    assert parse_model_ref("ollama:granite4.1:3b") == ("ollama", "granite4.1:3b")
    for bad in ("granite", "openai:gpt", "ollama:"):
        with pytest.raises(ValueError):
            parse_model_ref(bad)
    assert estimate_cost(settings, "ollama:x", 100, 100) == 0.0
    assert estimate_cost(settings, "gemini:unknown", 100, 100) is None
    priced = settings.model_copy(update={"model_prices": {"gemini:m": (1.0, 2.0)}})
    assert estimate_cost(priced, "gemini:m", 1_000_000, 500_000) == pytest.approx(2.0)


def test_cloud_providers_unconfigured_without_keys(settings: Settings) -> None:
    specs = provider_specs(settings.model_copy(update={"gemini_api_key": None, "xai_api_key": None}))
    assert specs["ollama"].configured
    assert not specs["gemini"].configured and not specs["xai"].configured


async def run(fake: FakeProviders, settings: Settings, chain: list[str], tool_ctx: Any = None) -> list[Any]:
    return [
        ev
        async for ev in engine.run_turn(
            settings=settings,
            messages=[{"role": "user", "content": "hi"}],
            model_chain=chain,
            tool_ctx=tool_ctx,
            client_factory=fake.factory,
        )
    ]


async def test_falls_back_when_first_provider_unavailable(settings: Settings) -> None:
    fake = FakeProviders({"gemini": [503], "ollama": [text_reply("local answer")]})
    events = await run(fake, settings, ["gemini:g", "ollama:o"])
    assert any(isinstance(e, engine.FellBack) and e.to_ref == "ollama:o" for e in events)
    done = events[-1]
    assert isinstance(done, engine.Completed) and done.text == "local answer" and done.model_ref == "ollama:o"
    assert done.cost_usd == 0.0


async def test_rejected_request_is_not_retried_elsewhere(settings: Settings) -> None:
    fake = FakeProviders({"gemini": [401], "ollama": [text_reply("should not be used")]})
    events = await run(fake, settings, ["gemini:g", "ollama:o"])
    assert isinstance(events[-1], engine.Failed) and "401" in events[-1].message
    assert [p for p, _ in fake.requests] == ["gemini"]


async def test_all_providers_down_reports_failure(settings: Settings) -> None:
    fake = FakeProviders({"gemini": [503], "ollama": [httpx.ConnectError("refused")]})
    events = await run(fake, settings, ["gemini:g", "ollama:o"])
    assert isinstance(events[-1], engine.Failed)


async def test_empty_chain_fails_cleanly(settings: Settings) -> None:
    events = await run(FakeProviders({}), settings, [])
    assert isinstance(events[-1], engine.Failed) and "No model" in events[-1].message


async def test_tool_loop_runs_tool_and_returns_final_answer(settings: Settings) -> None:
    from jarvis.modules.llm.tools import ToolContext

    fake = FakeProviders(
        {
            "ollama": [
                tool_call_reply("get_current_time", {"timezone": "Asia/Kolkata"}),
                text_reply("It is late."),
            ]
        }
    )
    ctx = ToolContext(session=None, user_id=uuid.uuid4(), timezone="UTC")  # type: ignore[arg-type]
    events = await run(fake, settings, ["ollama:o"], tool_ctx=ctx)
    finished = [e for e in events if isinstance(e, engine.ToolFinished)]
    assert finished and finished[0].ok and finished[0].result["timezone"] == "Asia/Kolkata"
    done = events[-1]
    assert isinstance(done, engine.Completed) and done.text == "It is late."
    assert done.tool_trace[0]["name"] == "get_current_time"
    assert (done.prompt_tokens, done.completion_tokens) == (30, 13)  # summed across both rounds
    second_request = fake.requests[1][1]
    assert second_request["messages"][-1]["role"] == "tool"
    assert "tools" in second_request


async def test_unknown_tool_and_bad_arguments_do_not_crash(settings: Settings) -> None:
    from jarvis.modules.llm.tools import ToolContext, run_tool

    ctx = ToolContext(session=None, user_id=uuid.uuid4(), timezone="UTC")  # type: ignore[arg-type]
    assert (await run_tool(ctx, "delete_everything", "{}"))[0] is False
    assert (await run_tool(ctx, "get_current_time", "{not json"))[0] is False
    ok, res = await run_tool(ctx, "get_current_time", '{"timezone": "Mars/Base"}')
    assert ok and "error" in res


async def test_runaway_tool_loop_is_stopped(settings: Settings) -> None:
    from jarvis.modules.llm.tools import ToolContext

    fake = FakeProviders({"ollama": [tool_call_reply("get_current_time", {})]})  # repeats forever
    ctx = ToolContext(session=None, user_id=uuid.uuid4(), timezone="UTC")  # type: ignore[arg-type]
    events = await run(fake, settings, ["ollama:o"], tool_ctx=ctx)
    assert isinstance(events[-1], engine.Failed) and "too many tool calls" in events[-1].message


async def test_local_model_list_cache_reuses_success_only(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from jarvis.modules.llm import router as llm_router

    calls = {"n": 0}

    async def fake(_s: Settings) -> list[str]:
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.ConnectError("down")
        return ["m"]

    monkeypatch.setattr(llm_router, "ollama_chat_models", fake)
    monkeypatch.setattr(llm_router, "_LOCAL_CACHE", {})
    with pytest.raises(httpx.ConnectError):
        await llm_router.cached_ollama_chat_models(settings)
    assert await llm_router.cached_ollama_chat_models(settings) == ["m"]
    assert await llm_router.cached_ollama_chat_models(settings) == ["m"]
    assert calls["n"] == 2  # the failure was not cached; the success was

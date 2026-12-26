"""One conversational turn: model routing, fallback, streaming and the tool-call loop.

Fallback rule: a provider that is *unavailable* (network, timeout, 429, 5xx) before it has produced
any text is skipped and the next model in the chain is tried; the switch is reported to the client.
Once text has streamed, a failure ends the turn with an error instead of silently changing model.
A *rejected* request (bad key, unknown model, invalid input) is never retried elsewhere.

Circuit breakers (Phase 7): a provider that failed repeatedly is paused for a cooldown and skipped at once
(reported as unavailable, so the chain falls back) instead of making every turn wait for its timeout.
"""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from jarvis.core import telemetry
from jarvis.core.config import Settings
from jarvis.core.logging import get_logger
from jarvis.core.reliability import breakers
from jarvis.modules.llm.client import (
    Finish,
    OpenAICompatClient,
    ProviderRejected,
    ProviderUnavailable,
    TextDelta,
    Usage,
)
from jarvis.modules.llm.providers import estimate_cost, make_client, parse_model_ref, provider_specs
from jarvis.modules.llm.tools import ToolContext, run_tool, tool_schemas

log = get_logger("jarvis.llm")

MAX_TOOL_ROUNDS = 4


# ---- events streamed to the caller ----
@dataclass(slots=True)
class Started:
    model_ref: str


@dataclass(slots=True)
class FellBack:
    from_ref: str
    to_ref: str
    reason: str


@dataclass(slots=True)
class Text:
    text: str


@dataclass(slots=True)
class ToolStarted:
    call_id: str
    name: str
    arguments: str


@dataclass(slots=True)
class ToolFinished:
    call_id: str
    name: str
    ok: bool
    result: dict[str, Any]


@dataclass(slots=True)
class Completed:
    model_ref: str
    text: str
    finish_reason: str
    prompt_tokens: int | None
    completion_tokens: int | None
    cost_usd: float | None
    latency_ms: int
    tool_trace: list[dict[str, Any]] = field(default_factory=list)


@dataclass(slots=True)
class Failed:
    model_ref: str | None
    message: str
    partial_text: str
    latency_ms: int
    tool_trace: list[dict[str, Any]] = field(default_factory=list)


EngineEvent = Started | FellBack | Text | ToolStarted | ToolFinished | Completed | Failed

ClientFactory = Callable[[str], OpenAICompatClient]


ToolRunner = Callable[[str, str, str], Awaitable[tuple[bool, dict[str, Any]]]]  # (call_id, name, args)


def default_client_factory(settings: Settings) -> ClientFactory:
    specs = provider_specs(settings)

    def factory(ref: str) -> OpenAICompatClient:
        provider, _ = parse_model_ref(ref)
        spec = specs[provider]
        if not spec.configured:
            raise ProviderRejected(f"{spec.name} is not configured (no API key in .env).")
        return make_client(spec, settings)

    return factory


def trace_status_error(message: str) -> Any:
    from opentelemetry.trace import Status, StatusCode

    return Status(StatusCode.ERROR, message[:200])


def _add(a: int | None, b: int | None) -> int | None:
    if a is None and b is None:
        return None
    return (a or 0) + (b or 0)


async def run_turn(
    *,
    settings: Settings,
    messages: list[dict[str, Any]],
    model_chain: list[str],
    tool_ctx: ToolContext | None,
    client_factory: ClientFactory | None = None,
    tools_override: list[dict[str, Any]] | None = None,
    tool_runner: ToolRunner | None = None,
    max_rounds: int = MAX_TOOL_ROUNDS,
) -> AsyncIterator[EngineEvent]:
    """Stream one model turn, running tool calls between rounds.

    Chat passes only `tool_ctx` (read-only L1 tools). Agents pass their own tool schemas and a runner that
    sends every call through the permission gateway.
    """
    factory = client_factory or default_client_factory(settings)
    started = time.perf_counter()

    def elapsed() -> int:
        return int((time.perf_counter() - started) * 1000)

    tools = (
        (tools_override if tools_override is not None else tool_schemas()) if tool_ctx is not None else None
    )
    tools = tools or None

    chain = list(dict.fromkeys(model_chain))  # de-duplicate, keep order
    if not chain:
        yield Failed(None, "No model is available. Start Ollama or add a provider key.", "", elapsed())
        return

    convo = list(messages)
    text_parts: list[str] = []
    trace: list[dict[str, Any]] = []
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    reported_cost: float | None = None
    any_cost_reported = False

    idx = 0
    ref = chain[0]
    yield Started(ref)
    rounds = 0
    while True:
        rounds += 1
        produced_text = False
        finish: Finish | None = None
        error: Exception | None = None
        client: OpenAICompatClient | None = None
        try:
            provider_name: str = parse_model_ref(ref)[0]
        except ValueError:
            provider_name = "unknown"
        breaker = breakers(settings).get(provider_name)
        paused = not breaker.allow()
        if paused:
            error = ProviderUnavailable(
                f"{provider_name} is paused after repeated failures; "
                f"it will be tried again in {int(breaker.retry_in()) + 1} s."
            )
        else:
            try:
                client = factory(ref)
            except (ProviderRejected, ValueError) as exc:
                error = exc

        call_started = time.perf_counter()
        span = telemetry.tracer().start_span(
            "llm.call", attributes={"llm.provider": provider_name, "llm.model_ref": ref, "llm.round": rounds}
        )
        if client is not None:
            try:
                _, model = parse_model_ref(ref)
                async for ev in client.stream_chat(model, convo, tools=tools):
                    if isinstance(ev, TextDelta):
                        produced_text = True
                        text_parts.append(ev.text)
                        yield Text(ev.text)
                    elif isinstance(ev, Usage):
                        prompt_tokens = _add(prompt_tokens, ev.prompt_tokens)
                        completion_tokens = _add(completion_tokens, ev.completion_tokens)
                        if ev.cost_usd is not None:
                            any_cost_reported = True
                            reported_cost = (reported_cost or 0.0) + ev.cost_usd
                    elif isinstance(ev, Finish):
                        finish = ev
            except (ProviderUnavailable, ProviderRejected) as exc:
                error = exc
            finally:
                await client.aclose()
            # Only a provider that could not be reached counts against its breaker; a rejection (bad key,
            # unknown model) means it is up.
            if isinstance(error, ProviderUnavailable):
                breaker.record_failure(str(error))
            else:
                breaker.record_success()
        outcome = "paused" if paused else ("ok" if error is None else type(error).__name__)
        span.set_attribute("llm.outcome", outcome)
        if prompt_tokens is not None:
            span.set_attribute("llm.prompt_tokens", prompt_tokens)
        if error is not None:
            span.set_status(trace_status_error(str(error)))
        span.end()
        telemetry.count(
            "jarvis.llm.calls", "Model calls by provider and outcome", provider=provider_name, outcome=outcome
        )
        telemetry.record_ms(
            "jarvis.llm.duration",
            "Model call duration",
            (time.perf_counter() - call_started) * 1000,
            provider=provider_name,
        )

        if error is not None:
            retryable = isinstance(error, ProviderUnavailable) or (
                isinstance(error, ProviderRejected) and "not configured" in str(error)
            )
            if retryable and not produced_text and rounds == 1 and not text_parts and idx + 1 < len(chain):
                idx += 1
                log.warning("llm_fallback", from_ref=ref, to_ref=chain[idx], reason=str(error))
                yield FellBack(ref, chain[idx], str(error))
                ref = chain[idx]
                rounds = 0
                continue
            log.warning("llm_failed", model=ref, error=str(error))
            yield Failed(ref, str(error), "".join(text_parts), elapsed(), trace)
            return

        if finish is None:
            yield Failed(
                ref, "The provider ended the reply without finishing.", "".join(text_parts), elapsed(), trace
            )
            return
        if finish.reason == "tool_calls" and finish.tool_calls and tool_ctx is not None:
            if rounds > max_rounds:
                yield Failed(
                    ref, "Stopped: too many tool calls in one turn.", "".join(text_parts), elapsed(), trace
                )
                return
            convo.append(
                {
                    "role": "assistant",
                    "content": "".join(text_parts) or None,
                    "tool_calls": [
                        {
                            "id": c.id,
                            "type": "function",
                            "function": {"name": c.name, "arguments": c.arguments},
                        }
                        for c in finish.tool_calls
                    ],
                }
            )
            for call in finish.tool_calls:
                yield ToolStarted(call.id, call.name, call.arguments)
                if tool_runner is not None:
                    ok, result = await tool_runner(call.id, call.name, call.arguments)
                else:
                    ok, result = await run_tool(tool_ctx, call.name, call.arguments)
                trace.append({"id": call.id, "name": call.name, "arguments": call.arguments, "ok": ok})
                yield ToolFinished(call.id, call.name, ok, result)
                convo.append({"role": "tool", "tool_call_id": call.id, "content": json.dumps(result)})
            text_parts = []  # the final answer comes after the tool results
            continue

        cost = (
            reported_cost
            if any_cost_reported
            else estimate_cost(settings, ref, prompt_tokens, completion_tokens)
        )
        yield Completed(
            ref, "".join(text_parts), finish.reason, prompt_tokens, completion_tokens, cost, elapsed(), trace
        )
        return

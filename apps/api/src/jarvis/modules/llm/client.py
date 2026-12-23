"""Streaming client for OpenAI-compatible chat endpoints.

Ollama (`/v1`), Google Gemini (OpenAI compatibility layer), OpenRouter and xAI all accept the same
`POST /chat/completions` request and stream Server-Sent Events, so one client serves all four.

Error classes decide what the router may do next:
- ProviderUnavailable: network failure, timeout, 429 or 5xx → safe to try the next provider.
- ProviderRejected: any other 4xx (bad key, unknown model, invalid request) → stop and report.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

import httpx


class ProviderError(Exception):
    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class ProviderUnavailable(ProviderError):
    """Transient: the next provider in the fallback chain may be tried."""


class ProviderRejected(ProviderError):
    """Permanent for this request: do not retry elsewhere silently."""


@dataclass(slots=True)
class TextDelta:
    text: str


@dataclass(slots=True)
class ToolCall:
    id: str
    name: str
    arguments: str  # raw JSON text as streamed


@dataclass(slots=True)
class Usage:
    prompt_tokens: int | None
    completion_tokens: int | None
    cost_usd: float | None = None  # only when the provider itself reports it


@dataclass(slots=True)
class Finish:
    reason: str  # stop | length | tool_calls | content_filter | ...
    tool_calls: list[ToolCall] = field(default_factory=list)


StreamEvent = TextDelta | Usage | Finish


def _classify(status: int, body: str) -> ProviderError:
    snippet = body[:300].replace("\n", " ")
    if status == 429 or status >= 500:
        return ProviderUnavailable(f"Provider returned {status}: {snippet}", status=status)
    return ProviderRejected(f"Provider returned {status}: {snippet}", status=status)


class OpenAICompatClient:
    def __init__(
        self,
        base_url: str,
        api_key: str | None,
        *,
        timeout: float = 120,
        extra_headers: dict[str, str] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        headers = {"Content-Type": "application/json", **(extra_headers or {})}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers=headers,
            timeout=httpx.Timeout(timeout, connect=5),
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def list_models(self) -> list[str]:
        try:
            r = await self._client.get("/models", timeout=8)
        except httpx.HTTPError as exc:
            raise ProviderUnavailable(f"Cannot reach provider: {type(exc).__name__}") from exc
        if r.status_code != 200:
            raise _classify(r.status_code, r.text)
        data = r.json().get("data", [])
        return sorted(str(m["id"]) for m in data if isinstance(m, dict) and "id" in m)

    async def stream_chat(
        self,
        model: str,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float | None = None,
    ) -> AsyncIterator[StreamEvent]:
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if tools:
            payload["tools"] = tools
        if temperature is not None:
            payload["temperature"] = temperature

        calls: dict[int, ToolCall] = {}
        finish_reason: str | None = None
        try:
            async with self._client.stream("POST", "/chat/completions", json=payload) as r:
                if r.status_code != 200:
                    body = (await r.aread()).decode("utf-8", "replace")
                    raise _classify(r.status_code, body)
                async for line in r.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    if "error" in chunk:
                        msg = (
                            chunk["error"].get("message")
                            if isinstance(chunk["error"], dict)
                            else chunk["error"]
                        )
                        raise ProviderRejected(f"Provider error: {msg}")
                    usage = chunk.get("usage")
                    if usage:
                        cost = usage.get("cost")
                        yield Usage(
                            prompt_tokens=usage.get("prompt_tokens"),
                            completion_tokens=usage.get("completion_tokens"),
                            cost_usd=float(cost) if isinstance(cost, int | float) else None,
                        )
                    for choice in chunk.get("choices") or []:
                        delta = choice.get("delta") or {}
                        if delta.get("content"):
                            yield TextDelta(delta["content"])
                        for tc in delta.get("tool_calls") or []:
                            idx = int(tc.get("index", 0))
                            fn = tc.get("function") or {}
                            cur = calls.get(idx)
                            if cur is None:
                                cur = calls[idx] = ToolCall(
                                    id=tc.get("id") or f"call_{idx}", name="", arguments=""
                                )
                            if tc.get("id"):
                                cur.id = tc["id"]
                            if fn.get("name"):
                                cur.name += fn["name"]
                            if fn.get("arguments"):
                                cur.arguments += fn["arguments"]
                        if choice.get("finish_reason"):
                            finish_reason = choice["finish_reason"]
        except httpx.TimeoutException as exc:
            raise ProviderUnavailable("Provider timed out.") from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailable(f"Cannot reach provider: {type(exc).__name__}") from exc

        ordered = [calls[i] for i in sorted(calls)]
        if ordered and finish_reason in (None, "stop"):
            finish_reason = "tool_calls"  # some servers report "stop" alongside tool calls
        yield Finish(reason=finish_reason or "stop", tool_calls=ordered)

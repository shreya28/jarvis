"""A scripted OpenAI-compatible server for tests: no network, deterministic streams."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx

from jarvis.modules.llm.client import OpenAICompatClient


def sse(*chunks: dict[str, Any], done: bool = True) -> bytes:
    body = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks)
    if done:
        body += "data: [DONE]\n\n"
    return body.encode()


def text_reply(text: str, *, prompt: int = 10, completion: int = 5, split: int = 3) -> bytes:
    parts = [text[i : i + split] for i in range(0, len(text), split)] or [""]
    chunks: list[dict[str, Any]] = [{"choices": [{"index": 0, "delta": {"content": p}}]} for p in parts]
    chunks.append({"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]})
    chunks.append({"choices": [], "usage": {"prompt_tokens": prompt, "completion_tokens": completion}})
    return sse(*chunks)


def tool_call_reply(name: str, args: dict[str, Any], call_id: str = "call_1") -> bytes:
    raw = json.dumps(args)
    half = len(raw) // 2
    return sse(
        {
            "choices": [
                {
                    "index": 0,
                    "delta": {
                        "tool_calls": [
                            {"index": 0, "id": call_id, "function": {"name": name, "arguments": raw[:half]}}
                        ]
                    },
                }
            ]
        },
        {
            "choices": [
                {"index": 0, "delta": {"tool_calls": [{"index": 0, "function": {"arguments": raw[half:]}}]}}
            ]
        },
        {"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]},
        {"choices": [], "usage": {"prompt_tokens": 20, "completion_tokens": 8}},
    )


Responder = Callable[[dict[str, Any]], httpx.Response]


class FakeProviders:
    """Maps provider id → list of responders consumed in order (the last one repeats)."""

    def __init__(self, script: dict[str, list[Responder | bytes | int | Exception]]) -> None:
        self.script = script
        self.requests: list[tuple[str, dict[str, Any]]] = []

    def _respond(self, provider: str, request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content or b"{}")
        self.requests.append((provider, payload))
        queue = self.script.get(provider) or [503]
        step = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(step, Exception):
            raise step
        if isinstance(step, int):
            return httpx.Response(step, text=f"scripted {step}")
        if isinstance(step, bytes):
            return httpx.Response(200, content=step, headers={"content-type": "text/event-stream"})
        return step(payload)

    def factory(self, ref: str) -> OpenAICompatClient:
        provider = ref.split(":", 1)[0]
        transport = httpx.MockTransport(lambda req: self._respond(provider, req))
        return OpenAICompatClient("http://fake/v1", "test-key", transport=transport)

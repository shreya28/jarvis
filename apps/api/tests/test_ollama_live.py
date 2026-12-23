"""Live check against the local Ollama server. Skipped automatically when Ollama is not running."""

from __future__ import annotations

import httpx
import pytest

from jarvis.core.config import get_settings
from jarvis.modules.llm import engine
from jarvis.modules.llm.router import ollama_chat_models


async def _models() -> list[str]:
    try:
        return await ollama_chat_models(get_settings())
    except httpx.HTTPError:
        return []


@pytest.mark.live
async def test_local_model_answers_through_the_engine() -> None:
    models = await _models()
    if not models:
        pytest.skip("Ollama is not running or has no chat model")
    events = [
        ev
        async for ev in engine.run_turn(
            settings=get_settings(),
            messages=[{"role": "user", "content": "Reply with exactly one word: ready"}],
            model_chain=[f"ollama:{models[0]}"],
            tool_ctx=None,
        )
    ]
    done = events[-1]
    assert isinstance(done, engine.Completed), getattr(done, "message", done)
    assert done.text.strip()
    assert done.cost_usd == 0.0

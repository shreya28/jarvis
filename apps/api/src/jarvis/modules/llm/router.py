"""Model providers: status, available models, usage totals."""

from __future__ import annotations

import asyncio
import time
from decimal import Decimal

import httpx
from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import func, select

from jarvis.core.config import Settings
from jarvis.core.deps import CurrentUser, SessionDep, SettingsDep
from jarvis.modules.conversations.models import Conversation, Message
from jarvis.modules.llm.client import ProviderError
from jarvis.modules.llm.providers import ProviderSpec, make_client, provider_specs

router = APIRouter(prefix="/llm", tags=["llm"])


class ProviderStatus(BaseModel):
    id: str
    name: str
    local: bool
    configured: bool
    reachable: bool | None  # None = not checked because it is not configured
    models: list[str]
    error: str | None


async def ollama_chat_models(settings: Settings) -> list[str]:
    """Local models that can chat (Ollama's native API reports capabilities; embeddings are excluded)."""
    async with httpx.AsyncClient(timeout=5) as client:
        r = await client.get(settings.ollama_base_url.rstrip("/") + "/api/tags")
        r.raise_for_status()
    out = []
    for m in r.json().get("models", []):
        caps = m.get("capabilities")
        if caps is None or "completion" in caps:
            out.append(str(m["name"]))
    return sorted(out)


_LOCAL_CACHE: dict[str, tuple[float, list[str]]] = {}
LOCAL_CACHE_SECONDS = 30.0


async def cached_ollama_chat_models(settings: Settings) -> list[str]:
    """Same as ollama_chat_models, but reuses a successful answer for 30 s (used on every message).
    Failures are never cached, so a server that comes back is noticed on the next message."""
    key = settings.ollama_base_url
    hit = _LOCAL_CACHE.get(key)
    now = time.monotonic()
    if hit and now - hit[0] < LOCAL_CACHE_SECONDS:
        return hit[1]
    models = await ollama_chat_models(settings)
    _LOCAL_CACHE[key] = (now, models)
    return models


async def probe(spec: ProviderSpec, settings: Settings) -> ProviderStatus:
    if not spec.configured:
        return ProviderStatus(
            id=spec.id,
            name=spec.name,
            local=spec.local,
            configured=False,
            reachable=None,
            models=[],
            error=None,
        )
    try:
        if spec.id == "ollama":
            models = await ollama_chat_models(settings)
        else:
            client = make_client(spec, settings)
            try:
                models = await client.list_models()
            finally:
                await client.aclose()
        return ProviderStatus(
            id=spec.id,
            name=spec.name,
            local=spec.local,
            configured=True,
            reachable=True,
            models=models,
            error=None,
        )
    except (ProviderError, httpx.HTTPError) as exc:
        message = str(exc) if isinstance(exc, ProviderError) else f"Cannot reach {spec.name}"
        return ProviderStatus(
            id=spec.id,
            name=spec.name,
            local=spec.local,
            configured=True,
            reachable=False,
            models=[],
            error=message,
        )


@router.get("/providers", response_model=list[ProviderStatus])
async def list_providers(_: CurrentUser, settings: SettingsDep) -> list[ProviderStatus]:
    specs = provider_specs(settings).values()
    return list(await asyncio.gather(*(probe(s, settings) for s in specs)))


class UsageRow(BaseModel):
    model_ref: str
    replies: int
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float | None  # None when no reply for this model had a known cost
    cost_complete: bool  # False if some replies had unknown cost


@router.get("/usage", response_model=list[UsageRow])
async def usage(user: CurrentUser, session: SessionDep) -> list[UsageRow]:
    q = (
        select(
            Message.model_ref,
            func.count(),
            func.coalesce(func.sum(Message.prompt_tokens), 0),
            func.coalesce(func.sum(Message.completion_tokens), 0),
            func.sum(Message.cost_usd),
            func.count(Message.cost_usd),
        )
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(Conversation.user_id == user.id, Message.role == "assistant", Message.model_ref.is_not(None))
        .group_by(Message.model_ref)
        .order_by(func.count().desc())
    )
    rows = (await session.execute(q)).all()
    out = []
    for ref, n, pt, ct, cost, n_costed in rows:
        out.append(
            UsageRow(
                model_ref=ref,
                replies=n,
                prompt_tokens=int(pt),
                completion_tokens=int(ct),
                cost_usd=float(cost) if isinstance(cost, Decimal | float | int) else None,
                cost_complete=n_costed == n,
            )
        )
    return out

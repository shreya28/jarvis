"""Conversations: CRUD plus a streaming reply endpoint (Server-Sent Events over POST)."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any

import anyio
import httpx
from fastapi import APIRouter, Query, Request, Response, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from jarvis.core.config import Settings
from jarvis.core.deps import CurrentUser, SessionDep, SettingsDep, get_rate_limiter
from jarvis.core.errors import NotFound, RateLimited
from jarvis.core.logging import get_logger
from jarvis.db.session import Database
from jarvis.modules.audit import service as audit
from jarvis.modules.conversations.models import Conversation, Message
from jarvis.modules.llm import engine
from jarvis.modules.llm.providers import parse_model_ref
from jarvis.modules.llm.router import cached_ollama_chat_models as ollama_chat_models
from jarvis.modules.llm.tools import ToolContext
from jarvis.modules.memory import service as memory
from jarvis.modules.memory.extract import extract_and_save
from jarvis.modules.settings.models import UserSettings
from jarvis.modules.settings.router import SettingsData

router = APIRouter(prefix="/conversations", tags=["conversations"])
log = get_logger("jarvis.conversations")

HISTORY_LIMIT = 40  # messages sent back to the model as context
CHAT_RATE = (30, 60)  # replies per window (seconds)


def _check_ref(v: str | None) -> str | None:
    if v is not None:
        parse_model_ref(v)
    return v


class ConversationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    title: str
    model_ref: str | None
    created_at: datetime
    updated_at: datetime


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    role: str
    content: str
    status: str
    error: str | None
    model_ref: str | None
    prompt_tokens: int | None
    completion_tokens: int | None
    cost_usd: float | None
    latency_ms: int | None
    tool_trace: list[dict[str, Any]]
    fallback_from: str | None
    memory_refs: list[dict[str, Any]] = []
    created_at: datetime

    @field_validator("cost_usd", mode="before")
    @classmethod
    def _dec(cls, v: object) -> object:
        return float(v) if isinstance(v, Decimal) else v


class ConversationDetail(ConversationOut):
    messages: list[MessageOut]


class ConversationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str | None = Field(default=None, min_length=1, max_length=120)
    model_ref: str | None = Field(default=None, max_length=160)

    @field_validator("model_ref")
    @classmethod
    def _ref(cls, v: str | None) -> str | None:
        return _check_ref(v)


class ConversationPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str | None = Field(default=None, min_length=1, max_length=120)
    model_ref: str | None = Field(default=None, max_length=160)

    @field_validator("model_ref")
    @classmethod
    def _ref(cls, v: str | None) -> str | None:
        return _check_ref(v)


class MessageCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content: str = Field(min_length=1, max_length=20_000)
    model_ref: str | None = Field(default=None, max_length=160)

    @field_validator("model_ref")
    @classmethod
    def _ref(cls, v: str | None) -> str | None:
        return _check_ref(v)


async def _owned(session: AsyncSession, user_id: uuid.UUID, conversation_id: uuid.UUID) -> Conversation:
    convo = await session.get(Conversation, conversation_id)
    if convo is None or convo.user_id != user_id:
        raise NotFound("Conversation not found.")
    return convo


@router.get("", response_model=list[ConversationOut])
async def list_conversations(
    user: CurrentUser,
    session: SessionDep,
    q: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> list[Conversation]:
    stmt = select(Conversation).where(Conversation.user_id == user.id)
    if q:
        escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        like = f"%{escaped}%"
        stmt = stmt.where(Conversation.title.ilike(like))
    stmt = stmt.order_by(Conversation.updated_at.desc()).limit(limit)
    return list((await session.execute(stmt)).scalars())


@router.post("", response_model=ConversationOut, status_code=status.HTTP_201_CREATED)
async def create_conversation(
    body: ConversationCreate, user: CurrentUser, session: SessionDep
) -> Conversation:
    convo = Conversation(
        id=uuid.uuid4(), user_id=user.id, title=body.title or "New conversation", model_ref=body.model_ref
    )
    session.add(convo)
    await session.commit()
    await session.refresh(convo)
    return convo


@router.get("/{conversation_id}", response_model=ConversationDetail)
async def get_conversation(
    conversation_id: uuid.UUID, user: CurrentUser, session: SessionDep
) -> dict[str, Any]:
    convo = await _owned(session, user.id, conversation_id)
    msgs = (
        await session.execute(
            select(Message)
            .where(Message.conversation_id == convo.id)
            .order_by(Message.created_at, Message.id)
        )
    ).scalars()
    return {**ConversationOut.model_validate(convo).model_dump(), "messages": list(msgs)}


@router.patch("/{conversation_id}", response_model=ConversationOut)
async def patch_conversation(
    conversation_id: uuid.UUID, body: ConversationPatch, user: CurrentUser, session: SessionDep
) -> Conversation:
    convo = await _owned(session, user.id, conversation_id)
    for k, v in body.model_dump(exclude_unset=True).items():
        if k == "title" and v is None:
            continue
        setattr(convo, k, v)
    await session.commit()
    await session.refresh(convo)
    return convo


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(conversation_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> Response:
    convo = await _owned(session, user.id, conversation_id)
    await session.execute(delete(Conversation).where(Conversation.id == convo.id))
    audit.record(session, "conversation.delete", user.id)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ------------------------------------------------------------------ streaming reply


async def _resolve_chain(
    settings: Settings, prefs: SettingsData, convo: Conversation, requested: str | None
) -> list[str]:
    chain: list[str] = []
    for ref in (
        requested,
        convo.model_ref,
        prefs.default_model,
        settings.default_model,
        *prefs.fallback_models,
    ):
        if ref and ref not in chain:
            chain.append(ref)
    if not any(r.startswith("ollama:") for r in chain):
        # Always end on a local model when one exists (only looked up when the chain has none).
        try:
            local = await ollama_chat_models(settings)
        except httpx.HTTPError:
            local = []
        if local:
            chain.append(f"ollama:{local[0]}")
    return chain


def _system_prompt(prefs: SettingsData, owner_name: str) -> str:
    now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    return (
        f"You are {prefs.assistant_name}, the personal AI assistant of {owner_name}. "
        f"Current time: {now}. The owner's time zone is {prefs.timezone}. "
        "Be concise, accurate and direct. If you do not know something, say so; never invent facts, "
        "results or capabilities. You can only use the tools provided to you; you cannot send messages, "
        "make purchases or change anything outside this conversation."
    )


def _finished(background: set[asyncio.Task[Any]]) -> Any:
    def done(task: asyncio.Task[Any]) -> None:
        background.discard(task)
        if not task.cancelled() and task.exception() is not None:
            log.error("memory_extract_crashed", error=repr(task.exception()))

    return done


def _sse(event: str, data: dict[str, Any]) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n".encode()


@router.post("/{conversation_id}/messages")
async def send_message(
    conversation_id: uuid.UUID,
    body: MessageCreate,
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
) -> StreamingResponse:
    limiter = get_rate_limiter(request)
    if await limiter.hit(f"chat:{user.id}", CHAT_RATE[1]) > CHAT_RATE[0]:
        raise RateLimited("Too many messages. Wait a minute and try again.")

    convo = await _owned(session, user.id, conversation_id)
    row = await session.get(UserSettings, user.id)
    prefs = SettingsData.model_validate(row.data if row else {})
    chain = await _resolve_chain(settings, prefs, convo, body.model_ref)

    history = list(
        (
            await session.execute(
                select(Message)
                .where(Message.conversation_id == convo.id, Message.status == "complete")
                .order_by(Message.created_at.desc(), Message.id.desc())
                .limit(HISTORY_LIMIT)
            )
        ).scalars()
    )[::-1]

    user_msg = Message(id=uuid.uuid4(), conversation_id=convo.id, role="user", content=body.content)
    session.add(user_msg)
    first_message = not history
    if first_message and convo.title == "New conversation":
        title = " ".join(body.content.split())
        convo.title = (title[:77] + "…") if len(title) > 80 else title
    convo.updated_at = datetime.now(UTC)
    await session.commit()

    messages: list[dict[str, Any]] = [{"role": "system", "content": _system_prompt(prefs, user.display_name)}]
    messages += [{"role": m.role, "content": m.content} for m in history]
    messages.append({"role": "user", "content": body.content})

    db: Database = request.app.state.db
    # Tests (and future plugins) may provide their own client factory; production uses the real providers.
    client_factory: engine.ClientFactory | None = getattr(request.app.state, "llm_client_factory", None)
    user_id = user.id
    convo_id = convo.id
    assistant_id = uuid.uuid4()
    embedder = request.app.state.embedder
    redis = request.app.state.redis
    background: set[asyncio.Task[Any]] = request.app.state.background_tasks
    user_text = body.content
    user_msg_id = user_msg.id

    async def stream() -> AsyncIterator[bytes]:
        yield _sse(
            "meta",
            {
                "conversation_id": str(convo_id),
                "user_message_id": str(user_msg.id),
                "assistant_message_id": str(assistant_id),
                "title": convo.title,
                "model_chain": chain,
            },
        )
        state: dict[str, Any] = {
            "fallback_from": None,
            "final": None,
            "partial": [],
            "model": None,
            "memory_refs": [],
        }
        if prefs.use_memory:
            try:
                async with db.sessionmaker() as ms:
                    recalled = await memory.recall_for_reply(
                        ms, embedder, redis, user_id=user_id, conversation_id=convo_id, message=user_text
                    )
                    messages[0]["content"] += memory.memory_prompt(recalled)
                    state["memory_refs"] = memory.memory_refs(recalled)
                    await ms.commit()
            except Exception:  # memory must never stop a reply
                log.exception("memory_recall_failed")
            if state["memory_refs"]:
                yield _sse("memory", {"items": state["memory_refs"]})

        async def persist() -> MessageOut:
            final = state["final"]
            async with db.sessionmaker() as s:
                if isinstance(final, engine.Completed):
                    msg = Message(
                        id=assistant_id,
                        conversation_id=convo_id,
                        role="assistant",
                        content=final.text,
                        status="complete",
                        model_ref=final.model_ref,
                        prompt_tokens=final.prompt_tokens,
                        completion_tokens=final.completion_tokens,
                        cost_usd=Decimal(str(final.cost_usd)) if final.cost_usd is not None else None,
                        latency_ms=final.latency_ms,
                        tool_trace=final.tool_trace,
                        fallback_from=state["fallback_from"],
                        memory_refs=state["memory_refs"],
                    )
                else:
                    failed = final or engine.Failed(
                        state["model"], "Stopped before the reply finished.", "".join(state["partial"]), 0
                    )
                    msg = Message(
                        id=assistant_id,
                        conversation_id=convo_id,
                        role="assistant",
                        content=failed.partial_text,
                        status="error",
                        error=failed.message,
                        model_ref=failed.model_ref,
                        latency_ms=failed.latency_ms or None,
                        tool_trace=failed.tool_trace,
                        fallback_from=state["fallback_from"],
                        memory_refs=state["memory_refs"],
                    )
                s.add(msg)
                await s.execute(
                    update(Conversation).where(Conversation.id == convo_id).values(updated_at=func.now())
                )
                await s.commit()
                await s.refresh(msg)
                return MessageOut.model_validate(msg)

        saved: MessageOut | None = None
        try:
            async with db.sessionmaker() as tool_session:
                ctx = ToolContext(
                    session=tool_session, user_id=user_id, timezone=prefs.timezone, embedder=embedder
                )
                try:
                    async for ev in engine.run_turn(
                        settings=settings,
                        messages=messages,
                        model_chain=chain,
                        tool_ctx=ctx,
                        client_factory=client_factory,
                    ):
                        if isinstance(ev, engine.Started):
                            state["model"] = ev.model_ref
                            yield _sse("model", {"model_ref": ev.model_ref})
                        elif isinstance(ev, engine.FellBack):
                            state["fallback_from"] = state["fallback_from"] or ev.from_ref
                            state["model"] = ev.to_ref
                            yield _sse(
                                "fallback", {"from": ev.from_ref, "to": ev.to_ref, "reason": ev.reason}
                            )
                        elif isinstance(ev, engine.Text):
                            state["partial"].append(ev.text)
                            yield _sse("delta", {"text": ev.text})
                        elif isinstance(ev, engine.ToolStarted):
                            state["partial"] = []
                            yield _sse("tool", {"id": ev.call_id, "name": ev.name, "state": "running"})
                        elif isinstance(ev, engine.ToolFinished):
                            yield _sse(
                                "tool",
                                {"id": ev.call_id, "name": ev.name, "state": "ok" if ev.ok else "error"},
                            )
                        else:
                            state["final"] = ev
                except Exception as exc:  # never leave the client hanging
                    log.exception("chat_stream_crashed")
                    state["final"] = engine.Failed(
                        state["model"], f"Internal error: {type(exc).__name__}", "".join(state["partial"]), 0
                    )
                finally:
                    with anyio.CancelScope(shield=True):
                        await tool_session.rollback()
        finally:
            # Runs even when the client disconnects (Stop button): keep what was written so far.
            with anyio.CancelScope(shield=True):
                saved = await persist()
        if saved is None:  # pragma: no cover - persist() always returns or raises
            return
        if prefs.learn_from_conversations and saved.status == "complete":
            task = asyncio.create_task(
                extract_and_save(
                    settings=settings,
                    db=db,
                    embedder=embedder,
                    user_id=user_id,
                    conversation_id=convo_id,
                    message_id=user_msg_id,
                    text=user_text,
                    model_chain=chain,
                    client_factory=client_factory,
                ),
                name=f"memory-extract-{assistant_id}",
            )
            background.add(task)
            task.add_done_callback(_finished(background))
        out = saved.model_dump(mode="json")
        yield _sse("done" if out["status"] == "complete" else "error", {"message": out})

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )

"""Memory API: browse, search, add, edit (versioned), delete, procedures, export/import, status."""

from __future__ import annotations

import base64
import binascii
import json
import uuid
from dataclasses import asdict
from datetime import datetime
from typing import Annotated, Any, Literal, cast

from fastapi import APIRouter, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import CursorResult, delete, func, select

from jarvis.core.deps import CurrentUser, SessionDep, get_rate_limiter
from jarvis.core.errors import NotFound, RateLimited
from jarvis.core.logging import get_logger
from jarvis.modules.audit import service as audit
from jarvis.modules.conversations.models import Conversation
from jarvis.modules.memory import archive
from jarvis.modules.memory.embeddings import Embedder
from jarvis.modules.memory.models import (
    MEMORY_KINDS,
    MemoryEmbedding,
    MemoryItem,
    MemoryVersion,
    Procedure,
    ProcedureVersion,
)
from jarvis.modules.memory.procedures import save_procedure
from jarvis.modules.memory.service import (
    MAX_CONTENT,
    embed_pending,
    revise_memory,
    save_memory,
    search_episodes,
    search_memories,
    working_memory,
)

router = APIRouter(prefix="/memory", tags=["memory"])
log = get_logger(__name__)

Kind = Literal["fact", "preference", "person", "project", "event", "other"]
MAX_IMPORT_BYTES = 20 * 1024 * 1024
FORGET_ALL_PHRASE = "DELETE ALL MEMORIES"


def _embedder(request: Request) -> Embedder:
    return request.app.state.embedder  # type: ignore[no-any-return]


# --------------------------------------------------------------------------------------- schemas


class ItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: str
    subject: str
    content: str
    importance: int
    pinned: bool
    source: str
    source_conversation_id: uuid.UUID | None
    source_message_id: uuid.UUID | None
    version: int
    use_count: int
    last_used_at: datetime | None
    created_at: datetime
    updated_at: datetime
    embedded: bool = False
    score: float | None = None
    reasons: list[str] = []


class VersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    version: int
    subject: str
    content: str
    reason: str
    source: str
    source_message_id: uuid.UUID | None
    created_at: datetime


class ItemDetail(ItemOut):
    versions: list[VersionOut]


class ItemCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Kind = "fact"
    subject: str = Field(min_length=1, max_length=120)
    content: str = Field(min_length=1, max_length=MAX_CONTENT)
    importance: int = Field(default=3, ge=1, le=5)
    pinned: bool = False


class ItemPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject: str | None = Field(default=None, min_length=1, max_length=120)
    content: str | None = Field(default=None, min_length=1, max_length=MAX_CONTENT)
    importance: int | None = Field(default=None, ge=1, le=5)
    pinned: bool | None = None


class ItemList(BaseModel):
    items: list[ItemOut]
    total: int


class Stats(BaseModel):
    total: int
    by_kind: dict[str, int]
    by_source: dict[str, int]
    embedded: int
    pending_embeddings: int
    embed_model: str
    procedures: int


class EpisodeOut(BaseModel):
    message_id: uuid.UUID
    conversation_id: uuid.UUID
    conversation_title: str
    role: str
    snippet: str
    created_at: datetime


class WorkingOut(BaseModel):
    conversation_id: uuid.UUID
    recalled: list[ItemOut]
    turns: int
    updated_at: str | None


class ProcedureOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    description: str
    steps: list[str]
    version: int
    created_at: datetime
    updated_at: datetime


class ProcedureVersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    version: int
    name: str
    description: str
    steps: list[str]
    created_at: datetime


class ProcedureDetail(ProcedureOut):
    versions: list[ProcedureVersionOut]


class ProcedureIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=2000)
    steps: list[Annotated[str, Field(min_length=1, max_length=500)]] = Field(min_length=1, max_length=50)


class ExportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    passphrase: str = Field(min_length=archive.MIN_PASSPHRASE, max_length=200)


class ImportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    passphrase: str = Field(min_length=1, max_length=200)
    data: str = Field(
        min_length=1, max_length=MAX_IMPORT_BYTES * 4 // 3 + 4, description="base64 of the .jmem file"
    )


class ImportOut(BaseModel):
    created: int
    updated: int
    unchanged: int
    skipped: int
    procedures: int


class ForgetAllIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirm: str


# ----------------------------------------------------------------------------------------- helpers


async def _owned_item(session: SessionDep, user_id: uuid.UUID, item_id: uuid.UUID) -> MemoryItem:
    item = await session.get(MemoryItem, item_id)
    if item is None or item.user_id != user_id:
        raise NotFound("Memory not found.")
    return item


async def _embedded_ids(session: SessionDep, items: list[MemoryItem]) -> set[uuid.UUID]:
    if not items:
        return set()
    rows = await session.execute(
        select(MemoryEmbedding.item_id, MemoryEmbedding.content_version).where(
            MemoryEmbedding.item_id.in_([i.id for i in items])
        )
    )
    versions = {i.id: i.version for i in items}
    return {item_id for item_id, v in rows if versions.get(item_id) == v}


def _out(item: MemoryItem, embedded: set[uuid.UUID], **extra: Any) -> ItemOut:
    out = ItemOut.model_validate(item)
    out.embedded = item.id in embedded
    for k, v in extra.items():
        setattr(out, k, v)
    return out


async def _try_embed(request: Request, session: SessionDep, user_id: uuid.UUID) -> None:
    """Best effort: if the embedding model is down, the item is embedded later by reindex or the next save."""
    await embed_pending(session, _embedder(request), user_id, limit=8)
    await session.commit()


# ------------------------------------------------------------------------------------------- items


@router.get("/items", response_model=ItemList)
async def list_items(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    q: Annotated[str | None, Query(max_length=300)] = None,
    kind: Annotated[list[Kind] | None, Query()] = None,
    pinned: bool | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ItemList:
    if q and q.strip():
        hits = await search_memories(
            session, _embedder(request), user.id, q, limit=limit, kinds=list(kind) if kind else None
        )
        if pinned is not None:
            hits = [h for h in hits if h.item.pinned == pinned]
        embedded = await _embedded_ids(session, [h.item for h in hits])
        return ItemList(
            items=[_out(h.item, embedded, score=round(h.score, 4), reasons=h.reasons) for h in hits],
            total=len(hits),
        )
    stmt = select(MemoryItem).where(MemoryItem.user_id == user.id)
    if kind:
        stmt = stmt.where(MemoryItem.kind.in_(kind))
    if pinned is not None:
        stmt = stmt.where(MemoryItem.pinned.is_(pinned))
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    items = list(
        (
            await session.execute(
                stmt.order_by(MemoryItem.pinned.desc(), MemoryItem.updated_at.desc())
                .limit(limit)
                .offset(offset)
            )
        ).scalars()
    )
    embedded = await _embedded_ids(session, items)
    return ItemList(items=[_out(i, embedded) for i in items], total=int(total))


@router.post("/items", response_model=ItemOut, status_code=status.HTTP_201_CREATED)
async def create_item(body: ItemCreate, request: Request, user: CurrentUser, session: SessionDep) -> ItemOut:
    result = await save_memory(
        session,
        user_id=user.id,
        kind=body.kind,
        subject=body.subject,
        content=body.content,
        importance=body.importance,
        pinned=True if body.pinned else None,  # re-saving never silently unpins
        source="manual",
        reason="Added by you",
    )
    audit.record(session, "memory.saved", user.id, outcome=result.outcome, kind=body.kind)
    await session.commit()
    await _try_embed(request, session, user.id)
    await session.refresh(result.item)
    return _out(result.item, await _embedded_ids(session, [result.item]))


@router.get("/items/{item_id}", response_model=ItemDetail)
async def get_item(item_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> ItemDetail:
    item = await _owned_item(session, user.id, item_id)
    versions = (
        await session.execute(
            select(MemoryVersion)
            .where(MemoryVersion.item_id == item.id)
            .order_by(MemoryVersion.version.desc())
        )
    ).scalars()
    base = _out(item, await _embedded_ids(session, [item]))
    return ItemDetail(**base.model_dump(), versions=[VersionOut.model_validate(v) for v in versions])


@router.patch("/items/{item_id}", response_model=ItemOut)
async def update_item(
    item_id: uuid.UUID, body: ItemPatch, request: Request, user: CurrentUser, session: SessionDep
) -> ItemOut:
    item = await _owned_item(session, user.id, item_id)
    try:
        changed = await revise_memory(
            session,
            item,
            content=body.content,
            subject=body.subject,
            importance=body.importance,
            pinned=body.pinned,
            reason="Edited by you",
            source="manual",
        )
    except ValueError as exc:
        from fastapi.exceptions import RequestValidationError

        raise RequestValidationError([{"loc": ["body"], "msg": str(exc), "type": "value_error"}]) from exc
    if changed:
        audit.record(session, "memory.edited", user.id, item_id=str(item.id), version=item.version)
    await session.commit()
    if changed:
        await _try_embed(request, session, user.id)
    await session.refresh(item)
    return _out(item, await _embedded_ids(session, [item]))


@router.delete("/items/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_item(item_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> Response:
    """Permanent: the item, its history and its embedding are erased."""
    item = await _owned_item(session, user.id, item_id)
    await session.delete(item)
    audit.record(session, "memory.deleted", user.id, item_id=str(item_id))
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/forget-all", status_code=status.HTTP_200_OK)
async def forget_all(body: ForgetAllIn, user: CurrentUser, session: SessionDep) -> dict[str, int]:
    """Erase every memory and procedure. Conversations are kept (delete those separately)."""
    if body.confirm != FORGET_ALL_PHRASE:
        from fastapi.exceptions import RequestValidationError

        raise RequestValidationError(
            [
                {
                    "loc": ["body", "confirm"],
                    "msg": f"Type '{FORGET_ALL_PHRASE}' to confirm",
                    "type": "value_error",
                }
            ]
        )
    items = cast(
        CursorResult[Any], await session.execute(delete(MemoryItem).where(MemoryItem.user_id == user.id))
    ).rowcount
    procs = cast(
        CursorResult[Any], await session.execute(delete(Procedure).where(Procedure.user_id == user.id))
    ).rowcount
    audit.record(session, "memory.forgot_all", user.id, memories=items, procedures=procs)
    await session.commit()
    return {"memories": int(items or 0), "procedures": int(procs or 0)}


# ------------------------------------------------------------------------------- status and search


@router.get("/stats", response_model=Stats)
async def stats(request: Request, user: CurrentUser, session: SessionDep) -> Stats:
    by_kind = dict(
        (
            await session.execute(
                select(MemoryItem.kind, func.count())
                .where(MemoryItem.user_id == user.id)
                .group_by(MemoryItem.kind)
            )
        ).all()
    )
    by_source = dict(
        (
            await session.execute(
                select(MemoryItem.source, func.count())
                .where(MemoryItem.user_id == user.id)
                .group_by(MemoryItem.source)
            )
        ).all()
    )
    embedder = _embedder(request)
    embedded = (
        await session.execute(
            select(func.count())
            .select_from(MemoryItem)
            .join(MemoryEmbedding, MemoryEmbedding.item_id == MemoryItem.id)
            .where(
                MemoryItem.user_id == user.id,
                MemoryEmbedding.content_version == MemoryItem.version,
                MemoryEmbedding.model == embedder.model,
            )
        )
    ).scalar_one()
    procedures = (
        await session.execute(select(func.count()).select_from(Procedure).where(Procedure.user_id == user.id))
    ).scalar_one()
    total = sum(by_kind.values())
    return Stats(
        total=total,
        by_kind={k: int(by_kind.get(k, 0)) for k in MEMORY_KINDS},
        by_source={k: int(v) for k, v in by_source.items()},
        embedded=int(embedded),
        pending_embeddings=total - int(embedded),
        embed_model=embedder.model,
        procedures=int(procedures),
    )


@router.post("/reindex")
async def reindex(request: Request, user: CurrentUser, session: SessionDep) -> dict[str, int]:
    limiter = get_rate_limiter(request)
    if await limiter.hit(f"memory-reindex:{user.id}", 60) > 5:
        raise RateLimited("Reindexing is limited to 5 times a minute.")
    done = 0
    for _ in range(20):  # at most 20 batches of 64 per call
        n = await embed_pending(session, _embedder(request), user.id)
        await session.commit()
        done += n
        if n == 0:
            break
    return {"embedded": done}


@router.get("/episodes", response_model=list[EpisodeOut])
async def episodes(
    user: CurrentUser,
    session: SessionDep,
    q: Annotated[str, Query(min_length=1, max_length=300)],
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> list[EpisodeOut]:
    return [EpisodeOut(**asdict(e)) for e in await search_episodes(session, user.id, q, limit=limit)]


@router.get("/working/{conversation_id}", response_model=WorkingOut)
async def working(
    conversation_id: uuid.UUID, request: Request, user: CurrentUser, session: SessionDep
) -> WorkingOut:
    convo = await session.get(Conversation, conversation_id)
    if convo is None or convo.user_id != user.id:
        raise NotFound("Conversation not found.")
    wm = await working_memory(request.app.state.redis, conversation_id)
    ids = [uuid.UUID(i) for i in wm["recalled"]]
    items = (
        list(
            (
                await session.execute(
                    select(MemoryItem).where(MemoryItem.user_id == user.id, MemoryItem.id.in_(ids))
                )
            ).scalars()
        )
        if ids
        else []
    )
    embedded = await _embedded_ids(session, items)
    return WorkingOut(
        conversation_id=conversation_id,
        recalled=[_out(i, embedded) for i in items],
        turns=wm["turns"],
        updated_at=wm["updated_at"],
    )


# -------------------------------------------------------------------------------------- procedures


async def _owned_procedure(session: SessionDep, user_id: uuid.UUID, procedure_id: uuid.UUID) -> Procedure:
    proc = await session.get(Procedure, procedure_id)
    if proc is None or proc.user_id != user_id:
        raise NotFound("Procedure not found.")
    return proc


@router.get("/procedures", response_model=list[ProcedureOut])
async def list_procedures(user: CurrentUser, session: SessionDep) -> list[ProcedureOut]:
    rows = (
        await session.execute(select(Procedure).where(Procedure.user_id == user.id).order_by(Procedure.name))
    ).scalars()
    return [ProcedureOut.model_validate(p) for p in rows]


@router.post("/procedures", response_model=ProcedureOut, status_code=status.HTTP_201_CREATED)
async def create_procedure(body: ProcedureIn, user: CurrentUser, session: SessionDep) -> ProcedureOut:
    existing = (
        await session.execute(
            select(Procedure).where(
                Procedure.user_id == user.id, Procedure.name == " ".join(body.name.split())
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        from jarvis.core.errors import Conflict

        raise Conflict("A procedure with this name already exists. Edit it instead.")
    proc, _ = await save_procedure(
        session, user.id, name=body.name, description=body.description, steps=body.steps
    )
    audit.record(session, "procedure.saved", user.id, procedure_id=str(proc.id))
    await session.commit()
    await session.refresh(proc)
    return ProcedureOut.model_validate(proc)


@router.get("/procedures/{procedure_id}", response_model=ProcedureDetail)
async def get_procedure(procedure_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> ProcedureDetail:
    proc = await _owned_procedure(session, user.id, procedure_id)
    versions = (
        await session.execute(
            select(ProcedureVersion)
            .where(ProcedureVersion.procedure_id == proc.id)
            .order_by(ProcedureVersion.version.desc())
        )
    ).scalars()
    return ProcedureDetail(
        **ProcedureOut.model_validate(proc).model_dump(),
        versions=[ProcedureVersionOut.model_validate(v) for v in versions],
    )


@router.put("/procedures/{procedure_id}", response_model=ProcedureOut)
async def update_procedure(
    procedure_id: uuid.UUID, body: ProcedureIn, user: CurrentUser, session: SessionDep
) -> ProcedureOut:
    proc = await _owned_procedure(session, user.id, procedure_id)
    clash = (
        await session.execute(
            select(Procedure.id).where(
                Procedure.user_id == user.id,
                Procedure.name == " ".join(body.name.split()),
                Procedure.id != proc.id,
            )
        )
    ).first()
    if clash:
        from jarvis.core.errors import Conflict

        raise Conflict("Another procedure already has this name.")
    _, changed = await save_procedure(
        session, user.id, name=body.name, description=body.description, steps=body.steps, procedure=proc
    )
    if changed:
        audit.record(session, "procedure.edited", user.id, procedure_id=str(proc.id), version=proc.version)
    await session.commit()
    await session.refresh(proc)
    return ProcedureOut.model_validate(proc)


@router.delete("/procedures/{procedure_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_procedure(procedure_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> Response:
    proc = await _owned_procedure(session, user.id, procedure_id)
    await session.delete(proc)
    audit.record(session, "procedure.deleted", user.id, procedure_id=str(procedure_id))
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ----------------------------------------------------------------------------------- export/import


@router.post(
    "/export", response_class=Response, responses={200: {"content": {"application/octet-stream": {}}}}
)
async def export_memories(
    body: ExportIn, request: Request, user: CurrentUser, session: SessionDep
) -> Response:
    limiter = get_rate_limiter(request)
    if await limiter.hit(f"memory-export:{user.id}", 60) > 5:
        raise RateLimited("Exports are limited to 5 a minute.")
    bundle = await archive.build_bundle(session, user.id)
    blob = archive.encrypt(json.dumps(bundle, ensure_ascii=False).encode(), body.passphrase)
    audit.record(session, "memory.exported", user.id, **bundle["counts"])
    await session.commit()
    stamp = bundle["exported_at"][:10]
    return Response(
        blob,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="jarvis-memory-{stamp}.jmem"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/import", response_model=ImportOut)
async def import_memories(
    body: ImportIn, request: Request, user: CurrentUser, session: SessionDep
) -> ImportOut:
    limiter = get_rate_limiter(request)
    if await limiter.hit(f"memory-import:{user.id}", 60) > 5:
        raise RateLimited("Imports are limited to 5 a minute.")
    try:
        blob = base64.b64decode(body.data, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise archive.BundleError("The file could not be read.") from exc
    if len(blob) > MAX_IMPORT_BYTES:
        raise archive.BundleError("Memory files are limited to 20 MB.")
    bundle = archive.read_bundle(archive.decrypt(blob, body.passphrase))
    counts = await archive.import_bundle(session, user.id, bundle)
    audit.record(session, "memory.imported", user.id, **counts)
    await session.commit()
    await _try_embed(request, session, user.id)
    return ImportOut(**counts)

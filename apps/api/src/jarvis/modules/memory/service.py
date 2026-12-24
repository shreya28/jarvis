"""Memory operations shared by the API, the chat engine, the extractor and the import/export code.

Rules that hold everywhere:
- Memories are never silently overwritten: every change adds a `memory_versions` row with a reason.
- Sensitive data (passwords, OTPs, PINs, card/account numbers, secrets, long digit strings) is refused.
- Every item keeps where it came from (manual, a conversation message, or an import).
- The same content saved again under another label is recognised as a duplicate, not stored twice.
"""

from __future__ import annotations

import asyncio
import json
import math
import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import Select, Text, cast, delete, func, literal_column, select, update
from sqlalchemy.dialects.postgresql import TSQUERY
from sqlalchemy.ext.asyncio import AsyncSession

from jarvis.core.errors import JarvisError
from jarvis.core.logging import get_logger
from jarvis.modules.conversations.models import Conversation, Message
from jarvis.modules.memory.embeddings import Embedder, EmbeddingUnavailable
from jarvis.modules.memory.models import (
    ENTITY_TYPES,
    MEMORY_KINDS,
    MemoryEmbedding,
    MemoryEntity,
    MemoryItem,
    MemoryLink,
    MemoryVersion,
)

log = get_logger(__name__)

MAX_CONTENT = 1000
MAX_ENTITIES = 6
_WORDS = re.compile(r"[\w'-]+")
WORKING_TTL = timedelta(hours=6)
PROMPT_LIMIT = 8  # memories given to the model per reply
PINNED_LIMIT = 5
QUERY_EMBED_TIMEOUT = 8.0  # seconds; past this, search runs on full text alone
# Vector relevance (tuned on the synthetic benchmark with nomic-embed-text v1.5, where right answers score
# 0.55-0.77 and the best wrong answer 0.52-0.62): a vector-only hit counts when the best hit reaches
# VECTOR_FLOOR and this hit is within VECTOR_BAND of the best one.
VECTOR_FLOOR = 0.60
VECTOR_BAND = 0.05

_SENSITIVE_WORDS = re.compile(
    r"\b(pass\s?words?|passcodes?|passwd|otps?|one[- ]time (?:pass)?code"
    r"|(?:upi |atm |card )?pin(?! ?code)(?: number)?"
    r"|cvv|cvc|security code|card number|credit card|debit card|bank account|account number|ifsc"
    r"|aadhaa?r|pan (?:card|number)|api key|secret key|private key|access token"
    r"|seed phrase|recovery phrase)\b",
    re.IGNORECASE,
)
_LONG_NUMBER = re.compile(r"(?:\d[ -]?){9,}\d")


class SensitiveData(JarvisError):
    status, code, title = 422, "sensitive-data", "Sensitive data is never stored"


def sensitive_reason(text: str) -> str | None:
    """Why `text` must not be stored, or None when it is fine."""
    if _SENSITIVE_WORDS.search(text):
        return "it mentions a password, PIN, OTP, card, account number or secret"
    if _LONG_NUMBER.search(text):
        return "it contains a long number (card, account, ID or phone number)"
    return None


def normalize_subject(subject: str) -> str:
    s = " ".join(subject.lower().split()).strip(" .,:;!?\"'")
    return s[:120]


def _same(a: str, b: str) -> bool:
    return " ".join(a.lower().split()).rstrip(".") == " ".join(b.lower().split()).rstrip(".")


def embed_text(item: MemoryItem) -> str:
    return f"{item.subject}: {item.content}"


# ------------------------------------------------------------------------------------------- writes


@dataclass(slots=True)
class SaveResult:
    item: MemoryItem
    outcome: str  # created | updated | unchanged | duplicate


@dataclass(slots=True, frozen=True)
class EntityRef:
    name: str
    type: str = "thing"
    relation: str = ""


def _entity_key(name: str) -> str:
    return " ".join(name.lower().split()).strip(" .,:;!?\"'")[:80]


async def link_entities(
    session: AsyncSession, item: MemoryItem, refs: list[EntityRef], *, replace: bool = False
) -> list[MemoryLink]:
    """Attach people/projects/places to an item (creating entities as needed). Sensitive names are skipped."""
    if replace:
        await session.execute(delete(MemoryLink).where(MemoryLink.item_id == item.id))
    existing = {
        link.entity_id: link
        for link in (await session.execute(select(MemoryLink).where(MemoryLink.item_id == item.id))).scalars()
    }
    out: list[MemoryLink] = []
    for ref in refs[:MAX_ENTITIES]:
        key = _entity_key(ref.name)
        if len(key) < 2 or sensitive_reason(ref.name) or len(existing) >= MAX_ENTITIES:
            continue
        etype = ref.type if ref.type in ENTITY_TYPES else "thing"
        entity = (
            await session.execute(
                select(MemoryEntity).where(MemoryEntity.user_id == item.user_id, MemoryEntity.key == key)
            )
        ).scalar_one_or_none()
        if entity is None:
            name = " ".join(ref.name.split())[:80]
            entity = MemoryEntity(id=uuid.uuid4(), user_id=item.user_id, name=name, key=key, type=etype)
            session.add(entity)
            await session.flush()
        elif entity.type == "thing" and etype != "thing":
            entity.type = etype  # learn a more specific type, never downgrade one
        relation = " ".join(ref.relation.lower().split())[:60]
        link = existing.get(entity.id)
        if link is None:
            link = MemoryLink(item_id=item.id, entity_id=entity.id, relation=relation)
            session.add(link)
            existing[entity.id] = link
        elif relation and not link.relation:
            link.relation = relation
        out.append(link)
    await session.flush()
    return out


async def prune_entities(session: AsyncSession, user_id: uuid.UUID) -> int:
    """Remove entities no memory refers to any more (after deletes)."""
    linked = select(MemoryLink.entity_id)
    result = await session.execute(
        delete(MemoryEntity).where(MemoryEntity.user_id == user_id, MemoryEntity.id.not_in(linked))
    )
    return int(getattr(result, "rowcount", 0) or 0)


async def _find_duplicate(
    session: AsyncSession, user_id: uuid.UUID, kind: str, content: str
) -> MemoryItem | None:
    """Same kind and the same words (ignoring case, spacing and a final full stop) under another label."""
    norm = " ".join(content.lower().split()).rstrip(".")
    stored = func.rtrim(func.lower(func.regexp_replace(MemoryItem.content, r"\s+", " ", "g")), ".")
    return (
        await session.execute(
            select(MemoryItem)
            .where(MemoryItem.user_id == user_id, MemoryItem.kind == kind, stored == norm)
            .limit(1)
        )
    ).scalar_one_or_none()


async def save_memory(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    kind: str,
    subject: str,
    content: str,
    source: str,
    reason: str,
    importance: int = 3,
    pinned: bool | None = None,
    source_message_id: uuid.UUID | None = None,
    source_conversation_id: uuid.UUID | None = None,
    happened_on: date | None = None,
    entities: list[EntityRef] | None = None,
) -> SaveResult:
    """Create the item, or add a new version when the same kind + subject already exists.

    A different subject with exactly the same content (same kind) is a duplicate: nothing new is stored,
    the existing item is returned (and gains any new entity links).
    """
    if kind not in MEMORY_KINDS:
        raise ValueError(f"unknown kind {kind!r}")
    subject_n = normalize_subject(subject)
    content = " ".join(content.split())[:MAX_CONTENT]
    if not subject_n or not content:
        raise ValueError("subject and content are required")
    why = sensitive_reason(f"{subject_n} {content}")
    if why:
        raise SensitiveData(f"Not saved: {why}. JARVIS never stores that kind of data.")

    existing = (
        await session.execute(
            select(MemoryItem).where(
                MemoryItem.user_id == user_id, MemoryItem.kind == kind, MemoryItem.subject == subject_n
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        changed = await revise_memory(
            session,
            existing,
            content=content,
            reason=reason,
            source=source,
            source_message_id=source_message_id,
            importance=importance if source != "conversation" else None,
            pinned=pinned,
            happened_on=happened_on,
        )
        if entities:
            await link_entities(session, existing, entities)
        return SaveResult(existing, "updated" if changed else "unchanged")

    duplicate = await _find_duplicate(session, user_id, kind, content)
    if duplicate is not None:
        if entities:
            await link_entities(session, duplicate, entities)
        if pinned and not duplicate.pinned:
            duplicate.pinned = True
            await session.flush()
        return SaveResult(duplicate, "duplicate")

    item = MemoryItem(
        id=uuid.uuid4(),
        user_id=user_id,
        kind=kind,
        subject=subject_n,
        content=content,
        importance=max(1, min(5, importance)),
        pinned=bool(pinned),
        source=source,
        source_message_id=source_message_id,
        source_conversation_id=source_conversation_id,
        happened_on=happened_on,
        version=1,
    )
    session.add(item)
    session.add(
        MemoryVersion(
            item_id=item.id,
            version=1,
            subject=subject_n,
            content=content,
            reason=reason[:200],
            source=source,
            source_message_id=source_message_id,
        )
    )
    await session.flush()
    if entities:
        await link_entities(session, item, entities)
    return SaveResult(item, "created")


async def revise_memory(
    session: AsyncSession,
    item: MemoryItem,
    *,
    content: str | None = None,
    subject: str | None = None,
    reason: str,
    source: str,
    source_message_id: uuid.UUID | None = None,
    importance: int | None = None,
    pinned: bool | None = None,
    happened_on: date | None = None,
    clear_happened_on: bool = False,
) -> bool:
    """Apply changes. Content/subject changes add a version; returns True when anything changed."""
    changed = False
    new_content = " ".join(content.split())[:MAX_CONTENT] if content is not None else item.content
    new_subject = normalize_subject(subject) if subject is not None else item.subject
    if not new_content or not new_subject:
        raise ValueError("subject and content are required")
    if not _same(new_content, item.content) or new_subject != item.subject:
        why = sensitive_reason(f"{new_subject} {new_content}")
        if why:
            raise SensitiveData(f"Not saved: {why}. JARVIS never stores that kind of data.")
        item.version += 1
        item.content = new_content
        item.subject = new_subject
        session.add(
            MemoryVersion(
                item_id=item.id,
                version=item.version,
                subject=new_subject,
                content=new_content,
                reason=reason[:200],
                source=source,
                source_message_id=source_message_id,
            )
        )
        changed = True
    if importance is not None and importance != item.importance:
        item.importance = max(1, min(5, importance))
        changed = True
    if pinned is not None and pinned != item.pinned:
        item.pinned = pinned
        changed = True
    new_date = None if clear_happened_on else (happened_on or item.happened_on)
    if new_date != item.happened_on:
        item.happened_on = new_date
        changed = True
    if changed:
        item.updated_at = datetime.now(UTC)
        await session.flush()
    return changed


async def embed_pending(
    session: AsyncSession, embedder: Embedder, user_id: uuid.UUID, *, limit: int = 64
) -> int:
    """Create or refresh embeddings for items that have none or an outdated one. Returns how many."""
    rows = (
        await session.execute(
            select(MemoryItem)
            .outerjoin(MemoryEmbedding, MemoryEmbedding.item_id == MemoryItem.id)
            .where(
                MemoryItem.user_id == user_id,
                (MemoryEmbedding.item_id.is_(None))
                | (MemoryEmbedding.content_version != MemoryItem.version)
                | (MemoryEmbedding.model != embedder.model),
            )
            .limit(limit)
        )
    ).scalars()
    items = list(rows)
    if not items:
        return 0
    try:
        vectors = await embedder.embed([embed_text(i) for i in items])
    except EmbeddingUnavailable as exc:
        log.warning("memory_embedding_unavailable", error=str(exc), pending=len(items))
        return 0
    for item, vec in zip(items, vectors, strict=True):
        row = await session.get(MemoryEmbedding, item.id)
        if row is None:
            session.add(
                MemoryEmbedding(
                    item_id=item.id, model=embedder.model, content_version=item.version, embedding=vec
                )
            )
        else:
            row.model = embedder.model
            row.content_version = item.version
            row.embedding = vec
            row.created_at = datetime.now(UTC)
    await session.flush()
    return len(items)


# -------------------------------------------------------------------------------------------- search


@dataclass(slots=True)
class Filters:
    """Narrowing that applies to listing and search alike.

    learned_*: when JARVIS was told (the item's first version). happened_*: the date the memory is about.
    entity_ids: memories linked to all of these people/projects/places.
    """

    entity_ids: list[uuid.UUID] = field(default_factory=list)
    learned_from: datetime | None = None
    learned_to: datetime | None = None
    happened_from: date | None = None
    happened_to: date | None = None


def apply_filters(stmt: Select[Any], f: Filters | None) -> Select[Any]:
    if f is None:
        return stmt
    for entity_id in f.entity_ids:
        stmt = stmt.where(
            select(MemoryLink.item_id)
            .where(MemoryLink.item_id == MemoryItem.id, MemoryLink.entity_id == entity_id)
            .exists()
        )
    if f.learned_from:
        stmt = stmt.where(MemoryItem.created_at >= f.learned_from)
    if f.learned_to:
        stmt = stmt.where(MemoryItem.created_at < f.learned_to)
    if f.happened_from:
        stmt = stmt.where(MemoryItem.happened_on >= f.happened_from)
    if f.happened_to:
        stmt = stmt.where(MemoryItem.happened_on <= f.happened_to)
    return stmt


@dataclass(slots=True)
class Hit:
    item: MemoryItem
    score: float
    text_rank: float = 0.0
    similarity: float | None = None
    reasons: list[str] = field(default_factory=list)


def _recency(updated_at: datetime, now: datetime) -> float:
    days = max(0.0, (now - updated_at).total_seconds() / 86400)
    return math.exp(-days / 90)  # roughly halves every two months


async def search_memories(
    session: AsyncSession,
    embedder: Embedder | None,
    user_id: uuid.UUID,
    query: str,
    *,
    limit: int = 10,
    kinds: list[str] | None = None,
    mode: str = "hybrid",  # hybrid | text | vector (the last two exist for the benchmark)
    filters: Filters | None = None,
) -> list[Hit]:
    query = query.strip()
    if not query:
        return []
    base = apply_filters(select(MemoryItem).where(MemoryItem.user_id == user_id), filters)
    if kinds:
        base = base.where(MemoryItem.kind.in_(kinds))
    hits: dict[uuid.UUID, Hit] = {}

    if mode in ("hybrid", "text"):
        # Any meaningful word may match (stop words dropped); more matching words rank higher.
        # (Cast straight back to tsquery: the words are already stemmed, so don't stem them twice.)
        tsq = cast(func.replace(cast(func.plainto_tsquery("english", query), Text), " & ", " | "), TSQUERY)
        rank = func.ts_rank_cd(MemoryItem.search, tsq)
        rows = (
            await session.execute(
                base.add_columns(rank).where(MemoryItem.search.op("@@")(tsq)).order_by(rank.desc()).limit(30)
            )
        ).all()
        top = max((float(r[1]) for r in rows), default=0.0) or 1.0
        for item, r in rows:
            hits[item.id] = Hit(item, 0.0, text_rank=float(r) / top, reasons=["words match"])

    if mode in ("hybrid", "vector") and embedder is not None:
        try:
            [qvec] = await asyncio.wait_for(embedder.embed([query], query=True), QUERY_EMBED_TIMEOUT)
        except (EmbeddingUnavailable, TimeoutError) as exc:
            log.info("memory_search_text_only", reason=str(exc) or "timeout")
        else:
            dist = MemoryEmbedding.embedding.cosine_distance(qvec)
            rows = (
                await session.execute(
                    base.join(MemoryEmbedding, MemoryEmbedding.item_id == MemoryItem.id)
                    .add_columns(dist)
                    .order_by(dist)
                    .limit(30)
                )
            ).all()
            for item, d in rows:
                sim = 1.0 - float(d)
                hit = hits.setdefault(item.id, Hit(item, 0.0))
                hit.similarity = sim

    # Similarity relative to the best hit: embedding scores are compressed (unrelated text still scores
    # ~0.5), so the gap to the best match says more than the raw number. Within 0.15 of the best → 0..1.
    top_sim = max((h.similarity for h in hits.values() if h.similarity is not None), default=0.0)
    now = datetime.now(UTC)
    for hit in hits.values():
        rel = 0.0
        if hit.similarity is not None and top_sim > 0:
            rel = max(0.0, 1.0 - (top_sim - hit.similarity) / 0.15)
            if top_sim >= VECTOR_FLOOR and hit.similarity >= top_sim - VECTOR_BAND:
                hit.reasons.append("similar meaning")
        hit.score = (
            0.60 * rel
            + 0.25 * hit.text_rank
            + 0.07 * _recency(hit.item.updated_at, now)
            + 0.05 * (hit.item.importance / 5)
            + (0.03 if hit.item.pinned else 0.0)
        )
    ordered = sorted(hits.values(), key=lambda h: h.score, reverse=True)
    if mode == "hybrid":  # only what is actually relevant; text/vector modes return raw rankings
        ordered = [h for h in ordered if h.text_rank > 0 or "similar meaning" in h.reasons]
    return ordered[:limit]


# ------------------------------------------------------------------------------- recall for a reply


def _wm_key(conversation_id: uuid.UUID) -> str:
    return f"jarvis:wm:{conversation_id}"


async def working_memory(redis: Redis, conversation_id: uuid.UUID) -> dict[str, Any]:
    raw = await redis.hgetall(_wm_key(conversation_id))
    data = {
        (k.decode() if isinstance(k, bytes) else k): (v.decode() if isinstance(v, bytes) else v)
        for k, v in raw.items()
    }
    return {
        "recalled": json.loads(data.get("recalled", "[]")),
        "turns": int(data.get("turns", "0")),
        "updated_at": data.get("updated_at"),
    }


async def recall_for_reply(
    session: AsyncSession,
    embedder: Embedder | None,
    redis: Redis | None,
    *,
    user_id: uuid.UUID,
    conversation_id: uuid.UUID,
    message: str,
) -> list[MemoryItem]:
    """Memories to give the model: pinned ones, then the most relevant, then last turn's (continuity)."""
    chosen: dict[uuid.UUID, MemoryItem] = {}
    pinned = (
        await session.execute(
            select(MemoryItem)
            .where(MemoryItem.user_id == user_id, MemoryItem.pinned.is_(True))
            .order_by(MemoryItem.importance.desc(), MemoryItem.updated_at.desc())
            .limit(PINNED_LIMIT)
        )
    ).scalars()
    for item in pinned:
        chosen[item.id] = item
    for hit in await search_memories(session, embedder, user_id, message, limit=PROMPT_LIMIT):
        if len(chosen) >= PROMPT_LIMIT:
            break
        chosen.setdefault(hit.item.id, hit.item)

    # Entity-based: a person/project/place named in the message brings its memories along.
    if len(chosen) < PROMPT_LIMIT:
        for item in await items_for_named_entities(session, user_id, message, limit=PROMPT_LIMIT):
            if len(chosen) >= PROMPT_LIMIT:
                break
            chosen.setdefault(item.id, item)

    if redis is not None and len(chosen) < PROMPT_LIMIT:
        try:
            previous = (await working_memory(redis, conversation_id))["recalled"]
        except Exception:  # working memory is a convenience; never fail a reply over it
            previous = []
        ids = [uuid.UUID(i) for i in previous if isinstance(i, str)][: PROMPT_LIMIT - len(chosen)]
        if ids:
            for item in (
                await session.execute(
                    select(MemoryItem).where(MemoryItem.user_id == user_id, MemoryItem.id.in_(ids))
                )
            ).scalars():
                chosen.setdefault(item.id, item)

    items = list(chosen.values())
    if items:
        await session.execute(
            update(MemoryItem)
            .where(MemoryItem.id.in_([i.id for i in items]))
            .values(use_count=MemoryItem.use_count + 1, last_used_at=func.now())
            .execution_options(synchronize_session=False)
        )
    if redis is not None:
        key = _wm_key(conversation_id)
        try:
            await redis.hset(
                key,
                mapping={
                    "recalled": json.dumps([str(i.id) for i in items]),
                    "updated_at": datetime.now(UTC).isoformat(timespec="seconds"),
                },
            )
            await redis.hincrby(key, "turns", 1)
            await redis.expire(key, int(WORKING_TTL.total_seconds()))
        except Exception as exc:
            log.warning("working_memory_unavailable", error=type(exc).__name__)
    return items


async def items_for_named_entities(
    session: AsyncSession, user_id: uuid.UUID, text: str, *, limit: int
) -> list[MemoryItem]:
    words = " " + " ".join(_WORDS.findall(text.lower())) + " "
    entities = [
        e
        for e in (
            await session.execute(select(MemoryEntity).where(MemoryEntity.user_id == user_id).limit(500))
        ).scalars()
        if f" {e.key} " in words
    ]
    if not entities:
        return []
    return list(
        (
            await session.execute(
                select(MemoryItem)
                .join(MemoryLink, MemoryLink.item_id == MemoryItem.id)
                .where(MemoryLink.entity_id.in_([e.id for e in entities]))
                .order_by(MemoryItem.importance.desc(), MemoryItem.updated_at.desc())
                .limit(limit)
            )
        )
        .scalars()
        .unique()
    )


def memory_prompt(items: list[MemoryItem]) -> str:
    if not items:
        return ""
    lines = [
        f"- ({i.kind}) {i.subject}: {i.content}"
        + (f" [date: {i.happened_on.isoformat()}]" if i.happened_on else "")
        for i in items
    ]
    return (
        "\n\nThings you remember about the owner (from your long-term memory; use them when relevant, "
        "do not recite them unprompted, and say so if they seem out of date):\n" + "\n".join(lines)
    )


def memory_refs(items: list[MemoryItem]) -> list[dict[str, str]]:
    return [{"id": str(i.id), "kind": i.kind, "subject": i.subject, "content": i.content} for i in items]


# ------------------------------------------------------------------------------------------ episodic


@dataclass(slots=True)
class Episode:
    message_id: uuid.UUID
    conversation_id: uuid.UUID
    conversation_title: str
    role: str
    snippet: str
    created_at: datetime


async def search_episodes(
    session: AsyncSession, user_id: uuid.UUID, query: str, *, limit: int = 20
) -> list[Episode]:
    query = query.strip()
    if not query:
        return []
    tsq = func.websearch_to_tsquery("english", query)
    doc = func.to_tsvector(literal_column("'english'"), Message.content)
    rank = func.ts_rank_cd(doc, tsq)
    snippet = func.ts_headline(
        "english",
        Message.content,
        tsq,
        "StartSel=«, StopSel=», MaxWords=30, MinWords=10, MaxFragments=2, FragmentDelimiter=' … '",
    )
    rows = (
        await session.execute(
            select(
                Message.id,
                Message.conversation_id,
                Conversation.title,
                Message.role,
                snippet,
                Message.created_at,
            )
            .join(Conversation, Conversation.id == Message.conversation_id)
            .where(Conversation.user_id == user_id, doc.op("@@")(tsq))
            .order_by(rank.desc(), Message.created_at.desc())
            .limit(limit)
        )
    ).all()
    return [Episode(*r) for r in rows]

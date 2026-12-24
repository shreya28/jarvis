"""Learning from conversation: turn what the owner says into durable memories.

Runs in the background after a reply is saved, only when the owner has "Learn from conversations" on.
Only the owner's own message is read (never the model's reply, so the model cannot plant memories),
the model must answer in strict JSON, and every candidate goes through the same checks as a manual
memory, including the sensitive-data filter.
"""

from __future__ import annotations

import json
import re
import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

from jarvis.core.config import Settings
from jarvis.core.logging import get_logger
from jarvis.db.session import Database
from jarvis.modules.audit import service as audit
from jarvis.modules.llm import engine
from jarvis.modules.memory.embeddings import Embedder
from jarvis.modules.memory.service import SensitiveData, embed_pending, save_memory, sensitive_reason

log = get_logger(__name__)

MAX_CANDIDATES = 3

# Cheap gate before spending a model call: the owner has to be talking about themselves or asking JARVIS
# to remember something. Questions like "what's the weather" never reach the extractor.
_SELF = re.compile(
    r"\b(i|i'm|im|i've|i'd|i'll|my|me|mine|we|our|remember|call me|note that)\b", re.IGNORECASE
)

EXTRACT_PROMPT = """You extract durable facts about the user from ONE message they wrote.
Return ONLY JSON: {"memories": [{"kind": "...", "subject": "...", "content": "...", "importance": 1-5}]}

Rules:
- kind is one of: fact, preference, person, project, event, other.
- subject is a short lower-case label for WHAT the fact is about (2-5 words), e.g. "home city",
  "favourite cuisine", "sister", "current project". Reuse the most natural label so a later change of the
  same fact gets the same subject.
- content is one short sentence in third person about the user, e.g. "Lives in Chennai."
- Only include things likely to stay true for weeks or more and useful later. Skip greetings, questions,
  one-off requests, opinions about this conversation, and anything about the assistant.
- NEVER include passwords, PINs, OTPs, card, bank or ID numbers, phone numbers, or secrets.
- At most 3 items. If there is nothing worth remembering, return {"memories": []}.
"""


class Candidate(BaseModel):
    kind: Literal["fact", "preference", "person", "project", "event", "other"]
    subject: str = Field(min_length=2, max_length=60)
    content: str = Field(min_length=3, max_length=300)
    importance: int = Field(default=3, ge=1, le=5)


def worth_extracting(text: str) -> bool:
    return len(text) >= 12 and bool(_SELF.search(text)) and sensitive_reason(text) is None


def parse_candidates(raw: str) -> list[Candidate]:
    """Lenient about wrapping (code fences, prose around the JSON), strict about the content."""
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    if not match:
        return []
    try:
        data: Any = json.loads(match.group(0))
    except json.JSONDecodeError:
        return []
    items = data.get("memories") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return []
    out: list[Candidate] = []
    for entry in items[:MAX_CANDIDATES]:
        try:
            out.append(Candidate.model_validate(entry))
        except ValidationError:
            continue
    return out


async def extract_and_save(
    *,
    settings: Settings,
    db: Database,
    embedder: Embedder,
    user_id: uuid.UUID,
    conversation_id: uuid.UUID,
    message_id: uuid.UUID,
    text: str,
    model_chain: list[str],
    client_factory: engine.ClientFactory | None = None,
) -> list[dict[str, str]]:
    """Returns what was learned: [{"id", "subject", "content", "outcome"}]."""
    if not worth_extracting(text) or not model_chain:
        return []
    answer: str | None = None
    async for ev in engine.run_turn(
        settings=settings,
        messages=[{"role": "system", "content": EXTRACT_PROMPT}, {"role": "user", "content": text}],
        model_chain=model_chain,
        tool_ctx=None,
        client_factory=client_factory,
    ):
        if isinstance(ev, engine.Completed):
            answer = ev.text
        elif isinstance(ev, engine.Failed):
            log.info("memory_extract_failed", error=ev.message)
            return []
    candidates = parse_candidates(answer or "")
    if not candidates:
        return []

    learned: list[dict[str, str]] = []
    async with db.sessionmaker() as session:
        for c in candidates:
            try:
                result = await save_memory(
                    session,
                    user_id=user_id,
                    kind=c.kind,
                    subject=c.subject,
                    content=c.content,
                    importance=c.importance,
                    source="conversation",
                    reason="Learned from conversation",
                    source_message_id=message_id,
                    source_conversation_id=conversation_id,
                )
            except (SensitiveData, ValueError):
                continue
            if result.outcome != "unchanged":
                learned.append(
                    {
                        "id": str(result.item.id),
                        "subject": result.item.subject,
                        "content": result.item.content,
                        "outcome": result.outcome,
                    }
                )
        if learned:
            audit.record(
                session, "memory.learned", user_id, count=len(learned), conversation_id=str(conversation_id)
            )
        await session.commit()
        if learned:
            await embed_pending(session, embedder, user_id)
            await session.commit()
    log.info("memory_learned", count=len(learned))
    return learned

"""Synthetic memory benchmark: how often the right memory is found, per search mode.

All data is invented sample data (no real person). Everything runs inside one transaction that is rolled
back, so the benchmark never leaves anything behind, even when pointed at a real database.

    python -m jarvis.modules.memory.benchmark            # real embeddings from Ollama
    python -m jarvis.modules.memory.benchmark --fake     # offline hash embedder (what CI runs)

Query types:
- keyword:    the query shares words with the memory ("filter coffee")
- paraphrase: same meaning, different words ("what hot drink do I like")
- update:     the fact changed; the newest version must be the one returned
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from jarvis.core.config import get_settings
from jarvis.db.session import Database
from jarvis.modules.auth.models import User
from jarvis.modules.memory.embeddings import Embedder, HashEmbedder, OllamaEmbedder
from jarvis.modules.memory.service import embed_pending, save_memory, search_memories

CORPUS: list[tuple[str, str, str]] = [
    ("fact", "home city", "Lives in Chennai, in the Adyar area."),
    ("preference", "coffee", "Prefers strong filter coffee with very little sugar."),
    ("preference", "music", "Listens to Carnatic music and lo-fi while working."),
    ("person", "sister", "Sister Priya is a doctor in Delhi."),
    ("person", "manager", "Manager is Arjun Mehta; weekly 1:1 on Mondays."),
    ("person", "best friend", "Best friend Karthik loves cricket and biryani."),
    ("project", "current project", "Building JARVIS, a private personal AI assistant."),
    ("project", "side project", "Writing a short book on product design."),
    ("fact", "diet", "Vegetarian; avoids onion and garlic on Tuesdays."),
    ("fact", "allergy", "Allergic to peanuts."),
    ("preference", "travel", "Prefers window seats and morning flights."),
    ("preference", "work hours", "Does deep work from 6 am to 10 am."),
    ("fact", "vehicle", "Rides an electric scooter to work."),
    ("event", "anniversary", "Wedding anniversary is on 14 February."),
    ("fact", "languages", "Speaks Tamil, English and some Hindi."),
    ("preference", "reading", "Enjoys science fiction novels, especially Asimov."),
    ("fact", "exercise", "Plays badminton on Saturday mornings."),
    ("person", "mentor", "Mentor Dr. Lakshmi teaches machine learning at a university."),
    ("preference", "communication", "Prefers short bullet-point summaries over long emails."),
    ("fact", "pet", "Has a beagle named Bruno."),
    ("event", "conference", "Speaking at a design conference in Bengaluru in March."),
    ("preference", "food", "Favourite dish is masala dosa."),
    ("fact", "education", "Studied computer science at Anna University."),
    ("preference", "tools", "Uses a mechanical keyboard and dark mode everywhere."),
    ("fact", "sleep", "Usually sleeps by 11 pm."),
]

QUERIES: list[tuple[str, str, str]] = [
    # (type, query, expected subject)
    ("keyword", "filter coffee", "coffee"),
    ("keyword", "Priya doctor", "sister"),
    ("keyword", "Arjun", "manager"),
    ("keyword", "peanuts", "allergy"),
    ("keyword", "badminton", "exercise"),
    ("keyword", "beagle Bruno", "pet"),
    ("keyword", "masala dosa", "food"),
    ("keyword", "Anna University", "education"),
    ("paraphrase", "what hot drink do I like", "coffee"),
    ("paraphrase", "which city do I live in", "home city"),
    ("paraphrase", "who is my boss", "manager"),
    ("paraphrase", "what food can make me sick", "allergy"),
    ("paraphrase", "do I eat meat", "diet"),
    ("paraphrase", "what sport do I play on weekends", "exercise"),
    ("paraphrase", "my dog", "pet"),
    ("paraphrase", "where did I go to college", "education"),
    ("paraphrase", "how do I get to the office", "vehicle"),
    ("paraphrase", "when am I most productive", "work hours"),
    ("paraphrase", "what books do I like", "reading"),
    ("paraphrase", "what am I building at the moment", "current project"),
]

UPDATES: list[tuple[str, str, str, str]] = [
    # (kind, subject, new content, query) — the answer must reflect the newer content
    ("fact", "home city", "Moved to Bengaluru, Indiranagar.", "where do I live now"),
    ("person", "manager", "New manager is Sneha Rao since January.", "who is my manager"),
]


@dataclass
class ModeResult:
    mode: str
    recall_at_1: dict[str, float]
    recall_at_3: dict[str, float]
    mean_ms: float


async def run_benchmark(session: AsyncSession, embedder: Embedder, user_id: uuid.UUID) -> dict[str, Any]:
    for kind, subject, content in CORPUS:
        await save_memory(
            session,
            user_id=user_id,
            kind=kind,
            subject=subject,
            content=content,
            source="manual",
            reason="benchmark",
        )
    await session.flush()
    t0 = time.perf_counter()
    while await embed_pending(session, embedder, user_id):
        pass
    embed_seconds = time.perf_counter() - t0

    results: list[ModeResult] = []
    for mode in ("text", "vector", "hybrid"):
        hits1: dict[str, list[bool]] = {}
        hits3: dict[str, list[bool]] = {}
        elapsed: list[float] = []
        for qtype, query, expected in QUERIES:
            t = time.perf_counter()
            found = await search_memories(session, embedder, user_id, query, limit=3, mode=mode)
            elapsed.append((time.perf_counter() - t) * 1000)
            subjects = [h.item.subject for h in found]
            hits1.setdefault(qtype, []).append(subjects[:1] == [expected])
            hits3.setdefault(qtype, []).append(expected in subjects)
        results.append(
            ModeResult(
                mode,
                {k: sum(v) / len(v) for k, v in hits1.items()},
                {k: sum(v) / len(v) for k, v in hits3.items()},
                sum(elapsed) / len(elapsed),
            )
        )

    # Updates: the fact changes. The old wording must never come back; the new one should be found.
    stale = found_new = 0
    for kind, subject, content, query in UPDATES:
        old = next(c for k, sub, c in CORPUS if sub == subject)
        await save_memory(
            session,
            user_id=user_id,
            kind=kind,
            subject=subject,
            content=content,
            source="manual",
            reason="update",
        )
        await embed_pending(session, embedder, user_id)
        found = await search_memories(session, embedder, user_id, query, limit=3)
        stale += sum(1 for h in found if h.item.content == old)
        found_new += any(h.item.content == content and h.item.version == 2 for h in found)

    return {
        "embedder": embedder.model,
        "memories": len(CORPUS),
        "queries": {t: sum(1 for q in QUERIES if q[0] == t) for t in ("keyword", "paraphrase")},
        "embed_seconds": round(embed_seconds, 2),
        "modes": [
            {
                "mode": r.mode,
                "recall@1": {k: round(v, 3) for k, v in r.recall_at_1.items()},
                "recall@3": {k: round(v, 3) for k, v in r.recall_at_3.items()},
                "mean_query_ms": round(r.mean_ms, 1),
            }
            for r in results
        ],
        "updates": {"found_new": f"{found_new}/{len(UPDATES)}", "stale_returned": stale},
    }


async def similarity_spread(embedder: Embedder) -> dict[str, float]:
    """Cosine similarity of each paraphrase query to its own memory vs the best wrong memory."""
    docs = {subject: f"{subject}: {content}" for _, subject, content in CORPUS}
    subjects = list(docs)
    dvecs = await embedder.embed([docs[s] for s in subjects])
    paraphrases = [q for q in QUERIES if q[0] == "paraphrase"]
    qvecs = await embedder.embed([q for _, q, _ in paraphrases], query=True)
    right, wrong = [], []
    for (_, _, expected), qv in zip(paraphrases, qvecs, strict=True):
        sims = {
            s: sum(a * b for a, b in zip(qv, dv, strict=True)) for s, dv in zip(subjects, dvecs, strict=True)
        }
        right.append(sims[expected])
        wrong.append(max(v for s, v in sims.items() if s != expected))
    return {
        "right_min": round(min(right), 3),
        "right_mean": round(sum(right) / len(right), 3),
        "wrong_max": round(max(wrong), 3),
        "wrong_mean": round(sum(wrong) / len(wrong), 3),
    }


async def _main(fake: bool) -> int:
    settings = get_settings()
    embedder: Embedder = HashEmbedder() if fake else OllamaEmbedder(settings)
    db = Database(settings.effective_database_url)
    try:
        async with db.sessionmaker() as session:
            user = User(
                id=uuid.uuid4(),
                email=f"benchmark-{uuid.uuid4().hex[:8]}@example.invalid",
                display_name="Benchmark",
                password_hash="!",  # noqa: S106 - not a hash, so this account can never sign in
            )
            session.add(user)
            await session.flush()
            report = await run_benchmark(session, embedder, user.id)
            if not fake:
                report["similarity"] = await similarity_spread(embedder)
            await session.rollback()  # leave nothing behind
    finally:
        await db.dispose()
    print(json.dumps(report, indent=2))
    return 0


def main() -> None:
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())  # psycopg needs it on Windows
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--fake", action="store_true", help="use the offline hash embedder")
    sys.exit(asyncio.run(_main(parser.parse_args().fake)))


if __name__ == "__main__":
    main()

"""Text embeddings for memory search.

Production uses the local Ollama server (`/api/embed`) with nomic-embed-text, which expects task
prefixes: "search_document: " for stored text and "search_query: " for queries. If Ollama is down,
memory still works: items are saved without an embedding (backfilled later) and search falls back to
full text.
"""

from __future__ import annotations

import hashlib
import math
import re
from typing import Protocol

import httpx

from jarvis.core.config import Settings
from jarvis.core.logging import get_logger
from jarvis.modules.memory.models import EMBEDDING_DIM

log = get_logger(__name__)


class EmbeddingUnavailable(Exception):
    pass


class Embedder(Protocol):
    model: str

    async def embed(self, texts: list[str], *, query: bool = False) -> list[list[float]]: ...


class OllamaEmbedder:
    def __init__(self, settings: Settings) -> None:
        self.model = settings.embed_model
        self.base = settings.ollama_base_url.rstrip("/")
        self.timeout = settings.embed_timeout_seconds

    async def embed(self, texts: list[str], *, query: bool = False) -> list[list[float]]:
        if not texts:
            return []
        prefix = "search_query: " if query else "search_document: "
        payload = {"model": self.model, "input": [prefix + t for t in texts], "truncate": True}
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(f"{self.base}/api/embed", json=payload)
        except httpx.HTTPError as exc:
            raise EmbeddingUnavailable(f"Ollama not reachable: {type(exc).__name__}") from exc
        if resp.status_code != 200:
            raise EmbeddingUnavailable(f"Ollama returned {resp.status_code}: {resp.text[:200]}")
        vectors = resp.json().get("embeddings")
        if not isinstance(vectors, list) or len(vectors) != len(texts):
            raise EmbeddingUnavailable("Ollama returned no embeddings")
        for v in vectors:
            if len(v) != EMBEDDING_DIM:
                raise EmbeddingUnavailable(
                    f"Model '{self.model}' gives {len(v)} dimensions, need {EMBEDDING_DIM}"
                )
        return [[float(x) for x in v] for v in vectors]


_WORD = re.compile(r"[a-z0-9]+")


class HashEmbedder:
    """TEST ONLY. Bag-of-words hashed into 768 dimensions: similar wording gives similar vectors.

    Deterministic and offline, so tests can exercise the vector path. It understands no meaning.
    """

    model = "test-hash-embedder"

    async def embed(self, texts: list[str], *, query: bool = False) -> list[list[float]]:
        out = []
        for text in texts:
            vec = [0.0] * EMBEDDING_DIM
            for word in _WORD.findall(text.lower()):
                h = int.from_bytes(hashlib.sha256(word.encode()).digest()[:4], "big")
                vec[h % EMBEDDING_DIM] += 1.0 if h & 1 << 31 else -1.0
            norm = math.sqrt(sum(x * x for x in vec)) or 1.0
            out.append([x / norm for x in vec])
        return out


def make_embedder(settings: Settings) -> Embedder:
    return HashEmbedder() if settings.embed_fake else OllamaEmbedder(settings)

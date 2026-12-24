# ADR 0006 — Long-term memory in Postgres with local embeddings

- **Status:** Accepted (2026-12-24, Phase 5)

## Context

JARVIS must remember the owner across conversations and restarts, show where each memory came from, let the
owner change or erase anything, never store secrets, and keep working with no cloud keys on a PC with very
little free memory.

## Decision

1. **One database.** Memories live in the existing Postgres: `memory_items` (one row per thing known,
   unique on kind + subject), `memory_versions` (every change, with a reason), `memory_embeddings`
   (pgvector, 768 dimensions, HNSW cosine index) and a generated `tsvector` column for full-text search.
   Procedures (`procedures`, `procedure_versions`) are versioned the same way. No separate vector database:
   one backup, one restore, transactional consistency.
2. **Layers.** Working memory is a Redis hash per conversation (what was recalled last turn, 6-hour TTL).
   Episodic memory is the existing messages table, searchable through a full-text index. Semantic and
   procedural memory are the tables above. Archival is encrypted export files plus database backups.
3. **Embeddings are local and optional.** `nomic-embed-text` v1.5 through Ollama, with its
   `search_document:` / `search_query:` prefixes. If Ollama is down, items are saved without an embedding,
   search falls back to full text, and `POST /memory/reindex` (or the next save) fills the gap. A query
   embedding that takes longer than 8 s is abandoned for that search.
4. **Hybrid retrieval, tuned on a benchmark.** Full text (any meaningful word, ranked by matches) plus vector
   similarity *relative to the best hit* (this model scores unrelated text around 0.5, so absolute scores
   separate poorly), plus small weights for recency, importance and pinning. A vector-only hit counts as
   relevant only when the best hit reaches 0.60 and it is within 0.05 of it. The synthetic benchmark
   (`python -m jarvis.modules.memory.benchmark`) is how these numbers were chosen and how changes are judged.
5. **Learning is conservative.** After a reply, a background task sends only the owner's own message
   (never the model's reply, so the model cannot plant memories) to the chat model with a strict JSON
   prompt. A cheap gate skips messages that are not about the owner. Candidates are validated, filtered for
   sensitive data, then saved: same kind + subject becomes a new version, never a duplicate. The owner can
   turn learning off, and memory use off, in settings.
6. **Never store secrets.** A filter refuses passwords, PINs, OTPs, CVVs, card / bank / account numbers,
   ID numbers, API keys and long digit runs, for manual, learned and imported memories alike.
7. **Transparency.** Each reply records which memories it was given (`messages.memory_refs`) and the chat
   shows them. Each memory shows its source (link to the conversation it came from) and full history.
8. **Export and backup.** Exports are AES-256-GCM files keyed from the owner's passphrase with scrypt,
   containing a SHA-256-checked JSON bundle; import merges (never deletes). Database backups are `pg_dump`
   custom archives with a manifest (checksum, schema revision, row counts), optionally encrypted the same
   way, verified by restoring into a scratch database and comparing row counts. Off-site copies are the
   owner's choice.

## Consequences

- Memory survives app and database restarts and is covered by the same backups as everything else.
- Learning costs one extra local model call per qualifying message, in the background. On this PC the
  query embedding adds roughly 1–2.5 s before a reply starts.
- The vector thresholds are model-specific: changing `JARVIS_EMBED_MODEL` requires re-running the benchmark
  and `reindex` (embeddings record the model that made them, so stale ones are detected).
- Memory is per owner. Sharing memories between users is out of scope.

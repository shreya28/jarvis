# Phase 05 — Long-term memory

- **Status:** ✅ Complete (2026-12-24), including Phase 5.1
- **Version:** 0.5.0, then 0.5.1

> **Correction (Phase 5.1).** The 0.5.0 report called this phase complete, but a re-read of the specification
> found gaps: decisions, goals, important dates, technical setups and relationships were not extracted; there
> was no temporal, entity-based or project-based retrieval, no knowledge graph, no memory timeline or graph view,
> and no tests for temporal retrieval or duplicate detection. Phase 5.1 (0.5.1) closed them; see
> [Phase 5.1](#phase-51--closing-the-specification-gaps) below.
- **Design record:** [ADR 0006 — long-term memory in Postgres with local embeddings](../adr/0006-long-term-memory.md)

## Implemented

### Memory layers
| Layer | Where | What it holds |
|---|---|---|
| Working | Redis, per conversation, 6 h | Memories recalled last turn, turn count |
| Episodic | `messages` + full-text index | Everything said, searchable from the Memory page |
| Semantic | `memory_items`, `memory_versions`, `memory_embeddings` (pgvector), `tsvector` | Facts, preferences, people, projects, events; every change versioned with a reason and source |
| Procedural | `procedures`, `procedure_versions` | Named step lists ("how I like X done"), versioned |
| Archival | `.jmem` exports, database backups | Encrypted, checksummed copies |

Migration `cd13e12cde8d` adds the tables, the HNSW and GIN indexes, and `messages.memory_refs`.

### Behaviour
- **Recall in replies:** pinned memories + the most relevant ones + last turn's, at most 8, given to the model. The reply records them and the chat shows **Used N memories** with the list. The model can also call the read-only `search_memory` tool.
- **Learning:** after a reply, the owner's own message (never the model's reply) goes to the local chat model with a strict JSON prompt in the background. A cheap gate skips messages that aren't about the owner. Same kind + subject → new version, never a duplicate. Source message and conversation are kept and linked.
- **Never stored:** passwords, PINs (UPI/ATM/card), OTPs, CVVs, card / bank / account / Aadhaar / PAN numbers, API keys, long digit runs. Applies to manual, learned and imported memories and to procedures. Postal “pin code” is allowed.
- **Embeddings:** `nomic-embed-text:v1.5` in Ollama. If it is unavailable, memories are saved anyway (keyword search only), and **Index now** / `POST /memory/reindex` catches up.
- **Settings:** “Use memory in replies” and “Learn from conversations” (both on by default), on the Memory page.

### API (`/api/v1/memory`)
| Endpoint | Purpose |
|---|---|
| `GET/POST /items`, `GET/PATCH/DELETE /items/{id}` | List or search (hybrid, with reasons), add, detail with full history, edit (new version), pin, permanent delete |
| `GET /stats`, `POST /reindex` | Counts by kind and source, embedding coverage; fill missing embeddings (rate-limited) |
| `GET /episodes?q=` | Past-conversation search with highlighted snippets |
| `GET /working/{conversation_id}` | What was recalled in that conversation's last turn |
| `GET/POST /procedures`, `GET/PUT/DELETE /procedures/{id}` | Procedures with version history |
| `POST /export`, `POST /import` | Encrypted file (AES-256-GCM, scrypt, ≥12-character passphrase, SHA-256 manifest); import merges and never deletes (both rate-limited) |
| `POST /forget-all` | Erase all memories and procedures; requires the exact phrase `DELETE ALL MEMORIES` |

### Web
- **Memory page** with four sections: Memories (search by meaning or keyword, kind filter, add, edit, history, pin, confirmed delete, source links), Procedures, Past conversations, Controls & backup (learning switches, export, import, erase with typed confirmation).
- Chat replies show which memories they used.

### Backups
- `python -m jarvis.ops.backup create | verify | restore-check | list`, and `scripts\backup.ps1` (create, keep newest 14, then restore-check).
- Custom-format `pg_dump` run inside the database container, a manifest with SHA-256, schema revision and per-table row counts, optional encryption (`JARVIS_BACKUP_PASSPHRASE`), optional second copy (`JARVIS_BACKUP_COPY_DIR`).
- **Restore-check** loads the backup into a scratch database, compares row counts with the manifest, then drops the scratch database. It never touches the live database.
- Verified on this PC: backup of the real `jarvis` database (empty: no owner account yet) created, verified (79 archive entries) and restore-checked; the live test restored sample data with matching counts, plain and encrypted.

## Benchmark (real local embeddings, this PC)

`python -m jarvis.modules.memory.benchmark`: 25 synthetic memories, 8 keyword queries, 12 paraphrased queries, 2 updated facts. Runs in a transaction that is rolled back.

| Search mode | Keyword recall@1 | Paraphrase recall@1 | Paraphrase recall@3 | Mean query time |
|---|---|---|---|---|
| Full text only | 1.00 | 0.25 | 0.25 | 18 ms |
| Vector only | 1.00 | 0.83 | 1.00 | ~2.4 s |
| **Hybrid (used)** | **1.00** | **0.83** | **0.92** | ~2.3 s |

- Updated facts: the old wording was never returned (0 stale); the new wording was found for 1 of 2 queries. The miss: after “home city” changed to “Moved to Bengaluru, Indiranagar.”, the query “where do I live now” shares no word with it and scored below the relevance bar.
- Hybrid deliberately returns nothing rather than a weak guess: its one paraphrase miss (“how do I get to the office” → “Rides an electric scooter”) scored below the bar.
- Similarity spread with this model: right answers 0.545–0.765 (mean 0.648), best wrong answer up to 0.622 (mean 0.573). That is why relevance is judged relative to the best hit.
- Query time is dominated by the embedding call on this PC (low free memory, chat model loaded alongside). The first tuning run had hybrid below vector-only (0.67 vs 0.83 recall@1) because single shared words outweighed meaning; scoring was changed and re-measured.

### Learning with the real model (granite4.1:3b)
| Message | Learned |
|---|---|
| I live in Chennai and I work as a product designer. | fact · home city · Lives in Chennai. (missed the job) |
| My sister Priya just moved to Delhi for her residency. | person · sister · Has a sister named Priya. (missed Delhi) |
| I prefer short bullet-point answers, please remember that. | preference · communication style |
| Can you tell me what the weather is like? | nothing |
| my UPI PIN is 4321, keep it safe | refused before any model call |
| I'm vegetarian, so never suggest meat dishes. | preference · diet preference · Is vegetarian. |

5–11 s per message after a 35 s first load, in the background (the reply is not delayed).

## Tests

| Suite | Total | Passed | Failed | Notes |
|---|---|---|---|---|
| API pytest (not live) | 136 | 136 | 0 | +28 memory tests: units (filter, parsing, embedder, encryption), versioning, refusal, ownership, hybrid search, reindex after outage, forget-all, procedures, export/import incl. tamper, recall in chat, learning, tool, offline benchmark |
| API live (`-m live`) | 3 | 3 | 0 | Ollama round trip, voice round trip, backup → verify → restore (plain + encrypted). Full run incl. live: 139/139 |
| Web vitest | 41 | 41 | 0 | +2: step parsing, source labels |
| `next build` | 1 | 1 | 0 | 12 routes |
| Playwright E2E (desktop + Pixel 7) | 65 | 63 | 0 | 2 skipped by design (as before). +6 memory tests. Earlier runs this phase: see errors 6–7 |

pip-audit: no known vulnerabilities. npm audit (production): 0.

## Errors found and fixed

1. Re-saving an existing memory without ticking “pin” silently unpinned it. Re-saving now only ever adds a pin; unpinning is an explicit edit.
2. Full-text recall required every word of the message to match, so “Suggest a coffee for me” missed “Prefers filter coffee”. Recall now matches any meaningful word and ranks by how many match.
3. The rewritten query was stemmed twice by Postgres (“coffee” → “coffe” → “coff”) and matched nothing; it is now cast straight back to a query.
4. Hybrid ranking let one shared word beat a much better meaning match, and a fixed 0.55 similarity bar filtered nothing with this model. Found by the benchmark; fixed with relative similarity and re-measured.
5. A pytest report file was written to the repository root (not git-ignored); removed, and reports now go to a temporary folder.
6. **Pre-existing voice bug, exposed by the full browser run:** voice preferences were loaded once when the app opened, and if that request failed or was slow, the built-in defaults (auto-send on, read replies aloud) silently applied. With auto-send switched off, a recording could still be sent and spoken. Voice decisions now wait for the saved preferences and retry loading them if needed. The mobile voice tests then passed 3 of 3 repeats.
7. **Intermittent, not reproduced:** in one full run the wake-word test timed out with the stop button disabled (a transcription that never returned under load), and in another the first setup check ran before the test API answered. Neither repeated: the wake-word test passed 3 of 3 alone and the final full run passed.

## Known issues

- **Not tried by you yet:** the owner account doesn't exist on the dev database, so the Memory page has only been exercised by automated tests and the checks above.
- Learning with the 3-billion-parameter local model catches the main fact in a sentence but can miss secondary details. A larger model (or a cloud key) will learn more per message.
- About 1–2.5 s is added before a reply starts on this PC, for the query embedding. If embedding takes over 8 s, that reply uses keyword recall only.
- Nightly backups are not scheduled automatically: registering a Task Scheduler job changes your system, so it is left to you (README → Backups). The off-site copy is your choice of location.
- Backups need Docker running (pg_dump runs inside the database container).
- The browser suite had two one-off failures this phase (error 7). If either recurs it will be treated as a defect.

## Phase 5.1 — closing the specification gaps

### Added
- **More kinds:** `decision`, `goal`, `date` (important dates), `config` (technical setups), alongside fact, preference, person, project, event, other. The extraction prompt defines each.
- **When it happened:** `happened_on` (a date) on memories, extracted when the owner states one, editable on the page, shown with each memory and given to the model as `[date: …]`.
- **Knowledge graph:** `memory_entities` (person, project, place, organisation, thing) and `memory_links` (memory ↔ entity, with a relation such as “sister” or “lives in”). Extraction proposes up to 6 entities per memory; entity names that look sensitive are skipped; entities with no memories left are removed. Migration `834292438b11`.
- **Duplicate detection:** the same content saved under another label (same kind) is not stored twice; the API returns `outcome: "duplicate"` and the page says so.
- **Retrieval by time, entity and project:** `GET /memory/items` filters by `entity` (ids), `learned_from` / `learned_to` (when JARVIS was told) and `happened_from` / `happened_to` (when it happened). The `search_memory` tool accepts `learned_after` / `learned_before`. When a message names a known person, project or place, its linked memories are recalled even if no words match.
- **Endpoints:** `GET /memory/entities`, `GET /memory/graph` (nodes and labelled edges: you → entity with the stated relation, entity ↔ entity when mentioned together), `GET /memory/timeline` (added / changed / happened, newest first, paged).
- **Web:** Memory page gains **Timeline** (grouped by month, “Show older”) and **Connections** (a radial graph with a text-equivalent list; choosing an entity shows its memories). The memory form gains a date and “People, projects or places”; memories show date badges and entity chips; a “Learned” filter (this week / month / year / older).
- **Export/import** carry dates and entity links (format version unchanged: the new fields are optional).

### Not built (by design, noted honestly)
- Attachments as a memory source: chat has no attachments yet. Exports and backups are local files; there is no object storage.

### Tests (Phase 5.1)
| Suite | Total | Passed | Failed | Notes |
|---|---|---|---|---|
| API pytest | 146 | 146 | 0 | +8 in `test_memory_quality.py`: new kinds, dates and entities extracted; contradiction keeps history and only the new value is recalled; duplicate under another label; temporal retrieval (learned and happened windows, tool, timeline order and paging); exact historical recall through versions; entity graph, entity recall in chat, pruning, sensitive entity names; source attribution; export/import round trip |
| Web vitest | 48 | 48 | 0 | +7: entity parsing, learned-window ranges, month grouping, date labels, graph layout |
| Playwright, memory spec (desktop + Pixel 7) | 9 | 9 | 0 | +1 test per device: dates, links, duplicates, timeline and connections. The full browser suite is re-run in Phase 6 |

### Errors found and fixed (Phase 5.1)
1. A Pydantic field named `date` hid the `date` type in its own annotation; the module now imports `datetime as dt`.
2. The graph labelled the owner → Priya edge with the subject of another memory (“current project”) instead of the stated relation (“sister”); edges now prefer a stated relation.
3. The connections list buttons had an accessible name that did not contain their visible text (axe `label-content-name-mismatch`); the count is now visible text plus a screen-reader word.
4. Browser test locators matched both the visible duplicate notice and its screen-reader announcement; fixed in the test.
5. One “learns from a conversation” run failed while a large package install loaded the PC (the model picker was still loading); it passed on the next two runs. Logged as load-related; E2E runs now keep the API log in the temp folder for diagnosis.

## Security status

- All memory endpoints require sign-in and are scoped to the owner; other users' ids return 404.
- Sensitive-data filter on every write path; learning reads only the owner's words, so model output cannot plant memories.
- Exports and optional backups are encrypted with keys derived from the owner's passphrase; nothing about the passphrase is stored. Imports are checksum-verified and rate-limited (20 MB cap).
- Deletes are permanent (item, history and embedding) and confirmed in the UI; erase-all needs a typed phrase.
- Test-only embeddings are refused outside `JARVIS_ENV=test`. Backups and `data/` stay git-ignored.

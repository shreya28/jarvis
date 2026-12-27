# JARVIS — Testing Strategy

## Rules

1. Never report a test result that was not actually run. Progress files quote real counts.
2. A milestone is complete only when its tests **and** the regression suite pass.
3. Failed tests are recorded, diagnosed, fixed and retested — never deleted or skipped to get green.
4. External services are tested against mocks in CI; live tests are opt-in (`JARVIS_LIVE_*=1`) and clearly labelled.
5. Test data is synthetic. No real personal data in fixtures.

## Layers

| Layer | Tooling | Scope | Runs |
|---|---|---|---|
| Backend unit | pytest | pure functions: security, config, schemas, routing logic | every commit |
| Backend integration | pytest + httpx `AsyncClient` against the ASGI app, real Postgres (`jarvis_test`) and Redis | API endpoints, auth flows, persistence | every commit (CI uses service containers) |
| Migrations | pytest + Alembic | `upgrade head → downgrade base → upgrade head`; model/migration drift check | every commit |
| Lint / types | ruff (incl. security rules), mypy (strict on `core/`) | backend | every commit |
| Frontend unit | Vitest + React Testing Library | components, API client | every commit |
| Frontend build | `next build`, `tsc --noEmit`, ESLint | whole web app | every commit |
| End-to-end | Playwright + axe-core | critical journeys on desktop and mobile, both themes, four widths; `scripts/e2e.ps1` against `jarvis_test` | Phase 2+ (live) |
| Model providers | `httpx.MockTransport`, scripted fake client factory | streaming parse, error classes, fallback, tool loop: no network, no keys | Phase 3+ (live) |
| Browser chat | scripted test-only model server (`apps/api/tests/e2e_fake_model_server.py`) | deterministic streamed replies, tool calls and slow replies for Stop; started by `scripts/e2e.ps1` and CI | Phase 3+ (live) |
| Live local model | `pytest -m live` against Ollama | one real round trip through the engine; skipped when Ollama is not running | Phase 3+ (live) |
| Voice (API) | scripted test-only engines (`JARVIS_VOICE_FAKE`, refused outside `JARVIS_ENV=test`), Starlette WebSocket client | transcribe/speak limits and errors, wake-word socket auth, origin and frame limits | Phase 4+ (live) |
| Voice (browser) | Chromium fake microphone + scripted engines | push-to-talk, auto-send off, too-short tap, Esc cancel, wake word, mic indicator and mute | Phase 4+ (live) |
| Live voice | `pytest -m live` against downloaded models | Piper → Whisper round trip and wake-word detection; skipped when models are missing | Phase 4+ (live) |
| Memory (API) | offline hash embedder (`JARVIS_EMBED_FAKE`), scripted model provider | versioning, sensitive-data filter, hybrid search, reindex, procedures, export/import tamper checks, recall in replies, learning (owner's words only), `search_memory` tool; 5.1: new kinds/dates/entities extracted, contradiction history, duplicate detection, temporal and entity retrieval, timeline, graph, source attribution | Phase 5+ (live) |
| Memory benchmark | `python -m jarvis.modules.memory.benchmark` (real embeddings); offline variant in pytest | recall@1/@3 per search mode on 25 synthetic memories and 20 queries; updated facts never come back stale | Phase 5+ (live) |
| Memory (browser) | scripted model server that learns "I live in X" | add/edit/history/pin/delete, refused PIN, learning then recall with "Used 1 memory", past-conversation search, procedures, encrypted export → forget all → import | Phase 5+ (live) |
| Backups | `pytest -m live` with the Postgres container | dump, manifest, second copy, damage detection, encrypted backup, retention, restore into a scratch database with matching row counts | Phase 5+ (live) |
| Agents (API) | scripted model provider routed by system prompt | registry and extensibility, gateway decisions per level, chat cannot skip the gateway, parallel stages, handoffs and shared context, retries then Core takeover, skipped dependents, retries never repeat a change, QA never reviews its own work, approvals (single use, hash, expiry, typed L4 code, owner only), cancel, interrupted runs | Phase 6+ (live) |
| Agents (live) | `pytest -m live tests/test_agents_live.py` with the real local model | Checkpoint 6: a goal handled by at least three specialised agents, reviewed, completed | Phase 6+ (live) |
| Agents (browser) | scripted model server | registry honesty, three agents in parallel stages with handoff and review, destructive action waits for approval then runs once | Phase 6+ (live) |
| Workspace (API) | `tests/test_workspace.py`, scripted model provider for agents | path rules, three-way merge, versions/history/diff/restore/rename/delete, conflict 409 with merge, edits outside JARVIS, limits and ownership, command allow-list and environment, real pytest and git runs, timeouts kill the process tree, sandboxed preview headers and tokens, live socket events and presence, agents writing code (L2) and running tests after approval (L3) with QA evidence | Phase 8+ (live) |
| Forge (API) | `tests/test_forge.py`, scripted role agents (`tests/forge_script.py`) | plan parsing and allow-list, the test gate on real runner output, the completion rule, plan hash, checkpoint sections; the full sample build with real pytest and git (first run fails on a deliberate bug, a fix round passes), writes refused before approval, a milestone that never passes stops and can be retried, plan revision, fallback plan, model outage and retry, resume and restart limit, ownership, cancel, limits, roster | Phase 9+ (live) |
| Forge (browser) | scripted model server + real command runner and git | Checkpoint 9: plan shown and approved, two milestones built and tested (round 0 fails, round 1 passes), checkpoint reports with commits, timeline, result opened as a workspace project with Forge authorship | Phase 9+ (live) |
| Computer use (API) | `tests/test_computer.py`: real headless Chromium against pages served on 127.0.0.1; a TEST-ONLY WinForms window (`tests/fixtures/testpad.ps1`) through Windows UI Automation (skipped off Windows); scripted agents | URL, key, app and typing rules; pressing judged on the element (L2/L3/L4); verification checks; the gateway's assessed level and agent caps; chat never sees the tools; off by default, stop, idle end; observe → act → verify with screenshots and owner-only access; refusals (approval missing, page changed, passwords, OTP, Alt+F4, `file:`); CAPTCHA hand-back and private browser profiles; desktop launch/type/press/close, unowned windows refused; Checkpoint 10 agent runs (browser fill + approved send, L4 code, desktop app + file + approved command) | Phase 10+ (live) |
| Computer use (browser) | scripted model server serving a sample page + real Chromium | Checkpoint 10 browser part through the UI: switch on, Browser Agent run, three verified actions with checks and a screenshot, Stop now | Phase 10+ (live) |
| Gmail (API) | `tests/test_mail.py` against `tests/fake_gmail.py` (local stand-in for Google's OAuth and Gmail endpoints, invented inbox); scripted agents | deadline and triage rules, MIME reading and reply building, token sealing and RFC 7636 PKCE, Google URLs only in tests; connect (single-use state, denied, partial scopes, no refresh token), tokens never stored or returned in plain text; sync keeps no bodies; refresh on expiry and 401, reconnect on revoked; live search and threads; drafts threaded and saved in Gmail; send needs confirm, placeholders refused, sent once; ownership; model-written reply and cited summary with rules fallback; follow-up notification and close on reply; disconnect revokes and deletes; Checkpoint 11 agent runs for the four spec requests (L4 send needs the code; a draft changed after approval is not sent) | Phase 11+ (live) |
| Gmail (browser) | stand-in Google on 11510 (started by `scripts/e2e.ps1` and CI) | connect through the consent redirect, triage with reasons, live search, thread with deadline, placeholder blocks Send, edit and save, confirmation naming recipient and subject, send, disconnect; axe | Phase 11+ (live) |
| GitHub (API) | `tests/test_github.py` against `tests/fake_github.py` (local stand-in for the GitHub REST API: throwaway App key, JWT verified, invented repositories); scripted agents | secret patterns and masking, codebase/commit/diff rules, checks summary, git blob SHA; API URL only in tests; not configured; JWT, token caching and renewal after a 401; wrong key; branches (prefix, no reuse), checks, runs, issues create/comment/close with confirm; review prepared then posted as COMMENT pinned to the head, stale review refused; merge refused on failing checks, pinned to the head SHA, protected base needs the typed name; Dependabot plus pattern check; import (skips secrets, binaries, hidden files) and draft PR on a new branch, refused when upstream changed the same files; README with base_version; tool levels and chat without writes; Checkpoint 12 agent runs (review then post after L3 approval; merge into protected after L4 code; new commits after approval stop the merge) | Phase 12+ (live) |
| GitHub (browser) | stand-in GitHub on 11520 (started by `scripts/e2e.ps1` and CI) | overview findings, security tab, PR review prepared and posted as a comment, merge into a protected branch only after typing its name (desktop only: the fake keeps state for the run), failing checks disable merge, issue after confirmation, import into a workspace; axe | Phase 12+ (live) |
| Finance (API) | `tests/test_finance.py` with synthetic statements from `tests/statements.py` (HDFC- and SBI-style CSV, signed-amount CSV, hand-written text PDF, RC4-encrypted PDF, empty PDF; every name invented); scripted agents | amounts, day-first dates, masking, merchant extraction, categorisation with reasons; preview stores nothing; import, re-import and overlap skip duplicates; file not kept; undo; other layouts and review flag; PDF direction from balance, continuation lines; encrypted/scanned/XLSX/unknown refused; manual entries, possible duplicates, PIN/OTP refused; rules learned and applied to the next import; summary, unusual payment, trend; budgets and alerts once per threshold; recurring vs varying amounts, dismiss, manual; goals; prepared payments (UPI link, never money moved, settle once); export escapes formulas; ownership and erase; tool levels and chat read-only; Checkpoint 13 agent runs (food spend last month; set budget + subscriptions; payment prepared only after L3 approval, request with a PIN denied) | Phase 13+ |
| Finance (browser) | real API, synthetic CSV uploaded from the test | empty state; preview then import; re-check shows everything already imported; overview; category change with rule; budget with progress bar; payment prepared with UPI link, marked paid; small-screen tabs without sideways overflow; axe | Phase 13+ |
| Desktop shell | `apps/desktop`: `node --test` (CI) and a Playwright Electron smoke test (local) | navigation and permission rules, isolated sandboxed renderer without Node, frozen bridge, external links handed to the default browser, camera refused, emergency stop reaches the page | Phase 10+ (live) |
| Workspace (browser) | scripted model server + real command runner | Checkpoint 8: document written and previewed, concurrent edit merged, agents write code and README, test run approved and passing, timeline and diff, terminal refuses chaining, sandboxed web preview reloads on change | Phase 8+ (live) |
| Mobile | Jest + React Native Testing Library | Phase 17 |
| Security | pip-audit, npm audit, gitleaks, auth/permission tests | every commit / nightly |
| Recovery & fault injection | `tests/test_faults.py` (marker `fault`): TCP proxy cuts Postgres/Redis connections; a real API process is hard-killed mid-run and restarted. `tests/test_reliability.py`: resume, give-up, leases, interrupted approvals, breakers, jitter, spans | database outage → 503 and recovery without restart; agent run survives a DB outage; Redis outage degrades; killed API resumes the run without repeating its change; provider outage → breaker skips it | Phase 7+ (live) |
| Memory benchmark | synthetic corpus, recall@k, temporal and contradiction cases | Phase 5+ |
| Performance | k6 or locust smoke on chat and retrieval | Phase 7+ |

## Running locally

```powershell
# start Postgres + Redis
docker compose -f infra/docker/compose.yaml --env-file .env up -d
# backend
cd apps/api; .\.venv\Scripts\python -m pytest
# frontend
cd apps/web; npm test; npm run build
```

Or run everything with `scripts/test-all.ps1`.

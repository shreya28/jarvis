# Phase 03 — Conversational engine

- **Status:** ✅ Complete (2026-12-23)
- **Version:** 0.3.0
- **Design record:** [ADR 0004 — one OpenAI-compatible client for every provider](../adr/0004-llm-providers.md)

## Implemented

### Providers and engine (`apps/api/src/jarvis/modules/llm/`)
| Provider | How it is reached | Status on this machine |
|---|---|---|
| Ollama (local) | `OLLAMA_BASE_URL` | **Working**: `granite4.1:3b` answers through the full engine (live test) |
| Google Gemini | OpenAI-compatible endpoint | Built and tested with a scripted transport. **Not activated:** needs your `GEMINI_API_KEY` in `.env` |
| OpenRouter | OpenAI-compatible endpoint | Same: needs `OPENROUTER_API_KEY` |
| xAI Grok | OpenAI-compatible endpoint | Same: needs `XAI_API_KEY` |

Cloud providers have **not** been exercised against the real services, because no keys are configured. They are reported as "Not configured" in the app, never as available.

- Streaming client with token usage, provider-reported cost, streamed tool-call assembly and error classification (unavailable vs rejected).
- **Fallback:** an unavailable model (network, timeout, 429, 5xx, no key) moves to the next one. A rejected request (other 4xx) stops with the real error. Fallback only happens before any text has streamed. The chain: chosen model, then the conversation's model, your default, `JARVIS_DEFAULT_MODEL`, your fallbacks (up to 3), and finally the first local model.
- **Tool calling:** read-only (level 1) tools only, at most 4 rounds: current time, recent activity, unread notifications. Bad arguments or unknown tools return an error to the model instead of crashing.
- **Cost:** only what the provider reports or what you set in `JARVIS_MODEL_PRICES` (USD per million tokens). Local models are free. Anything else is shown as "unknown", never guessed.

### Conversations API
| Endpoint | Purpose |
|---|---|
| `GET/POST /api/v1/conversations` (`q` search) | List and create |
| `GET/PATCH/DELETE /api/v1/conversations/{id}` | Read with messages, rename or change model, delete (audited) |
| `POST /api/v1/conversations/{id}/messages` | Send a message; the reply streams as Server-Sent Events: `meta`, `model`, `fallback`, `delta`, `tool`, `done`/`error` |
| `GET /api/v1/llm/providers` | Live status of each provider and its models |
| `GET /api/v1/llm/usage` | Replies, tokens and known cost per model |

- Migration `b8c6797cfe42`: `conversations`, `messages` tables (tokens, cost, latency, tool trace, fallback source).
- 30 messages per minute per user. Failed replies are saved as errors and not sent back to the model as context.
- If you press **Stop**, the server still saves what was written so far (shielded from the disconnect).
- Settings gained `default_model` and `fallback_models`; invalid model names return 422.

### Web
- **Conversation workspace** (`/conversations`, `/conversations/{id}`):
  - Conversation list with search; streaming replies rendered as Markdown (raw HTML in model output is never rendered).
  - The visualiser follows the reply: processing → executing (tools) → speaking → completed/error.
  - Tool-use badges, a fallback notice, model, tokens, time and cost on every reply, plus copy, retry on failure and stop.
  - Rename, and delete behind a confirmation dialog that says the deletion is permanent.
  - Per-conversation model picker; unusable providers are listed but disabled, with the reason.
  - Phones show the list or the thread, with a Back button.
- **Settings → Models:** provider status, default model, up to three fallbacks, and a usage table.
- **Integrations:** model providers show their live status.

## Tests

| Suite | Total | Passed | Failed | Notes |
|---|---|---|---|---|
| API pytest | 86 | 86 | 0 | +33: client parsing, error classes, fallback/reject, tool loop and limits, CRUD, streaming endpoint, history, rate limit, settings validation, cache, live Ollama |
| `next build` | 1 | 1 | 0 | 12 routes |
| Web vitest | 32 | 32 | 0 | +5: SSE parser (split chunks, CRLF, partial), model formatting, provider status |
| Playwright E2E (desktop + Pixel 7) | 49 | 48 | 0 | 1 skipped by design. +10 chat tests: streaming reply saved with tokens; tool use; Stop keeps partial text; rename/search/delete with confirmation; honest provider status; settings model choice persists |

**GitHub CI:** run 51276063341 on `b031d4d`. All 4 jobs passed (secret scan, API, web, end-to-end).

The browser tests use a **scripted, test-only model server** (`apps/api/tests/e2e_fake_model_server.py`), so they need no GPU, model download or key. `scripts/e2e.ps1` and CI start it automatically. The live Ollama test runs against your real local model and is skipped when Ollama is not running.

## Errors found and fixed during the phase
1. Python 3.11 rejects backslashes inside f-string expressions (search escaping). Moved out of the f-string.
2. An invalid fallback model in settings caused a 500 instead of a 422. Merge-time validation errors now return 422.
3. Stopping a reply could lose the partial text. The save is now shielded from client disconnects.
4. Phones had no way to start a new chat (the thread was hidden until one existed). Added a compose state and a Back button.
5. When a reply finished, focus jumped back to the message box even if you were renaming the conversation, so the rename was committed early. Focus now returns only when nothing else has it.
6. Each message re-queried Ollama for its model list. It is now cached for 30 s, and skipped entirely when the chain already has a local model. Failures are never cached.
7. `scripts/e2e.ps1` aborted when its output was redirected (stderr lines treated as errors). It now checks exit codes.
8. `scripts/e2e.ps1` stopped the `npx` launcher but not the Node web server under it. A later run then reused that server with a stale build, and pages failed with 500s. It now stops whole process trees.
9. Occasional 500s through the web proxy, with a plain-text body and no request ID, so the proxy produced them, not the API. Traces show them only when a request took 20 s or more while the machine was out of memory, so the cause is overload. As a precaution the API now also keeps idle connections open longer than the proxy (75 s); that change did not stop the 500s under overload.
10. After Stop, the page re-read the thread once, after 400 ms, and on a slow machine could miss the saved partial reply. It now retries briefly until the reply is saved.
11. The 32-page viewport sweep exceeded its 60 s limit on this machine; it is now marked slow (3× limit). What it checks is unchanged.
12. CI (Linux fonts): the command centre overflowed by 22 px at 375 px. The capability names are truncated, but the grid column had no shrinkable minimum, so the longer "Conversation (local + cloud models)" label widened it. The column now uses `grid-cols-1` (minmax(0, 1fr)).
13. CI: letters typed right after Ctrl+K, before focus reached the search box, were lost, so the palette showed unfiltered results. Real fast typists would hit this too. Keys typed in that moment now go into the search.
14. Creating the owner on a freshly started API (Argon2id) can exceed 10 s on this machine; the setup step now allows 30 s.

## Known issues / not done
- **Cloud providers are untested against the real services** (no keys). Add keys to `.env` yourself; the Integrations page then shows their live status.
- On this machine, with little free memory (about 0.8 GB), a full browser run takes over 20 minutes and requests take seconds. The chat tests allow 30 s per step for that reason.
- **On this machine, under memory pressure, browser tests can fail at random** (readiness 503, proxy 500 after 20 s or more, page-load timeouts). One full local run passed cleanly (48 passed, 0 failed); later partial runs on the same code hit these load failures. GitHub CI is the reference run.
- The command centre does not yet show conversation shortcuts; it links via the sidebar and palette.
- Conversations are not yet part of long-term memory (Phase 5).

## Security status
- All new endpoints require sign-in and check ownership (another user's conversation gives 404).
- API keys come only from `.env` (`SecretStr`, never logged, never sent to the browser). Tests force all cloud keys off.
- Model output is rendered as Markdown without raw HTML; links open with `noopener noreferrer nofollow`.
- Tools are read-only; nothing a model asks for can change data in this phase.
- Messaging is rate-limited per user.

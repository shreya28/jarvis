# ADR 0004 — One OpenAI-compatible client for every model provider

- **Status:** Accepted (Phase 3, 2026-12-23)

## Context
JARVIS must talk to Ollama (local), Google Gemini, OpenRouter and xAI Grok. It needs streaming, tool calls, token counts and fallback when a provider is down. Each vendor SDK adds dependencies, versions and behaviour to track.

## Decision
All four providers expose an OpenAI-compatible Chat Completions endpoint, so JARVIS uses **one small async client** (`modules/llm/client.py`, built on `httpx`) for all of them:

| Provider | Base URL | Key |
|---|---|---|
| Ollama | `OLLAMA_BASE_URL` + `/v1` | none |
| Gemini | `https://generativelanguage.googleapis.com/v1beta/openai` | `GEMINI_API_KEY` |
| OpenRouter | `https://openrouter.ai/api/v1` | `OPENROUTER_API_KEY` |
| xAI | `https://api.x.ai/v1` | `XAI_API_KEY` |

Models are named `provider:model` (for example `ollama:granite4.1:3b`).

**Fallback rules** (`modules/llm/engine.py`):
- *Unavailable* (network error, timeout, HTTP 429 or 5xx, or no key configured): try the next model in the chain.
- *Rejected* (any other 4xx, or an error object in the stream): stop and report. Retrying elsewhere would hide a real problem, such as a bad request or wrong model name.
- Fallback happens only before any text has streamed, so a reply is never stitched together from two models.

The chain is: the model chosen for the message, then the conversation's model, the owner's default, `JARVIS_DEFAULT_MODEL`, the owner's fallbacks, and finally the first local Ollama chat model.

**Cost** comes only from what the provider reports (OpenRouter) or prices the owner sets in `JARVIS_MODEL_PRICES`. Local models cost 0. Anything else is stored as unknown, never estimated.

**Tools:** read-only (level 1) tools only in Phase 3, at most 4 rounds per reply. Tool errors are returned to the model as data and never crash a reply.

## Consequences
- No vendor SDKs; a provider is one row in a table, so adding another OpenAI-compatible provider is easy.
- Vendor-only features (Gemini's native file API, for example) are not available through this path. If a later phase needs one, it gets its own adapter behind the same event interface.
- The client is tested with a scripted transport. The browser tests use a scripted model server (`apps/api/tests/e2e_fake_model_server.py`), which is clearly test-only.

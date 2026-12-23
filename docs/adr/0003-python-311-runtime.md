# ADR 0003 — Python 3.11 for the API runtime

- **Status:** accepted (2026-12-23)

## Context
The machine's default interpreter is Python 3.14; Python 3.11 is also installed. Later phases depend on AI/audio packages (faster-whisper, openWakeWord, Piper, Playwright, LangGraph) whose wheels often lag new Python releases.

## Decision
Pin the API virtualenv, Docker image and CI to Python 3.11. Code stays compatible with newer versions (no 3.11-only APIs), so upgrading later is a one-line change once the AI dependencies support it.

## Consequences
On Windows, psycopg's async driver needs a selector event loop; `python -m jarvis` and the test suite set it explicitly.

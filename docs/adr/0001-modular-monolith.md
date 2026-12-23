# ADR 0001 — Modular monolith with separate workers

- **Status:** accepted (2026-12-23)

## Context
JARVIS spans many domains (auth, chat, memory, agents, integrations, finance...). It runs on one owner's PC with limited RAM shared with other projects.

## Decision
One FastAPI application with strictly separated domain modules (`src/jarvis/modules/<name>`), one PostgreSQL database, and independently deployable worker processes for long-running work (agents, voice, schedulers) from Phase 3 onward.

## Consequences
- One deployment, one migration history, simple local development.
- Module boundaries are enforced by convention and review (modules call each other's services, not models).
- A module can be extracted into its own service later if it develops a real scaling or isolation need.

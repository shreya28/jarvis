# ADR 0002 — Short access JWT + rotating refresh token in an httpOnly cookie

- **Status:** accepted (2026-12-23)

## Context
JARVIS needs sign-in for the web dashboard now and for desktop/mobile clients later. It will eventually control email, code and money-adjacent workflows, so a stolen token must be short-lived and revocable.

## Decision
- 15-minute HS256 access tokens held in memory by the client, carrying the session id.
- Random 256-bit refresh tokens; only SHA-256 hashes stored; rotated on every use; reuse of a rotated token revokes the whole family.
- Web: refresh token in an `httpOnly`, `SameSite=Strict`, path-scoped cookie; the web app proxies `/api` so the cookie stays first-party.
- Every authenticated request also checks the session row, so logout is immediate (costs one indexed lookup per request).

## Consequences
- Two tabs refreshing at the same moment could trip reuse detection; the web client makes refresh single-flight.
- Desktop/mobile clients will send the refresh token in the request body from secure OS storage (Phase 10/17).

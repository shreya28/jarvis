# Phase 02 — Visual foundation

- **Status:** ✅ Complete (2026-12-23)
- **Version:** 0.2.0

## Implemented

### Backend (real data for every widget)
| Endpoint | Purpose |
|---|---|
| `GET /api/v1/notifications` (`unread_only`, `limit`) | Notifications + unread count |
| `POST /api/v1/notifications/{id}/read`, `POST /api/v1/notifications/read-all` | Mark read |
| `GET /api/v1/activity` (`limit`, `before`, `category`) | Human-readable audit trail, keyset-paginated |
| `GET /api/v1/settings`, `PATCH /api/v1/settings` | Server-side preferences; unknown keys and bad values rejected (422) |
| `GET /api/v1/auth/sessions`, `DELETE /api/v1/auth/sessions/{id}` | Active sessions; revoke one device |

- Migration `3880a144e813`: `notifications`, `user_settings` tables.
- Notifications are raised only for real events: owner setup complete, and refresh-token reuse (possible theft). Links are restricted to in-app paths.
- `python -m jarvis.devtools reset-test-db` resets **only** the test database; it refuses unless `JARVIS_ENV=test`.

### Web
- App shell: sidebar (desktop), slide-in navigation drawer (mobile), top bar with unread indicator, theme toggle, sign-out, skip link.
- Command palette (Ctrl/⌘ K): search over pages and actions, label matches ranked first, full keyboard control, works even before focus lands in the input.
- JARVIS visualiser: canvas orb with the seven states (idle, listening, processing, speaking, executing, completed, error); eased transitions; a still frame when reduced motion is on; `role="img"` with a state label.
- Pages: Command centre (greeting, orb tied to live system health, readiness, unread notifications, recent activity, honest capability list); Conversations, Agents, Memory (honest "not available yet" pages naming their phase, no inert controls); Integrations (what each needs; LinkedIn and Swiggy/Blinkit marked **Blocked**); Activity (grouped by day, filters, load more); Notifications (filter, mark read, mark all); Settings (theme, motion, visualiser preview, assistant name, time zone, quiet hours, sessions, sign out everywhere, about).
- Preferences sync from the server on sign-in, so every device matches.
- Light theme colours re-tuned for WCAG AA (accent `#00708c`, success `#0b6e47`, warning `#865400`; all ≥ 4.8:1 on their backgrounds).

## Tests

| Suite | Total | Passed | Failed | Notes |
|---|---|---|---|---|
| API pytest | 53 | 53 | 0 | +8: notifications, activity paging/filter, settings validation, session revoke, reuse notification, devtools guard |
| Web vitest | 27 | 27 | 0 | +15: orb states, formatting, capability registry guard |
| Playwright E2E (desktop 1440 px + Pixel 7) | 39 | 38 | 0 | 1 skipped by design (viewport sweep runs on desktop only) |
| `next build` | 1 | 1 | 0 | 11 routes |

E2E covers: owner setup through the UI; every page renders with **no serious or critical axe violations** and a clean console; the same in the light theme; no horizontal overflow at 375/768/1280/1920 px; redirect when signed out; navigation (sidebar and mobile drawer); command palette by keyboard; notification read flow; settings persistence across reload; all seven visualiser states; activity; session list and sign-out.

Run locally with `scripts\e2e.ps1`. It refuses if port 8040 is busy, resets `jarvis_test`, runs the suite and cleans up.

## Errors found and fixed during the phase
1. Light theme failed contrast for accent links and status badges. Colours darkened and checked numerically.
2. Pressing Escape straight after opening the command palette did nothing (focus not yet in the dialog). Key handling moved to a window listener while open.
3. The palette's exit animation could leave a stale dialog on fast reopen. Exit animations removed for dialogs.
4. Test race: waiting for a PATCH after the click. Now waits and clicks together.
5. Lint: a ref was written during render in `useAsync`. Moved to a layout effect.

## Decisions
- System font stack (Segoe UI Variable / Inter / system-ui) instead of bundled web fonts: no network, no extra bytes, native rendering.
- Canvas 2D for the orb instead of WebGL/Three.js: small, works everywhere, easily honours reduced motion.

## Known issues / not done
- The full `--profile app` Docker stack (API and web containers together) was not exercised; each image was verified separately in Phase 1.
- The Browser pane was hidden during manual checking, so the final visual check used page text and automated tests, not screenshots.
- Quiet hours are stored and editable but have no effect until proactive features (Phase 18).

## Security status
- All new endpoints require authentication; tested for 401 when signed out.
- Notification links restricted to in-app paths (no open redirect).
- Settings schema forbids unknown keys.
- Session revoke checks ownership (404 for another user's or unknown session).
- No secrets in code; the E2E password is generated per run and never written to disk.

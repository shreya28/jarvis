# Phase 02 — Visual foundation

- **Status:** ⏳ Not started (next)

## Implementation plan

1. Extend the design system: type scale, spacing, radii, shadows, motion tokens, component states; self-hosted fonts (no runtime network).
2. App shell: sidebar navigation, top bar, command palette (Ctrl+K), notification tray, responsive breakpoints.
3. JARVIS visualiser (central orb) with 7 states — idle, listening, processing, speaking, executing, completed, error — Canvas/SVG first; React Three Fiber only if it clearly improves it. Reduced-motion fallback.
4. Pages: command centre, conversation workspace, agent control centre, memory dashboard, integration manager, activity history, settings, notification centre.
5. Every widget shows real data or an honest empty state ("No agents have run yet") — no fake metrics.
6. Backend support needed for real data: `GET /api/v1/activity` (from `audit_events`), `GET /api/v1/notifications` + mark-read, user settings (theme, reduced motion) persisted server-side.
7. Playwright E2E: navigation, theme switching, keyboard navigation, axe accessibility, no console errors; desktop + mobile viewports.

## Acceptance criteria

- All navigation and interactive components work; no placeholder buttons.
- Responsive at 375 / 768 / 1280 / 1920 px.
- Theme switching persists; reduced motion honoured.
- axe: no serious/critical violations. Browser console clean.
- `next build`, unit and E2E suites pass.

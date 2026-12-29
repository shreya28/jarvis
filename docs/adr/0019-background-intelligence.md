# ADR 0019 — Background intelligence: owner-configured monitors, one scheduler, quiet hours that hold

_Status: accepted · 2026-12-29 · Phase 18_

## Context

The spec asks for a background intelligence system: morning briefings, email monitoring, GitHub
notifications, project monitoring, deadline reminders, internship monitoring, budget notifications, task
follow-ups and configurable website monitoring. The owner must control monitoring frequency, notification
preferences, data access, agent permissions, quiet hours and background execution. The binding rules still
apply: "Do not perform recurring external actions without explicit user configuration", "Never fabricate
external API capabilities", "Do not misrepresent mocked functionality as live functionality".

What already existed:

- `notifications` (Phase 2) and `quiet_hours` in user settings, stored but with no effect.
- Phase 16 productivity automations: a daily briefing, a weekly summary and deadline alerts, each off by
  default, run by the productivity sweeper.
- Data sources with read functions: Gmail triage (`mail.attention`, after a sync through the owner's Google
  OAuth client), GitHub through the owner's GitHub App (`github.workflow_runs`, `pulls`, `vulnerabilities`),
  career job boards (`career.refresh_source`), finance budgets (`finance.check_alerts`), agent runs, Forge
  builds and tasks, and a safe public page fetcher (`research.fetch_page`: private networks refused at every
  redirect, robots.txt respected, 6 MB cap, no scripts).
- Forge already notifies when a build fails or finishes; a career board refresh already notifies about new
  roles.

## Decision

1. **A `proactive` module with one table of monitors.** A monitor has a kind, a name, `enabled` (always off
   when created), a schedule, a delivery choice, a kind-specific configuration (validated by a Pydantic
   model per kind), and its own state for de-duplication. Nine kinds, one per spec feature: `briefing`,
   `email`, `github`, `projects`, `deadlines`, `internships`, `budget`, `followups` and `website`. Each kind
   except `website` has at most one monitor per owner; up to 10 website monitors.
2. **Monitors read and notify; they never act.** No monitor sends mail, comments on GitHub, applies for a
   role, moves money or changes a task. Anything that acts still goes through the agents and the permission
   gateway.
3. **Frequency.** `briefing`, `deadlines` and `followups` run once a day at the owner's local time. The others
   run every N minutes within bounds per kind, chosen to stay polite to other services: email and GitHub
   15 min – 1 day (default 60 min), projects 15 min – 1 day, budget 6 h – 1 day, internships 6 h – 7 days
   (default 1 day), website 1 h – 7 days (default 6 h).
4. **Data access is granted per source** in the proactive preferences: Mail, GitHub, Calendar, Finance,
   Career and Web. All start off. Enabling a monitor whose source is off is refused with a message naming the
   source; if access is later turned off, the monitor's runs are recorded as skipped with the reason, and it
   is not silently disabled. JARVIS's own records (tasks, reminders, agent runs, Forge builds) need no grant.
   The briefing includes a section only when its source is on.
5. **Delivery.** Per monitor: `notify` (a normal notification, which the desktop and phone show) or `feed`
   (kept only in the monitor's run history on the Proactive page).
6. **Quiet hours now hold notifications.** Notifications gain a nullable `deliver_after`. A background
   notification raised during the owner's quiet hours is stored with `deliver_after` set to the end of quiet
   hours in their timezone; lists, unread counts, "mark all read", the chat's unread tool and the briefing
   ignore it until then, so the desktop and phone see it only after quiet hours. This applies to monitors and
   to the Phase 16 automations. Reminders and mail follow-ups the owner set for a time are delivered at that
   time, as before.
7. **Background execution.** A master switch pauses every monitor at once (enabled monitors are kept). When
   switched back on, due monitors run once; missed runs are never replayed.
8. **One scheduler.** A sweeper in the API process wakes every `JARVIS_PROACTIVE_SWEEP_SECONDS` (30 s),
   claims due monitors with `FOR UPDATE SKIP LOCKED` and a 10-minute lease (so two workers never run the same
   monitor and a crashed run is picked up again), and runs each with a 60-second limit. A failure backs off
   (the interval doubles up to 16 times, at most one day); after three failures in a row the owner gets one
   notification. Every run is recorded (status, items found, notified, held, a short reason), keeping the
   last 30 per monitor. "Run now" runs a monitor at once from the page.
9. **No duplicates with what already notifies.** The internship monitor refreshes boards without the board
   refresh's own "new roles" notification and reports only new internships at or above the owner's match
   score. The projects monitor does not repeat Forge's failure notifications; it reports failed agent runs and
   reminds once about runs and Forge plans waiting for the owner longer than the configured hours. When the
   proactive briefing or deadline monitor is on, the Phase 16 productivity briefing or deadline alert is
   skipped.
10. **Agent permissions.** Two agent tools: `proactive_monitors` (L1, read) and `proactive_create_monitor`
    (L3: the owner approves each one through the gateway, because a monitor is a recurring background job). An
    approved monitor is still created switched off; the owner turns it on. The owner can also forbid agents
    from proposing monitors at all.
11. **What is live.** Briefing, projects, deadlines, follow-ups, budget and website monitors work now. Email
    needs the owner's Google OAuth client and consent; GitHub needs their GitHub App; both are tested against
    stand-ins and are marked so on the page. Internship monitoring reads the public boards the owner follows.

## Consequences

- One place to see and control everything JARVIS does in the background, with a history of each run.
- Website monitoring stores the page's text (up to 50,000 characters) to show what changed; it fetches only
  public pages the owner entered and obeys robots.txt.
- Monitors run inside the API process: if the API is not running, nothing runs (desktop app and server
  installs keep it running). A separate worker process can be added later without changing the model,
  thanks to the leases.

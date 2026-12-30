# Phase 18 — Proactive intelligence

| | |
|---|---|
| Status | ✅ Built and tested (API, web, scheduler) · email and GitHub monitors tested only against stand-ins until you connect Gmail and your GitHub App |
| Version | 0.18.0 |
| Decision record | [ADR 0019](../adr/0019-background-intelligence.md) |
| Page | Web → **Proactive** (`/proactive`) |

Background monitors that you configure. Every monitor is created switched off, reads only the sources you
grant, and only reports: it never sends, buys, applies or changes anything.

## Implemented

| Requirement (spec) | What was built |
|---|---|
| Morning briefings | Daily at your chosen local time: tasks due and overdue, agent runs and waiting approvals; calendar, mail, budgets and closing internships only if you granted those sources. Counted from your records; nothing written by a model. |
| Email monitoring | High-priority mail and mail that may need a reply (or high priority only), from messages synced from Gmail. Needs Gmail connected. |
| GitHub notifications | Failed workflow runs, new pull requests and security alerts for up to 10 repositories (or those imported into the workspace). The first run notes what already exists; later runs report only new items. Needs your GitHub App. |
| Project monitoring | Failed agent runs, and agent runs or Forge plans waiting for your approval longer than you choose (1–72 h). Forge failures are not repeated (Forge already notifies). |
| Deadline reminders | Daily: tasks, application deadlines and email deadlines due within 1–30 days (application and email items only with those sources granted). |
| Internship monitoring | Refreshes the company boards you follow (without their own notification) and reports new internships at or above your match score. First run notes existing ones. |
| Budget notifications | 80% and 100% budget alerts every 6 h to 1 day, through Finance's own de-duplicated alerts. |
| Task follow-ups | Daily: overdue tasks and tasks "in progress" unchanged for 1–30 days. |
| Website monitoring | Up to 10 public pages: notify when the text changes (with up to 3 new lines) or when a phrase appears. Uses the research fetcher: private and local networks refused at every redirect, robots.txt respected, 6 MB cap, at most 50,000 characters kept. No user name or password allowed in the address. |
| Monitoring frequency | Per monitor within each kind's limits (e.g. email 15 min–1 day, websites 1 h–7 days); daily kinds at a local time of day in your timezone. "Run now" for any monitor. |
| Notification preferences | Per monitor: notify, or keep results on the Proactive page only. Up to 3 new items arrive as separate notifications, more as one summary. |
| Data access | Mail, GitHub, Google Calendar, Finance, Career and Websites, each off until you turn it on. A monitor cannot be switched on while its source is off; turning a source off later makes its runs skip with the reason shown (not a silent disable). |
| Agent permissions | `proactive_monitors` (L1, also in chat) and `proactive_create_monitor` (L3: your approval for each one, created switched off; agents can never switch a monitor on). You can forbid agents from proposing monitors. |
| Quiet hours | Settings → quiet hours now hold notifications until the window ends (also the Phase 16 briefing, weekly summary and deadline alerts). Held notifications are not listed, counted or marked read until then. Reminders you set for a time are not held. |
| Background execution | One switch pauses every monitor; runs missed while paused are not made up later. |

## How it runs

One sweeper (`JARVIS_PROACTIVE_SWEEP_SECONDS`, default 30) claims due monitors with `FOR UPDATE SKIP LOCKED`
and a 10-minute lease, so two API processes never run the same monitor and a crashed run is retried after the
lease lapses. Each run has a 60 s limit. Failures back off (doubling, at most a day); after 3 failures in a row
you get one notification. The last 30 runs per monitor are kept. When the briefing or deadline monitor is on,
Productivity's own briefing and deadline alerts step aside so you never get both.

## Checkpoint 18

| Step | Result |
|---|---|
| Scheduler: two workers claim at once | exactly one gets the monitor; a lapsed lease is reclaimed |
| Background switch off, then on | nothing runs while off; one run when back on; missed runs not replayed |
| Failing check | error recorded with a safe message, backoff 60 → 240 → 960 min, one alert after 3 failures, monitor stays on |
| Quiet hours | notification created with `deliver_after`; hidden from list, unread count and "mark all read" until the window ends, then shown unread |
| Data access | enabling refused (409) while the source is off; revoking later gives skipped runs with the reason |
| Each kind | follow-ups, projects, briefing (sections only for granted sources), deadlines via automations, internships, budget delivery choice, website (baseline, change, phrase) tested; email against seeded Gmail rows with Gmail's sync replaced; GitHub with its API calls replaced |
| Agent tools | L1 / L3 levels, created switched off, refused when agents may not propose |

## Tests

| Suite | Total | Passed | Failed | Notes |
|---|---|---|---|---|
| API `tests/test_proactive.py` | 15 | 15 | 0 | real Postgres and Redis; a local test website; Gmail, GitHub, career and finance calls replaced where they would reach outside |
| API `test_productivity.py` (with the proactive file) | 30 together | 30 | 0 | automations hold for quiet hours and step aside |
| API `test_agents.py`, `test_finance.py`, `test_career.py` | 58 | 58 | 0 | chat tool list, changed `check_alerts` / `refresh_all` signatures |
| API tests before `test_platform_api` (local) | 307 | 307 | 0 | the run that had hung on CI; no hang locally |
| API full suite (CI run 52688675619) | 477 | 469 | 0 | 8 skipped (live checks) |
| API ruff / format / mypy strict | 158 files | clean | 0 | |
| Web Vitest | 128 | 128 | 0 | adds `proactive.test.ts` |
| Web `tsc`, ESLint | | clean | 0 | |
| Web E2E (CI run 52688675619) | 109 | 99 | 0 | 10 skipped (desktop-only / mobile-skipped); `proactive.spec.ts` passed on desktop |
| **CI run 52688675619** (commit 3075c96) | 7 jobs | 7 | 0 | API, web, E2E, mobile, Android build, desktop shell, secret scan |

## Defects found during the checkpoint

| Defect | Fix |
|---|---|
| CI's API job stalled for 40 min twice in an app-fixture teardown (passed locally) | A 60 s shutdown watchdog in the test fixture printed the stuck task: the workspace live-events listener (Phase 8) was cancelled inside redis-py's `pubsub.listen()` and never finished. It now polls `get_message()` with a 1 s timeout, exits when `stop()` moves to a new generation, always closes its pubsub, and `stop()` waits at most 5 s. Two CI runs since (52687058486, 52688675619): no stall. |
| Proactive sweeper not slowed in tests like the others | test settings set `proactive_sweep_seconds` to 3600; tests call the scheduler directly |
| axe `link-in-text-block` on Productivity and Proactive (6 E2E checks) | in-text links underlined |
| E2E clean-up used a stale access token | fetches a fresh one and checks each response |

## Known issues and limits

- **Email and GitHub monitors are tested only against stand-ins.** They become live when you connect Gmail (your Google OAuth client) and install your GitHub App; until then their runs skip with that reason.
- Monitors run inside the API process. If the API is not running, nothing runs (and missed runs are not made up).
- Website monitoring compares visible text only; pages built by JavaScript after load are not rendered. Sites that refuse robots are skipped with the reason.
- Text from watched websites and email subjects appears in notifications; agents reading notifications treat it as data like any other tool output.
- Internship match scores are only as good as your career profile; an empty profile is reported in the run message.

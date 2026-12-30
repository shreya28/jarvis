# JARVIS API reference (v0.19.1)

The API is a FastAPI application on `http://127.0.0.1:8040`, versioned under `/api/v1`. The web app reaches it through
its own `/api/v1` proxy, so the browser never needs CORS. This page lists every operation; the full machine-readable
schema (request and response bodies, fields, limits) is [openapi.json](api/openapi.json), and while JARVIS runs in
development the interactive version is at <http://127.0.0.1:8040/docs>.

## Conventions

- **Authentication**: `Authorization: Bearer <access token>` on every route except `/health/*`, sign-up and sign-in,
  token refresh (the `jarvis_refresh` cookie), phone pairing, OAuth callbacks and the sandboxed workspace preview.
  WebSockets send the access token as their first message.
- **Errors** are [RFC 9457](https://www.rfc-editor.org/rfc/rfc9457) `application/problem+json` with a `request_id`;
  they never include stack traces.
- **Agent actions** never run from these routes directly when they change things on the owner's behalf: they
  go through the permission gateway and the approvals routes (`/api/v1/approvals`).
- **Ownership**: every object belongs to one user and other users' ids answer 404.
- **Rate limits**: sign-in, pairing and registration are rate limited; others are not (one owner, localhost).

## Operations (283)

### activity (1)

| Method | Path | Summary |
|---|---|---|
| GET | `/api/v1/activity` | List Activity |

### agents (8)

| Method | Path | Summary |
|---|---|---|
| GET | `/api/v1/agents` | List Agents |
| POST | `/api/v1/agents/runs` | Start Run |
| GET | `/api/v1/agents/runs` | List Runs |
| GET | `/api/v1/agents/runs/{run_id}` | Get Run |
| POST | `/api/v1/agents/runs/{run_id}/cancel` | Cancel Run |
| GET | `/api/v1/approvals` | List Approvals |
| POST | `/api/v1/approvals/{approval_id}/approve` | Approve |
| POST | `/api/v1/approvals/{approval_id}/reject` | Reject |

### auth (9)

| Method | Path | Summary |
|---|---|---|
| GET | `/api/v1/auth/status` | Auth Status |
| POST | `/api/v1/auth/register` | Register |
| POST | `/api/v1/auth/login` | Login |
| POST | `/api/v1/auth/refresh` | Refresh |
| POST | `/api/v1/auth/logout` | Logout |
| POST | `/api/v1/auth/logout-all` | Logout All |
| GET | `/api/v1/auth/me` | Me |
| GET | `/api/v1/auth/sessions` | List Sessions |
| DELETE | `/api/v1/auth/sessions/{session_id}` | Revoke Session |

### career (25)

| Method | Path | Summary |
|---|---|---|
| GET | `/api/v1/career/overview` | Overview |
| GET | `/api/v1/career/profile` | Get Profile |
| PUT | `/api/v1/career/profile` | Put Profile |
| POST | `/api/v1/career/profile/import` | Import Profile |
| GET | `/api/v1/career/sources` | List Sources |
| POST | `/api/v1/career/sources` | Add Source |
| POST | `/api/v1/career/sources/refresh` | Refresh All |
| POST | `/api/v1/career/sources/{source_id}/refresh` | Refresh Source |
| DELETE | `/api/v1/career/sources/{source_id}` | Remove Source |
| GET | `/api/v1/career/opportunities` | Opportunities |
| POST | `/api/v1/career/opportunities` | Add Opportunity |
| GET | `/api/v1/career/opportunities/{opp_id}` | Get Opportunity |
| DELETE | `/api/v1/career/opportunities/{opp_id}` | Remove Opportunity |
| POST | `/api/v1/career/analyze` | Analyze Jd |
| GET | `/api/v1/career/research` | Research |
| GET | `/api/v1/career/applications` | List Applications |
| POST | `/api/v1/career/opportunities/{opp_id}/track` | Track |
| PATCH | `/api/v1/career/applications/{app_id}` | Update Application |
| DELETE | `/api/v1/career/applications/{app_id}` | Remove Application |
| GET | `/api/v1/career/documents` | List Documents |
| POST | `/api/v1/career/documents` | Create Document |
| POST | `/api/v1/career/opportunities/{opp_id}/documents` | Generate Document |
| PUT | `/api/v1/career/documents/{doc_id}` | Update Document |
| DELETE | `/api/v1/career/documents/{doc_id}` | Remove Document |
| POST | `/api/v1/career/erase` | Erase |

### commerce (23)

| Method | Path | Summary |
|---|---|---|
| GET | `/api/v1/commerce/status` | Status |
| POST | `/api/v1/commerce/oauth/start` | Oauth Start |
| DELETE | `/api/v1/commerce/account` | Disconnect |
| GET | `/api/v1/commerce/addresses` | Addresses |
| PUT | `/api/v1/commerce/address` | Select Address |
| GET | `/api/v1/commerce/search` | Search |
| GET | `/api/v1/commerce/cart` | Cart |
| PUT | `/api/v1/commerce/cart` | Prepare Cart |
| DELETE | `/api/v1/commerce/cart` | Clear Cart |
| POST | `/api/v1/commerce/checkout` | Checkout |
| POST | `/api/v1/commerce/orders/{ref}/payment` | Check Payment |
| GET | `/api/v1/commerce/orders` | Orders |
| GET | `/api/v1/commerce/history` | History |
| GET | `/api/v1/commerce/track` | Track |
| GET | `/api/v1/commerce/lists` | Lists |
| POST | `/api/v1/commerce/lists` | Create List |
| DELETE | `/api/v1/commerce/lists/{list_id}` | Delete List |
| POST | `/api/v1/commerce/lists/{list_id}/items` | Add Item |
| POST | `/api/v1/commerce/lists/{list_id}/cart` | List To Cart |
| PATCH | `/api/v1/commerce/items/{item_id}` | Update Item |
| DELETE | `/api/v1/commerce/items/{item_id}` | Delete Item |
| GET | `/api/v1/commerce/recommendations` | Recommendations |
| POST | `/api/v1/commerce/erase` | Erase |

### computer (5)

| Method | Path | Summary |
|---|---|---|
| GET | `/api/v1/computer/status` | Get Status |
| PUT | `/api/v1/computer/settings` | Put Settings |
| POST | `/api/v1/computer/stop` | Stop |
| GET | `/api/v1/computer/actions` | Actions |
| GET | `/api/v1/computer/actions/{action_id}/screenshot` | Screenshot |

### conversations (6)

| Method | Path | Summary |
|---|---|---|
| GET | `/api/v1/conversations` | List Conversations |
| POST | `/api/v1/conversations` | Create Conversation |
| GET | `/api/v1/conversations/{conversation_id}` | Get Conversation |
| PATCH | `/api/v1/conversations/{conversation_id}` | Patch Conversation |
| DELETE | `/api/v1/conversations/{conversation_id}` | Delete Conversation |
| POST | `/api/v1/conversations/{conversation_id}/messages` | Send Message |

### devices (7)

| Method | Path | Summary |
|---|---|---|
| POST | `/api/v1/devices/pairings` | Create Pairing |
| DELETE | `/api/v1/devices/pairings` | Cancel Pairing |
| POST | `/api/v1/devices/pair` | Pair |
| POST | `/api/v1/devices/refresh` | Refresh |
| POST | `/api/v1/devices/unpair` | Unpair |
| GET | `/api/v1/devices` | List Devices |
| DELETE | `/api/v1/devices/{device_id}` | Remove Device |

### finance (26)

| Method | Path | Summary |
|---|---|---|
| GET | `/api/v1/finance/overview` | Overview |
| GET | `/api/v1/finance/imports` | Imports |
| POST | `/api/v1/finance/imports` | Import Statement |
| POST | `/api/v1/finance/imports/{import_id}/undo` | Undo Import |
| GET | `/api/v1/finance/transactions` | Transactions |
| POST | `/api/v1/finance/transactions` | Add Transaction |
| PATCH | `/api/v1/finance/transactions/{tx_id}` | Update Transaction |
| DELETE | `/api/v1/finance/transactions/{tx_id}` | Delete Transaction |
| DELETE | `/api/v1/finance/accounts/{account_id}` | Delete Account |
| GET | `/api/v1/finance/summary` | Summary |
| GET | `/api/v1/finance/trend` | Trend |
| GET | `/api/v1/finance/budgets` | Budgets |
| PUT | `/api/v1/finance/budgets` | Set Budget |
| GET | `/api/v1/finance/recurring` | Recurring |
| POST | `/api/v1/finance/recurring` | Add Recurring |
| POST | `/api/v1/finance/recurring/ignore` | Ignore Recurring |
| DELETE | `/api/v1/finance/recurring/{rec_id}` | Delete Recurring |
| GET | `/api/v1/finance/goals` | Goals |
| POST | `/api/v1/finance/goals` | Add Goal |
| POST | `/api/v1/finance/goals/{goal_id}/contributions` | Contribute |
| DELETE | `/api/v1/finance/goals/{goal_id}` | Delete Goal |
| GET | `/api/v1/finance/payments` | Payments |
| POST | `/api/v1/finance/payments` | Prepare Payment |
| POST | `/api/v1/finance/payments/{pay_id}/settle` | Settle Payment |
| GET | `/api/v1/finance/export.csv` | Export Csv |
| POST | `/api/v1/finance/erase` | Erase |

### forge (9)

| Method | Path | Summary |
|---|---|---|
| GET | `/api/v1/forge/roles` | List Roles |
| GET | `/api/v1/forge/builds` | List Builds |
| POST | `/api/v1/forge/builds` | Create Build |
| GET | `/api/v1/forge/builds/{build_id}` | Get Build |
| POST | `/api/v1/forge/builds/{build_id}/approve` | Approve Plan |
| POST | `/api/v1/forge/builds/{build_id}/revise` | Revise Plan |
| POST | `/api/v1/forge/builds/{build_id}/retry` | Retry Build |
| POST | `/api/v1/forge/builds/{build_id}/cancel` | Cancel Build |
| GET | `/api/v1/forge/builds/{build_id}/handoff` | Handoff |

### github (25)

| Method | Path | Summary |
|---|---|---|
| GET | `/api/v1/github/status` | Status |
| GET | `/api/v1/github/repos` | Repos |
| GET | `/api/v1/github/overview` | Overview |
| GET | `/api/v1/github/file` | Read File |
| GET | `/api/v1/github/commits` | Commits |
| GET | `/api/v1/github/branches` | Branches |
| POST | `/api/v1/github/branches` | Create Branch |
| GET | `/api/v1/github/checks` | Checks |
| GET | `/api/v1/github/runs` | Runs |
| POST | `/api/v1/github/runs/{run_id}/rerun-failed` | Rerun |
| GET | `/api/v1/github/pulls` | Pulls |
| GET | `/api/v1/github/pulls/{number}` | Pull |
| POST | `/api/v1/github/pulls/{number}/review` | Review |
| POST | `/api/v1/github/reviews/{review_id}/post` | Post Review |
| POST | `/api/v1/github/pulls/{number}/merge` | Merge |
| GET | `/api/v1/github/issues` | Issues |
| POST | `/api/v1/github/issues` | Create Issue |
| POST | `/api/v1/github/issues/{number}/comments` | Comment |
| POST | `/api/v1/github/issues/{number}/close` | Close |
| GET | `/api/v1/github/vulnerabilities` | Vulnerabilities |
| GET | `/api/v1/github/imports` | Imports |
| POST | `/api/v1/github/imports` | Import Repo |
| GET | `/api/v1/github/imports/{project_id}` | Changes |
| POST | `/api/v1/github/imports/{project_id}/readme` | Readme |
| POST | `/api/v1/github/imports/{project_id}/pull-request` | Prepare |

### health (2)

| Method | Path | Summary |
|---|---|---|
| GET | `/health/live` | Live |
| GET | `/health/ready` | Ready |

### llm (2)

| Method | Path | Summary |
|---|---|---|
| GET | `/api/v1/llm/providers` | List Providers |
| GET | `/api/v1/llm/usage` | Usage |

### mail (18)

| Method | Path | Summary |
|---|---|---|
| GET | `/api/v1/mail/status` | Status |
| POST | `/api/v1/mail/oauth/start` | Oauth Start |
| POST | `/api/v1/mail/sync` | Sync |
| DELETE | `/api/v1/mail/account` | Disconnect |
| GET | `/api/v1/mail/messages` | Messages |
| GET | `/api/v1/mail/attention` | Attention |
| POST | `/api/v1/mail/summary` | Summary |
| GET | `/api/v1/mail/search` | Search |
| GET | `/api/v1/mail/threads/{thread_id}` | Thread |
| POST | `/api/v1/mail/threads/{thread_id}/analysis` | Analysis |
| POST | `/api/v1/mail/threads/{thread_id}/draft` | Draft |
| GET | `/api/v1/mail/drafts` | Drafts |
| PUT | `/api/v1/mail/drafts/{draft_id}` | Update Draft |
| DELETE | `/api/v1/mail/drafts/{draft_id}` | Discard Draft |
| POST | `/api/v1/mail/drafts/{draft_id}/send` | Send |
| GET | `/api/v1/mail/follow-ups` | Follow Ups |
| POST | `/api/v1/mail/follow-ups` | Add Follow Up |
| POST | `/api/v1/mail/follow-ups/{follow_up_id}/done` | Close Follow Up |

### memory (20)

| Method | Path | Summary |
|---|---|---|
| GET | `/api/v1/memory/items` | List Items |
| POST | `/api/v1/memory/items` | Create Item |
| GET | `/api/v1/memory/items/{item_id}` | Get Item |
| PATCH | `/api/v1/memory/items/{item_id}` | Update Item |
| DELETE | `/api/v1/memory/items/{item_id}` | Delete Item |
| POST | `/api/v1/memory/forget-all` | Forget All |
| GET | `/api/v1/memory/entities` | List Entities |
| GET | `/api/v1/memory/graph` | Graph |
| GET | `/api/v1/memory/timeline` | Timeline |
| GET | `/api/v1/memory/stats` | Stats |
| POST | `/api/v1/memory/reindex` | Reindex |
| GET | `/api/v1/memory/episodes` | Episodes |
| GET | `/api/v1/memory/working/{conversation_id}` | Working |
| GET | `/api/v1/memory/procedures` | List Procedures |
| POST | `/api/v1/memory/procedures` | Create Procedure |
| GET | `/api/v1/memory/procedures/{procedure_id}` | Get Procedure |
| PUT | `/api/v1/memory/procedures/{procedure_id}` | Update Procedure |
| DELETE | `/api/v1/memory/procedures/{procedure_id}` | Delete Procedure |
| POST | `/api/v1/memory/export` | Export Memories |
| POST | `/api/v1/memory/import` | Import Memories |

### notifications (3)

| Method | Path | Summary |
|---|---|---|
| GET | `/api/v1/notifications` | List Notifications |
| POST | `/api/v1/notifications/{notification_id}/read` | Mark Read |
| POST | `/api/v1/notifications/read-all` | Mark All Read |

### proactive (11)

| Method | Path | Summary |
|---|---|---|
| GET | `/api/v1/proactive/overview` | Overview |
| GET | `/api/v1/proactive/kinds` | Kinds |
| GET | `/api/v1/proactive/prefs` | Get Prefs |
| PATCH | `/api/v1/proactive/prefs` | Patch Prefs |
| GET | `/api/v1/proactive/monitors` | List Monitors |
| POST | `/api/v1/proactive/monitors` | Create Monitor |
| PATCH | `/api/v1/proactive/monitors/{monitor_id}` | Patch Monitor |
| DELETE | `/api/v1/proactive/monitors/{monitor_id}` | Delete Monitor |
| POST | `/api/v1/proactive/monitors/{monitor_id}/run` | Run Monitor |
| GET | `/api/v1/proactive/monitors/{monitor_id}/runs` | Monitor Runs |
| GET | `/api/v1/proactive/feed` | Feed |

### productivity (26)

| Method | Path | Summary |
|---|---|---|
| GET | `/api/v1/productivity/overview` | Overview |
| GET | `/api/v1/productivity/calendar/status` | Calendar Status |
| POST | `/api/v1/productivity/calendar/connect` | Calendar Connect |
| DELETE | `/api/v1/productivity/calendar/account` | Calendar Disconnect |
| GET | `/api/v1/productivity/calendar/events` | List Events |
| POST | `/api/v1/productivity/calendar/events` | Create Event |
| PATCH | `/api/v1/productivity/calendar/events/{event_id}` | Update Event |
| POST | `/api/v1/productivity/calendar/events/{event_id}/delete` | Delete Event |
| GET | `/api/v1/productivity/tasks` | List Tasks |
| POST | `/api/v1/productivity/tasks` | Create Task |
| PATCH | `/api/v1/productivity/tasks/{task_id}` | Update Task |
| DELETE | `/api/v1/productivity/tasks/{task_id}` | Delete Task |
| GET | `/api/v1/productivity/tasks/from-email` | Email Suggestions |
| POST | `/api/v1/productivity/tasks/from-email` | Task From Email |
| GET | `/api/v1/productivity/reminders` | List Reminders |
| POST | `/api/v1/productivity/reminders` | Create Reminder |
| PATCH | `/api/v1/productivity/reminders/{reminder_id}` | Update Reminder |
| DELETE | `/api/v1/productivity/reminders/{reminder_id}` | Delete Reminder |
| GET | `/api/v1/productivity/briefing` | Briefing |
| GET | `/api/v1/productivity/weekly` | Weekly |
| GET | `/api/v1/productivity/deadlines` | Deadlines |
| POST | `/api/v1/productivity/schedule/propose` | Propose |
| POST | `/api/v1/productivity/schedule/apply` | Apply |
| GET | `/api/v1/productivity/preferences` | Get Prefs |
| PUT | `/api/v1/productivity/preferences` | Put Prefs |
| POST | `/api/v1/productivity/erase` | Erase |

### research (27)

| Method | Path | Summary |
|---|---|---|
| GET | `/api/v1/research/overview` | Overview |
| POST | `/api/v1/research/search` | Search |
| GET | `/api/v1/research/projects` | List Projects |
| POST | `/api/v1/research/projects` | Create Project |
| GET | `/api/v1/research/projects/{project_id}` | Get Project |
| PATCH | `/api/v1/research/projects/{project_id}` | Patch Project |
| DELETE | `/api/v1/research/projects/{project_id}` | Delete Project |
| POST | `/api/v1/research/projects/{project_id}/sources` | Add Source |
| POST | `/api/v1/research/projects/{project_id}/files` | Add File |
| POST | `/api/v1/research/analyze` | Analyze |
| GET | `/api/v1/research/sources/{source_id}` | Get Source |
| PATCH | `/api/v1/research/sources/{source_id}` | Patch Source |
| DELETE | `/api/v1/research/sources/{source_id}` | Delete Source |
| POST | `/api/v1/research/sources/{source_id}/fetch` | Fetch Source |
| POST | `/api/v1/research/findings` | Add Finding |
| DELETE | `/api/v1/research/findings/{finding_id}` | Delete Finding |
| GET | `/api/v1/research/projects/{project_id}/compare` | Compare |
| GET | `/api/v1/research/projects/{project_id}/gaps` | Gaps |
| GET | `/api/v1/research/projects/{project_id}/bibliography` | Bibliography |
| POST | `/api/v1/research/projects/{project_id}/reports` | Generate |
| GET | `/api/v1/research/reports` | List Reports |
| POST | `/api/v1/research/documents` | Create Document |
| GET | `/api/v1/research/reports/{report_id}` | Get Report |
| PUT | `/api/v1/research/reports/{report_id}` | Put Report |
| DELETE | `/api/v1/research/reports/{report_id}` | Delete Report |
| GET | `/api/v1/research/reports/{report_id}/export` | Export |
| POST | `/api/v1/research/erase` | Erase |

### settings (2)

| Method | Path | Summary |
|---|---|---|
| GET | `/api/v1/settings` | Get Settings |
| PATCH | `/api/v1/settings` | Patch Settings |

### system (3)

| Method | Path | Summary |
|---|---|---|
| GET | `/api/v1/system/info` | Info |
| GET | `/api/v1/system/reliability` | Reliability |
| POST | `/api/v1/system/breakers/{name}/reset` | Reset Breaker |

### voice (3)

| Method | Path | Summary |
|---|---|---|
| GET | `/api/v1/voice/status` | Voice Status |
| POST | `/api/v1/voice/transcribe` | Transcribe |
| POST | `/api/v1/voice/speak` | Speak |

### workspace (22)

| Method | Path | Summary |
|---|---|---|
| GET | `/api/v1/workspace/projects` | List Projects |
| POST | `/api/v1/workspace/projects` | Create Project |
| GET | `/api/v1/workspace/projects/{project_id}` | Get Project |
| PATCH | `/api/v1/workspace/projects/{project_id}` | Update Project |
| DELETE | `/api/v1/workspace/projects/{project_id}` | Delete Project |
| GET | `/api/v1/workspace/projects/{project_id}/files` | List Files |
| GET | `/api/v1/workspace/projects/{project_id}/file` | Read File |
| PUT | `/api/v1/workspace/projects/{project_id}/file` | Write File |
| DELETE | `/api/v1/workspace/projects/{project_id}/file` | Delete File |
| POST | `/api/v1/workspace/projects/{project_id}/rename` | Rename File |
| GET | `/api/v1/workspace/projects/{project_id}/history` | File History |
| GET | `/api/v1/workspace/projects/{project_id}/diff` | File Diff |
| GET | `/api/v1/workspace/projects/{project_id}/version` | File Version |
| POST | `/api/v1/workspace/projects/{project_id}/restore` | Restore |
| POST | `/api/v1/workspace/projects/{project_id}/rescan` | Rescan |
| GET | `/api/v1/workspace/projects/{project_id}/search` | Search |
| GET | `/api/v1/workspace/projects/{project_id}/timeline` | Timeline |
| POST | `/api/v1/workspace/projects/{project_id}/commands` | Run Command |
| GET | `/api/v1/workspace/projects/{project_id}/commands` | List Commands |
| GET | `/api/v1/workspace/projects/{project_id}/commands/{command_id}` | Get Command |
| GET | `/api/v1/workspace/commands/help` | Command Help |
| POST | `/api/v1/workspace/projects/{project_id}/preview-token` | Preview Token |

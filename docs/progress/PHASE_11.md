# Phase 11 — Gmail

- **Status:** ✅ Complete (2026-12-26). **Production activation blocked** until the owner creates a Google OAuth client and connects (roadmap checkpoint "live read-only demo on the owner's inbox" not yet done).
- **Version:** 0.11.0
- **Design record:** [ADR 0012 — Gmail through the official API with the owner's own OAuth client](../adr/0012-gmail.md)

## Implemented

| Requirement (spec) | What was built |
|---|---|
| Official Gmail API | Gmail REST API v1 only (`users.getProfile`, `users.messages.list/get`, `users.threads.get`, `users.drafts.create/update/delete/send`) through `GmailClient` (httpx). No IMAP, no scraping. |
| OAuth authentication | Authorisation code with PKCE (S256), `access_type=offline`, consent prompt; state random, stored as SHA-256, tied to the owner, single use, 10 minutes. Scopes `gmail.readonly` + `gmail.compose` only; a partial grant is revoked and explained; a grant without a refresh token is refused with instructions. The owner's own client from `.env`; nothing hardcoded. |
| Inbox access | Sync of the last 14 days (configurable), up to 300 messages, new messages fetched once; bodies used for triage then dropped; rows outside the window deleted. Re-sync when older than 5 minutes. |
| Email search | Live Gmail search (`q`, Gmail syntax) plus cached filters by category, priority and text. |
| Email summarisation | Today / yesterday / this week: the model summarises only the numbered emails and cites them as [n]; citations outside the sources are removed; without a model, a plain count from the triage. |
| Thread analysis | Live thread (quoted history cut), deadlines per message, participants; the model writes four sections (Summary, What is asked of you, Open questions, Suggested next step) from the thread only. |
| Priority classification | Explainable local score: deadline nearness, sent directly to the owner, known contact (from sent mail), asks something, urgent subject, Gmail's IMPORTANT label; newsletters/promotions/automated mail lowered. high / normal / low with reasons shown. |
| Deadline extraction | ISO, Indian day-first numeric dates, "5 January", "December 30th, 2026", weekdays ("by Friday"), today/tonight/tomorrow/EOD; only within 60 characters after a cue ("by", "due", "last date", "before", "submit", "close", "register", …); past and >400-day dates dropped. |
| Reply drafting | From the owner's words, or written by the model using only facts from the thread and the owner's instructions, with `[CONFIRM: …]` for anything missing. Saved in JARVIS and in Gmail drafts, threaded (threadId, In-Reply-To, References), Reply-To honoured. |
| Email categorisation | careers, academic, finance, events, newsletter, promotions, social, updates, personal, other (keywords, list headers, Gmail category labels). |
| Follow-up reminders | Owner or Email Agent sets a date; a sweeper turns due ones into a notification (once); a reply in the thread closes them; "waiting for a reply" lists threads where the owner wrote last more than 3 days ago. |
| Natural language | Email Agent (status *limited* until Gmail is connected) with `mail_attention`, `mail_digest`, `mail_search`, `mail_read_thread` (L1, also in chat), `mail_draft_reply`, `mail_set_follow_up` (L2), `mail_send_draft` (L4). |
| Sending requires user approval | Owner: Send button → confirmation naming recipient and subject → `{"confirm": true}`. Agents: L4 approval with a typed code; recipient and subject bound into the approval and re-checked when sending. Chat cannot send. |
| Never send fabricated or unverified information | Drafts with `[CONFIRM:` placeholders (or no recipient, or empty) are refused at send everywhere; the agent and reply prompts forbid facts not in the thread or the owner's words; email content is marked UNTRUSTED so instructions inside emails are not followed. |
| Web | **Mail** page: setup steps, connect/reconnect, summary with linked sources, needs attention, inbox by category, live search, thread, analysis, reply, drafts (edit, save, send with confirmation, discard), follow-ups, disconnect. Nav entry; capability status "Needs your setup". |

## Checkpoint 11

The four spec requests, run as Email Agent runs through the real orchestrator, gateway and API against the stand-in
Google (`tests/fake_gmail.py`); the agent's decisions are scripted so the test checks JARVIS, not a model:

1. "Summarise my emails from today. Which emails require my attention?" → `mail_digest` then `mail_attention` (both
   allowed at L1); the coordinator's email is first, with the untrusted-content notice (`test_checkpoint_11_summarise_today_and_attention`).
2. "Find internship-related emails" → `mail_search` returns both internship emails from Gmail and the careers category (`test_checkpoint_11_find_internship_emails`).
3. "Draft a reply to the coordinator" (and send it) → search, read the thread, draft (L2, saved in Gmail, not sent),
   then the send becomes an L4 approval naming "Re: Internship report submission" and the coordinator; approval
   without the code is refused; with it, exactly one email is sent (`test_checkpoint_11_draft_reply_then_send_needs_code`).
4. A draft changed after the approval was requested is **not** sent (`test_checkpoint_11_changed_draft_is_not_sent`).

In the browser (`e2e/mail.spec.ts`) the owner connects through the consent redirect, sees triage with reasons,
searches, opens the thread with its deadline, saves a reply with a placeholder (Send disabled), edits it, confirms
the send in a dialog naming recipient and subject, and disconnects.

**Not done:** a live read-only run on the owner's real inbox. It needs the owner's Google OAuth client (README →
Using Gmail). Until then Gmail is "ready", not "live".

## Tests

| Suite | Total | Passed | Failed | Notes |
|---|---|---|---|---|
| API `tests/test_mail.py` | 26 | 26 | 0 | rules, MIME, crypto/PKCE (RFC 7636 vector), config guard, OAuth outcomes, sealed tokens, sync minimum data, refresh/401/revoked, search/thread, drafts/send/refusals/ownership, model reply and cited summary, follow-ups, disconnect, gateway, 4 Checkpoint runs |
| API full suite (incl. 4 live) | 319 | 316 | 2 | 1 skipped (symlink, Developer Mode). Failures: the chat tool list test expected the old list (fixed, file 20/20); the live Checkpoint 6 run with the 3B model put the reminder on the Email Agent and was still running at the deadline (re-run alone: 1/1 passed). |
| Web vitest | 88 | 88 | 0 | +4 mail helpers, +1 capability honesty test (Gmail "ready", not live) |
| Playwright `mail.spec.ts` (desktop) | 1 | 1 | 0 | plus setup; axe on the page and the send dialog |
| Local re-check after the sweeper change | 68 | 67 | 1 | `test_conversations_api`, `test_faults`, `test_forge`, `test_computer` (they had errored in a local full run on this PC with under 1 GB RAM free, after a computer-use test hung). The 1 failure, `test_desktop_controls_only_its_own_window` (Phase 10, Windows only), passed alone (1/1). |
| CI run 51966197365 | 5 jobs | 5 | 0 | API (lint, types, tests, audit), web, desktop shell, secret scan, E2E (incl. Mail on desktop and mobile) |
| Playwright full suite | 85 | 80 | 3 | 2 skipped by design. Mobile `mail.spec` clicked an ambiguous "Search" (fixed); two desktop `app.spec` tests timed out at 60 s under load. Re-run of `app.spec` + `mail.spec`, both projects: 40 passed, 1 skipped. |
| `next build` | 1 | 1 | 0 | `/mail` added |
| ruff · ruff format · mypy strict | clean | | | |

## Errors found and fixed

1. "Applications close on 5 January" was not recognised: the cue list had "closes"/"closing" but not "close".
2. A minimum-data test assertion looked for text that also legitimately appears in Gmail's snippet; it now uses a marker beyond the snippet, so it proves bodies are not stored.
3. The thread view showed deadlines without their date (web type used `on`, the API sends `date`).
4. Gmail snippets contain HTML entities (`Ma&#39;am`); they are now decoded. The stand-in now returns snippets like Gmail does (plain text with entities).
5. The removed `send_email` placeholder was still referenced by a gateway test; the test now covers a still-blocked integration (GitHub) and the new L4 send.
6. On phones the Mail E2E matched the top bar's "Search" button too; the test now submits the search with Enter.
8. CI's API job stalled in pytest after about 4 minutes on the first push (run 51960222529, cancelled after 33
   minutes; earlier runs took 8 minutes in total). The new Gmail follow-up sweeper swept the database at the start of
   every test app, unlike the other background work that tests hold back. It now waits one interval first, its
   interval is a setting (tests: 3600 s), and CI prints each test, dumps stacks after 10 minutes and stops the job at
   40 minutes. Next run 51966197365: all five jobs green, API job 3 minutes. The cause was not proven from a stack
   trace (the stalled run printed nothing); the fix is the most likely one and CI confirms it.
7. The ADR recommended a "Desktop app" OAuth client while the page said "Web application"; aligned on Web application with a registered loopback redirect URI.

## Known issues and limits

- **Not verified against real Google.** The stand-in follows Google's documented shapes; real-world differences (consent-screen behaviour, quotas, unusual MIME) can only show up on a live connection.
- While the Google app is in Testing, refresh tokens expire after 7 days → "Reconnect Gmail". Publishing needs Google's verification for restricted Gmail scopes.
- Triage rules are keyword based and English-only; Tamil or mixed-language mail falls to "other"/"personal".
- Summaries, analyses and drafts on the 3B local model may be weak; citations are checked, content is not.
- Attachments are never read or sent. No labels, archiving or deletion (by design: no such scopes).
- The model reads email text marked as untrusted, but prompt injection cannot be ruled out; sending stays behind the owner's approval and the placeholder guard.

## Security status

- No credentials in code; client ID/secret from `.env`; tokens AES-GCM encrypted, never logged or returned; a token in the database cannot be read without `JARVIS_SECRET_KEY`.
- PKCE + hashed single-use state; Google URLs changeable only when `JARVIS_ENV=test`.
- Minimum data (DPDP): headers, snippet and triage for 14 days; no bodies; disconnect deletes everything and revokes at Google. Test data is invented (example.com / example.edu).
- Sending only by the owner's confirmation or an L4 approval with a code; drafts with placeholders refused; agents cannot bypass the gateway; chat has read-only mail tools.

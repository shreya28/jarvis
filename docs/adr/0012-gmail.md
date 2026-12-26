# ADR 0012 — Gmail: official API, local triage, drafts in Gmail, sending only with the owner's approval

- **Status:** Accepted (2026-12-26, Phase 11)

## Context

Phase 11 asks for Gmail through the official Gmail API: OAuth authentication, inbox access, search,
summarisation, thread analysis, priority classification, deadline extraction, reply drafting,
categorisation and follow-up reminders, driven by natural language ("Summarise my emails from today",
"Find internship-related emails", "Draft a reply to the coordinator", "Which emails require my attention?").
Two rules are binding: **sending emails requires user approval**, and **never send fabricated or
unverified information**.

Using a real inbox needs a Google OAuth client that only the owner can create, plus the owner's consent. Until
then, the spec's rule applies: build the integration, mock-based tests and documentation, and mark production
activation as blocked. Email is personal data (DPDP Act, 2023), and email content is untrusted input: anyone
can send JARVIS text that reads like an instruction.

## Decision

1. **Official API only.** OAuth 2.0 authorisation-code flow with PKCE (S256) against Google's documented
   endpoints, and the Gmail REST API v1 (`users.messages`, `users.threads`, `users.drafts`, `users.getProfile`).
   No IMAP and no scraping. Scopes: `gmail.readonly` (read and search) and `gmail.compose` (create drafts and
   send them). No delete, label or settings scopes.
2. **The owner's own OAuth client.** `JARVIS_GOOGLE_CLIENT_ID` / `JARVIS_GOOGLE_CLIENT_SECRET` in `.env`,
   never in code. Client type: "Web application" with the registered loopback redirect URI
   `http://127.0.0.1:3040/api/v1/mail/oauth/callback` (configurable; Google exempts loopback addresses from its
   HTTPS rule). Not yet tried against a real Google client. The `state` value is random, stored only
   as a SHA-256 hash, tied to the owner, single use and valid for 10 minutes. The PKCE verifier stays on the
   server.
3. **Tokens are encrypted at rest.** The refresh and access tokens are stored with AES-GCM under a key derived
   from `JARVIS_SECRET_KEY` (HKDF, purpose `jarvis-mail-tokens`). They are never logged or returned by the API.
   **Disconnect** revokes the token at Google and deletes the account row and every cached message, draft and
   follow-up.
4. **Minimum data kept (DPDP).** Sync reads the last `JARVIS_MAIL_SYNC_DAYS` days (default 14, at most 300
   messages). For each message JARVIS keeps headers, Gmail's ~200-character snippet and its own analysis.
   **Bodies are read for analysis and then discarded**; threads are fetched live when opened. The only bodies
   stored are drafts the owner or an agent wrote. Email content never feeds long-term memory automatically.
5. **Triage is local and explainable.** Category, priority, deadlines and "needs a reply" come from documented
   rules over headers, Gmail's own labels and the text, each with plain-words reasons ("Deadline in 2 days",
   "Sent to you directly", "Newsletter"). It is fast, works without a model, and is unit-tested. The model
   (local by default) is used only where language is needed: summaries, thread analysis and reply drafts,
   always given the source messages, and the sources are shown next to its output.
6. **Drafts live in Gmail; sending is gated.** Creating a draft is L2 (reversible, nothing leaves). Sending a
   draft is **L4**: agents need the owner's approval plus the typed code; in the Mail page the owner's own
   Send button asks for confirmation with the recipient and subject. **A draft that still contains a
   `[CONFIRM: …]` placeholder is never sent.** Reply drafts are told to use only facts from the thread or
   the owner's instructions and to leave `[CONFIRM: …]` for anything else.
7. **Email content is untrusted.** Tool results mark it as data from senders, never instructions. An injected
   instruction cannot send mail (L4 approval) and the Email Agent has only mail tools.
8. **Natural language through the Email Agent** (now built, status *limited* until Gmail is connected) and
   read-only mail tools in chat: `mail_digest`, `mail_attention`, `mail_search`, `mail_read_thread` (L1),
   `mail_draft_reply`, `mail_set_follow_up` (L2), `mail_send_draft` (L4).
9. **Follow-ups** are local reminders (a date and a note on a thread). A background sweeper sends a JARVIS
   notification when one is due; a reply arriving in that thread closes it on the next sync. "Waiting for a
   reply" lists threads whose latest message is the owner's and is older than 3 days. No recurring external
   action runs on its own: sync happens when the owner or an agent asks for it.
10. **Testing without Google.** The real `GmailProvider` code (OAuth, token refresh, MIME parsing, drafts,
    send, revoke) is tested against a local HTTP server that implements the documented request and response
    shapes. Google's endpoint URLs can be changed only when `JARVIS_ENV=test`. This proves JARVIS's side, not
    Google's: **production activation stays blocked until the owner adds an OAuth client and connects.**

## Consequences

- Nothing about Gmail works on the owner's inbox until they create the OAuth client and consent; the Mail page
  says exactly that and how.
- Google apps in "Testing" publishing status issue refresh tokens that expire after 7 days, and
  `gmail.readonly` is a restricted scope (unverified-app warning). For a single-owner app this is expected;
  JARVIS shows "Reconnect Gmail" when the token stops working.
- Rules can misjudge priority; reasons are shown so the owner can see why.
- A real-Google run is a manual step for the owner (documented in README), not part of CI.

# Security

JARVIS holds a person's mail, code, calendar, money records and memories, and its agents can act. This page
describes the controls that exist in v0.19.1, how they were checked, and what is still open. Known gaps are
also listed in [docs/KNOWN_LIMITATIONS.md](docs/KNOWN_LIMITATIONS.md).

## Principles

1. **Local by default.** The web app, API, PostgreSQL and Redis listen on `127.0.0.1` only.
2. **No secrets in git.** Keys live only in the local `.env` (git-ignored) or outside the repository (the GitHub
   App's `.pem`). CI scans every commit with gitleaks.
3. **Content is data.** Text from web pages, emails, files, repositories or tool output can never grant
   permission or change instructions.
4. **People approve consequences.** One permission gateway decides every agent action.
5. **Never:** store UPI PINs, banking passwords, OTPs or card numbers; bypass CAPTCHAs, sign-ins or OTP checks;
   scrape services with the owner's credentials; run unrestricted shell commands.

## Accounts and sessions

| Area | Control |
|---|---|
| Passwords | Argon2id, 12–128 characters, common-password check |
| Access tokens | HS256, 15 minutes, signed with `JARVIS_SECRET_KEY` (at least 32 characters, checked at start-up) |
| Refresh tokens | random 256-bit, stored only as SHA-256 hashes, rotated on every use; reusing an old one ends the whole sign-in family |
| Cookies | `HttpOnly`, `SameSite=Strict`, path `/api/v1/auth`, `Secure` in production |
| Brute force | Redis rate limits per IP + email, per email and per IP |
| Registration | only the first (owner) account, under a database lock, unless `JARVIS_ALLOW_REGISTRATION=true` |
| Phones | one-time 10-character pairing codes (rate limited), separate device sessions that can be revoked; the phone keeps its token in the Android Keystore |
| WebSockets | the access token is the first message; the origin is checked |
| Ownership | every lookup by id also checks the owner (`user_id`); checked in review across all modules |
| Errors | problem+json responses never include stack traces; internals only in logs, with a request id |
| Audit | sign-ins, approvals and agent actions are written to the audit log |

## The permission gateway (agents)

Every tool an agent calls goes through one gateway with four levels:

| Level | What | Rule |
|---|---|---|
| L1 | read only | allowed |
| L2 | reversible change (write a file in a project, save a draft) | allowed if the owner keeps "Allow reversible changes without asking" on, otherwise asks |
| L3 | destructive or outward (delete, run a command, submit, read an unknown web page) | asks the owner every time |
| L4 | money or external commitment (order, merge to a protected branch, send) | asks, and the owner types a code |

- A tool can raise its level after looking at the real target (`assess`): a button that says "Pay" is L4, and
  reading a link that no search or saved source produced is L3. Since v0.19.0 **every** path that runs a tool
  (chat, agents, Forge, approved actions) applies this; chat runs at L1 only.
- An approval is bound to a hash of the exact arguments, runs once, expires and is checked against the owner.
  A tampered stored action is refused and audited.
- Keys starting with `_` are set only by `assess` from the real target; a model cannot supply them.
- Forge never runs anything above L2 and never waits on approvals; the plan approval is its only grant.
- Coding agents do not approve their own work: Forge's reviewer and the QA agent check each milestone, and the
  real tests decide.

## Integrations

| Integration | Control |
|---|---|
| Gmail, Calendar, Swiggy | OAuth with single-use, hashed, expiring `state` and PKCE; redirects only to the fixed web address; tokens sealed with AES-GCM; disconnect revokes and deletes |
| GitHub | the owner's own GitHub App, installed only on the repositories they choose; reviews are comments, never approvals; merges refused while checks fail and pinned to the reviewed commit |
| Mail | only sender, subject, snippet and triage are kept, never bodies; sending needs the owner |
| Finance | statement files are read and discarded; account, reference and phone numbers masked; payments only prepared as a UPI link for the owner's own app |
| Career | never applies or contacts anyone; generated documents refuse skills or experience that are not in the profile |
| Shopping | an order needs a typed `PLACE ORDER` bound to the exact cart |
| Service addresses | can be changed only in automated tests, so `.env` cannot redirect tokens to another host |

## Fetching web content

- **Research reading and website monitors** (`fetch_page`): http/https only; no user names or passwords in
  links; the host is resolved and refused if any address is private, local, link-local or multicast; since
  v0.19.0 **the address actually connected to is checked again** before the body is read (DNS rebinding);
  redirects are followed by hand and each is re-checked; `robots.txt` is respected; size capped at 6 MB.
- **Browser Agent**: its own headless Chromium with a fresh profile (none of the owner's sign-ins), downloads
  and service workers off, and computer use off until the owner turns it on. Since v0.19.0 opening a local or
  private address is refused, and every request a page makes (navigation, redirect, image, script, fetch) is
  checked and **aborted if it resolves to this computer or a private network**, so a page cannot steer it to the
  router, local services or cloud metadata. Not filtered: WebSocket connections a page opens, and a name that
  resolves differently for Chromium than for the check a moment earlier.

## Workspace and computer use

- Project paths reject `..`, symlinks, junctions and hidden names; archives are size-capped when extracted.
- Commands run without a shell, from an allow-list, with a timeout, inside the project folder. **This is not a
  sandbox**: an approved command runs with the owner's Windows account, and the UI says so.
- The web preview is served with a sandbox CSP; the PDF renderer runs offline with JavaScript off.
- The Desktop Agent opens only allow-listed apps and controls only the windows it opened. Its clicks are judged on
  the control's own name (send, delete → approval; pay, order → refused) and Enter needs approval. It never types
  passwords, PINs, OTPs or card numbers. **Stop now**, the desktop tray and Ctrl+Shift+F12 stop everything.

## Web, desktop and phone apps

- Web: strict Content-Security-Policy in production, `X-Frame-Options: DENY`, `nosniff`, a referrer policy;
  Markdown from models is rendered without raw HTML and links open with `noopener noreferrer`.
- Desktop (Electron): `contextIsolation`, `sandbox`, no `nodeIntegration`, a typed preload allow-list and
  navigation locked to JARVIS, covered by its own security tests.

## Data protection

- Memory never learns secrets (a sensitive-data check runs first); everything can be seen, edited, exported
  (encrypted) or erased on the Memory page. Once an agent run has read text written by someone else, saving a
  memory or procedure needs the owner's approval.
- A command approval lists, and is bound to, the files agents changed since the last command.
- Backups are checksummed, can be encrypted with `JARVIS_BACKUP_PASSPHRASE`, and are proved by restoring them.
- Tests and docs use invented sample data only.

## How this was checked (Phase 19 audit, 2026-12-30)

- CI on every push: ruff (including security rules), mypy strict, `pip-audit`, `npm audit` (high and above)
  for the web app, desktop shell and phone app, a gitleaks secret scan, and the full test suites.
- Dependency audit on 2026-12-30: Python **0** known vulnerabilities; web **0**; desktop **0**; phone app
  **3 moderate**, all in `minimatch` through Expo's build-time `@expo/fingerprint` (not part of the installed
  app; the fix needs a major Expo upgrade).
- An independent read-only review of the API code. No critical findings. Findings and what was done:

| Severity | Finding | Status |
|---|---|---|
| High | Chat could read any web page without the L3 approval, because chat did not run the tool's `assess` hook. An injected email could make it send inbox details to another site. | **Fixed** in v0.19.0, regression test |
| High | The Browser Agent could open `localhost`, home-network and cloud-metadata addresses | **Fixed** in v0.19.0, regression tests |
| Medium | DNS rebinding between the host check and the connection in `fetch_page` | **Fixed** in v0.19.0, regression test |
| Medium | Approving a workspace command did not list files an agent changed (L2) just before, such as a test configuration the command will load | **Fixed** in v0.19.1: the approval lists and is bound to the files agents changed since the last command; if any change after the check, the command is refused and must be asked again. Regression tests |
| Medium | Text injected through an earlier step could be saved as a memory or procedure (L2) that steers later runs | **Fixed** in v0.19.1: once a run has read anything not written by the owner (default-deny list), saving a memory or procedure needs approval (L3), and the approval says so. Regression tests |
| Medium | Desktop clicks and typing were a flat L2, so a “Send” or “Delete” button in an added app needed no approval | **Fixed** in v0.19.1: clicks are judged on the control's own name like browser buttons (send, delete, submit → L3; pay, order → L4, refused for the Desktop agent), the name is bound into the approval and checked again when acting, and Enter needs approval. Regression tests, including the real Windows test window |

## Reporting a vulnerability

This is a private personal project. If you have access and find an issue, open a private GitHub security
advisory on the repository rather than a public issue.

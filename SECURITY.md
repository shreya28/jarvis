# Security Policy

JARVIS is a personal AI system that will eventually hold email, code, calendar, financial and memory data. Security is a design constraint, not a later phase.

## Principles

1. **Local by default.** Every service binds to `127.0.0.1`. Nothing is exposed to the network without a deliberate configuration change.
2. **No secrets in git.** Credentials live in `.env` (git-ignored) or, from Phase 3, in the encrypted credential store. `.env.example` holds names only.
3. **Least privilege.** Agents and tools get only the permissions they need; the permission gateway (Phase 6) enforces levels L1–L4.
4. **Content is data.** Text from web pages, emails, files or tool output can never grant permission or change instructions.
5. **Humans approve consequences.** Destructive actions (L3) and financial transactions or external submissions (L4) require explicit, action-specific approval.
6. **Never:** store UPI PINs, banking passwords or OTPs; bypass CAPTCHAs, authentication or OTP checks; scrape services with the owner's credentials; run unrestricted shell commands.

## Implemented controls (Phase 1)

| Area | Control |
|---|---|
| Passwords | Argon2id (argon2-cffi defaults), 12–128 chars, common-password check |
| Tokens | 15-min HS256 access JWT; random 256-bit refresh token, SHA-256 hashed at rest, rotation with reuse detection (whole family revoked) |
| Cookies | `httpOnly`, `SameSite=Strict`, path-scoped to `/api/v1/auth`, `Secure` in production |
| Brute force | Redis-backed login rate limiting per IP+email and per IP |
| Registration | Only the first (owner) account can self-register unless explicitly enabled |
| Errors | Problem+json responses never include stack traces; internals only in logs |
| Config | Production start-up guard rejects weak secret key, wildcard CORS, enabled docs |
| Audit | Auth events written to `audit_events` with request id |
| Transport | API and DBs on loopback only; Postgres and Redis password-protected |
| Headers | `X-Content-Type-Options`, `X-Frame-Options: DENY`, `Referrer-Policy`, strict CSP on the web app |

## Planned controls

- Encrypted credential vault (AES-GCM, key from OS keyring / DPAPI) — Phase 3.
- Memory encryption at rest + signed, checksummed backups — Phase 5.
- Permission gateway, approval hashing, audit of every tool call — Phase 6.
- Electron: `contextIsolation`, `sandbox`, no `nodeIntegration`, typed preload allow-list — Phase 10.
- CI: dependency audit (`pip-audit`, `npm audit`), secret scanning (gitleaks), static analysis (ruff security rules / bandit) — CI runs `ruff` security rules and `pip-audit` from Phase 1.

## Reporting a vulnerability

This is a private personal project. If you have access and find an issue, open a private GitHub security advisory on the repository rather than a public issue.

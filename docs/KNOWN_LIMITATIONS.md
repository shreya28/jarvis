# Known limitations (v0.19.1)

What JARVIS does not do, does not yet do, or has not been tried against for real. "Tested against a stand-in"
means the integration is complete and tested against a local imitation of the service that follows its
published documentation; it has **not** yet run against the real service, and the first real connection may
show differences.

## Not production-ready for other people

JARVIS is built and tested for **one owner on their own Windows PC**. It is not hardened for a shared server,
several users or the open internet (no TLS of its own, a small database pool, in-process background jobs).
Exposing it beyond `127.0.0.1` is unsupported.

## Waiting on the owner (activation)

| Feature | State | What activates it |
|---|---|---|
| Gmail | complete, tested against a stand-in | your Google OAuth client and consent (user guide → Using Gmail) |
| Google Calendar | complete, tested against a stand-in | the same client, the Calendar API enabled and consent |
| GitHub | complete, tested against a stand-in | your GitHub App installed on the repositories you choose |
| Swiggy Instamart and Food | complete, tested against a stand-in | signing in with Swiggy; Swiggy's documents disagree on whether third-party apps may connect yet, so sign-in may be refused |
| Email and GitHub monitors | complete, tested against stand-ins | Gmail and GitHub connected |
| Cloud AI models (Gemini, OpenRouter, xAI) | built, not tried with real keys | your own API key in `.env` |
| Brave web search | tested against a stand-in | your Brave key |
| Wikipedia company and topic lookups | live service checked | `JARVIS_CONTACT` set |
| Finance import | tested on synthetic statements only | importing a real statement you download |
| Voice | verified with synthesised speech and a simulated microphone | trying it with your microphone |
| Android app | built, unit-tested, smoke-tested on an emulator | installing on your phone |
| Nightly backups | the script works and proves restores | a Task Scheduler job you create (JARVIS does not change your system) |

## Blocked (no authorised access)

| Feature | Why |
|---|---|
| LinkedIn profile sync and job search | LinkedIn's API is partner-only; use your LinkedIn data export |
| Bank / Google Pay connection | no consumer API; Account Aggregator is for regulated entities only. Statement import instead; payments are only prepared |
| Blinkit | no official API; JARVIS does not scrape |
| iOS app | needs macOS and Xcode; nothing claims an iOS build |
| Remote push to the phone | needs your Firebase / Apple developer accounts |

## Security limits

See [SECURITY.md](../SECURITY.md) for the full audit.

- The workspace command runner is allow-listed but **not a sandbox**: an approved command runs with your Windows
  account. The approval lists the files agents changed since the last command, but it cannot tell you whether
  that code is safe; read them before approving code you do not trust.
- Prompt injection (instructions hidden in email, web pages or repositories) cannot be ruled out with language
  models. Anything consequential still needs your approval. After a task has read outside text, saving a memory
  or procedure also needs it; other reversible saves (drafts, notes, files) stay automatic by default.
- Desktop clicks are judged by the control's name (“Send”, “Delete”, “Pay”). A control with no name, or an icon
  button named only by a picture, is judged L2, so keep mail, chat and payment apps out of `JARVIS_COMPUTER_APPS`.
- The Browser Agent's network guard does not filter WebSocket connections opened by a page, or a name that
  resolves differently for Chromium than for the check a moment earlier.
- Stored service tokens are sealed with a key derived from `JARVIS_SECRET_KEY`; memories, finance records and
  other data are protected by the database password and your Windows account, not separately encrypted.
- The phone app needs HTTPS in front of the API to be used over Wi-Fi (your reverse proxy or private network);
  not set up here.

## Quality limits

- With the default small local model (3 billion parameters), planning, reviews, summaries, drafts and code are
  noticeably weaker than with a large model; the checks catch wrong citations, invented quotes, invented
  qualifications and failing tests, but not a weak paraphrase. A larger model or a cloud key improves this.
- Mail triage and finance categories are rule-based and English-only; Tamil or mixed-language text falls to
  "other".
- Statement PDFs with unusual layouts lose rows (listed in the preview); scanned PDFs need OCR, which is not built.
- Website monitors and research reading see the page's HTML text only, not content built by JavaScript.
- Workspace collaboration is merge-on-save, not live co-editing; files over 1 MiB and binary files are not versioned.
- Desktop control: Windows only; Store apps that reuse a running window are refused.
- Forge verifies Python projects end to end; other stacks are generated but not verified here.

## Operational limits

- Background work (reminders, monitors, mail sync, agent recovery) runs inside the API process: nothing runs while
  the API is stopped, and missed runs are not made up.
- An agent run interrupted by a crash resumes within about 40 seconds of the API starting again; an interrupted
  *approved* action is marked for you to check rather than run twice.
- The database pool holds 10 connections. JARVIS is built for one person: about two pages' worth of parallel
  requests are served together; beyond that requests queue, and under a full pool the readiness check
  (`/health/ready`) reports "degraded".
- On a PC with little free memory (this one often has about 1 GB free), requests, model replies and the full
  test suites are slow. CI is the reference for timings.
- Firefox and Safari are not tested (the browser suite uses Chromium, desktop and mobile sizes).
- The desktop app has no installer or code signing; the Android APK is signed with the debug key.
- No licence has been chosen: [CONFIRM: licence].

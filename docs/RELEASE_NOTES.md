# JARVIS v0.19.0 release notes

**Date:** 2026-12-30 · **Phase:** 19 of 19 (final audit and release)

## What this release is

This release finishes the 19-phase roadmap. It is a personal AI operating system built for **one owner on their
own Windows PC**. Every phase is built and passes its tests, and the final audit found no critical defects.

It is **not** declared production-ready for anyone else. Four integrations are complete but have run only
against local stand-ins (Gmail, Calendar, GitHub, Swiggy). A few features are blocked by the providers (LinkedIn,
bank connections, Blinkit) or by hardware (iOS). Three medium security findings remain open and are documented.
See [known limitations](KNOWN_LIMITATIONS.md).

## What you get

- **Conversation and voice**: streaming chat with local or cloud models and automatic fallback; push-to-talk,
  spoken replies and an optional wake word, all on your PC.
- **Memory**: learns lasting facts (never secrets), searches by meaning and keyword, shows what each reply used,
  and can be edited, exported encrypted or erased.
- **Agents**: 15 specialised agents behind one permission gateway. Reversible changes can run without asking;
  destructive ones need your approval; money and external actions also need a typed code. Runs survive crashes.
- **Workspace and Forge**: project folders with versions, safe merges, an allow-listed command runner and a
  sandboxed preview; Forge plans, builds, tests and reviews software milestone by milestone after you approve
  the plan.
- **Computer use** (off until you turn it on): a Browser Agent in its own Chromium and a Desktop Agent for
  allow-listed apps, with a screenshot of every action and an emergency stop.
- **Your services, with your consent**: Gmail, Google Calendar, GitHub (your own App), Swiggy Instamart and Food,
  bank statement import with prepared UPI payments, career discovery from public job boards with your LinkedIn
  export, research on OpenAlex, Crossref, arXiv and the web, and documents in Word, PDF, Excel, PowerPoint,
  HTML and Markdown.
- **Productivity and proactive monitors**: tasks, reminders, schedules, briefings, and background monitors that
  start switched off, read only the sources you allow, and only notify you, respecting quiet hours.
- **Apps**: web (desktop and phone sizes, WCAG AA), an Electron desktop shell with a tray, and an Android app
  that pairs with a one-time code.

## New in v0.19.0

Security fixes from the final audit:

- **Chat could read any web page without approval.** Chat ran every read-only tool without checking its real
  target, so a link that no search or saved source produced (which needs approval) could be read directly. An
  email with hidden instructions could have used this to send inbox details to another site. Every path that
  runs a tool now applies the target check.
- **The Browser Agent could reach your own network.** It now refuses `localhost`, home-network and cloud-metadata
  addresses, and blocks any request a page makes to them.
- **DNS rebinding in page reading** is closed by checking the address actually connected to.

Also new: performance tests, and the full documentation set (installation, configuration, API reference, user
guide, security, testing report, known limitations, these notes).

## Upgrading from v0.18.0

No database changes. Pull, reinstall the API (`pip install -e ".[dev]"`) and the web app (`npm ci`), then restart.
The new setting `JARVIS_COMPUTER_BROWSER_ALLOW_LOCAL` is for automated tests only; do not set it.

## Before you rely on it

1. Take a backup and schedule it (user guide → Backups).
2. Connect the services you want, one at a time. Each first real connection is that integration's first live
   run, so check its results.
3. Keep computer use off unless you are using it, and keep `JARVIS_COMPUTER_APPS` to the default apps.
4. When working on code you do not trust in the workspace, turn off "Allow reversible changes without asking".

## Verification

GitHub Actions run 52701448082: 475 API tests, 128 web unit tests, 99 browser tests, 31 phone-app tests and 5
desktop-shell tests passed, with 0 failures. The Android APK built. Locally, 11 live checks passed, including
a backup restore. Full detail is in the [testing report](TESTING_REPORT.md).

## Documentation

[Installation](INSTALLATION.md) · [Configuration](CONFIGURATION.md) · [User guide](USER_GUIDE.md) ·
[API](API.md) · [Architecture](ARCHITECTURE.md) · [Security](../SECURITY.md) ·
[Testing report](TESTING_REPORT.md) · [Known limitations](KNOWN_LIMITATIONS.md) · [Changelog](../CHANGELOG.md)

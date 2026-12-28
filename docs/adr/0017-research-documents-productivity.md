# ADR 0017 — Research from open scholarly APIs, documents in five formats, and productivity with Google Calendar

_Status: accepted · 2026-12-28 · Phase 16_

## Context

The spec asks for a research system (web research, academic paper discovery, source comparison, summarisation,
citation management, literature reviews, research gap identification, document and report generation, PDF
analysis) supporting PDF, DOCX, XLSX, PPTX and Markdown, with source attribution and a clear line between verified
findings and AI-generated interpretations. It also asks for Google Calendar, tasks, reminders, daily briefings,
weekly summaries, deadline tracking, email-derived tasks, project scheduling, notifications and configurable
background automations, with no recurring external action unless the owner configures it.

## Investigation (2026-12-27 and 2026-12-28)

| Source | Finding | Checked how |
|---|---|---|
| OpenAlex | Free scholarly works API (`api.openalex.org/works?search=`), no account. Without a key, requests share a small daily budget; a free key gives your own budget. Its responses include text addressed to AI agents asking them to register with the user's email: treated as data, not acted on; the owner gets a key themselves. | Docs and live requests; live check `tests/test_research_live.py` passed |
| Crossref | Free works API (`api.crossref.org/works`), no key; DOI lookups. Asks clients to identify themselves ("polite pool"). | Docs and live requests; live search and DOI checks passed |
| arXiv | Free Atom API (`export.arxiv.org/api/query`), no key, asks for one request every 3 seconds. Papers are preprints, not peer reviewed. | Docs; on 2026-12-28 the live check could not run: arXiv answered 429 to this machine after earlier runs, then timed out. Unverified live; tested against the stand-in |
| Brave Search | General web search API; needs the owner's own API key (free tier with sign-up). | Docs; tested against the stand-in only (no key) |
| Wikipedia search | MediaWiki search API, no key; **refuses automated clients without contact details in the User-Agent (403, including robots.txt).** | Live: 403 without `JARVIS_CONTACT` |
| Google Calendar API v3 | OAuth 2.0 with the owner's own Google client. `calendar.events` gives events on the owner's calendars without settings or sharing. `sendUpdates=none` adds or changes events without emailing guests. | Google docs; tested against `tests/fake_gmail.py`, which now also stands in for Calendar |
| Python libraries | python-docx (DOCX) and openpyxl (XLSX) are maintained and audit clean. python-pptx needs Pillow, which had an unfixed advisory when checked. PDF output can reuse the Chromium that computer use already installs. | `pip-audit` |

## Decision

### Research

1. **Paper search** queries OpenAlex and arXiv (Crossref for DOI lookups and on request). **Web search** uses Brave
   when the owner sets `JARVIS_BRAVE_API_KEY`, otherwise Wikipedia's search, which needs `JARVIS_CONTACT`. Every
   result keeps its provider, the API URL and when it was read; nothing is invented when a field is missing.
2. **Reading pages and PDFs carefully**: only http(s); private, loopback and link-local addresses refused at every
   redirect (at most 4, each checked); robots.txt respected (a 401/403 robots.txt counts as "do not fetch"); size
   caps (6 MB pages, 8 MB API replies); no scripts run. Loopback is allowed only with `JARVIS_ENV=test`.
3. **Verified vs interpretation.** Verified: what a service returned, text read from a page or file, and findings,
   which are saved only when their quote appears word for word in the source's stored text. Interpretation:
   anything a model writes. It is labelled "AI interpretation" with the model and date. Its citation numbers are
   checked against the project's sources (citations to missing sources are removed and listed), and each quote is
   looked up in its cited source (quotes not found are marked in the text). Without a model, reports are written
   by rules from verified material only and labelled as such.
4. **Comparisons, gaps and bibliographies come from stored fields**, not a model. Gaps are sentences the sources
   themselves state ("remains unclear", "future work", …) plus counted observations (no recent sources, only
   preprints, …). APA, IEEE and BibTeX lists use only stored fields and leave out what is missing.
5. **Documents**: one Markdown subset in; DOCX (python-docx), XLSX (openpyxl, with text that looks like a formula
   stored as text), PPTX (Office Open XML written directly, no new dependency), PDF (printed by the existing
   Chromium with JavaScript off, offline and every request blocked), HTML (escaped) and Markdown out. Reading the
   same formats: size checks, zip-bomb checks on Office files, no macros, formulas read as saved values.
6. **Agents**: Research and Document agents are live with 14 tools. L1: search, read pages that came from a search
   or a saved source, read projects, comparisons, gaps, bibliographies and documents. Reading any other link needs
   approval (L3), so a page cannot steer an agent to fetch addresses of its choosing. L2: create projects, add
   sources, read full text, save verified findings, save documents (citations checked). Nothing sends anything
   anywhere. `web_search` (a placeholder) is removed.

### Productivity

7. **Google Calendar** uses the owner's own Google OAuth client (the Gmail one), a **separate consent** with only
   `calendar.events`, its own callback (`/api/v1/productivity/calendar/oauth/callback`), sealed tokens and refresh,
   "reconnect" after revocation, and disconnect revokes at Google. Production activation needs the owner's consent.
8. **Guests are never emailed by default** (`sendUpdates=none`); the owner chooses to notify them. For agents:
   creating an event without guests is L2; an event with guests, changing an event or deleting one is L3.
9. **Tasks** (priority, due date, estimate, project, source), **reminders** (once, daily, weekdays, weekly; in the
   owner's time zone), **deadlines** (tasks, reminders, mail deadlines and career deadlines), **email-derived
   tasks** (suggested from synced Gmail messages with a deadline or that need a reply, last 21 days; added only
   when the owner presses Add or an agent uses the L2 tool), and **scheduling** (open tasks placed in free working
   time around calendar events, earliest due date then priority; a proposal changes nothing until applied, and
   applying can also add events to the calendar, without guests).
10. **Briefings and weekly summaries are counted**, not written by a model.
11. **Background automations** (daily briefing, weekly summary, deadline alerts) are **off until the owner turns
    each on**. A sweeper checks every 30 seconds (`JARVIS_PRODUCTIVITY_SWEEP_SECONDS`) and only creates JARVIS
    notifications; the scheduled briefing only reads the calendar. Nothing recurring writes to an outside service.
    Due reminders are delivered as notifications by the same sweeper.
12. **Productivity Agent** is live with 16 tools (L1 reads; L2 tasks, tasks from email, schedule, events without
    guests; L3 guests, event changes and deletions, deleting a task).

## Consequences

- Paper search works with no account; OpenAlex's shared budget may run out on a busy network until the owner adds
  a free key. arXiv may rate-limit; JARVIS says so instead of retrying fast.
- General web search beyond Wikipedia needs the owner's Brave key; Wikipedia needs `JARVIS_CONTACT`.
- Calendar works only after the owner adds the calendar redirect URI to their Google OAuth client, enables the
  Calendar API and grants consent. Until then the page shows the setup steps.
- PDF export needs Chromium (`python -m playwright install chromium`), already required for computer use.
- "Erase research data" and "Erase productivity data" delete everything in each area (the latter also disconnects
  Calendar; events stay in Google).

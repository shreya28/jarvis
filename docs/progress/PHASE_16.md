# Phase 16 — Research, documents and productivity

_Status: ✅ Complete · research works without any account (OpenAlex and Crossref checked live); **Google Calendar waits for your consent**; general web search beyond Wikipedia needs your own Brave key._
_Date: 2026-12-28 · Version 0.16.0 · ADR [0017](../adr/0017-research-documents-productivity.md)_

Research sources were checked live against OpenAlex and Crossref (search and DOI lookup) and a public page; arXiv
rate-limited this machine on the day (unverified live); Wikipedia needs `JARVIS_CONTACT`. Everything else was
tested against `apps/api/tests/fake_research.py` (invented papers and a small website) and `apps/api/tests/fake_gmail.py`,
which now also stands in for Google Calendar with **invented** events. No real calendar was touched.

## Investigation: what authorised access exists?

| Source | Finding | Result |
|---|---|---|
| OpenAlex | Free works API, no account; small shared daily budget without a key, free key for your own. Its replies contain text asking AI agents to register with the user's email: treated as data, not acted on. | **Built**, verified live. Optional `JARVIS_OPENALEX_API_KEY`. |
| Crossref | Free works API and DOI lookups, no key. | **Built**, verified live. |
| arXiv | Free Atom API, one request per 3 s; preprints. | **Built**; live check blocked on the day (HTTP 429, then timeout). Tested against the stand-in. |
| Brave Search | Web search API with your own key. | **Built**, stand-in only. Optional `JARVIS_BRAVE_API_KEY`. |
| Wikipedia search | Refuses clients without contact details (403, robots.txt too). | **Built**, needs `JARVIS_CONTACT`. |
| Google Calendar API v3 | Your own OAuth client; `calendar.events`; `sendUpdates=none` adds events without emailing guests. | **Built**, stand-in only. **Activation needs your consent** (redirect URI + Calendar API enabled on your Gmail OAuth client). |

## Implemented

| Requirement (spec) | What was built |
|---|---|
| Web research | Brave with your key, otherwise Wikipedia (with `JARVIS_CONTACT`); careful page reading (robots.txt, private addresses refused at each redirect, size caps, no scripts). |
| Academic paper discovery | OpenAlex + arXiv search, Crossref DOI lookup; authors, year, venue, DOI, open access, citation count where given. |
| Source attribution | Every source keeps its service, API URL, retrieval time and a verification record ("Returned by OpenAlex", "Read from the page", "added by hand: unverified"). |
| Verified findings vs AI interpretation | Findings saved only when the quote is word for word in the stored text. Model text labelled "AI interpretation" with model and date; citations to missing sources removed; quotes not found marked. |
| Source comparison | Table from stored fields (year, service, preprint, cited by, open access, full text, findings, key terms) and terms shared by several sources. |
| Research summarisation, literature reviews, report generation | Summary, literature review, gap analysis and report: model-written and checked, or rules-only from verified material when no model is set up. |
| Citation management | APA, IEEE, BibTeX from stored fields only; missing fields left out. |
| Research gap identification | Sentences the sources state ("remains unclear", "future work", …) quoted with location, plus counted observations. |
| Document generation; PDF, DOCX, XLSX, PPTX, Markdown | One Markdown subset → DOCX, XLSX, PPTX, PDF, HTML, Markdown; documents written, edited and exported on the Research page. |
| PDF analysis | PDF, DOCX, XLSX, PPTX, Markdown, text and HTML read safely (zip-bomb checks, no macros); pages, words, sentences, reading time, sections, references, frequent terms, DOI. |
| Google Calendar integration | Separate consent, `calendar.events` only, sealed tokens and refresh, reconnect, revoke on disconnect; events listed, created (guests emailed only if chosen), changed, deleted with confirmation. |
| Task management | Priority, due date, estimate, project, source; complete, delete. |
| Reminders | Once, daily, weekdays, weekly, in your time zone; delivered as notifications. |
| Daily briefings, weekly summaries | Counted from tasks, reminders, mail, career and calendar; not written by a model. |
| Deadline tracking | Tasks, reminders, mail deadlines and career deadlines in one list. |
| Email-derived tasks | Suggested from synced Gmail messages with a deadline or needing a reply (last 21 days); added only by you or the L2 tool. |
| Project scheduling | Tasks placed in free working time around calendar events; read-only proposal; apply stores blocks and can add calendar events without guests. |
| Notifications; configurable background automations; no recurring external action without configuration | Daily briefing, weekly summary and deadline alerts, each off until you turn it on; they only create JARVIS notifications. |
| Agents | Research and Document agents live (14 tools); Productivity Agent live (16 tools; guests, event changes, deletions need approval). |
| Web | **Research** and **Productivity** pages; nav; capabilities (research and tasks live, Google Calendar ready for your consent); Integrations (paper search, Brave Search and Google Calendar built). |

## Checkpoint 16

Scripted agent runs against the stand-ins:

1. **Report generation** (`test_checkpoint_16_research_agent_writes_a_cited_report`): the Research Agent searches
   (L1), creates a project and adds a source (verified at OpenAlex), saves a word-for-word finding while an invented
   quote is refused, reads a page that came from its search (allowed), and saves a model-written report: the
   citation `[4]` to a source that does not exist is removed. Reading a link that did not come from a search waits
   for the owner's approval (L3). The report is exported as DOCX and read back with its `[1]` citation. (Every
   format, PDF and PPTX included, is exported in `test_documents_export_in_every_format`.)
2. **Calendar demo** (`test_checkpoint_16_calendar_demo`): the Productivity Agent reads the week's events, creates
   a task, proposes and applies a schedule, and adds an event without guests, all allowed; an event with a guest
   and deleting an event wait for the owner's approval (L3), and no guest was sent to Google before approval.

Browser: `e2e/research.spec.ts` (project → search → add source → full text → refused and accepted findings →
compare, gaps, APA bibliography → report labelled AI interpretation with the missing citation `[7]` removed and the
invented quote flagged → DOCX download → own document) and `e2e/productivity.spec.ts` (Calendar consent through the
stand-in → events → event without guests → task and reminder → schedule applied to the calendar → delete with
confirmation → automation on and off), axe on each view.

## Tests

| Suite | Total | Passed | Failed | Notes |
|---|---|---|---|---|
| API `tests/test_research.py` | 22 | 22 | 0 | documents, citations, sources and SSRF, API, privacy, Checkpoint run |
| API `tests/test_productivity.py` | 15 | 15 | 0 | calendar, tasks, email tasks, reminders, briefings, automations, schedule, erase, Checkpoint run |
| API live `tests/test_research_live.py` (`-m live`) | 6 | 4 | 0 | OpenAlex, Crossref, DOI and a public page read passed; arXiv skipped (429, then timeout); Wikipedia skipped (needs `JARVIS_CONTACT`) |
| API suite without live tests (`-m "not live"`) | 434 | 431 | 2 | 1 skipped (symlink test needs Developer Mode). Failures: the chat tool allow-list test (expected set not updated for the 17 new read-only tools; updated, `test_agents.py` 20/20) and a Swiggy token-refresh test that passed when rerun alone (timing under memory pressure; Phase 14 code unchanged) |
| API full suite incl. live (two attempts) | 448 | — | — | **not completed**: Docker Desktop exited during both runs (machine low on memory with other apps open), so most tests errored on "connection refused"; not counted as results. The live 3-agent local-model test did not get a clean run this phase |
| Web vitest | 120 | 120 | 0 | +10 research/productivity helpers, +1 capability check |
| Desktop shell (node --test) | 5 | 5 | 0 | version bump only |
| Playwright full suite (desktop + mobile) | 105 | 89 | 8 | 8 skipped (desktop-only flows). All 52 desktop tests passed, including both new specs. The 8 failures were mobile memory, voice and workspace tests that hit 500/503 at sign-in while Postgres crashed and restarted (its log: server processes exited, recovery mode) |
| Playwright mobile rerun (memory, voice, workspace) | 12 | 11 | 0 | 1 skipped (desktop-only) |
| `next build` · tsc · eslint · ruff · ruff format · mypy strict (147 files) | clean | | | |
| CI run 52246762677 | 5 jobs | 5 | 0 | API (lint, types, full non-live suite, audit), web, desktop shell, secret scan, E2E |

## Errors found and fixed

- PDF export failed on Windows (subprocesses cannot start on the selector loop the API uses): printing now runs on a
  worker thread with its own Proactor loop.
- All-day events: `YYYY-MM-DD` was read as a midnight time; date-only strings are now dates.
- Wikipedia answers 403 (robots.txt too) without contact details: web search falls back to Wikipedia only with
  `JARVIS_CONTACT` and says so.
- The productivity task form overflowed its column so another panel covered the Add button (found by the browser
  test); it now wraps.
- After applying a schedule the task list did not refresh; it now reloads with the rest of the page.
- The research search field had the same label as the header's search button; renamed "Search terms".
- The desktop lockfile still said 0.14.0; all versions are 0.16.0.

## Known issues

- Google Calendar is tested only against a stand-in. Activation needs your consent: add the redirect URI to your
  Google OAuth client, enable the Calendar API and press Connect.
- arXiv was not verified live (rate limit on the day). Brave was tested only against the stand-in (needs your key).
- Without a model, reports are extracts of verified material; model reports depend on the local model's quality,
  and the checks catch wrong citation numbers and invented quotes but not a wrong paraphrase.
- The full API suite including live tests did not complete on this machine today because Docker Desktop exited
  under memory pressure; CI runs the full non-live suite.

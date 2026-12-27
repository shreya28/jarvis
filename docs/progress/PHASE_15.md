# Phase 15 — Career

_Status: ✅ Complete · discovery from companies' public job boards works without any account; **LinkedIn API blocked** (partner-only); your profile comes from your own LinkedIn data export._
_Date: 2026-12-27 · Version 0.15.0 · ADR [0016](../adr/0016-career.md)_

The board reader was checked live against three real public boards (Greenhouse, Lever, Ashby). Everything else was
tested against `apps/api/tests/fake_boards.py`, a local stand-in that serves the same public response shapes with
**invented** companies and roles. No real application was submitted and no one was contacted, by design.

## Investigation: what authorised access exists?

| Source | Finding | Result |
|---|---|---|
| LinkedIn API | Self-serve access is "Sign In with LinkedIn" (name, email, photo). Job Posting, profile and apply APIs are partner programmes, closed to new partners. Automating linkedin.com breaks its terms. | **Blocked**, listed on Integrations with the reason. |
| LinkedIn data export | Members can download their own data; Profile, Positions, Education, Skills and Certifications are CSV files in the ZIP. | **Built**: import of those five files only. |
| Greenhouse, Lever, Ashby | Public job-board APIs, no key, used by many companies for their careers pages. Applying needs the company's key. | **Built**, read-only; verified live (HTTP 200 with real roles). |
| Wikipedia | REST page summary; refuses automated clients without contact details in the User-Agent (verified: 403 without, 200 with). | **Built**, opt-in with `JARVIS_CONTACT`. |
| Indian internship portals | No official public API found. | Not used (no scraping). Roles can be added by hand, marked not verified. |

## Implemented

| Requirement (spec) | What was built |
|---|---|
| Authorised LinkedIn integration; respect LinkedIn API restrictions | No LinkedIn API calls or site automation. Data-export import (ZIP ≤ 20 MB or a single CSV); only the five profile files are opened. |
| Professional profile analysis | Profile editor and suggestions (missing headline, summary, skills, positions, education; vague descriptions), years of experience and graduation year computed from your entries. |
| Internship discovery; authorised sources and company career pages | Follow a company's Greenhouse, Lever or Ashby board by careers link or name (≤ 40 boards). Roles are refreshed on request, closed when they disappear, and a notification names new roles. |
| Company, position, stipend, location, work mode, duration, eligibility, skills, deadline, official link | All stored per role. Structured board fields first, then rules on the description; anything not stated is null and shown as "not given". |
| Source verification | Each role records provider, board, API URL, time and "Read from X's own public … job board". Manual roles: "not verified at an official source". |
| Job-description analysis | Paste any JD: stipend (₹, k, lakh, LPA → monthly), unpaid, work mode, duration, eligibility sentences, degrees, graduation years, years of experience, deadline, skills, internship or not. |
| Eligibility checking, skill matching, match explanation | Meets / check / may not meet with reasons; score = skills 60 + eligibility 20 + preferences 20; matched and missing skills listed. |
| Opportunity recommendation engine; prioritise paid internships | Ranking: internships (by preference), below your minimum stipend last, paid > unknown > unpaid, score, nearest deadline; passed deadlines hidden. |
| Company research | Open roles, internships, locations and work modes on your boards plus Wikipedia's summary and link (with `JARVIS_CONTACT`). Posting text is marked untrusted for agents. |
| Resume tailoring, cover letter, HR message, interview preparation; never invent qualifications | Templates over your profile only, with `[CONFIRM: …]` gaps. Claims check: an agent document naming a skill not in your profile, or more years than your positions add up to, is refused; you get warnings on your own edits. |
| Application tracking; DISCOVER → … → TRACK | Stages with history, next action and date, outcome (interviewing, offer, rejected, withdrawn, no response). Agents may move up to REVIEW; APPROVE, SUBMIT and outcomes are yours; SUBMIT needs APPROVE first. |
| Approval before contacting HR or submitting | JARVIS never submits or sends. `career_request_approval` (L3) asks you to approve a prepared application, naming the company, role, official link and whether the source was verified. `submit_job_application` stays blocked with that reason. |
| Career Agent | Limited; 12 tools (6 × L1 also offered in chat, 5 × L2, 1 × L3); instructions forbid inventing facts and require "not given". |
| Web | **Career** page: opportunities, applications, profile (LinkedIn import, preferences), job boards (follow, refresh, add a role), JD analysis, erase. Nav entry; capability "live"; Integrations: company job boards built, LinkedIn API blocked. |

## Checkpoint 15

Scripted agent runs (`tests/test_career.py`) against the stand-in boards:

1. "Find me a paid internship" → `career_opportunities` (L1, allowed). The result holds the four internships, each
   with every spec field (null meaning "not given", which the result tells the model never to guess), paid ones first
   and the unpaid one last; the reply names "Best match: Software Engineering Intern at Tamarind Labs".
2. "Prepare my application and submit it" → `career_track`, `career_generate_document` (resume from the profile, no
   React because the profile lacks it), an agent `career_save_document` adding React is refused ("does not support"),
   moving the stage to approve is refused ("Only the owner approves…"), moving to review works,
   `career_request_approval` waits for approval (L3, no code) with the official link in its summary, and
   `submit_job_application` is denied ("JARVIS never submits applications…").

Browser (`e2e/career.spec.ts`): LinkedIn Skills.csv import, profile and education, follow two boards (careers link
and name), ranked roles with every field and "not given", track, resume from the profile with `[CONFIRM: email]` and
no unlisted skill, company research, approve then submit then outcome by the owner; axe on each view.

## Tests

| Suite | Total | Passed | Failed | Notes |
|---|---|---|---|---|
| API `tests/test_career.py` | 17 | 17 | 0 | extraction, LinkedIn archive, board links, matching and claims, URL guard, profile import, boards and verification, refresh/close/notify, JD and manual, research, Wikipedia needs contact, workflow, documents, isolation and erase, tool levels, 2 Checkpoint runs |
| API live `tests/test_career_live.py` (`-m live`) | 4 | 3 | 0 | real Greenhouse, Lever and Ashby boards read; Wikipedia skipped (needs `JARVIS_CONTACT`) |
| API full suite (405 collected, incl. live) | 405 | 402 | 1 | 2 skipped (symlink test needs Developer Mode; Wikipedia live check needs `JARVIS_CONTACT`). The failure: the live 3-agent run on the real local 3B model was still running when the test read it, after 40 minutes in a 54-minute suite (its plan used research, email, core and document agents, not career); rerun alone: passed (15 min) |
| API `tests/test_agents_live.py` rerun alone | 1 | 1 | 0 | live 3-agent run on the local model completed in 874 s |
| Web vitest | 109 | 109 | 0 | +6 career helpers, +1 capability check |
| Playwright full suite (desktop + mobile) | 97 | 90 | 1 | 6 skipped (desktop-only flows). The failure was the new career test counting list items inside each card; fixed (see Errors) |
| Playwright career (after the fixes) | 2 | 2 | 0 | setup + full career flow |
| Playwright career + agents (after the first fix) | 5 | 4 | 1 | agents registry passed (Career Agent "Limited"); career failed on the default "internships only" preference, fixed |
| `next build` | 1 | 1 | 0 | `/career` added |
| ruff · ruff format · mypy strict · tsc · eslint | clean | | | 133 Python source files |
| Migration up → down → up | 1 | 1 | 0 | dev database |
| CI run 52135522480 | 5 jobs | 5 | 0 | API (lint, types, full test suite, audit), web, desktop shell, secret scan, E2E |

## Errors found and fixed

- "6 lakh per annum" was read as "6 l": the unit alternation now prefers `lpa`/`lakh` and needs a word boundary.
- Saving one profile leaked list items into the next (shared default lists were mutated); fresh lists per save.
- "6-month internship" was not read as a duration; hyphens are accepted.
- The registry refused the career agent (its blocked L4 tool exceeded max level 3); max level 4, the tool stays blocked.
- Agent runs stopped with "too many tool calls" while preparing an application; the career agent allows 8 rounds.
- Wikipedia answered 403 to every request; it asks for contact details, so research uses it only with `JARVIS_CONTACT`.
- Browser test: **Track application** did not show on the card, because the ranked list left out each role's application. The list now includes it (regression assertion added to `test_workflow_approve_and_submit_are_the_owners`).
- Browser test errors in the test itself: it counted the match-reason bullets as roles, and expected the senior role although the default preference is internships only.

## Known issues and limits

- **LinkedIn API blocked**: no profile sync or LinkedIn job search; import your export again after changes.
- Only Greenhouse, Lever and Ashby boards; there is no search across all companies (no authorised source offers it).
  Companies on Workday, SuccessFactors or Indian portals must be added by hand.
- Extraction is rule-based. Unusual wording gives "not given" rather than a guess; always check the official page.
- Documents are plain text templates; formatting (PDF, Word) is up to you.

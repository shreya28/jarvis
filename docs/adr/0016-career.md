# ADR 0016 — Career from public company job boards and the owner's LinkedIn data export

_Status: accepted · 2026-12-27 · Phase 15_

## Context

The spec asks for a career assistant: authorised LinkedIn integration, profile analysis, internship discovery,
company research, job-description analysis, eligibility checking, skill matching, resume tailoring, cover letters,
HR message drafts, application tracking and interview preparation, with an opportunity recommendation engine that
prioritises paid internships. Each opportunity must show company, position, stipend, location, work mode,
duration, eligibility, skills, deadline, the official application link, source verification and a match
explanation. Research must use "authorised sources, company career pages and publicly available information". The
workflow is DISCOVER → RESEARCH → MATCH → PREPARE → REVIEW → APPROVE → SUBMIT → TRACK; approval is required before
contacting HR or submitting; qualifications and experience must never be invented; LinkedIn's API restrictions and
automation policies must be respected.

## Investigation (2026-12-27)

| Source | Finding | Checked how |
|---|---|---|
| LinkedIn APIs | Self-serve "Sign In with LinkedIn using OpenID Connect" gives only `openid`, `profile` (name, photo) and `email`. The Job Posting API is partner-only and "not currently accepting new partnerships"; profile, search and apply APIs need partner programmes. Automating linkedin.com is against its terms. | Microsoft Learn LinkedIn docs, developer.linkedin.com partner pages |
| LinkedIn data export | Members can download their own data (Settings & Privacy → Data privacy → Get a copy of your data). The archive has `Profile.csv`, `Positions.csv`, `Education.csv`, `Skills.csv`, `Certifications.csv` (positions and education in the larger archive), plus files about other people (connections, messages). | LinkedIn Help 50191 and third-party guides |
| Greenhouse | Public Job Board API: `GET boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true`, no key. Only POSTing applications needs the company's key. | Docs, and a live request (200, 198 roles on a public board) |
| Lever | Public Postings API: `GET api.lever.co/v0/postings/{site}?mode=json`, no key; applying needs a key. | Docs summaries, and a live request (200) |
| Ashby | Public Job Posting API: `GET api.ashbyhq.com/posting-api/job-board/{board}?includeCompensation=true`, no key. | Ashby developer docs, and a live request (200) |
| Wikipedia | REST page summary `GET en.wikipedia.org/api/rest_v1/page/summary/{title}`. Wikimedia refuses automated clients (403) unless the User-Agent carries contact information. | Live requests from httpx: 403 without contact, 200 with |
| Indian internship sites | No official public API found for Internshala or similar; scraping them is not authorised. | Search |

## Decision

1. **LinkedIn API: blocked.** Nothing useful is available to a personal app, so JARVIS does not connect to LinkedIn
   and never automates linkedin.com. The authorised path is the owner's **data export**: JARVIS reads the five
   profile CSVs from the ZIP (or a CSV alone) and never opens any other file in it.
2. **Discovery from company job boards the owner follows** (Greenhouse, Lever, Ashby), by careers link or board
   name. Requests go to fixed base URLs plus a checked board name, so nothing typed can point JARVIS elsewhere; the
   base URLs can change only when `JARVIS_ENV=test`. Each role keeps its source and when it was read
   ("Verified: read from Acme's own public Lever job board"). Roles the owner adds by hand are marked not verified.
3. **Honest fields.** Structured board fields come first (Lever `salaryRange`, Ashby compensation, Greenhouse
   deadline and metadata). Anything else (stipend, work mode, duration, eligibility sentences, skills, deadline) is
   read from the description by rules, and only when stated. Otherwise it is null and shown as "not given". No model
   fills in fields.
4. **Matching is explainable**: skills 60 (hard skills the posting names that the profile lists, with synonyms such
   as PostgreSQL → SQL), eligibility 20 (degree, graduation year and years of experience compared with the
   profile: meets / check / may not meet), preferences 20 (work mode, location). Every reason is returned.
   **Ranking:** internships (by preference), then roles below the owner's minimum stipend last, then paid before
   unknown before unpaid, then score, then the nearest deadline.
5. **Documents only from the owner's facts.** Resume, cover letter, recruiter message and interview preparation
   are built by templates from the profile; gaps are `[CONFIRM: …]`. A claims check refuses any document an agent
   writes that names skills the profile lacks, or more years of experience than its positions add up to. The owner
   may write anything but gets the same warnings.
6. **Workflow and approvals.** Agents may track a role and move it up to REVIEW. APPROVE, SUBMIT and outcomes are
   the owner's. An agent asks for approval with `career_request_approval` (L3; the approval names the company,
   role, official link and whether the source was verified). **JARVIS never submits applications** (board apply
   endpoints need the company's key) **or contacts recruiters**: it drafts the message; sending is the owner's
   (or Mail's own L3 approval). The old `submit_job_application` stays listed, blocked, with that reason.
7. **Company research**: open roles on followed boards plus Wikipedia's own summary with its link. The Wikipedia
   call is made only when the owner sets `JARVIS_CONTACT` (their email or a URL), because Wikimedia asks for it.
   That contact is sent only to Wikipedia.
8. **Data kept locally**: profile and preferences, followed boards, roles read from them (closed when they
   disappear), applications with their history, and documents. "Erase career data" deletes all of it.
9. **Tests** use `tests/fake_boards.py` (public response shapes, invented companies). A separate `live` test runs
   the reader against three real public boards.

## Consequences

- Career works without any account or key; the owner chooses which companies to follow. There is no search across
  all companies (no authorised source offers that), and Indian internship portals without APIs are not covered.
- LinkedIn stays blocked unless LinkedIn opens partner access; Integrations says so.
- Rule-based extraction misses facts phrased unusually. It errs towards "not given", never towards a guess.

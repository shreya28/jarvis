# Phase 12 — GitHub

_Status: ✅ Complete · **production activation blocked** until you register and install your own GitHub App._
_Date: 2026-12-27 · Version 0.12.0 · ADR [0013](../adr/0013-github.md)_

Everything below was built and tested against `tests/fake_github.py`, a local stand-in for GitHub's documented REST
endpoints with a throwaway App key and invented repositories. It proves JARVIS's side only. **No real GitHub
repository has been touched yet**; the roadmap's "live demo on a test repo" is waiting for your App.

## Implemented

| Requirement (spec) | What was built |
|---|---|
| GitHub App or scoped OAuth | Your own GitHub App: RS256 App JWT (9 minutes) → installation token (1 hour, memory only, renewed 5 minutes early or after one 401). Key read from `JARVIS_GITHUB_PRIVATE_KEY_PATH`; nothing hardcoded or stored. Permissions are chosen by you per repository (README → Using GitHub). |
| Repository access | Repositories of the installation, file contents (text, size-limited), git tree, languages. |
| Codebase analysis | Overview: stack from manifests, languages, top folders, tests, CI workflows, README/licence/contributing/changelog, Docker, large and sensitive files; findings with level and reason. |
| Commit analysis | Last N days: authors, conventional kinds, per day, most-changed files and large commits (details of the first 15 commits), unclear messages, findings. |
| Pull request reviews | Rule checks on added lines (debug statements, TODO/FIXME, code without tests, large change, sensitive files, deleted files) plus optional model notes limited to the diff. Saved as a draft review; posted only as `COMMENT` with the reviewed `commit_id`; refused if the PR moved since. Never `APPROVE`. |
| Issue management | List, open, comment, close (owner: confirm; agents: L3 approval). |
| Branch management | List with protection; create from the default branch, agents only under `jarvis/`, never over an existing name (L2). |
| README generation / documentation | README draft from the file list, manifests and the existing README, with `[CONFIRM: …]` for unknown facts; written into the imported workspace project with `base_version` (merge-on-save, never a blind overwrite). |
| Test execution | Check runs and statuses summarised per PR (passing / failing / pending), Actions runs, re-run failed jobs (L3). Code itself is tested in the imported workspace with the Phase 8 runner. |
| Vulnerability detection | Dependabot alerts (with the reason when off or not permitted) plus a local pattern check for committed secrets in up to 60 files, values masked. |
| Development assistance | GitHub Agent (20 tools, *limited* until the App is installed); read-only tools also in chat. Import a branch into a workspace project for you, agents or Forge. |
| Forge creates branches and prepares PRs | Changes in the imported project → blobs, tree, commit on the import's base → new `jarvis/<slug>-<6 hex>` ref → **draft** pull request. |
| Approval before merging protected branches | Merge is L3, or **L4 (approval + typed code)** when the base is protected; the owner's page needs the branch name typed. The approval binds the head SHA, which GitHub must still match. Refused with failing checks, drafts and conflicts. |
| Never overwrite without inspecting | Prepared changes never go to an existing branch; before committing, JARVIS compares `base...head` and refuses when upstream changed the same files; files skipped at import (secrets, binaries, hidden, > 1 MB) are never touched; README writes use `base_version`. No force-push anywhere. |
| Web | **GitHub** page: setup steps; repository picker; overview, pull requests (review, post, merge), issues, branches, commits, security, workspace (import, README draft, draft PR). Nav entry; capability status "ready". |

## Checkpoint 12

Run as scripted agent tests against the stand-in (`tests/test_github.py`):

1. "Review pull request 7" → the GitHub Agent reads the PR (L1), prepares the review, asks to post it (L3); after
   your approval it is posted as a comment pinned to the head commit.
2. "Merge pull request 7" into protected `main` → L4: approval **and** the typed code; merged with the approved SHA.
3. A commit lands after the approval → the merge is refused ("New commits arrived after this was approved") and
   nothing is merged.

Browser (`e2e/github.spec.ts`): overview findings, security tab, review prepared and posted, merge button disabled
until `main` is typed, then merged; a PR with failing checks cannot be merged; issue after confirmation; import
into a workspace; axe on the page and the merge dialog.

## Tests

| Suite | Total | Passed | Failed | Notes |
|---|---|---|---|---|
| API `tests/test_github.py` | 21 | 21 | 0 | rules and masking, config guard, not configured, JWT/token cache/renewal, wrong key, analysis, branches/checks/runs/issues, review as COMMENT, merge pinning and protected confirm, vulnerabilities, import and draft PR with upstream clash, README, tool levels, chat read-only, 3 Checkpoint runs |
| API full suite (incl. 4 live) | 340 | 337 | 2 | 1 skipped (symlink, Developer Mode). Both failures were the gateway bug below (a GitHub merge run and a Gmail send run refused because a SHA / UUID held 10+ digits); both passed alone, then fixed |
| API after the fix: `test_github` + `test_mail` + `test_agents` | 67 | 67 | 0 | includes the new gateway regression checks |
| Web vitest | 90 | 90 | 0 | +3 GitHub helpers, GitHub "ready" honesty check. A first run during the backend suite had 2 timeouts; the re-run passed 90/90 |
| Playwright full suite (desktop + mobile) | 89 | 86 | 0 | 3 skipped: 2 by design, plus the mobile copy of the merge test (the simulated GitHub keeps the merge for the run) |
| `next build` | 1 | 1 | 0 | `/github` added |
| ruff · ruff format · mypy strict | clean | | | 111 source files |
| CI run 52082236419 | 5 jobs | 5 | 0 | API (lint, types, tests, audit), web, desktop shell, secret scan, E2E (incl. GitHub on desktop and mobile) |

## Errors found and fixed

- **Gateway refused actions at random (since Phase 6).** The "no card or account numbers in agent arguments" rule
  (10+ digits in a row) also matched record ids and commit SHAs: about a quarter of random UUIDs and SHAs contain
  such a run. Found when the full suite failed one GitHub merge run and one Gmail send run that pass alone. Now
  UUIDs and 40-character SHAs are ignored by that rule, values bound by a tool's `assess` hook (`_` keys) are not
  scanned, and any `_` keys a model sends itself are dropped, so it cannot forge a bound SHA or protection flag.
  Regression tests in `test_agents.py` and the Checkpoint 12 merge test.
- Prepared reviews, imports and other records were never committed (services here commit explicitly); found by
  the first test run ("Review not found"). Every audited write now commits.
- `.env` files were not scanned by the pattern check (only by file name); added an environment-file rule.
- Every call built a new HTTP client, which loads the TLS context: about 1 s per GitHub request on this PC, so the
  security tab took 23 s. One pool per event loop now; the same page takes under 0.4 s.
- On a phone the seven section tabs pushed the whole page sideways; the tab bar now scrolls by itself.
- Lint: long lines, an f-string with a multi-line replacement field (invalid on Python 3.11).

## Known issues and limits

- **Not tried on real GitHub.** The stand-in follows GitHub's documented shapes, but real responses (rate limits,
  secondary limits, large monorepos, GitHub Enterprise) are unverified until you install your App.
- Trees over GitHub's truncation limit are analysed partially and say so; imports skip files over 1 MB.
- Model review notes and README drafts come from the local 3B model by default and are opinions; the rule checks
  are what the merge gate relies on. The merge gate itself does not use the model.
- Only squash merge from the page (agents may choose merge/squash/rebase).
- The Gmail client has the same per-request HTTP client cost (about 1 s per call on this PC); not changed here.

## Security status

- No credentials in code or the repository; the App key stays on your PC outside the repo, tokens live in memory.
- The API URL can be changed only in automated tests; the test key is generated at run time.
- Repository content, issues and commit messages are wrapped as untrusted input for the model.
- Writes go through the permission gateway; agents cannot approve their own pull requests (reviews are comments)
  and cannot merge into a protected branch without your typed code.

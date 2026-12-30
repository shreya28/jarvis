# Phase 19 — Final audit and release

_Status: complete (2026-12-30) · version 0.19.0_

## Goal (from the spec)

Conduct a complete technical audit. Verify that services start, integrations authenticate, critical journeys
work, migrations succeed, tests pass, builds succeed, permissions are enforced, background workers function,
memory persists, backups restore, tasks recover, provider fallback works and no critical security
vulnerabilities remain. Run unit, integration, end-to-end, regression, security, performance, recovery and build
tests. Produce the final documentation set. Do not declare the system production-ready while critical defects
remain.

## Implemented

| Milestone | Result |
|---|---|
| 19.1 Security audit | Dependency audits (pip-audit, npm audit for web, desktop and phone), secret scan, frontend checks, and an independent read-only review of the API. 0 critical, 2 high, 4 medium findings |
| 19.2 Fixes | Both high findings and one medium fixed, each with regression tests (below); three medium ones documented with mitigations |
| 19.3 Performance tests | `tests/test_performance.py` (marker `perf`): p95 budgets for six common reads and a write, and a concurrent burst |
| 19.4 Full test matrix | CI run 52701448082 green on all 7 jobs; local live checks (backup restore, local model, three-agent run, voice, real job boards and research services) |
| 19.5 Documentation | installation, configuration, API reference (generated from OpenAPI), user guide, security, testing report, known limitations, release notes; architecture updated to final |

### Security fixes

| Finding | Fix | Tests |
|---|---|---|
| High: chat skipped tools' `assess` hooks, so `research_read_page` could fetch an unknown link (L3) with no approval; injected email text could have used it to send inbox data out | `run_tool` runs `assess` unless the caller already did, refuses when the judged level exceeds the cleared level, and strips model-supplied `_` keys; the orchestrator and approved actions pass `assessed=True`; Forge now gets the check too | `test_chat_cannot_read_an_unknown_page_without_approval` |
| High: Browser Agent could open localhost, LAN and cloud-metadata addresses | `browser_open` refuses non-public hosts; a Chromium `context.route` guard aborts every request that resolves to a non-public address; `JARVIS_COMPUTER_BROWSER_ALLOW_LOCAL` (test only) for the local test pages | `test_only_public_addresses_count_as_public`, `test_browser_refuses_local_addresses_unless_tests_allow_them`; the 25 computer tests still pass with the guard on |
| Medium: DNS rebinding between the host check and the connection in `fetch_page` | the connected peer address is checked before the body is read | `test_the_connected_address_is_checked_too` |

The three remaining medium findings were fixed the same day in v0.19.1 (see the follow-up below).

## Files changed

- API: `modules/llm/tools.py` (`run_tool`), `modules/agents/orchestrator.py`, `modules/agents/gateway.py`,
  `modules/computer/{policy,browser,service,tools}.py`, `modules/research/sources.py`, `core/config.py`.
- Tests: `tests/test_performance.py` (new), `test_agents.py`, `test_computer.py`, `test_research.py`;
  `pyproject.toml` (`perf` marker, version).
- CI and scripts: `JARVIS_COMPUTER_BROWSER_ALLOW_LOCAL` in the E2E job and `scripts/e2e.ps1`.
- Docs: `docs/{INSTALLATION,CONFIGURATION,API,USER_GUIDE,KNOWN_LIMITATIONS,TESTING_REPORT,RELEASE_NOTES}.md`,
  `docs/api/openapi.json` (new); `SECURITY.md`, `docs/ARCHITECTURE.md`, `docs/TESTING_STRATEGY.md`, `README.md`,
  `CHANGELOG.md` (also records Phase 18's fixes, which were missing).
- Version 0.19.0 in the API, web, desktop and phone packages.

## Tests

| Suite | Total | Passed | Failed | Skipped |
|---|---|---|---|---|
| API full suite (CI run 52701448082) | 484 | 475 | 0 | 9 (7 live, 2 Windows-only) |
| API live checks (local) | 14 | 11 | 0 | 3 (2 need `JARVIS_CONTACT`, arXiv rate limit) |
| API security-affected suites (local: agents, computer, research, Forge, commerce, mail, GitHub, career, productivity) | 201 | 199 | 2 → fixed | 0 |
| API performance (local) | 3 | 3 | 0 | 0 |
| Web vitest | 128 | 128 | 0 | 0 |
| E2E (CI) | 109 | 99 | 0 | 10 |
| Desktop shell | 5 | 5 | 0 | 0 |
| Phone app | 31 | 31 | 0 | 0 |
| Android release build | 1 | 1 | 0 | 0 |
| ruff · ruff format · mypy strict | 158 files | clean | 0 | 0 |

The two local failures were tests that drive tools the way the gateway does after assessing a call; their helper
now says so (`assessed=True`), and the tools' own element checks are what they verify.

## Defects found during the audit

| Defect | Fix |
|---|---|
| The three security findings above | fixed |
| SECURITY.md still listed encryption, the gateway and Electron hardening as "planned" | rewritten |
| ARCHITECTURE.md still described the Phase 0 baseline | updated |
| README status said Calendar was "planned, not built yet" | rewritten |
| CHANGELOG had no entry for Phase 18's fixes | added |
| A burst of 50 concurrent requests made `/health/ready` report degraded | not a defect for one owner (10-connection pool); documented in known limitations and the testing report |

## Known issues and limits

See [KNOWN_LIMITATIONS.md](../KNOWN_LIMITATIONS.md). In short: Gmail, Calendar, GitHub and Swiggy have run
only against stand-ins; LinkedIn, bank connections, Blinkit and iOS are blocked; three medium security findings
were fixed in v0.19.1; the phone app has run only on an emulator; the default 3B local model limits quality.

## Follow-up: v0.19.1 (2026-12-30)

| Finding | Fix | Tests (`tests/test_audit_followups.py` unless noted) |
|---|---|---|
| Medium: command approval did not list files agents changed at L2 just before | `run_command` and `computer_run_command` assess the files agents changed since the last command (path and version), show them in the approval and bind them; a change after the check refuses the command | `test_a_command_approval_covers_the_files_agents_changed`; `test_agents_build_and_test_code_in_a_project` (test_workspace) checks the approval names `calc.py` and `test_calc.py` |
| Medium: injected text could be saved as a memory or procedure at L2 | `remember` and `save_procedure` become L3 once the run used any tool not on the owner-only list; the approval names that tool | `test_saving_memory_after_outside_text_needs_approval` (both tools) |
| Medium: desktop clicks and typing were a flat L2 | clicks judged on the control's name (`press_level`), name bound and re-checked when acting; Enter is L3 | `test_desktop_clicks_are_judged_on_the_control`, `test_desktop_enter_needs_approval`; `test_desktop_controls_only_its_own_window` (test_computer, real window) presses a Send button |

## Checkpoint

No critical defects are open. JARVIS v0.19.0 is released for its owner's personal use. It is **not** declared
production-ready for other users, for the reasons above.

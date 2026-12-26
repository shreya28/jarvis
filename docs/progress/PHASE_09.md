# Phase 09 — JARVIS Forge

- **Status:** ✅ Complete (2026-12-26)
- **Version:** 0.9.0
- **Design record:** [ADR 0010 — a staged build loop with role agents, real test gates and owner approval](../adr/0010-forge.md)

## Implemented

| Requirement (spec) | What was built |
|---|---|
| Specialised agents | Nine role agents in Forge's own roster: Architect, Frontend, Backend, Database, AI, DevOps and QA Engineers (read and write project files), Security Engineer and Code Reviewer (read-only). None can delete files or run commands. The 15 JARVIS agents are unchanged. |
| 1. Understand requirements · 2. Specification | Architect writes `docs/SPEC.md` from the requirements (and any revision feedback). |
| 3. Architecture | Architect writes `docs/ARCHITECTURE.md`. |
| 4. Milestones | Architect returns 1–6 milestones as JSON, each with a goal, roles and acceptance criteria, plus one test command checked against the workspace allow-list. QA is added to every milestone. An unusable plan (twice) becomes one honest fallback milestone, marked as such. |
| Owner involvement before changes | Forge stops at **plan review**. Approval carries a SHA-256 of the spec, architecture, milestones and test command; a different plan is refused (`409`). Until then the permission gateway refuses every write by a role agent. Up to 5 revisions. |
| 5. Project structure | DevOps Engineer writes the skeleton; Forge runs `git init` and commits it. |
| 6. Implement milestone | The milestone's engineers work one after another through gateway-checked file tools; every file version records the role (`forge-backend`, …). |
| 7. Run tests | Forge (actor `forge`) runs the approved test command in the project through the Phase 8 command runner; the runner's summary is parsed (pytest, node, Jest/Vitest). |
| 8. Review | Code Reviewer gets the milestone's changed files and the real test output and judges every acceptance criterion. |
| 9. Fix failures | Not passing → the reasons and the output tail go back to the engineers (fix round), up to 3 rounds; then the build stops with "needs attention" and the owner can retry. |
| 10. Update documentation | Architect updates `README.md` after each passing milestone. |
| 11. Checkpoint | `forge/checkpoints/MNN.md` and the milestone's `report`, assembled from recorded test runs, file versions and reviews, with all nine mandatory sections; a git commit per completed milestone; `HANDOFF.md` refreshed. |
| 12. Next milestone | Repeats 6–11; then a read-only security review (`forge/REPORT.md`) and a final commit. |
| "Never mark a milestone complete based solely on code generation" | Completion is a rule, not a model's opinion: test command exited 0, passed > 0 with no failures, **and** the reviewer approved with every criterion confirmed. |
| Agents do not approve their own work | Implementers never review; the reviewer is read-only; the test result comes from the runner, not from a model. |
| Integrations: Git, terminal | Local git and the allow-listed runner (Phase 8), run by Forge, not by role agents. |
| Integrations: browser | Workspace preview for HTML projects (Phase 8). Not part of Forge's gate. |
| Integrations: external coding agents, Claude Code, Antigravity | `HANDOFF.md` in the project folder (requirements, test command, milestone table, how to continue) plus `GET /forge/builds/{id}/handoff`. That is the supported interface: any tool that opens a folder can continue. No proprietary IDE API is called or imitated. |
| Integrations: MCP, GitHub | **Not built in this phase.** MCP server exposure is planned; GitHub arrives in Phase 12 (needs a GitHub App). |
| Durability | Phase 7 leases and sweeper reused for builds (resume at the current stage, at most 3 restarts); cancel; retry. |
| Web | **Forge** page (builds, new build, the team) and build page (workflow stepper, plan review with approve/revise, milestones with test rounds and checkpoint reports, security review, live timeline). Workspace timeline labels Forge's work. |

### Platforms (honest scope)

| Platform | Status |
|---|---|
| Python (pytest) | Verified end to end (API and browser tests) |
| Node (`npm test`, `node --test`) | Allowed and parsed; not exercised end to end in this phase |
| Web front ends | Code can be written and previewed; verified only through a test command |
| Android, iOS, desktop | Code can be written; **cannot be built or tested on this PC**, so never reported as verified |

## Checkpoint 9 — a sample project built through the loop with tests

`apps/web/e2e/forge.spec.ts` (desktop and mobile) and `test_a_sample_project_is_built_through_the_loop_with_tests`
(API), against the real API, database, command runner, pytest and git. The role agents are scripted
(`apps/api/tests/forge_script.py`), so the test checks Forge's loop, not a model's skill:

1. Requirements for a temperature converter → spec, architecture, two milestones (Conversion functions; Command line), test command `pytest -q -p no:cacheprovider`. Forge stops for approval; only the two plan documents exist.
2. A forged plan hash is refused (409). The owner approves.
3. DevOps writes the skeleton; `git init` and a commit.
4. Milestone 1: the Backend Engineer's first version has a deliberate bug. The real test run fails (`1 passed, 2 failed`); the reviewer refuses; the fix task carries the failure. Round 1: the fix, the tests pass (`3 passed`), the reviewer approves, README updated, checkpoint report and commit.
5. Milestone 2 passes on its first run (QA added automatically); checkpoint and commit.
6. Security review (no findings), `forge/REPORT.md`, final commit. Status "Completed", 2 of 2 milestones.
7. The project opens in the Workspace: "Forge Backend Engineer created temperature.py", "JARVIS Forge ran pytest -q -p no:cacheprovider".

Result: passed on desktop and mobile with axe checks and no console errors.

**Not yet tried:** a Forge build driven by the real local model (Ollama 3B). Small models may fail to plan or to
write passing code; Forge then stops with "needs attention" rather than pretending. This is a known limit, not a
verified result.

## Tests

| Suite | Total | Passed | Failed | Notes |
|---|---|---|---|---|
| API pytest (not live) | 266 | 265 | 0 | 1 skipped (symlink test needs Windows Developer Mode; runs on CI). +30 Forge tests. One full run of 270 tests in 20 min 5 s, which also ran the 4 live tests below. |
| API live (Ollama was running) | 4 | 4 | 0 | Checkpoint 6 three-agent run on the real local model (14 min 27 s), local model through the engine, voice round trip, backup restore. |
| Web vitest | 79 | 79 | 0 | +6 Forge (workflow, step states, statuses, role and actor labels) |
| Playwright E2E, full run | 81 | 78 | 1 | 2 skipped by design; +2 (Forge × desktop/mobile). The failure: mobile `/conversations` saw 5 HTTP 500s while the PC had 1.4 GB of 15.6 GB RAM free; the API log shows no 500, only 5–6 s requests and one database timeout (503). Re-run of `app.spec.ts`: that test passed on both viewports; desktop navigation then hit a context-teardown timeout and passed on its own re-run (3/3). Recorded as load-related, not hidden. |
| `next build` | 1 | 1 | 0 | |

## Errors found and fixed

1. The checkpoint commit read the hash with `git log --format=%H`, but the runner refuses `%`; now `git log -1 --pretty=oneline` and a 40-hex match.
2. Structured replies without a `summary` key were dropped by the output parser; the raw object is now kept.
3. Python and database clocks could disagree, so "files changed in this milestone" could miss files; the milestone start now uses the database clock.
4. A cancel during a stage could be overwritten by the stage finishing; every stage re-reads the status first.
5. Role titles would have read "Forge Architect of JARVIS Forge of JARVIS" in prompts; renamed and checked.
6. E2E: the new test first ran signed out (missing fixture) and hit duplicate texts; the build page's status row is now a labelled live region (`role="status"`), which also announces progress to screen readers.

## Security

- Role agents: workspace file tools only, every call through the gateway, no deletes or commands, nothing before approval; an "approval" outcome is treated as a refusal, so no role agent can ask its way past the owner.
- Commands: only the approved test command and fixed local git commands, through the Phase 8 allow-list (no shell, no chaining, minimal environment, time and output limits). **Not a sandbox**, as before.
- Commit messages are sanitised; the timeline stores file sizes, not file contents.
- Limits: 2 live builds per owner, one per project, 6 starts a minute, 5 revisions, 3 fix rounds, 3 restarts.
- No new secrets, keys or external services.

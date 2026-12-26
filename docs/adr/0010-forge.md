# ADR 0010 — JARVIS Forge: a staged build loop with role agents, real test gates and owner approval

- **Status:** Accepted (2026-12-26, Phase 9)

## Context

Phase 9 asks for an autonomous software-engineering environment. It must follow a 12-step workflow:
understand requirements, write a specification, design the architecture, plan milestones, create the project
structure, then for each milestone implement, test, review, fix, update docs and checkpoint, then move on.

The spec also requires:

- **Role agents:** Architect, Frontend, Backend, Database, AI, DevOps, QA and Security Engineers, and a
  Code Reviewer.
- **Milestone reports:** every milestone must record its plan, files changed, tests executed and their
  results, errors found and resolved, remaining issues, acceptance criteria and completion status.
- **No completion on code alone:** "Never mark a milestone complete based solely on code generation."
- **Integrations:** Git, terminal, browser, MCP, external coding agents and Google Antigravity handoff
  "through supported interfaces", without pretending an unsupported API exists.

Phase 8 already provides projects as folders with versions, a command runner restricted to an allow-list,
a sandboxed preview, and the permission gateway that every agent tool call goes through.

## Decision

1. **A Forge build is a durable state machine on top of a workspace project.**
   - **Data:** `forge_builds` holds the requirements, stage, spec, architecture, approved test command, lease
     and status. `forge_milestones` holds the plan, acceptance criteria, fix rounds and the checkpoint
     report. `forge_events` holds the execution timeline: stages, agent turns with their tool calls, test
     runs, reviews and checkpoints.
   - **Resuming:** every stage commits before the next one starts. A build holds a renewable lease like an
     agent run (ADR 0008). After a crash the sweeper resumes it at its current stage, at most 3 times.
2. **Stages map one-to-one onto the spec's workflow:**

   | Stage | Who | What it produces |
   |---|---|---|
   | Specification | Architect | `docs/SPEC.md` |
   | Architecture | Architect | `docs/ARCHITECTURE.md` |
   | Milestones | Architect | structured JSON: 1–6 milestones, each with roles and acceptance criteria, plus one test command |
   | Plan review | **Owner** | approve, or ask for a revision with feedback |
   | Structure | DevOps Engineer | project skeleton; then `git init` and a first commit |
   | Implement | the milestone's roles, one after another | files in the project |
   | Test | Forge | runs the approved command |
   | Review | Code Reviewer | a verdict per acceptance criterion |
   | Fix | implementers | rework from the failing tests and review issues (up to 3 rounds) |
   | Docs | Architect | updated `README.md` |
   | Checkpoint | Forge | writes `forge/checkpoints/MNN.md`, then commits it to git |
   | Security | Security Engineer | a review of the whole project, saved in `forge/REPORT.md` |

3. **What decides that a milestone is done is not a model.** A milestone completes only when all three
   hold:
   - the approved test command really ran and exited 0;
   - its output shows at least one passed test and no failures, for runners whose summary Forge can read
     (pytest, `node --test`, Jest/Vitest);
   - the Code Reviewer approved it and marked every acceptance criterion met.

   The reviewer never implements, so no agent approves its own work, and the test gate checks the work
   independently. After 3 failed fix rounds the milestone is marked **failed**. The build then stops with
   "needs attention" and waits for the owner to retry or cancel.

   The checkpoint report is assembled by Forge from what it recorded (file versions, command output, review
   verdicts and fix history), not written by a model, so the reported test results cannot be invented.
4. **The owner approves the plan, and that approval is scoped.** After planning, the build waits for the
   owner. The approval is bound to a hash of the exact spec, architecture, milestones and test command, so
   a plan that changed since it was shown cannot be approved. Approving allows exactly this and nothing
   more:
   - role agents may create and edit files inside this project (L2 writes, still checked by the gateway's
     policy);
   - Forge may run that one test command and local git commands (`init`, `add`, `commit`, `log`).

   Role agents get no delete or run-command tools. Anything else still goes through the normal approvals.
   Running the approved command never needs another approval. Every call is recorded with the gateway's
   decision.
5. **Role agents are separate from the 15 JARVIS agents.** They are `AgentSpec`s in a separate Forge roster
   and use the same gateway and permission levels. The JARVIS agent registry stays as it is.
6. **Integrations, honestly:**
   - **Git:** local, isolated per project. Each checkpoint is a commit.
   - **Terminal:** the Phase 8 runner.
   - **Browser:** the Phase 8 sandboxed preview.
   - **External coding agents, including Claude Code and Google Antigravity:** the supported interface is the
     project folder itself. Forge keeps a `HANDOFF.md` in the project, with spec, architecture, milestone
     status, how to run the tests and open issues, which any external tool can open and continue from.
     There is no API to either product and none is claimed.
   - **MCP:** not built in Phase 9 and marked as planned.
   - **GitHub** (branches, pull requests, protected-branch approvals): Phase 12.
7. **Platforms.** Forge can write code for any platform. It can only *verify* it where the test command is
   allowed by the runner and the toolchain is installed:
   - **Verified end to end:** Python (pytest).
   - **Allowed, not exercised end to end in this phase:** Node (`npm test`, `node --test`).
   - **Not verifiable on this PC; reported as unverified, never as done:** Android, iOS and desktop builds.

## Consequences

- Forge is slower than a free-running agent, but every milestone has evidence behind it.
- Small local models may fail to plan or to write passing code. The build then stops with "needs attention"
  instead of pretending, so the 3B model's results are reported as they are.
- Milestones run one after another, and so do the roles within a milestone, so two agents never edit at
  once.

# Phase 08 — Collaborative workspace

- **Status:** ✅ Complete (2026-12-26)
- **Version:** 0.8.0
- **Design record:** [ADR 0009 — folders plus versions, merge-based collaboration, allow-listed commands, sandboxed preview](../adr/0009-collaborative-workspace.md)

## Implemented

| Requirement (spec) | What was built |
|---|---|
| Conversational interface | Agents panel inside the project: describe the work, watch runs, approve, read results, save a result as a document. Chat stays on Conversations. |
| Document editor | Markdown editing (CodeMirror) with live preview: Write / Split / Read. |
| Code editor | CodeMirror 6 with Python, JavaScript/TypeScript, HTML, CSS, JSON and Markdown highlighting in accessible colours; Ctrl+S saves. Loaded only on the workspace page. |
| File explorer | Folder tree, new file (folders via `/`), rename, delete with confirmation, text search across files, "check for changes made outside JARVIS". |
| Terminal | Allow-listed command runner (python, pytest, node, `npm test`/`npm run`, local git, ls, cat): no shell, no chaining or redirects, minimal environment without JARVIS settings or keys, git isolated from the JARVIS repository, 60 s limit with process-tree kill, output cap, output streamed live. **Labelled "not a sandbox".** |
| Browser preview | HTML pages served through a 10-minute preview link with a CSP sandbox (scripts and forms run; no network, no JARVIS session) in a sandboxed iframe; reloads when files change. |
| Agent activity | Agent runs scoped to the project; files and commands record the run that made them; approvals in the same panel; QA review gets the real files and command output. |
| Research workspace | Research template (notes and sources); Research Agent can read and search project files; results saved as documents. |
| Collaborative editing | Every save names the version it started from. A stale save returns `409` with a three-way merge to review (combined automatically when edits touch different lines, marked when they overlap). Live socket shows changes from other windows, agents, commands and edits outside JARVIS, plus who has which file open. |
| Execution timeline | Every version (who, what, when), command and agent run in one list, with diffs and restore. |
| Code / document generation, editing, file analysis, multi-agent collaboration | Agent tools `list_files`, `read_file`, `search_files` (L1), `write_file`, `replace_in_file` (L2), `delete_file`, `run_command` (L3), offered only in project runs. Coding Agent is now "live"; Document and QA agents use the workspace. |
| Visibility into what agents are doing | Timeline actor labels ("Coding Agent created calc.py"), run ids on versions and commands, live file and command events, approvals shown where the work happens. |

## Checkpoint 8 — a complete collaborative document and coding workflow

`apps/web/e2e/workspace.spec.ts`, desktop and mobile, against the real API, database and command runner (the language model is the scripted test server):

1. Create a project; write `SPEC.md` in the document editor; the preview follows; save makes v2.
2. Another device (a separate sign-in) saves a change: the open editor picks it up live. Then a real concurrent edit: this editor changes the first line while the other device changes the last line. Saving shows the merge dialog ("touch different lines"); saving the merge gives v5 with both changes.
3. Agents are asked to build the calculator. The Coding Agent writes `calc.py` and `test_calc.py` without asking (L2), then asks to run pytest (L3). The owner approves; the real test run passes; the Document Agent then writes `README.md`; the run finishes.
4. The timeline shows "Coding Agent created calc.py", "Document Agent created README.md", "Coding Agent ran pytest … Succeeded" and the agent run; the diff of the merged spec is shown.
5. The owner runs pytest in the terminal (1 passed); a chained command is refused.
6. A web project previews in the sandbox (its script ran) and reloads when a file changes.

Result: passed on desktop and mobile, with axe checks and no unexpected console errors (the one deliberate 409 from step 2 is asserted to be the only one).

API-level equivalent: `test_agents_build_and_test_code_in_a_project` (files written with actor and run id, command waits for approval, runs after it, QA prompt contains the real code and test output).

## Tests

| Suite | Total | Passed | Failed | Notes |
|---|---|---|---|---|
| API pytest (not live) | 236 | 235 | 0 | 1 skipped: the symlink-escape test needs Windows Developer Mode to create a symlink (runs on Linux CI). +55 workspace tests. Full run 235/235 + 1 skip in 11 min 23 s on a heavily loaded PC; the preview-log redaction test was added after and passed with the workspace, reliability and platform files (77/77 + 1 skip). |
| Web vitest | 73 | 73 | 0 | +18: tree, path rules, labels, save protocol, conflict handling |
| Playwright E2E, full run | 79 | 77 | 0 | 2 skipped by design; +4 (2 workspace tests × desktop/mobile) |
| `next build` | 1 | 1 | 0 | |

ruff and mypy (strict) clean; eslint clean; pip-audit: no known vulnerabilities; npm audit: 0 vulnerabilities. New dependencies: `@uiw/react-codemirror`, `@codemirror/*` language packs, `@codemirror/language`, `@lezer/highlight` (MIT).

## Errors found and fixed

1. Workspace file tools were offered in ordinary chat and in runs without a project (they could only fail). Now only in project runs.
2. Running pytest through JARVIS's Python loaded JARVIS's own test plugins (~30 s for one test). Plugin auto-loading is now off for the default interpreter (~2 s).
3. Notepad-style CRLF edits made every line conflict in the merge. The merge now ignores line-ending differences and keeps the file's style.
4. The API's global `X-Frame-Options: DENY` (and Next's) would have blocked the preview iframe; the preview path alone now sends `SAMEORIGIN`. Its `Cross-Origin-Resource-Policy: same-origin` would have blocked the sandboxed page's own CSS and JS (opaque origin); removed for preview responses.
5. The preview token appeared in access logs and would have appeared in trace spans; it is now redacted in logs and preview URLs are excluded from tracing.
6. The terminal cleared the command box when an earlier command returned, wiping what the owner had started typing; it now clears only if the box still holds the sent command.
7. CodeMirror's default syntax colours failed WCAG AA contrast on the dark theme (found by axe); replaced with the app's colour tokens.
8. In the E2E test, the "other device" shared the page's refresh cookie, so its refresh rotated the session and signed the page out (theft protection working as designed). The test now signs the device in separately.
9. CI (Linux) found that mypy rejected the Windows-only process flags (`os.name` check); now `sys.platform`, and the type check is run for both platforms.
10. CI (Linux) found that `C:/Windows/x.py` was not refused there because it is not absolute on Linux. Arguments that start with a drive letter, `/` or `\` are now refused on every platform.
11. CI's mobile run turned the clean merge into a conflict because the test pressed Enter line by line and, under Android emulation, CodeMirror merged quick Enter presses (blank lines lost). The test now inserts the text in one go, like a paste; the merge itself was correct.

## Known issues

- The command runner is **not a sandbox**: allowed programs (python, node) run as you and can do anything you can. The allow-list stops accidents and casual misuse, not a determined script. Agents need approval for every command.
- Collaboration is merge-on-save, not character-by-character co-editing (no CRDT); simultaneous typing in the same lines produces conflict markers to resolve.
- Projects live under one folder on this PC; there is no import of an existing folder elsewhere yet (copy it into `data\workspaces\<id>` and press "check for changes").
- Files over 1 MiB, binary files and folders such as `.git` or `node_modules` are not shown or versioned.
- Not verified with a real language model in this phase; the 3B local model may struggle to write correct code (see Phase 6 notes). The checkpoint used the scripted test model.

## Security status

- Paths are relative only; `..`, drive letters, `~`, dot-names, reserved names, symlinks and junctions are refused (tested).
- Commands: no shell, allow-list, no chaining or redirects, no absolute or parent paths in arguments, environment without JARVIS settings or API keys (tested by reading `os.environ` from a project script), git cannot reach the JARVIS repository (tested), timeout kills the process tree (tested).
- Agents: writing is L2 (can be set to ask), deleting and running commands are L3 and always need approval; agents never approve their own work (QA reviews with real evidence).
- Preview: separate short-lived token type (an access token is refused), CSP sandbox without same-origin, no network, framable only by JARVIS, token kept out of logs and traces.
- Every project, file, version and command is owner-only (another user gets 404, tested). Project deletion and commands are audited.

# ADR 0009 — Collaborative workspace: files on disk, versions in the database, merge-based collaboration

- **Status:** Accepted (2026-12-26, Phase 8)

## Context

Phase 8 asks for a workspace with a document editor, code editor, file explorer, terminal, browser preview,
agent activity, research workspace, collaborative editing and an execution timeline, supporting code and
document generation, editing, file analysis and multi-agent collaboration, with visibility into what agents
do. Checkpoint 8: a complete collaborative document and coding workflow. The specification also says JARVIS
must never execute unrestricted shell commands, and Phase 9 (Forge) will build an engineering environment on
top of this one.

## Decision

1. **Projects are folders; history is in the database.** Each project is a folder under
   `JARVIS_WORKSPACE_ROOT` (default `data/workspaces/<project id>`), so commands, git and Phase 9 work on
   real files. Every change JARVIS makes (owner save, agent write, rename, delete, restore) first records a
   version row (`workspace_file_versions`: path, version, full content, SHA-256, actor, agent run). Changes
   made by a command are detected afterwards by comparing the folder with the last recorded versions and are
   recorded with actor `command`. Deleting keeps the history, so deletes can be undone.
2. **Safe paths and sizes.** Paths are relative, POSIX-style, without `..`, drive letters, reserved Windows
   names or hidden segments; the resolved path must stay inside the project folder and no component may be
   a symlink or junction. Text (UTF-8) files only, 1 MiB per file, 2 000 files and 50 MiB per project.
   `.git`, `node_modules`, `__pycache__`, `.venv` and similar folders are not listed or versioned.
3. **Collaboration is merge-based, not character-by-character.** JARVIS has one owner; the collaborators are
   the owner's devices and tabs and the agents. Each save carries the version it was based on. If the file
   moved on, the server returns `409` with a three-way merge (base, yours, theirs): clean merges are offered
   for one-click saving, overlaps are marked like git conflict markers. A project WebSocket (Redis pub/sub,
   so it works across API processes) pushes file changes, command output, agent progress and presence (who
   has which file open). Open files without unsaved edits update live; with unsaved edits the owner is shown
   who changed the file and can review the merge. Real-time co-typing (CRDTs such as Yjs) was rejected: it
   needs a second sync server and buys little for a single owner whose agents write whole changes.
4. **The terminal is an allow-listed command runner, not a shell.** Commands are split into arguments and
   run without a shell (no pipes, redirection or chaining), in the project folder, with a minimal
   environment (no JARVIS settings or API keys), a timeout (default 60 s, max 300 s), an output cap and the
   whole process tree killed on timeout. Allowed: `python` (incl. `-m pytest`), `pytest`, `node`, `npm test`,
   `npm run <script>`, and local `git` (`init status diff log add commit show branch checkout restore`; no
   remotes, push, pull or clone), plus built-ins `ls`, `cat`, `pwd`. Code run this way runs with the
   owner's Windows account: it is **not a sandbox**, which the UI says. Isolated execution belongs to
   Phase 9. Owner-typed commands run directly; agents ask through the `run_command` tool at **L3**, so the
   owner approves the exact command every time.
5. **Agents get workspace tools through the existing gateway.** A run started from a project carries
   `project_id`; its agents may use `list_files`, `read_file`, `search_files` (L1), `write_file`,
   `replace_in_file` (L2, reversible through history; auto-allowed only if the owner allows reversible
   changes), `delete_file` and `run_command` (L3, approval). Tools refuse when the run has no project. The
   Coding, Document, Research and QA agents get the tools their role needs; QA reads the real files, and an
   agent still never approves its own work.
6. **Preview runs in a sandbox.** HTML files are previewed in an `<iframe sandbox="allow-scripts">` loaded
   from `/api/v1/workspace/preview/<token>/<path>`, where the token is a 10-minute JWT scoped to one
   project. Responses carry `Content-Security-Policy: sandbox allow-scripts; connect-src 'none'; …`, so the
   page runs in an opaque origin, cannot call the JARVIS API or read its cookies, and cannot send data out.
   Markdown is previewed in the app.
7. **Timeline.** One chronological feed per project merges file versions, command runs and agent runs,
   each with its actor; any version can be compared with the previous one and restored.

## Consequences

- Disk and database can drift if someone edits the folder outside JARVIS; the next command run or the
  “Rescan” action records those edits as `external` versions.
- Full-content versions are simple and make every restore exact; with the size caps the cost is bounded.
  Revisit (deltas or pruning) if projects grow large.
- No live co-typing cursors. Conflicts are rare and visible rather than impossible.
- Running code is only as safe as the code: the owner decides, and agents must ask every time.

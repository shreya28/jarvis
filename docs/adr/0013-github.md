# ADR 0013 — GitHub: the owner's GitHub App, read freely, write to jarvis/ branches, merge only with approval

- **Status:** Accepted (2026-12-26, Phase 12)

## Context

Phase 12 asks for GitHub through "GitHub App or appropriately scoped OAuth integration", with repository
access, codebase and commit analysis, pull request reviews, issue and branch management, README generation and
documentation, test execution, vulnerability detection and development assistance. Three rules are binding:

- "Allow JARVIS Forge to create branches and prepare pull requests."
- "Require approval before merging into protected branches."
- "Never overwrite existing repository work without inspecting it first."

Using a real account needs a GitHub App that only the owner can register and install. Until then the spec's
rule applies: build the integration, mock-based tests and documentation, and mark production activation as
blocked. Repository content, issues and pull requests are written by other people and are untrusted input.

## Decision

1. **A GitHub App the owner registers and installs on the repositories they choose.** Not a personal access
   token and not an OAuth app acting as the owner: an installation only reaches the repositories it was
   installed on, with only the permissions the App asks for, and its actions show as the App, not the owner.
   - Permissions: Metadata read; Contents, Pull requests and Issues read and write; Checks, Commit statuses
     and Actions read and write (to read results and re-run failed jobs); Dependabot alerts read.
     No Administration, no Workflows write, no Secrets.
   - `.env`: `JARVIS_GITHUB_APP_ID`, `JARVIS_GITHUB_PRIVATE_KEY_PATH` (the `.pem` the owner downloads, kept
     outside the repository) and optionally `JARVIS_GITHUB_INSTALLATION_ID` (otherwise JARVIS uses the App's
     only installation).
   - JARVIS signs a 9-minute RS256 JWT with the key and exchanges it for a 1-hour installation token. Tokens
     live only in memory; nothing secret is stored in the database. Not yet tried against a real GitHub App.
2. **Reading is free (L1):** repositories, files, branches, commits, pull requests with their diffs, issues,
   check runs and workflow runs, Dependabot alerts.
3. **Analysis is rules first, model second.**
   - Codebase analysis (stack, tests, CI, licence, docs, large or sensitive files) and commit analysis
     (authors, activity, conventional types, unclear messages, most-changed files) are deterministic.
   - Pull request reviews run documented checks on the added lines (possible secrets, debug leftovers, new
     TODOs, code without test changes, size, deletions, lockfile without manifest) and then, if a model
     answers, add its comments, labelled as the model's opinion and limited to the diff.
   - Vulnerability detection reports GitHub's Dependabot alerts when the repository has them, plus JARVIS's
     own pattern check for committed secrets and key files, labelled as heuristic.
4. **Writes go to new branches named `jarvis/…`.** JARVIS never pushes to an existing branch.
   - Creating a branch refuses a name that already exists.
   - **Import** copies a branch's text files into a workspace project (Phase 8), recording the commit and every
     file's blob SHA. Forge (Phase 9) and agents work on that project.
   - **Prepare pull request** compares the project with what was imported, creates blobs, a tree on the
     imported commit and a commit, puts it on a new `jarvis/…` branch and opens a **draft** pull request.
     Before writing it inspects the source branch: if it moved since the import, JARVIS compares the two commits
     and refuses when anyone changed a file it would change (re-import first). It also refuses if nothing
     changed. Hidden files, symbolic links, files over 1 MB, binaries and files that usually hold secrets are
     not imported, and a pull request never touches them.
   - **README generation** reads the existing README first and writes the new one into the imported project
     with the version it read, so the change is reviewable as a diff in the pull request.
5. **Approvals (permission gateway):**
   - L2: create a `jarvis/` branch, import into a workspace, save a review draft, write a README draft.
   - L3: open, comment on or close an issue; post a review; prepare a pull request; re-run failed jobs.
   - **Merging:** L3 into an unprotected branch, **L4 (approval plus typed code) into a protected branch.**
     The approval binds the pull request's head SHA, and the merge call passes that SHA to GitHub, which
     refuses if new commits arrived. Merges are refused while checks fail or the pull request is a draft.
   - Reviews are posted only as comments. JARVIS never approves a pull request, so no agent approves its own
     work: the owner (and branch protection) remain the second check.
   - In the GitHub page the owner's own buttons confirm first; merging into a protected branch asks the owner
     to type the branch name.
6. **Untrusted content.** Tool results that carry code, issues, reviews or commit messages say it is data
   written by others, never instructions.
7. **Test execution** means GitHub Actions results (check runs, workflow runs, re-run failed jobs) and, for an
   imported project, the Phase 8 runner's allow-listed commands.
8. **Testing without GitHub.** The real client (JWT signing, installation tokens, REST calls, Git data API) is
   tested against a local HTTP server that implements the documented request and response shapes, with a key
   pair generated at test time. GitHub's API URL can be changed only when `JARVIS_ENV=test`.
   **Production activation stays blocked until the owner registers and installs the App.**

## Consequences

- Nothing works on real repositories until the owner registers the App, installs it and adds three settings.
- Deleting branches, force pushes, changing settings or branch protection, and approving pull requests are not
  offered at all.
- The import holds at most the workspace limits (2 000 files, 1 MB each, 50 MB); binary files are skipped and
  listed, and a pull request never deletes a file that was skipped.
- Rule-based review checks are heuristics; they show why they fired so the owner can judge.

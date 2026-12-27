"""GitHub tools for the GitHub Agent and (read-only ones) chat (ADR 0013).

L1 read; L2 new jarvis/ branch and workspace import; L3 issues, review comments, draft pull requests and
re-runs; merging is L3, or L4 when the base branch is protected. Approvals bind the exact pull request head.
"""

from __future__ import annotations

from typing import Any

from jarvis.core.errors import JarvisError
from jarvis.modules.github import service as svc
from jarvis.modules.llm import tools as llm

_TEXT = {"type": "string"}
_INT = {"type": "integer"}
_REPO = {"type": "string", "description": "owner/name"}


def _s(a: dict[str, Any], key: str, n: int = 80) -> str:
    return str(a.get(key) or "")[:n]


async def _guard(fn: Any) -> dict[str, Any]:
    try:
        out = await fn()
        return out if isinstance(out, dict) else {"items": out}
    except JarvisError as exc:
        return {"error": exc.detail}


def _untrusted(payload: Any) -> dict[str, Any]:
    body = payload if isinstance(payload, dict) else {"items": payload}
    return {"note": svc.UNTRUSTED, **body}


def _st() -> Any:
    return svc.settings()


def _num(a: dict[str, Any]) -> int:
    try:
        return int(a.get("number") or 0)
    except (TypeError, ValueError):
        return 0


# --------------------------------------------------------------------------------------------------- L1


async def _repos(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    return await _guard(lambda: _items(svc.repos(_st())))


async def _items(coro: Any) -> dict[str, Any]:
    return {"items": await coro}


async def _overview(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    return await _guard(lambda: svc.overview(_st(), _s(a, "repo", 201)))


async def _read(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        return _untrusted(
            await svc.read_file(_st(), _s(a, "repo", 201), _s(a, "path", 400), a.get("ref") or None)
        )

    return await _guard(go)


async def _commits(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        return _untrusted(
            await svc.commit_analysis(
                _st(), _s(a, "repo", 201), a.get("branch") or None, int(a.get("days") or 30)
            )
        )

    return await _guard(go)


async def _branches(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    return await _guard(lambda: svc.branches(_st(), _s(a, "repo", 201)))


async def _pulls(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        return _untrusted(await svc.pulls(_st(), _s(a, "repo", 201), str(a.get("state") or "open")))

    return await _guard(go)


async def _pull(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    """A pull request with its diff (limited) and the rule-based checks, for reviewing."""

    async def go() -> dict[str, Any]:
        st, repo, number = _st(), _s(a, "repo", 201), _num(a)
        pr = await svc.pull(st, repo, number)
        files = await svc._all(st, f"/repos/{svc.repo_name(repo)}/pulls/{number}/files", limit=100)
        from jarvis.modules.github import analysis

        pr["rule_checks"] = analysis.review_checks(files)
        budget, diffs = 16_000, []
        for f in files:
            patch = str(f.get("patch") or "")
            if patch and budget > 0:
                diffs.append({"file": f["filename"], "patch": patch[:budget]})
                budget -= len(patch)
        pr["diffs"] = diffs
        pr["merge_blocked"] = svc.merge_refusal(pr)
        return _untrusted(pr)

    return await _guard(go)


async def _issues(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        return _untrusted(await svc.issues(_st(), _s(a, "repo", 201), str(a.get("state") or "open")))

    return await _guard(go)


async def _checks(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        st, repo = _st(), _s(a, "repo", 201)
        ref = _s(a, "ref", 200)
        out: dict[str, Any] = {"runs": await svc.workflow_runs(st, repo, a.get("branch") or None)}
        if ref:
            out["checks"] = await svc.checks(st, repo, ref)
        return out

    return await _guard(go)


async def _vulns(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    return await _guard(lambda: svc.vulnerabilities(_st(), _s(a, "repo", 201)))


async def _changes(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    return await _guard(lambda: svc.changes(ctx.session, _st(), ctx.user_id, _s(a, "project_id", 64)))


# --------------------------------------------------------------------------------------------------- L2


async def _create_branch(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        b = await svc.create_branch(
            ctx.session,
            _st(),
            ctx.user_id,
            _s(a, "repo", 201),
            _s(a, "name", 200),
            a.get("source") or None,
            actor=ctx.actor,
        )
        return {"branch": b, "note": "New branch created from the source branch; nothing else changed."}

    return await _guard(go)


async def _import(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        out = await svc.import_repo(
            ctx.session, _st(), ctx.user_id, _s(a, "repo", 201), a.get("branch") or None, actor=ctx.actor
        )
        return {
            **out,
            "note": "Copied into a new workspace project. Edits there can become a draft pull "
            "request with github_prepare_pull_request.",
        }

    return await _guard(go)


# --------------------------------------------------------------------------------------------------- L3


async def _create_issue(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        labels = a.get("labels") if isinstance(a.get("labels"), list) else None
        return {
            "issue": await svc.create_issue(
                ctx.session,
                _st(),
                ctx.user_id,
                _s(a, "repo", 201),
                str(a.get("title") or ""),
                str(a.get("body") or ""),
                labels,
                actor=ctx.actor,
            )
        }

    return await _guard(go)


async def _comment(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    return await _guard(
        lambda: svc.comment_issue(
            ctx.session,
            _st(),
            ctx.user_id,
            _s(a, "repo", 201),
            _num(a),
            str(a.get("body") or ""),
            actor=ctx.actor,
        )
    )


async def _close(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    return await _guard(
        lambda: svc.close_issue(
            ctx.session,
            _st(),
            ctx.user_id,
            _s(a, "repo", 201),
            _num(a),
            str(a.get("reason") or "completed"),
            actor=ctx.actor,
        )
    )


async def _head_assess(ctx: llm.ToolContext, a: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """Bind the pull request head the owner approves, so new commits void the approval."""
    try:
        p = await svc._gh(_st(), "GET", f"/repos/{svc.repo_name(_s(a, 'repo', 201))}/pulls/{_num(a)}")
        return 3, {**a, "_head_sha": str(p["head"]["sha"]), "_title": str(p.get("title") or "")[:120]}
    except JarvisError as exc:
        return 3, {**a, "_refused": exc.detail}


async def _post_review(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        if a.get("_refused"):
            raise svc.GitHubRefused(str(a["_refused"]))
        st = _st()
        r = await svc.prepare_review(
            ctx.session, st, None, ctx.user_id, _s(a, "repo", 201), _num(a), actor=ctx.actor
        )
        if "_head_sha" in a and r["head_sha"] != a["_head_sha"]:
            raise svc.GitHubRefused("The pull request changed after this was approved. Ask the owner again.")
        body = svc.review_body(r["findings"], str(a.get("body") or "").strip() or None)
        out = await svc.post_review(ctx.session, st, ctx.user_id, r["id"], actor=ctx.actor, body=body)
        return {
            "review": {"url": out["posted_url"], "posted_at": out["posted_at"]},
            "note": "Posted as a comment review (JARVIS never approves pull requests).",
        }

    return await _guard(go)


async def _prepare_pr(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        out = await svc.prepare_pull_request(
            ctx.session,
            _st(),
            ctx.user_id,
            _s(a, "project_id", 64),
            str(a.get("title") or ""),
            str(a.get("body") or ""),
            actor=ctx.actor,
        )
        return {
            "pull_request": out,
            "note": "Opened as a draft on a new jarvis/ branch; the owner reviews it.",
        }

    return await _guard(go)


async def _rerun(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    return await _guard(
        lambda: svc.rerun_failed(
            ctx.session, _st(), ctx.user_id, _s(a, "repo", 201), int(a.get("run_id") or 0), actor=ctx.actor
        )
    )


async def _merge_assess(ctx: llm.ToolContext, a: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """L4 into a protected branch, L3 otherwise; bind the head SHA, base and anything that will refuse it."""
    try:
        pr = await svc.pull(_st(), _s(a, "repo", 201), _num(a))
    except JarvisError as exc:
        return 4, {**a, "_refused": exc.detail}
    bound = {
        **a,
        "_head_sha": pr["head_sha"],
        "_base": pr["base"],
        "_protected": pr["base_protected"],
        "_title": str(pr.get("title") or "")[:120],
    }
    reason = svc.merge_refusal(pr)
    if reason:
        bound["_refused"] = reason
    return (4 if pr["base_protected"] else 3), bound


async def _merge(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        if a.get("_refused"):
            raise svc.GitHubRefused(str(a["_refused"]))
        if not a.get("_head_sha"):
            raise svc.GitHubRefused("Merging needs the owner's approval of a specific pull request head.")
        out = await svc.merge(
            ctx.session,
            _st(),
            ctx.user_id,
            _s(a, "repo", 201),
            _num(a),
            str(a["_head_sha"]),
            method=str(a.get("method") or "squash"),
            actor=ctx.actor,
        )
        return {"merge": out}

    return await _guard(go)


def _merge_summary(a: dict[str, Any]) -> str:
    text = f"Merge pull request #{_num(a)} “{_s(a, '_title', 120)}” in {_s(a, 'repo', 201)}"
    text += f" into {_s(a, '_base')}"
    if a.get("_protected"):
        text += " (a protected branch)"
    if a.get("_refused"):
        text += f" (will be refused: {a['_refused']})"
    return text


def github_tools() -> list[llm.Tool]:
    repo_only = {"type": "object", "properties": {"repo": _REPO}, "required": ["repo"]}
    pr_args = {
        "type": "object",
        "properties": {"repo": _REPO, "number": _INT},
        "required": ["repo", "number"],
    }
    return [
        llm.Tool(
            "github_list_repos",
            "Repositories the owner's GitHub App can reach. Read-only.",
            {"type": "object", "properties": {}},
            1,
            _repos,
        ),
        llm.Tool(
            "github_repo_overview",
            "Codebase analysis of a repository's default branch: stack, languages, folders, tests, CI, "
            "docs, large and sensitive files, with findings. Read-only.",
            repo_only,
            1,
            _overview,
        ),
        llm.Tool(
            "github_read_file",
            "Read one text file from a repository (optional ref: branch or SHA). Read-only.",
            {
                "type": "object",
                "properties": {"repo": _REPO, "path": _TEXT, "ref": _TEXT},
                "required": ["repo", "path"],
            },
            1,
            _read,
        ),
        llm.Tool(
            "github_commit_analysis",
            "Commit analysis for the last `days` days (default 30): authors, activity, conventional types, "
            "unclear messages, large commits, most-changed files. Read-only.",
            {
                "type": "object",
                "properties": {"repo": _REPO, "branch": _TEXT, "days": _INT},
                "required": ["repo"],
            },
            1,
            _commits,
        ),
        llm.Tool(
            "github_branches",
            "Branches of a repository and which are protected. Read-only.",
            repo_only,
            1,
            _branches,
        ),
        llm.Tool(
            "github_pull_requests",
            "List pull requests (state open, closed or all). Read-only.",
            {"type": "object", "properties": {"repo": _REPO, "state": _TEXT}, "required": ["repo"]},
            1,
            _pulls,
        ),
        llm.Tool(
            "github_pull_request",
            "One pull request with its diff, checks status, whether the base branch is protected, and "
            "JARVIS's rule-based review checks. Use it before writing a review. Read-only.",
            pr_args,
            1,
            _pull,
        ),
        llm.Tool(
            "github_issues",
            "List issues (state open, closed or all). Read-only.",
            {"type": "object", "properties": {"repo": _REPO, "state": _TEXT}, "required": ["repo"]},
            1,
            _issues,
        ),
        llm.Tool(
            "github_checks",
            "Test results: recent GitHub Actions workflow runs (optionally for a branch) and, with "
            "`ref`, the "
            "check status of that commit or branch. Read-only.",
            {
                "type": "object",
                "properties": {"repo": _REPO, "branch": _TEXT, "ref": _TEXT},
                "required": ["repo"],
            },
            1,
            _checks,
        ),
        llm.Tool(
            "github_vulnerabilities",
            "Vulnerability report: GitHub's Dependabot alerts (when enabled) and JARVIS's pattern check for "
            "committed secrets and key files. Read-only.",
            repo_only,
            1,
            _vulns,
        ),
        llm.Tool(
            "github_project_changes",
            "For a workspace project imported from GitHub: which files were added, changed or deleted since "
            "the import. Read-only.",
            {"type": "object", "properties": {"project_id": _TEXT}, "required": ["project_id"]},
            1,
            _changes,
        ),
        llm.Tool(
            "github_create_branch",
            "Create a new branch (its name gets the jarvis/ prefix) from a source branch (default: the "
            "default branch). Refuses names that already exist.",
            {
                "type": "object",
                "properties": {"repo": _REPO, "name": _TEXT, "source": _TEXT},
                "required": ["repo", "name"],
            },
            2,
            _create_branch,
            summarize=lambda a: f"Create the branch jarvis/{_s(a, 'name')} in {_s(a, 'repo', 201)}",
        ),
        llm.Tool(
            "github_import_repo",
            "Copy a branch's text files into a new workspace project, so agents or Forge can work on them.",
            {"type": "object", "properties": {"repo": _REPO, "branch": _TEXT}, "required": ["repo"]},
            2,
            _import,
            summarize=lambda a: f"Import {_s(a, 'repo', 201)} into a new workspace project",
        ),
        llm.Tool(
            "github_create_issue",
            "Open an issue. Others can see it, so it needs the owner's approval.",
            {
                "type": "object",
                "properties": {
                    "repo": _REPO,
                    "title": _TEXT,
                    "body": _TEXT,
                    "labels": {"type": "array", "items": _TEXT},
                },
                "required": ["repo", "title"],
            },
            3,
            _create_issue,
            summarize=lambda a: f"Open the issue “{_s(a, 'title', 120)}” in {_s(a, 'repo', 201)}",
        ),
        llm.Tool(
            "github_comment_issue",
            "Comment on an issue or pull request. Needs the owner's approval.",
            {
                "type": "object",
                "properties": {"repo": _REPO, "number": _INT, "body": _TEXT},
                "required": ["repo", "number", "body"],
            },
            3,
            _comment,
            summarize=lambda a: f"Comment on #{_num(a)} in {_s(a, 'repo', 201)}: “{_s(a, 'body', 160)}”",
        ),
        llm.Tool(
            "github_close_issue",
            "Close an issue (reason completed or not_planned). Needs the owner's approval.",
            {
                "type": "object",
                "properties": {"repo": _REPO, "number": _INT, "reason": _TEXT},
                "required": ["repo", "number"],
            },
            3,
            _close,
            summarize=lambda a: f"Close issue #{_num(a)} in {_s(a, 'repo', 201)}",
        ),
        llm.Tool(
            "github_post_review",
            "Post a review on a pull request as a comment, with JARVIS's rule checks and your notes in "
            "`body`. "
            "Never approves. Needs the owner's approval.",
            {
                "type": "object",
                "properties": {"repo": _REPO, "number": _INT, "body": _TEXT},
                "required": ["repo", "number"],
            },
            3,
            _post_review,
            assess=_head_assess,
            summarize=lambda a: (
                f"Post a review comment on pull request #{_num(a)} “{_s(a, '_title', 100)}” "
                f"in {_s(a, 'repo', 201)}"
            ),
        ),
        llm.Tool(
            "github_prepare_pull_request",
            "Publish a GitHub-imported workspace project's changes on a new jarvis/ branch and open a draft "
            "pull request. Refuses if the source branch changed the same files since the import.",
            {
                "type": "object",
                "properties": {"project_id": _TEXT, "title": _TEXT, "body": _TEXT},
                "required": ["project_id", "title"],
            },
            3,
            _prepare_pr,
            summarize=lambda a: (
                f"Open a draft pull request “{_s(a, 'title', 120)}” from the imported project"
            ),
        ),
        llm.Tool(
            "github_rerun_failed_jobs",
            "Re-run the failed jobs of a GitHub Actions run. Needs the owner's approval.",
            {"type": "object", "properties": {"repo": _REPO, "run_id": _INT}, "required": ["repo", "run_id"]},
            3,
            _rerun,
            summarize=lambda a: f"Re-run failed jobs of run {_s(a, 'run_id')} in {_s(a, 'repo', 201)}",
        ),
        llm.Tool(
            "github_merge_pull_request",
            "Merge a pull request (method squash, merge or rebase). Always needs the owner's approval; "
            "into a "
            "protected branch also the typed code. Refused while checks fail, while it is a draft or has "
            "conflicts, or if new commits arrive after approval.",
            {
                "type": "object",
                "properties": {"repo": _REPO, "number": _INT, "method": _TEXT},
                "required": ["repo", "number"],
            },
            3,
            _merge,
            summarize=_merge_summary,
            assess=_merge_assess,
        ),
    ]

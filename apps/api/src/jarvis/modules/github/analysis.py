"""Deterministic analysis for GitHub (ADR 0013): codebase, commits, pull request checks and secret patterns.

Every finding says why it fired. These are heuristics, shown as such; a model's comments are added separately.
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import UTC, datetime
from pathlib import PurePosixPath
from typing import Any

# -------------------------------------------------------------------------------------------- secrets

SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("GitHub token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{40,})\b")),
    ("Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b")),
    ("Stripe live key", re.compile(r"\b[sr]k_live_[0-9A-Za-z]{16,}\b")),
    ("Private key", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----")),
    (
        "Secret in an environment file",
        re.compile(
            r"^\s*(?:export\s+)?[A-Z0-9_]*(?:KEY|SECRET|TOKEN|PASSWORD|PASSWD)[A-Z0-9_]*\s*=\s*([^\s#'\"]{12,})"
        ),
    ),
    (
        "Hard-coded secret",
        re.compile(
            r"""(?i)\b(?:api[_-]?key|secret(?:[_-]?key)?|passw(?:or)?d|access[_-]?token|auth[_-]?token)\b"""
            r"""\s*[:=]\s*["']([^"'\s]{12,})["']"""
        ),
    ),
]
_PLACEHOLDER = re.compile(
    r"(?i)(example|changeme|change[-_]me|your[_-]|xxx|placeholder|dummy|test|fake|<|\$\{)"
)

SENSITIVE_FILES = re.compile(
    r"(?i)(^|/)(\.env(\.[a-z0-9_-]+)?|id_rsa|id_dsa|id_ecdsa|id_ed25519|credentials\.json|"
    r"service[-_]account[^/]*\.json|\.pypirc|\.netrc|[^/]+\.(pem|key|p12|pfx|jks|keystore))$"
)
_SAFE_ENV = re.compile(r"(?i)\.env\.(example|sample|template|dist|defaults?)$")


def sensitive_file(path: str) -> bool:
    return bool(SENSITIVE_FILES.search(path)) and not _SAFE_ENV.search(path)


def mask(value: str) -> str:
    return value[:4] + "…" if len(value) > 4 else "…"


def scan_text(text: str) -> list[dict[str, Any]]:
    """Possible secrets in text, with 1-based line numbers. Values are masked."""
    found: list[dict[str, Any]] = []
    for n, line in enumerate(text.splitlines(), 1):
        for kind, pat in SECRET_PATTERNS:
            m = pat.search(line)
            if not m:
                continue
            value = m.group(1) if m.groups() else m.group(0)
            if kind in ("Hard-coded secret", "Secret in an environment file") and _PLACEHOLDER.search(value):
                continue
            found.append({"kind": kind, "line": n, "match": mask(value)})
            break
    return found


# ------------------------------------------------------------------------------------------- codebase

MANIFESTS = {
    "package.json": "Node.js",
    "pyproject.toml": "Python",
    "requirements.txt": "Python",
    "setup.py": "Python",
    "Pipfile": "Python",
    "go.mod": "Go",
    "Cargo.toml": "Rust",
    "pom.xml": "Java (Maven)",
    "build.gradle": "Java/Kotlin (Gradle)",
    "build.gradle.kts": "Kotlin (Gradle)",
    "Gemfile": "Ruby",
    "composer.json": "PHP",
    "pubspec.yaml": "Dart/Flutter",
    "Package.swift": "Swift",
}
LOCKFILES = {
    "package-lock.json": "package.json",
    "yarn.lock": "package.json",
    "pnpm-lock.yaml": "package.json",
    "poetry.lock": "pyproject.toml",
    "uv.lock": "pyproject.toml",
    "Pipfile.lock": "Pipfile",
    "Cargo.lock": "Cargo.toml",
    "go.sum": "go.mod",
    "Gemfile.lock": "Gemfile",
    "composer.lock": "composer.json",
}
_TEST_PATH = re.compile(
    r"(?i)(^|/)(tests?|__tests__|spec|e2e)/|(^|/)test_[^/]+\.py$|_test\.(py|go)$|\.(test|spec)\.[jt]sx?$"
)
_CODE_EXT = {
    ".py",
    ".js",
    ".jsx",
    ".ts",
    ".tsx",
    ".go",
    ".rs",
    ".java",
    ".kt",
    ".rb",
    ".php",
    ".cs",
    ".swift",
    ".dart",
    ".c",
    ".cc",
    ".cpp",
    ".h",
    ".vue",
    ".svelte",
}
LARGE_FILE = 1024 * 1024


def is_test(path: str) -> bool:
    return bool(_TEST_PATH.search(path))


def is_code(path: str) -> bool:
    return PurePosixPath(path).suffix.lower() in _CODE_EXT


def codebase(tree: list[dict[str, Any]], languages: dict[str, int], repo: dict[str, Any]) -> dict[str, Any]:
    files = [t for t in tree if t.get("type") == "blob"]
    paths = [str(f["path"]) for f in files]
    names = {PurePosixPath(p).name for p in paths}
    lower = {p.lower() for p in paths}
    top = Counter(p.split("/", 1)[0] for p in paths if "/" in p)
    stack = sorted({label for name, label in MANIFESTS.items() if name in names})
    tests = [p for p in paths if is_test(p)]
    ci = sorted(p for p in paths if p.startswith(".github/workflows/") and p.endswith((".yml", ".yaml")))
    readme = next((p for p in paths if "/" not in p and p.lower().startswith("readme")), None)
    licence = next((p for p in paths if "/" not in p and p.lower().startswith(("license", "licence"))), None)
    large = sorted(
        (
            {"path": f["path"], "bytes": int(f.get("size") or 0)}
            for f in files
            if int(f.get("size") or 0) > LARGE_FILE
        ),
        key=lambda x: -int(x["bytes"]),
    )[:20]
    sensitive = sorted(p for p in paths if sensitive_file(p))[:50]
    total = sum(languages.values()) or 1
    langs = [
        {"language": k, "percent": round(v * 100 / total, 1)}
        for k, v in sorted(languages.items(), key=lambda kv: -kv[1])
    ][:8]

    findings: list[dict[str, str]] = []
    if sensitive:
        findings.append(
            {
                "level": "high",
                "text": f"{len(sensitive)} file(s) that usually hold secrets or keys are committed.",
            }
        )
    if not tests:
        findings.append({"level": "medium", "text": "No test files found (tests/, test_*.py, *.test.ts, …)."})
    if not ci:
        findings.append(
            {"level": "medium", "text": "No GitHub Actions workflow, so nothing runs tests on each push."}
        )
    if not readme:
        findings.append({"level": "medium", "text": "No README at the top level."})
    if not licence:
        findings.append({"level": "low", "text": "No licence file: others may not reuse the code."})
    if large:
        findings.append({"level": "low", "text": f"{len(large)} file(s) over 1 MB are committed."})
    for lock, manifest in LOCKFILES.items():
        if manifest in names and lock in names:
            break
    else:
        if any(m in names for m in ("package.json", "pyproject.toml", "Cargo.toml", "go.mod")):
            findings.append(
                {"level": "low", "text": "No dependency lockfile, so installs are not reproducible."}
            )

    return {
        "repo": repo.get("full_name"),
        "default_branch": repo.get("default_branch"),
        "description": repo.get("description") or "",
        "private": bool(repo.get("private")),
        "files": len(files),
        "bytes": sum(int(f.get("size") or 0) for f in files),
        "truncated_tree": False,
        "top_folders": [{"folder": k, "files": v} for k, v in top.most_common(8)],
        "languages": langs,
        "stack": stack,
        "tests": {"count": len(tests), "examples": tests[:5]},
        "ci_workflows": ci,
        "docs": {
            "readme": readme,
            "licence": licence,
            "contributing": any(p.startswith("contributing") for p in lower),
            "changelog": any(p.startswith("changelog") for p in lower),
        },
        "docker": "Dockerfile" in names or any(n.startswith("docker-compose") for n in names),
        "large_files": large,
        "sensitive_files": sensitive,
        "findings": findings,
    }


# -------------------------------------------------------------------------------------------- commits

_CONVENTIONAL = re.compile(
    r"^(feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert)(\(.+\))?!?:", re.I
)
_VAGUE = re.compile(r"^(fix|fixes|update|updates|wip|changes|misc|stuff|test|minor|tmp|\.)\.?$", re.I)


def _when(c: dict[str, Any]) -> datetime | None:
    raw = ((c.get("commit") or {}).get("author") or {}).get("date")
    try:
        return datetime.fromisoformat(str(raw).replace("Z", "+00:00")) if raw else None
    except ValueError:
        return None


def commits(items: list[dict[str, Any]], details: list[dict[str, Any]], days: int) -> dict[str, Any]:
    authors: Counter[str] = Counter()
    kinds: Counter[str] = Counter()
    per_day: Counter[str] = Counter()
    vague: list[dict[str, str]] = []
    merges = 0
    for c in items:
        commit = c.get("commit") or {}
        who = (c.get("author") or {}).get("login") or (commit.get("author") or {}).get("name") or "unknown"
        authors[str(who)] += 1
        first = str(commit.get("message") or "").strip().splitlines()[0] if commit.get("message") else ""
        if len(c.get("parents") or []) > 1:
            merges += 1
        m = _CONVENTIONAL.match(first)
        kinds[m.group(1).lower() if m else "other"] += 1
        if _VAGUE.match(first) or len(first) < 8:
            vague.append({"sha": str(c.get("sha", ""))[:7], "message": first[:80]})
        when = _when(c)
        if when:
            per_day[when.astimezone(UTC).date().isoformat()] += 1
    churn: Counter[str] = Counter()
    big: list[dict[str, Any]] = []
    for d in details:
        files = d.get("files") or []
        for f in files:
            churn[str(f.get("filename"))] += int(f.get("changes") or 0)
        total = int((d.get("stats") or {}).get("total") or 0)
        if total > 500:
            first = (
                str((d.get("commit") or {}).get("message") or "").splitlines()[0][:80]
                if d.get("commit")
                else ""
            )
            big.append({"sha": str(d.get("sha", ""))[:7], "lines": total, "message": first})
    latest = max((w for w in (_when(c) for c in items) if w), default=None)
    findings: list[str] = []
    if items and len(vague) * 3 >= len(items):
        findings.append(f"{len(vague)} of {len(items)} commit messages don't say what changed.")
    if big:
        findings.append(f"{len(big)} commit(s) change more than 500 lines at once, which is hard to review.")
    if authors and authors.most_common(1)[0][1] * 10 >= len(items) * 9 and len(items) >= 10:
        findings.append("Almost all recent commits are by one person.")
    return {
        "days": days,
        "count": len(items),
        "merges": merges,
        "latest": latest.isoformat() if latest else None,
        "authors": [{"login": k, "commits": v} for k, v in authors.most_common(10)],
        "kinds": dict(kinds.most_common()),
        "per_day": dict(sorted(per_day.items())),
        "most_changed_files": [{"path": k, "changes": v} for k, v in churn.most_common(10)],
        "large_commits": big[:10],
        "unclear_messages": vague[:10],
        "findings": findings,
        "details_from": len(details),
    }


# -------------------------------------------------------------------------------------- pull requests

_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
_DEBUG = re.compile(r"\b(console\.log\(|debugger;|breakpoint\(\)|pdb\.set_trace\(|binding\.pry|var_dump\()")
_TODO = re.compile(r"\b(TODO|FIXME|XXX|HACK)\b")


def added_lines(patch: str) -> list[tuple[int, str]]:
    """(new line number, text) for each added line of a unified diff."""
    out: list[tuple[int, str]] = []
    line = 0
    for raw in patch.splitlines():
        m = _HUNK.match(raw)
        if m:
            line = int(m.group(1))
            continue
        if raw.startswith("+") and not raw.startswith("+++"):
            out.append((line, raw[1:]))
            line += 1
        elif raw.startswith("-") and not raw.startswith("---"):
            continue
        else:
            line += 1
    return out


def review_checks(files: list[dict[str, Any]]) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    names = {str(f.get("filename")) for f in files}
    adds = sum(int(f.get("additions") or 0) for f in files)
    dels = sum(int(f.get("deletions") or 0) for f in files)
    for f in files:
        path = str(f.get("filename"))
        if f.get("status") == "removed":
            findings.append({"level": "info", "file": path, "line": None, "text": "File deleted."})
            continue
        if sensitive_file(path):
            findings.append(
                {
                    "level": "high",
                    "file": path,
                    "line": None,
                    "text": "This file usually holds secrets or keys; it should not be committed.",
                }
            )
        patch = f.get("patch")
        if not patch:
            if int(f.get("changes") or 0):
                findings.append(
                    {
                        "level": "info",
                        "file": path,
                        "line": None,
                        "text": "No diff shown by GitHub (binary or too large); check it by hand.",
                    }
                )
            continue
        test_file = is_test(path)
        for n, text in added_lines(str(patch)):
            for s in scan_text(text):
                findings.append(
                    {
                        "level": "high",
                        "file": path,
                        "line": n,
                        "text": f"Possible {s['kind']} ({s['match']}).",
                    }
                )
            if not test_file and _DEBUG.search(text):
                findings.append(
                    {"level": "medium", "file": path, "line": n, "text": "Debugging statement left in."}
                )
            if _TODO.search(text):
                findings.append({"level": "low", "file": path, "line": n, "text": "New TODO/FIXME."})
    code = [n for n in names if is_code(n) and not is_test(n)]
    if code and not any(is_test(n) for n in names):
        findings.append(
            {
                "level": "medium",
                "file": None,
                "line": None,
                "text": f"Code changed in {len(code)} file(s) but no tests were added or changed.",
            }
        )
    if adds + dels > 500:
        findings.append(
            {
                "level": "low",
                "file": None,
                "line": None,
                "text": f"Large change ({adds} added, {dels} removed lines); consider splitting it.",
            }
        )
    for lock, manifest in LOCKFILES.items():
        lock_hit = [n for n in names if PurePosixPath(n).name == lock]
        if lock_hit and not any(PurePosixPath(n).name == manifest for n in names):
            findings.append(
                {
                    "level": "low",
                    "file": lock_hit[0],
                    "line": None,
                    "text": f"{lock} changed without {manifest}: check the dependency update is intended.",
                }
            )
    order = {"high": 0, "medium": 1, "low": 2, "info": 3}
    return sorted(findings, key=lambda x: order.get(str(x["level"]), 9))


def checks_summary(check_runs: list[dict[str, Any]], statuses: list[dict[str, Any]]) -> dict[str, Any]:
    """Combine check runs and commit statuses into passing / failing / pending."""
    failing, pending, passing = [], [], []
    for c in check_runs:
        name = str(c.get("name"))
        if c.get("status") != "completed":
            pending.append(name)
        elif c.get("conclusion") in ("success", "neutral", "skipped"):
            passing.append(name)
        else:
            failing.append(name)
    for s in statuses:
        name = str(s.get("context"))
        state = s.get("state")
        (passing if state == "success" else pending if state == "pending" else failing).append(name)
    state = "failing" if failing else "pending" if pending else "passing" if passing else "none"
    return {"state": state, "failing": failing, "pending": pending, "passing": passing}

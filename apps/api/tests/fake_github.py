"""TEST ONLY: a local stand-in for the GitHub REST API as a GitHub App installation sees it (ADR 0013).

It implements the documented request and response shapes JARVIS uses: App JWT (RS256, verified with the public
half of a key pair generated at start), installation tokens, repositories, commits, git trees, blobs, commits
and refs, branches with protection, contents, compare, pull requests (files with patches, reviews, merge with
the head SHA check), issues and comments, check runs and statuses, Actions runs and re-runs, Dependabot
alerts.
It proves JARVIS's side only; it is not GitHub.

All repositories, people and content are invented (octo-org, example.com), per the DPDP rule for tests.
"""

from __future__ import annotations

import base64
import difflib
import hashlib
import json
import re
import secrets
import threading
import time
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

APP_ID = "424242"
INSTALLATION = 7001
REPO = "octo-org/website"
OTHER = "octo-org/notes"


def blob_sha(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\x00" % len(data) + data, usedforsecurity=False).hexdigest()


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# Built at runtime so secret scanners never see a literal value in this file.
FAKE_KEY = "q8Zr2Lm9" + "Xv4Tn7Wp" + "Hs3K"
APP_JS = (
    "import { add } from './util.js';\n\n"
    "export function total(items) {\n  return items.reduce((s, i) => add(s, i.price), 0);\n}\n"
)
APP_JS_FEATURE = (
    "import { add } from './util.js';\n\n"
    "export function total(items) {\n  console.log('items', items);\n  // TODO: handle discounts\n"
    "  return items.reduce((s, i) => add(s, i.price), 0);\n}\n\n"
    "export function login(user) {\n  return Boolean(user && user.name);\n}\n"
)


class FakeGitHub:
    def __init__(self, key_path: Path) -> None:
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        key_path.write_bytes(
            key.private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
            )
        )
        self.public_key = key.public_key()
        self.lock = threading.RLock()
        self.requests: list[str] = []
        self.tokens: dict[str, float] = {}
        self.blobs: dict[str, bytes] = {}
        self.trees: dict[str, dict[str, tuple[str, str]]] = {}  # sha -> {path: (mode, blob sha)}
        self.commits: dict[str, dict[str, Any]] = {}
        self.refs: dict[str, dict[str, str]] = {REPO: {}, OTHER: {}}
        self.protected: dict[str, set[str]] = {REPO: {"main"}, OTHER: set()}
        self.pulls: dict[str, list[dict[str, Any]]] = {REPO: [], OTHER: []}
        self.issues: dict[str, list[dict[str, Any]]] = {REPO: [], OTHER: []}
        self.comments: list[dict[str, Any]] = []
        self.reviews: list[dict[str, Any]] = []
        self.merges: list[dict[str, Any]] = []
        self.check_runs: dict[str, list[dict[str, Any]]] = {}
        self.reruns: list[int] = []
        self.runs: dict[str, list[dict[str, Any]]] = {REPO: [], OTHER: []}
        self.server: ThreadingHTTPServer | None = None
        self._seed()

    # ------------------------------------------------------------------------------------------ seed
    def _tree(self, files: dict[str, bytes], modes: dict[str, str] | None = None) -> str:
        entries = {}
        for path, data in files.items():
            sha = blob_sha(data)
            self.blobs[sha] = data
            entries[path] = ((modes or {}).get(path, "100644"), sha)
        return self._store_tree(entries)

    def _store_tree(self, entries: dict[str, tuple[str, str]]) -> str:
        sha = hashlib.sha1(json.dumps(sorted(entries.items())).encode(), usedforsecurity=False).hexdigest()
        self.trees[sha] = dict(entries)
        return sha

    def _commit(self, tree: str, parents: list[str], message: str, login: str, when: datetime) -> str:
        sha = hashlib.sha1(f"{tree}{parents}{message}{when}".encode(), usedforsecurity=False).hexdigest()
        self.commits[sha] = {
            "tree": tree,
            "parents": parents,
            "message": message,
            "login": login,
            "date": _iso(when),
        }
        return sha

    def _seed(self) -> None:
        now = datetime.now(UTC)
        base = {
            "README.md": b"# Website\n\nA small shop front.\n",
            "package.json": json.dumps(
                {
                    "name": "website",
                    "scripts": {"test": "node --test"},
                    "dependencies": {"left-pad": "1.0.0"},
                },
                indent=2,
            ).encode(),
            "package-lock.json": b'{"lockfileVersion": 3}\n',
            "src/util.js": b"export const add = (a, b) => a + b;\n",
            "tests/app.test.js": b"import test from 'node:test';\ntest('adds', () => {});\n",
            ".github/workflows/ci.yml": b"name: CI\non: [push]\njobs: {}\n",
            ".env": f"API_KEY={FAKE_KEY}\n".encode(),
            "config/settings.js": f'export const settings = {{ apiKey: "{FAKE_KEY}" }};\n'.encode(),
            "assets/logo.png": b"\x89PNG\r\n\x1a\n\x00\x00\x00binary",
        }
        c1 = self._commit(self._tree(base), [], "Initial commit", "asha-dev", now - timedelta(days=9))
        with_app = {**base, "src/app.js": APP_JS.encode()}
        c2 = self._commit(
            self._tree(with_app), [c1], "feat: add cart total", "asha-dev", now - timedelta(days=5)
        )
        c3 = self._commit(self._tree(with_app), [c2], "fix", "ravi-k", now - timedelta(days=2))
        self.refs[REPO]["main"] = c3
        feature = {**with_app, "src/app.js": APP_JS_FEATURE.encode()}
        f1 = self._commit(self._tree(feature), [c3], "feat: add login", "ravi-k", now - timedelta(days=1))
        self.refs[REPO]["feature/login"] = f1
        typo = {**with_app, "README.md": b"# Website\n\nA small shop front for books.\n"}
        t1 = self._commit(
            self._tree(typo), [c3], "docs: describe the shop", "meera-s", now - timedelta(hours=5)
        )
        self.refs[REPO]["fix/readme"] = t1
        self.check_runs[f1] = [{"name": "CI / test", "status": "completed", "conclusion": "success"}]
        self.check_runs[t1] = [{"name": "CI / test", "status": "completed", "conclusion": "failure"}]
        self.pulls[REPO] = [
            self._pull(7, "Add login", "feature/login", "main", "ravi-k", now - timedelta(hours=20)),
            self._pull(9, "Describe the shop", "fix/readme", "main", "meera-s", now - timedelta(hours=4)),
        ]
        self.issues[REPO] = [
            {
                "number": 3,
                "title": "Cart total ignores discounts",
                "state": "open",
                "user": {"login": "meera-s"},
                "labels": [{"name": "bug"}],
                "comments": 1,
                "body": "Steps: add a discounted item.",
                "updated_at": _iso(now - timedelta(days=1)),
                "html_url": f"https://github.example/{REPO}/issues/3",
            },
        ]
        self.runs[REPO] = [
            {
                "id": 501,
                "name": "CI",
                "head_branch": "fix/readme",
                "head_sha": t1,
                "status": "completed",
                "conclusion": "failure",
                "event": "pull_request",
                "created_at": _iso(now - timedelta(hours=4)),
                "html_url": f"https://github.example/{REPO}/actions/runs/501",
            },
        ]
        n1 = self._commit(
            self._tree({"notes.md": b"# Notes\n"}), [], "Initial commit", "asha-dev", now - timedelta(days=3)
        )
        self.refs[OTHER]["main"] = n1

    def _pull(
        self, number: int, title: str, head: str, base: str, login: str, when: datetime
    ) -> dict[str, Any]:
        return {
            "number": number,
            "title": title,
            "head_ref": head,
            "base_ref": base,
            "user": {"login": login},
            "state": "open",
            "draft": False,
            "merged_at": None,
            "body": f"{title}.",
            "updated_at": _iso(when),
        }

    # ------------------------------------------------------------------------------------------ server
    def start(self, port: int = 0) -> str:
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: object) -> None:
                return

            def _send(self, status: int, body: Any = None) -> None:
                raw = b"" if body is None else json.dumps(body).encode()
                self.send_response(status)
                if body is not None:
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _json(self) -> Any:
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                return json.loads(raw) if raw else {}

            def do_GET(self) -> None:
                fake.handle(self, "GET")

            def do_POST(self) -> None:
                fake.handle(self, "POST")

            def do_PUT(self) -> None:
                fake.handle(self, "PUT")

            def do_PATCH(self) -> None:
                fake.handle(self, "PATCH")

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def stop(self) -> None:
        if self.server:
            self.server.shutdown()

    def expire_tokens(self) -> None:
        with self.lock:
            for t in self.tokens:
                self.tokens[t] = 0

    def push(self, repo: str, branch: str, files: dict[str, bytes], message: str) -> str:
        """Simulate someone else pushing to a branch (merges `files` into its tree)."""
        with self.lock:
            head = self.refs[repo][branch]
            entries = dict(self.trees[self.commits[head]["tree"]])
            for path, data in files.items():
                self.blobs[blob_sha(data)] = data
                entries[path] = ("100644", blob_sha(data))
            sha = self._commit(self._store_tree(entries), [head], message, "someone-else", datetime.now(UTC))
            self.refs[repo][branch] = sha
            return sha

    # ------------------------------------------------------------------------------------------ routing
    def handle(self, h: Any, method: str) -> None:
        url = urlparse(h.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        path = unquote(url.path)
        self.requests.append(f"{method} {path}")
        auth = h.headers.get("Authorization", "").removeprefix("Bearer ")
        if path.startswith("/app/"):
            try:
                claims = jwt.decode(
                    auth, self.public_key, algorithms=["RS256"], options={"require": ["exp", "iat", "iss"]}
                )
            except jwt.PyJWTError:
                return h._send(401, {"message": "A JSON web token could not be decoded"})
            if str(claims["iss"]) != APP_ID or claims["exp"] - claims["iat"] > 660:
                return h._send(401, {"message": "Bad JWT"})
            if path == "/app/installations" and method == "GET":
                return h._send(200, [{"id": INSTALLATION, "account": {"login": "octo-org"}}])
            if path == f"/app/installations/{INSTALLATION}/access_tokens" and method == "POST":
                token = "ghs_" + secrets.token_hex(18)
                with self.lock:
                    self.tokens[token] = time.time() + 3600
                return h._send(
                    201, {"token": token, "expires_at": _iso(datetime.now(UTC) + timedelta(hours=1))}
                )
            return h._send(404, {"message": "Not Found"})
        if self.tokens.get(auth, 0) < time.time():
            return h._send(401, {"message": "Bad credentials"})
        with self.lock:
            try:
                return self._api(h, method, path, q)
            except KeyError:
                return h._send(404, {"message": "Not Found"})

    def _repo_json(self, full: str) -> dict[str, Any]:
        return {
            "full_name": full,
            "private": full == OTHER,
            "default_branch": "main",
            "description": "Shop front" if full == REPO else "",
            "language": "JavaScript",
            "open_issues_count": len([i for i in self.issues[full] if i["state"] == "open"]),
            "pushed_at": _iso(datetime.now(UTC)),
            "html_url": f"https://github.example/{full}",
        }

    def _resolve(self, full: str, ref: str) -> str:
        if ref in self.refs[full]:
            return self.refs[full][ref]
        for sha in self.commits:
            if sha.startswith(ref) and len(ref) >= 7:
                return sha
        raise KeyError(ref)

    def _files_between(self, old_tree: str | None, new_tree: str) -> list[dict[str, Any]]:
        old = self.trees.get(old_tree or "", {})
        new = self.trees[new_tree]
        out = []
        for path in sorted(set(old) | set(new)):
            a, b = old.get(path), new.get(path)
            if a == b:
                continue
            before = self.blobs[a[1]].decode("utf-8", "replace").splitlines() if a else []
            after = self.blobs[b[1]].decode("utf-8", "replace").splitlines() if b else []
            patch = "\n".join(list(difflib.unified_diff(before, after, lineterm="", n=3))[2:])
            adds = sum(1 for x in patch.splitlines() if x.startswith("+"))
            dels = sum(1 for x in patch.splitlines() if x.startswith("-"))
            status = "added" if not a else "removed" if not b else "modified"
            out.append(
                {
                    "filename": path,
                    "status": status,
                    "additions": adds,
                    "deletions": dels,
                    "changes": adds + dels,
                    "patch": patch,
                }
            )
        return out

    def _commit_json(self, sha: str, detail: bool = False) -> dict[str, Any]:
        c = self.commits[sha]
        out: dict[str, Any] = {
            "sha": sha,
            "parents": [{"sha": p} for p in c["parents"]],
            "author": {"login": c["login"]},
            "commit": {
                "message": c["message"],
                "tree": {"sha": c["tree"]},
                "author": {"name": c["login"], "date": c["date"]},
            },
        }
        if detail:
            parent_tree = self.commits[c["parents"][0]]["tree"] if c["parents"] else None
            files = self._files_between(parent_tree, c["tree"])
            out["files"] = files
            out["stats"] = {"total": sum(f["changes"] for f in files)}
        return out

    def _history(self, head: str) -> list[str]:
        out, seen, stack = [], set(), [head]
        while stack:
            sha = stack.pop()
            if sha in seen:
                continue
            seen.add(sha)
            out.append(sha)
            stack.extend(self.commits[sha]["parents"])
        return sorted(out, key=lambda s: self.commits[s]["date"], reverse=True)

    def _pull_json(self, full: str, p: dict[str, Any]) -> dict[str, Any]:
        head = self.refs[full].get(p["head_ref"], p.get("head_sha", ""))
        return {
            "number": p["number"],
            "title": p["title"],
            "user": p["user"],
            "state": p["state"],
            "draft": p["draft"],
            "merged_at": p["merged_at"],
            "body": p["body"],
            "updated_at": p["updated_at"],
            "base": {"ref": p["base_ref"], "sha": self.refs[full][p["base_ref"]]},
            "head": {"ref": p["head_ref"], "sha": head},
            "mergeable": True,
            "additions": 0,
            "deletions": 0,
            "html_url": f"https://github.example/{full}/pull/{p['number']}",
        }

    def _page(self, q: dict[str, str], items: list[Any]) -> list[Any]:
        per, page = int(q.get("per_page", 30)), int(q.get("page", 1))
        return items[(page - 1) * per : page * per]

    def _api(self, h: Any, method: str, path: str, q: dict[str, str]) -> None:
        if path == "/installation/repositories":
            items = [self._repo_json(REPO), self._repo_json(OTHER)]
            return h._send(200, {"total_count": 2, "repositories": self._page(q, items)})
        m = re.match(r"^/repos/([^/]+/[^/]+)(/.*)?$", path)
        if not m or m.group(1) not in self.refs:
            return h._send(404, {"message": "Not Found"})
        full, rest = m.group(1), m.group(2) or ""
        if rest == "" and method == "GET":
            return h._send(200, self._repo_json(full))
        if rest == "/languages":
            return h._send(200, {"JavaScript": 5400, "YAML": 120} if full == REPO else {"Markdown": 10})
        if rest == "/commits" and method == "GET":
            head = self._resolve(full, q.get("sha", "main"))
            shas = self._history(head)
            if q.get("since"):
                since = q["since"].replace("+00:00", "Z")[:19]
                shas = [s for s in shas if self.commits[s]["date"][:19] >= since]
            return h._send(200, self._page(q, [self._commit_json(s) for s in shas]))
        if mm := re.match(r"^/commits/(.+)/check-runs$", rest):
            sha = self._resolve(full, mm.group(1))
            runs = self.check_runs.get(sha, [])
            return h._send(200, {"total_count": len(runs), "check_runs": runs})
        if mm := re.match(r"^/commits/(.+)/status$", rest):
            self._resolve(full, mm.group(1))
            return h._send(200, {"state": "pending", "statuses": []})
        if mm := re.match(r"^/commits/([^/]+)$", rest):
            return h._send(200, self._commit_json(self._resolve(full, mm.group(1)), detail=True))
        if mm := re.match(r"^/git/trees/([0-9a-f]+)$", rest):
            tree = self.trees[mm.group(1)]
            items = [
                {"path": p, "mode": mode, "type": "blob", "sha": sha, "size": len(self.blobs[sha])}
                for p, (mode, sha) in sorted(tree.items())
            ]
            return h._send(200, {"sha": mm.group(1), "tree": items, "truncated": False})
        if mm := re.match(r"^/git/blobs/([0-9a-f]+)$", rest):
            data = self.blobs[mm.group(1)]
            return h._send(
                200,
                {
                    "sha": mm.group(1),
                    "size": len(data),
                    "encoding": "base64",
                    "content": base64.b64encode(data).decode(),
                },
            )
        if rest == "/git/blobs" and method == "POST":
            body = h._json()
            data = (
                base64.b64decode(body["content"])
                if body.get("encoding") == "base64"
                else body["content"].encode()
            )
            self.blobs[blob_sha(data)] = data
            return h._send(201, {"sha": blob_sha(data)})
        if rest == "/git/trees" and method == "POST":
            body = h._json()
            entries = dict(self.trees[body["base_tree"]]) if body.get("base_tree") else {}
            for e in body["tree"]:
                if e.get("sha") is None:
                    entries.pop(e["path"], None)
                else:
                    if e["sha"] not in self.blobs:
                        return h._send(422, {"message": "Invalid tree info"})
                    entries[e["path"]] = (e["mode"], e["sha"])
            return h._send(201, {"sha": self._store_tree(entries)})
        if rest == "/git/commits" and method == "POST":
            body = h._json()
            sha = self._commit(
                body["tree"], body["parents"], body["message"], "jarvis-app[bot]", datetime.now(UTC)
            )
            return h._send(201, {"sha": sha})
        if mm := re.match(r"^/git/commits/([0-9a-f]+)$", rest):
            c = self.commits[mm.group(1)]
            return h._send(200, {"sha": mm.group(1), "tree": {"sha": c["tree"]}, "message": c["message"]})
        if mm := re.match(r"^/git/ref/heads/(.+)$", rest):
            sha = self.refs[full][mm.group(1)]
            return h._send(
                200, {"ref": f"refs/heads/{mm.group(1)}", "object": {"sha": sha, "type": "commit"}}
            )
        if rest == "/git/refs" and method == "POST":
            body = h._json()
            name = body["ref"].removeprefix("refs/heads/")
            if name in self.refs[full]:
                return h._send(422, {"message": "Reference already exists"})
            if body["sha"] not in self.commits:
                return h._send(422, {"message": "Object does not exist"})
            self.refs[full][name] = body["sha"]
            return h._send(201, {"ref": body["ref"], "object": {"sha": body["sha"]}})
        if rest == "/branches":
            items = [
                {"name": n, "protected": n in self.protected[full], "commit": {"sha": s}}
                for n, s in sorted(self.refs[full].items())
            ]
            return h._send(200, self._page(q, items))
        if mm := re.match(r"^/branches/(.+)$", rest):
            name = mm.group(1)
            return h._send(
                200,
                {
                    "name": name,
                    "protected": name in self.protected[full],
                    "commit": {"sha": self.refs[full][name]},
                },
            )
        if mm := re.match(r"^/contents/(.+)$", rest):
            tree = self.trees[self.commits[self._resolve(full, q.get("ref", "main"))]["tree"]]
            _mode, sha = tree[mm.group(1)]
            data = self.blobs[sha]
            return h._send(
                200,
                {
                    "type": "file",
                    "path": mm.group(1),
                    "sha": sha,
                    "size": len(data),
                    "encoding": "base64",
                    "content": base64.b64encode(data).decode(),
                },
            )
        if mm := re.match(r"^/compare/([0-9a-f]+)\.\.\.([0-9a-f]+)$", rest):
            a, b = self.commits[mm.group(1)], self.commits[mm.group(2)]
            return h._send(200, {"files": self._files_between(a["tree"], b["tree"])})
        if rest == "/pulls" and method == "GET":
            state = q.get("state", "open")
            items = [
                self._pull_json(full, p) for p in self.pulls[full] if state == "all" or p["state"] == state
            ]
            return h._send(200, self._page(q, items))
        if rest == "/pulls" and method == "POST":
            body = h._json()
            if body["head"] not in self.refs[full]:
                return h._send(422, {"message": "Validation Failed"})
            number = 10 + len(self.pulls[full])
            p = self._pull(
                number, body["title"], body["head"], body["base"], "jarvis-app[bot]", datetime.now(UTC)
            )
            p.update({"draft": bool(body.get("draft")), "body": body.get("body", "")})
            self.pulls[full].append(p)
            return h._send(201, self._pull_json(full, p))
        if mm := re.match(r"^/pulls/(\d+)(/.*)?$", rest):
            p = next(x for x in self.pulls[full] if x["number"] == int(mm.group(1)))
            sub = mm.group(2) or ""
            if sub == "" and method == "GET":
                return h._send(200, self._pull_json(full, p))
            if sub == "/files":
                base_tree = self.commits[self.refs[full][p["base_ref"]]]["tree"]
                head_tree = self.commits[self.refs[full][p["head_ref"]]]["tree"]
                return h._send(200, self._page(q, self._files_between(base_tree, head_tree)))
            if sub == "/reviews" and method == "POST":
                body = h._json()
                review = {
                    "id": 900 + len(self.reviews),
                    "number": p["number"],
                    **body,
                    "html_url": f"https://github.example/{full}/pull/{p['number']}#review",
                }
                self.reviews.append(review)
                return h._send(200, review)
            if sub == "/merge" and method == "PUT":
                body = h._json()
                head = self.refs[full][p["head_ref"]]
                if body.get("sha") != head:
                    return h._send(
                        409, {"message": "Head branch was modified. Review and try the merge again."}
                    )
                if p["state"] != "open":
                    return h._send(405, {"message": "Pull Request is not mergeable"})
                base = self.refs[full][p["base_ref"]]
                sha = self._commit(
                    self.commits[head]["tree"],
                    [base],
                    f"{p['title']} (#{p['number']})",
                    "jarvis-app[bot]",
                    datetime.now(UTC),
                )
                self.refs[full][p["base_ref"]] = sha
                p.update({"state": "closed", "merged_at": _iso(datetime.now(UTC)), "head_sha": head})
                self.merges.append({"number": p["number"], **body})
                return h._send(
                    200, {"merged": True, "sha": sha, "message": "Pull Request successfully merged"}
                )
        if rest == "/issues" and method == "GET":
            state = q.get("state", "open")
            prs = [
                {"number": p["number"], "title": p["title"], "state": p["state"], "pull_request": {}}
                for p in self.pulls[full]
            ]
            items = [i for i in self.issues[full] if state == "all" or i["state"] == state] + prs
            return h._send(200, self._page(q, items))
        if rest == "/issues" and method == "POST":
            body = h._json()
            number = 20 + len(self.issues[full])
            issue = {
                "number": number,
                "title": body["title"],
                "state": "open",
                "user": {"login": "jarvis-app[bot]"},
                "labels": [{"name": n} for n in body.get("labels", [])],
                "comments": 0,
                "body": body.get("body", ""),
                "updated_at": _iso(datetime.now(UTC)),
                "html_url": f"https://github.example/{full}/issues/{number}",
            }
            self.issues[full].append(issue)
            return h._send(201, issue)
        if mm := re.match(r"^/issues/(\d+)/comments$", rest):
            body = h._json()
            self.comments.append({"number": int(mm.group(1)), "body": body["body"]})
            return h._send(201, {"html_url": f"https://github.example/{full}/issues/{mm.group(1)}#comment"})
        if (mm := re.match(r"^/issues/(\d+)$", rest)) and method == "PATCH":
            issue = next(i for i in self.issues[full] if i["number"] == int(mm.group(1)))
            issue.update(h._json())
            return h._send(200, issue)
        if rest == "/actions/runs":
            items = [r for r in self.runs[full] if not q.get("branch") or r["head_branch"] == q["branch"]]
            return h._send(200, {"total_count": len(items), "workflow_runs": items})
        if (mm := re.match(r"^/actions/runs/(\d+)/rerun-failed-jobs$", rest)) and method == "POST":
            self.reruns.append(int(mm.group(1)))
            return h._send(201, None)
        if rest == "/dependabot/alerts":
            if full == OTHER:
                return h._send(403, {"message": "Dependabot alerts are disabled for this repository."})
            alert = {
                "number": 1,
                "html_url": f"https://github.example/{full}/security/dependabot/1",
                "dependency": {
                    "package": {"name": "left-pad", "ecosystem": "npm"},
                    "manifest_path": "package.json",
                },
                "security_advisory": {"severity": "high", "summary": "Example advisory for tests"},
                "security_vulnerability": {"first_patched_version": {"identifier": "1.3.0"}},
            }
            return h._send(200, self._page(q, [alert]))
        return h._send(404, {"message": "Not Found"})


if __name__ == "__main__":  # E2E: python tests/fake_github.py 11520 <key path>
    import sys

    port = int(sys.argv[1]) if len(sys.argv) > 1 else 11520
    key = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("fake-github-app.pem")
    fake = FakeGitHub(key)
    base = fake.start(port)
    print(f"Fake GitHub (TEST ONLY) on {base}, App key at {key}", flush=True)
    threading.Event().wait()

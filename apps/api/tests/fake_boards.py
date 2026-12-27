"""TEST ONLY: a local stand-in for the public job-board APIs and Wikipedia's page summary (ADR 0016).

Paths and response SHAPES follow what Greenhouse (boards-api.greenhouse.io/v1), Lever (api.lever.co/v0)
and Ashby (api.ashbyhq.com/posting-api) return publicly, checked on 2026-12-27. Every company, role,
stipend and text below is INVENTED. It proves JARVIS's side only.

  /greenhouse/boards/<board>/jobs?content=true
  /lever/postings/<board>?mode=json
  /ashby/job-board/<board>?includeCompensation=true
  /wiki/page/summary/<title>
"""

from __future__ import annotations

import html
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import unquote, urlparse

GH_JOBS: list[dict[str, Any]] = [
    {
        "id": 9001,
        "title": "Software Engineering Intern",
        "company_name": "Tamarind Labs",
        "absolute_url": "https://careers.tamarind.example/jobs/9001",
        "location": {"name": "Chennai, India"},
        "first_published": "2026-12-10T10:00:00+05:30",
        "updated_at": "2026-12-20T10:00:00+05:30",
        "application_deadline": None,
        "metadata": [{"id": 1, "name": "Workplace Type", "value": "Hybrid", "value_type": "single_select"}],
        "content": html.escape(
            "<p>Join our platform team for a 6-month internship.</p>"
            "<ul><li>Stipend: ₹40,000 per month</li>"
            "<li>Skills: Python, SQL and Git; React is a plus.</li>"
            "<li>Eligibility: currently pursuing B.Tech in Computer Science, graduating in 2027.</li></ul>"
            "<p>Apply by 31 January 2027.</p>"
        ),
    },
    {
        "id": 9002,
        "title": "Data Analyst Intern",
        "company_name": "Tamarind Labs",
        "absolute_url": "https://careers.tamarind.example/jobs/9002",
        "location": {"name": "Bengaluru, India"},
        "first_published": "2026-12-12T10:00:00+05:30",
        "metadata": [],
        "content": html.escape(
            "<p>Unpaid internship for 3 months, on-site.</p><p>You know Excel, SQL and Tableau.</p>"
            "<p>Open to students of any degree.</p>"
        ),
    },
    {
        "id": 9003,
        "title": "Senior Backend Engineer",
        "company_name": "Tamarind Labs",
        "absolute_url": "https://careers.tamarind.example/jobs/9003",
        "location": {"name": "Remote, India"},
        "first_published": "2026-12-01T10:00:00+05:30",
        "metadata": [],
        "content": html.escape("<p>5+ years of experience with Go, Kubernetes and AWS. Salary ₹30 LPA.</p>"),
    },
]

LEVER_JOBS: list[dict[str, Any]] = [
    {
        "id": "a1b2c3d4-0000-4000-8000-000000000001",
        "text": "Machine Learning Intern",
        "categories": {"commitment": "Internship", "location": "Remote", "team": "Research"},
        "workplaceType": "remote",
        "createdAt": 1798000000000,
        "descriptionPlain": "A 4-6 months research internship. Stipend ₹25,000/month.",
        "lists": [
            {
                "text": "What you bring",
                "content": "<li>Python and PyTorch</li><li>Machine learning basics</li>",
            },
            {
                "text": "Who can apply",
                "content": "<li>Students currently enrolled in a B.Tech or M.Tech</li>",
            },
        ],
        "additionalPlain": "",
        "salaryRange": None,
        "hostedUrl": "https://jobs.lever.co/neem/a1b2c3d4-0000-4000-8000-000000000001",
        "applyUrl": "https://jobs.lever.co/neem/a1b2c3d4-0000-4000-8000-000000000001/apply",
    }
]

ASHBY_JOBS: list[dict[str, Any]] = [
    {
        "id": "f0000000-0000-4000-8000-0000000000a1",
        "title": "Product Design Intern",
        "employmentType": "Intern",
        "location": "Mumbai",
        "workplaceType": "OnSite",
        "isRemote": False,
        "isListed": True,
        "publishedAt": "2026-12-15T09:00:00.000+00:00",
        "jobUrl": "https://jobs.ashbyhq.com/kokum/f0000000-0000-4000-8000-0000000000a1",
        "descriptionPlain": "Three month internship. Figma and user research. Final-year design students.",
        "compensation": {
            "compensationTierSummary": "₹30K per month",
            "summaryComponents": [
                {
                    "compensationType": "Salary",
                    "interval": "1 MONTH",
                    "currencyCode": "INR",
                    "minValue": 30000,
                    "maxValue": None,
                }
            ],
        },
    },
    {"id": "f0000000-0000-4000-8000-0000000000a2", "title": "Hidden role", "isListed": False},
]

WIKI = {
    "Tamarind_Labs": {
        "type": "standard",
        "title": "Tamarind Labs",
        "description": "Invented test company",
        "extract": "Tamarind Labs is an invented company used only in JARVIS's automated tests.",
        "content_urls": {"desktop": {"page": "https://en.wikipedia.org/wiki/Tamarind_Labs"}},
    }
}


class FakeBoards:
    def __init__(self) -> None:
        self.server: ThreadingHTTPServer | None = None
        self.base = ""
        self.gh_jobs = [dict(j) for j in GH_JOBS]
        self.calls: list[str] = []
        self.agents: list[str] = []  # User-Agent of each Wikipedia request
        self.fail: int | None = None

    def start(self, port: int = 0) -> str:
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def _send(self, status: int, body: Any) -> None:
                raw = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_POST(self) -> None:
                url = urlparse(self.path)
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                if url.path == "/_test/reset":
                    fake.gh_jobs = [dict(j) for j in GH_JOBS]
                    fake.fail = None
                    fake.calls.clear()
                elif url.path == "/_test/config":
                    if "fail" in body:
                        fake.fail = body["fail"]
                    if body.get("close_greenhouse"):
                        fake.gh_jobs = [j for j in fake.gh_jobs if j["id"] != body["close_greenhouse"]]
                    if body.get("add_greenhouse"):
                        fake.gh_jobs.append(body["add_greenhouse"])
                self._send(200, {"ok": True})

            def do_GET(self) -> None:
                url = urlparse(self.path)
                parts = [unquote(p) for p in url.path.split("/") if p]
                fake.calls.append(url.path)
                if fake.fail:
                    self._send(fake.fail, {"error": "test failure"})
                    return
                if parts[:2] == ["greenhouse", "boards"] and len(parts) == 4 and parts[3] == "jobs":
                    if parts[2] != "tamarind":
                        self._send(404, {"status": 404, "error": "Job not found"})
                        return
                    self._send(200, {"jobs": fake.gh_jobs, "meta": {"total": len(fake.gh_jobs)}})
                elif parts[:2] == ["lever", "postings"] and len(parts) == 3:
                    if parts[2] != "neem":
                        self._send(404, {"ok": False, "error": "Document not found"})
                        return
                    self._send(200, LEVER_JOBS)
                elif parts[:2] == ["ashby", "job-board"] and len(parts) == 3:
                    if parts[2] != "kokum":
                        self._send(404, {"error": "not found"})
                        return
                    self._send(200, {"apiVersion": "1", "jobs": ASHBY_JOBS})
                elif parts[:3] == ["wiki", "page", "summary"] and len(parts) == 4:
                    fake.agents.append(self.headers.get("User-Agent") or "")
                    page = WIKI.get(parts[3])
                    self._send(200 if page else 404, page or {"type": "not_found"})
                else:
                    self._send(404, {"error": "unknown path"})

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self.base

    def urls(self) -> dict[str, str]:
        return {
            "greenhouse_api_url": f"{self.base}/greenhouse",
            "lever_api_url": f"{self.base}/lever",
            "ashby_api_url": f"{self.base}/ashby",
            "wikipedia_api_url": f"{self.base}/wiki",
            "contact": "career-tests@example.invalid",  # only ever sent to this stand-in
        }

    def stop(self) -> None:
        if self.server:
            self.server.shutdown()
            self.server.server_close()


if __name__ == "__main__":  # E2E: python tests/fake_boards.py 11540
    import sys

    fake = FakeBoards()
    print(
        f"Fake job boards (TEST ONLY) on {fake.start(int(sys.argv[1]) if len(sys.argv) > 1 else 11540)}",
        flush=True,
    )
    threading.Event().wait()

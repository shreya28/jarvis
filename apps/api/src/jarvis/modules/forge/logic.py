"""Forge logic that needs no database or model: plan parsing and validation, the test gate, the plan hash
and the reports. Kept pure so it is tested directly."""

from __future__ import annotations

import hashlib
import json
import re
import shlex
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field, ValidationError, field_validator

from jarvis.modules.forge.roles import IMPLEMENTERS

MAX_MILESTONES = 6
MAX_FIX_ROUNDS = 3  # after the first test run; then the milestone fails and the owner decides
# Test commands Forge may run for a build. They must also pass the workspace allow-list.
TEST_COMMAND_PREFIXES = (("pytest",), ("python", "-m", "pytest"), ("npm", "test"), ("node", "--test"))


class PlannedMilestone(BaseModel):
    title: str = Field(min_length=3, max_length=160)
    goal: str = Field(min_length=3, max_length=2000)
    roles: list[str] = Field(min_length=1, max_length=4)
    acceptance: list[str] = Field(min_length=1, max_length=6)

    @field_validator("roles")
    @classmethod
    def _roles(cls, value: list[str]) -> list[str]:
        roles = [r.strip().lower().removesuffix(" engineer").replace(" ", "") for r in value]
        unknown = [r for r in roles if r not in IMPLEMENTERS]
        if unknown:
            raise ValueError(f"unknown roles {unknown}; use {list(IMPLEMENTERS)}")
        if "qa" not in roles:
            roles.append("qa")  # every milestone gets tests
        # implementers first, QA last, no duplicates
        return list(dict.fromkeys([r for r in roles if r != "qa"] + ["qa"]))

    @field_validator("acceptance")
    @classmethod
    def _acceptance(cls, value: list[str]) -> list[str]:
        items = [v.strip()[:300] for v in value if v and v.strip()]
        if not items:
            raise ValueError("at least one acceptance criterion")
        return items


class Plan(BaseModel):
    milestones: list[PlannedMilestone] = Field(min_length=1, max_length=MAX_MILESTONES)
    test_command: str = Field(min_length=3, max_length=200)


class CriterionVerdict(BaseModel):
    criterion: str = ""
    met: bool = False
    evidence: str = ""


class Review(BaseModel):
    approved: bool = False
    criteria: list[CriterionVerdict] = Field(default_factory=list)
    issues: list[str] = Field(default_factory=list)
    notes: str = ""


class StepOutput(BaseModel):
    summary: str = ""
    result: str = ""
    handoff: str = ""


def json_object(raw: str) -> dict[str, Any] | None:
    """The first JSON object in a model reply (models like to wrap JSON in prose or code fences)."""
    text = raw.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
    if fence:
        text = fence.group(1)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        value = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


def parse_output(raw: str) -> StepOutput:
    obj = json_object(raw)
    if obj is None or not ({"summary", "result"} & obj.keys()):
        # Plain text, or a structured reply in the format the task asked for: keep all of it as the result.
        return StepOutput(summary=raw.strip()[:300] if obj is None else "", result=raw.strip())
    try:
        return StepOutput.model_validate(
            {k: str(v) if v is not None else "" for k, v in obj.items() if k in StepOutput.model_fields}
        )
    except ValidationError:
        return StepOutput(summary=raw.strip()[:300], result=raw.strip())


def check_test_command(command: str) -> str | None:
    """None if Forge may use this as a build's test command, else why not."""
    try:
        argv = shlex.split(command.strip(), posix=True)
    except ValueError as exc:
        return f"cannot read the command ({exc})"
    if not any(tuple(argv[: len(p)]) == p for p in TEST_COMMAND_PREFIXES):
        allowed = ", ".join(" ".join(p) for p in TEST_COMMAND_PREFIXES)
        return f"a test command must start with one of: {allowed}"
    return None


def parse_plan(raw: str, validate_command: Any = None) -> tuple[Plan | None, str | None]:
    """(plan, error). `validate_command` is the workspace allow-list check (raises on refusal)."""
    obj = json_object(raw)
    if obj is None:
        return None, "The reply was not a JSON object."
    try:
        plan = Plan.model_validate(obj)
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(p) for p in first["loc"])
        return None, f"{where}: {first['msg']}"
    why = check_test_command(plan.test_command)
    if why is None and validate_command is not None:
        try:
            validate_command(plan.test_command)
        except ValueError as exc:
            why = str(exc)
    if why:
        return None, f"test_command: {why}"
    return plan, None


def parse_review(raw: str) -> Review | None:
    obj = json_object(raw)
    if obj is None:
        return None
    try:
        return Review.model_validate(obj)
    except ValidationError:
        return None


def fallback_plan(requirements: str) -> Plan:
    """Used when the Architect cannot produce a valid plan twice: one milestone covering everything. It is
    recorded as `plan_source = "fallback"` and the owner sees it before approving."""
    return Plan(
        milestones=[
            PlannedMilestone(
                title="Implement the requirements",
                goal=requirements[:2000],
                roles=["backend", "qa"],
                acceptance=["The requirements are implemented and covered by passing automated tests."],
            )
        ],
        test_command="pytest -q -p no:cacheprovider",
    )


# ------------------------------------------------------------------------------------------ the test gate


@dataclass(frozen=True, slots=True)
class TestOutcome:
    ran: bool  # the command actually ran (not refused, not timed out)
    exit_code: int | None
    passed: int | None  # None when the runner's summary is not recognised
    failed: int | None
    recognised: bool

    @property
    def ok(self) -> bool:
        """The gate: exit 0, and when the summary is readable, at least one pass and no failures."""
        if not self.ran or self.exit_code != 0:
            return False
        if self.recognised:
            return (self.passed or 0) > 0 and (self.failed or 0) == 0
        return True

    def describe(self) -> str:
        if not self.ran:
            return "The tests did not run."
        counts = (
            f"{self.passed or 0} passed, {self.failed or 0} failed"
            if self.recognised
            else "test counts not recognised"
        )
        return f"exit code {self.exit_code}; {counts}"


def _num(pattern: str, text: str) -> int | None:
    found = re.findall(pattern, text, re.IGNORECASE | re.MULTILINE)
    return int(found[-1]) if found else None


def read_test_output(status: str, exit_code: int | None, output: str) -> TestOutcome:
    ran = status in ("succeeded", "failed")
    text = output[-20000:]
    passed = failed = None
    recognised = False
    # pytest: "3 passed, 1 failed in 0.12s" / "1 failed" / "no tests ran" / "2 errors"
    if re.search(r"=+ .*(passed|failed|error|no tests ran).* in [\d.]+s", text) or re.search(
        r"^\d+ (passed|failed|errors?)\b", text, re.MULTILINE
    ):
        recognised = True
        passed = _num(r"(\d+) passed", text) or 0
        failed = (_num(r"(\d+) failed", text) or 0) + (_num(r"(\d+) errors?\b", text) or 0)
    # node --test: "# pass 3" / "# fail 0" (newer Node prints an information sign instead of #)
    elif re.search(r"^[#\u2139] pass \d+", text, re.MULTILINE):
        recognised = True
        passed = _num(r"^[#\u2139] pass (\d+)", text) or 0
        failed = _num(r"^[#\u2139] fail (\d+)", text) or 0
    # Jest / Vitest: "Tests:       1 failed, 3 passed, 4 total" / "Tests  3 passed (3)"
    elif re.search(r"^\s*Tests:?\s+.*\d+ (passed|failed)", text, re.MULTILINE):
        recognised = True
        line = re.findall(r"^\s*Tests:?\s+(.*)$", text, re.MULTILINE)[-1]
        passed = _num(r"(\d+) passed", line) or 0
        failed = _num(r"(\d+) failed", line) or 0
    return TestOutcome(ran=ran, exit_code=exit_code, passed=passed, failed=failed, recognised=recognised)


def milestone_passes(
    tests_ok: bool, tests_described: str, review: Review | None, acceptance: list[str]
) -> tuple[bool, list[str]]:
    """Whether a milestone may be marked done, and if not, why (the reasons go to the fix round). The test
    result comes from Forge's own run (TestOutcome.ok), never from the review."""
    reasons: list[str] = []
    if not tests_ok:
        reasons.append(f"The tests did not pass ({tests_described}).")
    if review is None:
        reasons.append("The Code Reviewer gave no usable verdict.")
    else:
        if not review.approved:
            reasons.append("The Code Reviewer did not approve.")
        met = {c.criterion.strip().lower() for c in review.criteria if c.met}
        missing = [a for a in acceptance if a.strip().lower() not in met]
        if len(review.criteria) >= len(acceptance) and all(c.met for c in review.criteria):
            missing = []  # verdicts given for every criterion, worded slightly differently
        for a in missing:
            reasons.append(f"Acceptance criterion not confirmed met: {a}")
        reasons.extend(f"Review issue: {i}" for i in review.issues[:10])
    return (not reasons, reasons)


# ------------------------------------------------------------------------------------------------ hashing


def plan_hash(
    spec: str | None, architecture: str | None, milestones: list[dict[str, Any]], command: str | None
) -> str:
    canonical = json.dumps(
        {
            "spec": spec or "",
            "architecture": architecture or "",
            "milestones": milestones,
            "test": command or "",
        },
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


# ------------------------------------------------------------------------------------------------ reports


def checkpoint_markdown(report: dict[str, Any]) -> str:
    """The mandatory milestone report, from what Forge recorded (never from a model's claims)."""

    def bullets(items: list[str], empty: str = "None.") -> str:
        return "\n".join(f"- {i}" for i in items) if items else empty

    tests = report.get("tests", [])
    test_lines = [f"Round {t['round']}: `{t['command']}` → {t['status']} ({t['outcome']})" for t in tests]
    criteria = [
        f"{'✅' if c.get('met') else '❌'} {c.get('criterion', '')}"
        + (f" — {c['evidence']}" if c.get("evidence") else "")
        for c in report.get("acceptance", [])
    ]
    return "\n".join(
        [
            f"# Milestone {report['position']}: {report['title']}",
            "",
            f"**Completion status:** {report['status']}",
            "",
            "## Implementation plan",
            report.get("plan", ""),
            "",
            "## Files changed",
            bullets([f"`{f['path']}` ({f['operation']} by {f['actor']})" for f in report.get("files", [])]),
            "",
            "## Tests executed",
            bullets(test_lines),
            "",
            "## Test results",
            report.get("final_result", "No test run."),
            "",
            "## Errors discovered",
            bullets(report.get("errors_found", [])),
            "",
            "## Errors resolved",
            bullets(report.get("errors_resolved", [])),
            "",
            "## Remaining issues",
            bullets(report.get("remaining", [])),
            "",
            "## Acceptance criteria",
            bullets(criteria),
            "",
            "_Written by JARVIS Forge from recorded test runs, file versions and review verdicts._",
            "",
        ]
    )


def handoff_markdown(
    title: str,
    requirements: str,
    test_command: str | None,
    milestones: list[dict[str, Any]],
    status: str,
) -> str:
    """HANDOFF.md: the supported interface for external coding agents (open the folder, read this)."""
    rows = "\n".join(
        f"| {m['position']} | {m['title']} | {m['status']} | {', '.join(m.get('remaining') or []) or '—'} |"
        for m in milestones
    )
    return f"""# Handoff: {title}

This project was built by JARVIS Forge. Any developer or coding tool (for example Claude Code or Google
Antigravity) can continue from this folder: there is no special API, only these files.

- **Build status:** {status}
- **Requirements:** see below; specification in `docs/SPEC.md`, architecture in `docs/ARCHITECTURE.md`
- **Run the tests:** `{test_command or "not decided yet"}`
- **Milestone reports:** `forge/checkpoints/`

| # | Milestone | Status | Open issues |
|---|---|---|---|
{rows}

## Requirements

{requirements}
"""

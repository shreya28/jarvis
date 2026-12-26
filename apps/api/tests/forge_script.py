"""TEST-ONLY script for JARVIS Forge role agents: a deterministic stand-in for a language model.

It builds a small temperature converter in two milestones. The first implementation has a deliberate bug
(Fahrenheit without the +32), so the first real test run fails, the Code Reviewer asks for changes and the
fix round corrects it: the build demonstrates the implement → test → review → fix → checkpoint loop.
Used by tests/test_forge.py (through FakeProviders) and by the E2E fake model server.

`forge_reply(system, task, tools_done)` returns ("say", text) or ("call", tool_name, arguments).
"""

from __future__ import annotations

import json
import re
from typing import Any

TEMPERATURE_BUGGY = (
    '"""Temperature conversion."""\n\n\n'
    "def c_to_f(celsius: float) -> float:\n    return celsius * 9 / 5\n\n\n"
    "def f_to_c(fahrenheit: float) -> float:\n    return (fahrenheit - 32) * 5 / 9\n"
)
TEMPERATURE = TEMPERATURE_BUGGY.replace("celsius * 9 / 5\n", "celsius * 9 / 5 + 32\n")
TEMPERATURE_TEST = (
    "from temperature import c_to_f, f_to_c\n\n\n"
    "def test_freezing_point() -> None:\n    assert c_to_f(0) == 32\n\n\n"
    "def test_boiling_point() -> None:\n    assert c_to_f(100) == 212\n\n\n"
    "def test_back_to_celsius() -> None:\n    assert f_to_c(212) == 100\n"
)
CLI = (
    '"""Command line: python cli.py 100 C → 212.0 F."""\n\n'
    "import sys\n\nfrom temperature import c_to_f, f_to_c\n\n\n"
    "def main(argv: list[str]) -> str:\n"
    "    value, unit = float(argv[0]), argv[1].upper()\n"
    '    return f"{c_to_f(value)} F" if unit == "C" else f"{f_to_c(value)} C"\n\n\n'
    'if __name__ == "__main__":\n    print(main(sys.argv[1:]))\n'
)
CLI_TEST = (
    "from cli import main\n\n\n"
    'def test_celsius_to_fahrenheit() -> None:\n    assert main(["100", "C"]) == "212.0 F"\n\n\n'
    'def test_fahrenheit_to_celsius() -> None:\n    assert main(["32", "f"]) == "0.0 C"\n'
)
PLAN = {
    "milestones": [
        {
            "title": "Conversion functions",
            "goal": "c_to_f and f_to_c in temperature.py",
            "roles": ["backend", "qa"],
            "acceptance": ["c_to_f(0) returns 32", "f_to_c(212) returns 100"],
        },
        {
            "title": "Command line",
            "goal": "cli.py converts a value and unit given as arguments",
            "roles": ["backend"],
            "acceptance": ["main(['100', 'C']) returns '212.0 F'"],
        },
    ],
    "test_command": "pytest -q -p no:cacheprovider",
}

Reply = tuple[str, str] | tuple[str, str, dict[str, Any]]


def result(summary: str, text: str = "") -> Reply:
    return ("say", json.dumps({"summary": summary, "result": text or summary, "handoff": ""}))


def role_of(system: str) -> str | None:
    found = re.match(r"You are the Forge ([A-Za-z ]+?) of JARVIS, a personal", system)
    return found.group(1) if found else None


def _criteria(task: str) -> list[str]:
    block = task.split("Acceptance criteria:", 1)[-1]
    return [line[2:].strip() for line in block.splitlines() if line.startswith("- ")][:6]


def forge_reply(system: str, task: str, tools_done: int) -> Reply | None:
    role = role_of(system)
    if role is None:
        return None
    stage = re.match(r"Forge stage: (\w+)", task)
    name = stage.group(1) if stage else ""
    milestone = 2 if ("Milestone 2 of" in task or "Milestone 2 (" in task) else 1
    if role == "Architect":
        if name == "specification":
            return result(
                "Specification written.",
                "# Temperature converter\n\n## Purpose\nConvert between Celsius and Fahrenheit.\n\n"
                "## Acceptance criteria\n- Correct conversions\n- A command line\n",
            )
        if name == "architecture":
            return result(
                "Architecture written.",
                "# Architecture\n\n- `temperature.py`: pure conversion functions\n- `cli.py`: argument "
                "parsing\n- `tests/`: pytest\n",
            )
        if name == "milestones":
            return ("say", json.dumps(PLAN))
        if name == "docs":
            if tools_done == 0:
                readme = (
                    "# Temperature converter\n\n`temperature.py` converts between Celsius and Fahrenheit"
                    + (
                        " and `cli.py` does it from the command line (`python cli.py 100 C`)"
                        if milestone == 2
                        else ""
                    )
                    + ".\n\nRun the tests with `pytest -q`.\n"
                )
                return ("call", "write_file", {"path": "README.md", "content": readme})
            return result("README updated.")
    if role == "DevOps Engineer":
        if tools_done == 0:
            return ("call", "write_file", {"path": "requirements.txt", "content": "pytest\n"})
        if tools_done == 1:
            return ("call", "write_file", {"path": "tests/__init__.py", "content": "# tests package\n"})
        if tools_done == 2:
            return ("call", "write_file", {"path": ".gitignore", "content": "__pycache__/\n.venv/\n"})
        return result("Project skeleton created.")
    if role == "Backend Engineer":
        if tools_done == 0:
            if milestone == 2:
                return ("call", "write_file", {"path": "cli.py", "content": CLI})
            content = TEMPERATURE if name == "fix" else TEMPERATURE_BUGGY
            return ("call", "write_file", {"path": "temperature.py", "content": content})
        return result("Fixed c_to_f." if name == "fix" else "Implemented the milestone.")
    if role == "QA Engineer":
        if name == "fix":
            return result("The tests are right; no change needed.")
        if tools_done == 0:
            path, content = (
                ("tests/test_cli.py", CLI_TEST)
                if milestone == 2
                else ("tests/test_temperature.py", TEMPERATURE_TEST)
            )
            return ("call", "write_file", {"path": path, "content": content})
        return result("Tests written.")
    if role == "Code Reviewer":
        passed = "→ succeeded" in task
        criteria = [{"criterion": c, "met": passed, "evidence": "tests"} for c in _criteria(task)]
        return (
            "say",
            json.dumps(
                {
                    "approved": passed,
                    "criteria": criteria,
                    "issues": [] if passed else ["c_to_f forgets to add 32."],
                    "notes": "Matches the criteria." if passed else "Fix the conversion.",
                }
            ),
        )
    if role == "Security Engineer":
        return (
            "say",
            json.dumps({"findings": [], "summary": "No security problems found in two small modules."}),
        )
    return result(f"{role} finished.")

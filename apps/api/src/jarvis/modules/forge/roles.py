"""The Forge roster: role agents for building software (ADR 0010).

They are ordinary `AgentSpec`s, so every tool call goes through the same permission gateway as the JARVIS
agents, but they live in their own roster: the 15 JARVIS agents stay as they are. Role agents can read and
write files in the build's project. None of them can delete files or run commands: Forge itself runs the
approved test command. The reviewer roles cannot write at all, so no agent reviews its own work.
"""

from __future__ import annotations

from jarvis.modules.agents.registry import AgentSpec
from jarvis.modules.llm.tools import TOOLS

_READ = ("list_files", "read_file", "search_files")
_WRITE = ("write_file", "replace_in_file")

FORGE_RULES = """You are part of JARVIS Forge, which builds software in one project folder, one milestone at a
time.
- Work only on the task you are given, in this project. Keep the code small, clear and typed.
- Read the files you need first (list_files, read_file). Write complete files with write_file.
- Put tests under tests/ (pytest unless the plan says otherwise); tests import code from the project root.
- Never invent test results: Forge runs the tests itself and tells you what happened.
- Never write secrets, keys, passwords or personal data into files; use environment variables.
- You cannot run commands or delete files. If something needs that, say so in your result."""


def _role(name: str, title: str, description: str, instructions: str, *, writes: bool = True) -> AgentSpec:
    return AgentSpec(
        name=f"forge-{name}",
        title=title,
        description=description,
        instructions=f"{instructions}\n\n{FORGE_RULES}",
        tools=(*_READ, *_WRITE) if writes else _READ,
        max_level=2 if writes else 1,
        status="live",
    )


ROLES: dict[str, AgentSpec] = {
    spec.name.removeprefix("forge-"): spec
    for spec in (
        _role(
            "architect",
            "Forge Architect",
            "Turns requirements into a specification, an architecture and milestones; keeps the README "
            "current.",
            "You turn the owner's requirements into a clear specification, a simple architecture and a short "
            "milestone plan, and you keep the project README accurate. Prefer the simplest design that meets "
            "the requirements.",
        ),
        _role(
            "frontend",
            "Forge Frontend Engineer",
            "Builds user interfaces: pages, components, styles, client logic.",
            "You build user interfaces: HTML, CSS, JavaScript/TypeScript and client logic. Keep them "
            "accessible.",
        ),
        _role(
            "backend",
            "Forge Backend Engineer",
            "Builds application logic, APIs and command-line tools.",
            "You build application logic, APIs and command-line tools. Validate inputs and handle errors.",
        ),
        _role(
            "database",
            "Forge Database Engineer",
            "Designs schemas, migrations and data access.",
            "You design data models, schemas, migrations and data access code. Use parameterised queries "
            "only.",
        ),
        _role(
            "ai",
            "Forge AI Engineer",
            "Builds AI features: prompts, model calls, evaluation.",
            "You build AI features: prompts, model calls behind an interface that tests can fake, and simple "
            "evaluations. Never hardcode API keys.",
        ),
        _role(
            "devops",
            "Forge DevOps Engineer",
            "Creates the project structure, configuration and run scripts.",
            "You create the project structure: folders, configuration, dependency lists, a .gitignore and "
            "run instructions. Do not write application features.",
        ),
        _role(
            "qa",
            "Forge QA Engineer",
            "Writes and maintains the automated tests for each milestone.",
            "You write automated tests that check the milestone's acceptance criteria, including edge cases "
            "and invalid input. Test behaviour, not implementation details.",
        ),
        _role(
            "security",
            "Forge Security Engineer",
            "Reviews the finished project for security problems.",
            "You review code for security problems: injection, unsafe input handling, secrets in code, "
            "unsafe file or network access, missing validation. Report only problems you can point to in "
            "the code.",
            writes=False,
        ),
        _role(
            "reviewer",
            "Forge Code Reviewer",
            "Reviews each milestone against its acceptance criteria and the real test results.",
            "You review a milestone: read the changed files, compare them with each acceptance criterion and "
            "look at the real test output you are given. You never approve work whose tests failed.",
            writes=False,
        ),
    )
}

IMPLEMENTERS = ("frontend", "backend", "database", "ai", "devops", "qa")

if any(t not in TOOLS for spec in ROLES.values() for t in spec.tools):  # pragma: no cover - import-time guard
    raise RuntimeError("A Forge role uses an unknown tool.")


def role(name: str) -> AgentSpec:
    return ROLES[name]

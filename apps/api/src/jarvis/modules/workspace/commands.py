"""The workspace command runner: an allow-list, never a shell (ADR 0009 §4).

A command line is split into arguments and checked against a short list of programs. It runs without a
shell (no pipes, redirection, chaining or variable expansion), in the project folder, with a minimal
environment that holds no JARVIS settings or API keys, a timeout, and an output cap; on timeout the whole
process tree is killed. Afterwards the folder is re-scanned so every file the command changed appears in the
project history with actor "command".

This is not a sandbox: `python` and `node` run the project's code with the owner's own account.
"""

from __future__ import annotations

import asyncio
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from jarvis.core.logging import get_logger
from jarvis.modules.workspace import events
from jarvis.modules.workspace.models import CommandRun, WorkspaceProject
from jarvis.modules.workspace.paths import PathError, clean_path, project_dir, resolve, walk

log = get_logger(__name__)

MAX_OUTPUT = 256 * 1024
MAX_COMMAND = 500
MAX_RUNNING_PER_PROJECT = 2
_FORBIDDEN_CHARS = set("|&;<>`$%^\n\r")
GIT_SUBCOMMANDS = frozenset(
    {
        "init",
        "status",
        "diff",
        "log",
        "add",
        "commit",
        "show",
        "branch",
        "checkout",
        "restore",
        "rm",
        "mv",
        "switch",
    }
)
_GIT_BAD_OPTIONS = (
    "--output",
    "--exec",
    "--upload-pack",
    "--receive-pack",
    "--git-dir",
    "--work-tree",
    "--config",
)
_ENV_KEEP = (
    "PATH",
    "PATHEXT",
    "SYSTEMROOT",
    "SYSTEMDRIVE",
    "WINDIR",
    "COMSPEC",
    "TEMP",
    "TMP",
    "HOME",
    "USERPROFILE",
    "APPDATA",
    "LOCALAPPDATA",
    "HOMEDRIVE",
    "HOMEPATH",
    "NUMBER_OF_PROCESSORS",
    "PROCESSOR_ARCHITECTURE",
    "LANG",
    "LC_ALL",
    "TZ",
)
_running: dict[uuid.UUID, int] = {}

HELP = (
    "Allowed: python …, pytest …, node …, npm test, npm run <script>, git "
    + "|".join(sorted(GIT_SUBCOMMANDS))
    + " …, and ls, cat, pwd. No pipes, redirection or chaining."
)


class CommandRefused(ValueError):
    """The command is not allowed; the message says why in plain words."""


@dataclass(slots=True)
class Plan:
    """What will actually run: either a builtin or an argument vector."""

    display: str
    argv: list[str] = field(default_factory=list)
    builtin: str | None = None
    builtin_arg: str | None = None


@dataclass(frozen=True, slots=True)
class RunnerConfig:
    root: Path
    python: str | None = None
    timeout: int = 60


def parse(command: str, config: RunnerConfig) -> Plan:
    text = command.strip()
    if not text:
        raise CommandRefused("Type a command.")
    if len(text) > MAX_COMMAND:
        raise CommandRefused("That command is too long.")
    if any(ch in _FORBIDDEN_CHARS for ch in text):
        raise CommandRefused("Pipes, redirection, chaining and variables are not supported. " + HELP)
    try:
        args = shlex.split(text, posix=True)
    except ValueError as exc:
        raise CommandRefused(f"Could not read that command: {exc}.") from exc
    program, rest = args[0], args[1:]
    for arg in rest:
        if (
            os.path.isabs(arg)
            or arg.startswith(("/", "\\"))  # absolute on any platform, not only this one
            or re.match(r"^[A-Za-z]:", arg) is not None  # drive letters, also when running on Linux
            or arg.startswith("..")
            or "/../" in arg.replace("\\", "/")
            or arg.startswith("~")
        ):
            raise CommandRefused("Arguments must stay inside the project (no absolute paths or ..).")
    python = config.python or sys.executable
    if program in ("ls", "dir", "cat", "type", "pwd"):
        name = {"dir": "ls", "type": "cat"}.get(program, program)
        if len(rest) > 1:
            raise CommandRefused(f"{program} takes at most one path.")
        if name == "cat" and not rest:
            raise CommandRefused("cat needs a file path.")
        return Plan(text, builtin=name, builtin_arg=rest[0] if rest else None)
    if program in ("python", "python3", "py"):
        return Plan(text, [python, *rest])
    if program == "pytest":
        return Plan(text, [python, "-m", "pytest", *rest])
    if program == "node":
        node = shutil.which("node")
        if node is None:
            raise CommandRefused("Node.js is not installed on this computer.")
        return Plan(text, [node, *rest])
    if program == "npm":
        if not rest or not (rest[0] == "test" or (rest[0] == "run" and len(rest) >= 2)):
            raise CommandRefused("Only “npm test” and “npm run <script>” are allowed (no installs).")
        node = shutil.which("node")
        cli = Path(node).parent / "node_modules" / "npm" / "bin" / "npm-cli.js" if node else None
        if node is None or cli is None or not cli.is_file():
            raise CommandRefused("npm is not installed on this computer.")
        return Plan(text, [node, str(cli), *rest])
    if program == "git":
        if not rest or rest[0] not in GIT_SUBCOMMANDS:
            raise CommandRefused(
                "Allowed git commands: "
                + ", ".join(sorted(GIT_SUBCOMMANDS))
                + ". No remotes, push, pull or clone."
            )
        if any(a.startswith(_GIT_BAD_OPTIONS) or a == "-C" or a == "-c" for a in rest):
            raise CommandRefused("That git option is not allowed in the workspace.")
        git = shutil.which("git")
        if git is None:
            raise CommandRefused("Git is not installed on this computer.")
        return Plan(text, [git, *rest])
    raise CommandRefused(f"“{program}” is not an allowed command. " + HELP)


def minimal_env(config: RunnerConfig) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k.upper() in _ENV_KEEP}
    env.update(
        {
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUNBUFFERED": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            "NO_COLOR": "1",
            "FORCE_COLOR": "0",
            "CI": "1",
            # Git must never find a repository above the project (e.g. the JARVIS repo itself).
            "GIT_CEILING_DIRECTORIES": str(config.root.resolve()),
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_AUTHOR_NAME": "JARVIS workspace",
            "GIT_AUTHOR_EMAIL": "workspace@jarvis.local",
            "GIT_COMMITTER_NAME": "JARVIS workspace",
            "GIT_COMMITTER_EMAIL": "workspace@jarvis.local",
        }
    )
    if config.python is None:
        # JARVIS's own interpreter carries JARVIS's test plugins; they do not belong in the owner's project
        # (and loading them made a one-test run take ~30 s instead of ~2 s on this kind of PC).
        env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    return env


def _kill_tree(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(  # noqa: S603 - fixed arguments, our own child's pid
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],  # noqa: S607
                capture_output=True,
                timeout=10,
                check=False,
            )
        else:
            os.killpg(proc.pid, getattr(signal, "SIGKILL", signal.SIGTERM))  # type: ignore[attr-defined,unused-ignore]
    except (OSError, subprocess.SubprocessError):
        proc.kill()


def _run_blocking(
    argv: list[str], cwd: Path, env: dict[str, str], timeout: int, on_line: Callable[[str], None]
) -> tuple[int | None, bool, str, bool]:
    """(exit code, timed out, output, truncated). Runs in a worker thread."""
    kwargs: dict[str, object] = {}
    if sys.platform == "win32":  # sys.platform (not os.name) so type checkers on Linux skip this branch
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    else:
        kwargs["start_new_session"] = True
    proc = subprocess.Popen(  # noqa: S603 - argv comes from parse(): an allow-listed program, no shell
        argv,
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        **kwargs,  # type: ignore[call-overload]
    )
    timed_out = threading.Event()

    def expire() -> None:
        timed_out.set()
        _kill_tree(proc)

    timer = threading.Timer(timeout, expire)
    timer.daemon = True
    timer.start()
    chunks: list[str] = []
    size = 0
    truncated = False
    try:
        if proc.stdout is None:  # pragma: no cover - stdout is always a pipe here
            raise OSError("no output pipe")
        for raw in iter(proc.stdout.readline, b""):
            line = raw.decode("utf-8", errors="replace")
            if size < MAX_OUTPUT:
                part = line[: MAX_OUTPUT - size]
                chunks.append(part)
                size += len(part)
                on_line(part)
                if len(part) < len(line):
                    truncated = True
            else:
                truncated = True
        code = proc.wait()
    finally:
        timer.cancel()
        _kill_tree(proc)
    return (None if timed_out.is_set() else code), timed_out.is_set(), "".join(chunks), truncated


def _builtin(plan: Plan, base: Path) -> tuple[int, str]:
    if plan.builtin == "pwd":
        return 0, "/\n"
    try:
        rel = clean_path(plan.builtin_arg) if plan.builtin_arg not in (None, ".", "./") else ""
        target = resolve(base, rel) if rel else base
    except PathError as exc:
        return 1, f"{exc}\n"
    if plan.builtin == "ls":
        if target.is_file():
            return 0, f"{rel}\n"
        if not target.is_dir():
            return 1, f"{rel or '.'}: no such folder\n"
        prefix = f"{rel}/" if rel else ""
        names = sorted(
            {
                r[len(prefix) :].split("/")[0] + ("/" if "/" in r[len(prefix) :] else "")
                for r, _ in walk(base)
                if r.startswith(prefix)
            }
        )
        return 0, "".join(f"{n}\n" for n in names) or "(empty)\n"
    if not target.is_file():
        return 1, f"{rel}: no such file\n"
    data = target.read_bytes()[:MAX_OUTPUT]
    return 0, data.decode("utf-8", errors="replace")


async def create(
    session: AsyncSession,
    project: WorkspaceProject,
    command: str,
    config: RunnerConfig,
    *,
    actor: str,
    run_id: uuid.UUID | None = None,
) -> tuple[CommandRun, Plan | None]:
    """Record the command (refused ones too, so the timeline is complete). Returns the plan if it may run."""
    plan: Plan | None
    try:
        plan = parse(command, config)
        error = None
    except CommandRefused as exc:
        plan, error = None, str(exc)
    if plan is not None and plan.builtin is None and _running.get(project.id, 0) >= MAX_RUNNING_PER_PROJECT:
        plan, error = (
            None,
            f"{MAX_RUNNING_PER_PROJECT} commands are already running in this project. Wait for one.",
        )
    row = CommandRun(
        project_id=project.id,
        command=command.strip()[:MAX_COMMAND],
        actor=actor[:40],
        run_id=run_id,
        status="running" if plan else "refused",
        output="" if plan else (error or "") + "\n",
        finished_at=None if plan else datetime.now(UTC),
    )
    session.add(row)
    await session.flush()
    return row, plan


async def execute(
    session: AsyncSession, project: WorkspaceProject, row: CommandRun, plan: Plan, config: RunnerConfig
) -> CommandRun:
    """Run a created command to completion, streaming output as events, then record changed files."""
    from jarvis.modules.workspace.service import rescan

    base = project_dir(config.root, project.id)
    base.mkdir(parents=True, exist_ok=True)
    await events.emit(project.id, "command_started", id=str(row.id), command=row.command, actor=row.actor)
    started = time.monotonic()
    code: int | None
    if plan.builtin is not None:
        code, output = _builtin(plan, base)
        timed_out, truncated = False, False
        await events.emit(project.id, "command_output", id=str(row.id), text=output)
    else:
        loop = asyncio.get_running_loop()
        pending: list[str] = []
        lock = threading.Lock()

        def on_line(line: str) -> None:
            with lock:
                pending.append(line)

        async def pump(stop: asyncio.Event) -> None:
            while True:
                stopped = stop.is_set()
                with lock:
                    text = "".join(pending)
                    pending.clear()
                if text:
                    await events.emit(project.id, "command_output", id=str(row.id), text=text)
                if stopped:
                    return
                try:
                    await asyncio.wait_for(stop.wait(), timeout=0.25)
                except TimeoutError:
                    continue

        _running[project.id] = _running.get(project.id, 0) + 1
        stop = asyncio.Event()
        pumper = asyncio.create_task(pump(stop))
        try:
            code, timed_out, output, truncated = await loop.run_in_executor(
                None, _run_blocking, plan.argv, base, minimal_env(config), config.timeout, on_line
            )
        except OSError as exc:
            code, timed_out, output, truncated = (
                1,
                False,
                f"Could not start the command: {exc.strerror or exc}\n",
                False,
            )
        finally:
            stop.set()
            await pumper
            _running[project.id] = max(0, _running.get(project.id, 1) - 1)
    if timed_out:
        output += f"\n[Stopped after {config.timeout} s: the time limit for workspace commands.]\n"
    row.output = output
    row.truncated = truncated
    row.exit_code = code
    row.status = "timed_out" if timed_out else ("succeeded" if code == 0 else "failed")
    row.duration_ms = int((time.monotonic() - started) * 1000)
    row.finished_at = datetime.now(UTC)
    await session.flush()
    changed = (
        []
        if plan.builtin
        else await rescan(session, config.root, project, actor="command", command_id=row.id)
    )
    await session.commit()
    log.info(
        "workspace_command", status=row.status, exit_code=code, ms=row.duration_ms, files_changed=len(changed)
    )
    await events.emit(
        project.id,
        "command_finished",
        id=str(row.id),
        status=row.status,
        exit_code=code,
        files_changed=[v.path for v in changed],
    )
    return row

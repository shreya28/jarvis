"""Workspace file operations. Every change is versioned before it touches the disk (ADR 0009)."""

from __future__ import annotations

import asyncio
import difflib
import hashlib
import os
import shutil
import tempfile
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from jarvis.core.errors import Conflict, JarvisError, NotFound
from jarvis.modules.workspace import events
from jarvis.modules.workspace.merge import merge3
from jarvis.modules.workspace.models import CommandRun, FileVersion, WorkspaceProject
from jarvis.modules.workspace.paths import (
    MAX_FILE_BYTES,
    MAX_FILES,
    MAX_PROJECT_BYTES,
    PathError,
    clean_path,
    decode_text,
    language_of,
    project_dir,
    resolve,
    walk,
)

MAX_PROJECTS = 100
SEARCH_LIMIT = 50

_locks: dict[uuid.UUID, asyncio.Lock] = defaultdict(asyncio.Lock)


class WorkspaceError(JarvisError):
    status, code, title = 400, "workspace-error", "Workspace request refused"


class EditConflict(Conflict):
    """The file changed since the editor loaded it. Carries a three-way merge for the owner to review."""

    code = "edit-conflict"
    title = "The file changed while you were editing"

    def __init__(
        self, *, path: str, current_version: int, current: str, merged: str, conflicts: int, actor: str
    ):
        who = "an agent" if actor not in ("owner", "command", "external") else actor
        super().__init__(f"{path} was changed by {who} while you were editing it.")
        self.path = path
        self.current_version = current_version
        self.current = current
        self.merged = merged
        self.conflicts = conflicts
        self.actor = actor


@dataclass(slots=True)
class FileInfo:
    path: str
    size: int
    language: str
    version: int | None
    text: bool
    modified_at: datetime


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _now() -> datetime:
    return datetime.now(UTC)


def base_dir(root: Path, project: WorkspaceProject) -> Path:
    return project_dir(root, project.id)


# ---------------------------------------------------------------- projects


async def get_project(session: AsyncSession, user_id: uuid.UUID, project_id: uuid.UUID) -> WorkspaceProject:
    project = await session.get(WorkspaceProject, project_id)
    if project is None or project.user_id != user_id:
        raise NotFound("No such project.")
    return project


async def create_project(
    session: AsyncSession, root: Path, user_id: uuid.UUID, name: str, description: str, template: str
) -> WorkspaceProject:
    count = await session.scalar(
        select(func.count()).select_from(WorkspaceProject).where(WorkspaceProject.user_id == user_id)
    )
    if (count or 0) >= MAX_PROJECTS:
        raise WorkspaceError(f"You already have {MAX_PROJECTS} projects. Delete one first.")
    project = WorkspaceProject(user_id=user_id, name=name.strip(), description=description.strip())
    session.add(project)
    await session.flush()
    folder = base_dir(root, project)
    folder.mkdir(parents=True, exist_ok=True)
    for path, content in TEMPLATES.get(template, {}).items():
        await write_file(session, root, project, path, content.format(name=project.name), actor="owner")
    return project


async def delete_project(session: AsyncSession, root: Path, project: WorkspaceProject) -> None:
    folder = base_dir(root, project)
    await session.delete(project)
    await session.flush()
    if folder.is_dir():
        shutil.rmtree(folder, ignore_errors=True)


TEMPLATES: dict[str, dict[str, str]] = {
    "blank": {},
    "python": {
        "README.md": "# {name}\n\nDescribe what this project does.\n",
        "app.py": (
            'def main() -> None:\n    print("Hello from {name}")\n\n\n'
            'if __name__ == "__main__":\n    main()\n'
        ),
        "test_app.py": "from app import main\n\n\ndef test_main_runs() -> None:\n    main()\n",
    },
    "web": {
        "README.md": "# {name}\n\nOpen index.html in Preview.\n",
        "index.html": (
            '<!doctype html>\n<html lang="en">\n<head>\n  <meta charset="utf-8">\n  <title>{name}</title>\n'
            '  <link rel="stylesheet" href="style.css">\n</head>\n<body>\n  <h1>{name}</h1>\n'
            '  <p id="out">Loading…</p>\n  <script src="app.js"></script>\n</body>\n</html>\n'
        ),
        "style.css": "body {{ font-family: system-ui, sans-serif; margin: 2rem; }}\n",
        "app.js": 'document.getElementById("out").textContent = "Hello from {name}";\n',
    },
    "research": {
        "notes.md": "# {name}\n\n## Question\n\n## What we know\n\n## Open questions\n",
        "sources.md": "# Sources\n\nList each source with a link and what it supports.\n",
    },
}


# ---------------------------------------------------------------- reading


async def latest_versions(session: AsyncSession, project_id: uuid.UUID) -> dict[str, FileVersion]:
    rows = await session.execute(
        select(FileVersion)
        .ext(distinct_on(FileVersion.path))
        .where(FileVersion.project_id == project_id)
        .order_by(FileVersion.path, FileVersion.version.desc())
    )
    return {v.path: v for v in rows.scalars()}


async def list_files(session: AsyncSession, root: Path, project: WorkspaceProject) -> list[FileInfo]:
    latest = await latest_versions(session, project.id)
    out: list[FileInfo] = []
    for rel, path in walk(base_dir(root, project)):
        try:
            stat = path.stat()
        except OSError:
            continue
        version = latest.get(rel)
        out.append(
            FileInfo(
                path=rel,
                size=stat.st_size,
                language=language_of(rel),
                version=version.version if version is not None and not version.deleted else None,
                text=stat.st_size <= MAX_FILE_BYTES and _is_text(path),
                modified_at=datetime.fromtimestamp(stat.st_mtime, UTC),
            )
        )
    return out


def _is_text(path: Path) -> bool:
    try:
        with path.open("rb") as fh:
            return decode_text(fh.read(8192)) is not None or False
    except (OSError, UnicodeDecodeError):
        return False


def _read_disk(path: Path) -> str | None:
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if len(data) > MAX_FILE_BYTES:
        return None
    return decode_text(data)


async def read_file(
    session: AsyncSession, root: Path, project: WorkspaceProject, raw_path: str
) -> tuple[str, str, int]:
    """(path, content, version). Records edits made outside JARVIS first, so the version is honest."""
    rel = _clean(raw_path)
    target = _resolve(root, project, rel)
    if not target.is_file():
        raise NotFound(f"{rel} does not exist.")
    content = _read_disk(target)
    if content is None:
        raise WorkspaceError(f"{rel} is not a text file JARVIS can open (binary or over 1 MB).")
    latest = (await latest_versions(session, project.id)).get(rel)
    if latest is None or latest.deleted or latest.sha256 != _sha(content):
        latest = await _record(
            session, project, rel, content, actor="external", operation="edited" if latest else "created"
        )
    return rel, content, latest.version


def _clean(raw: str) -> str:
    try:
        return clean_path(raw)
    except PathError as exc:
        raise WorkspaceError(str(exc)) from exc


def _resolve(root: Path, project: WorkspaceProject, rel: str) -> Path:
    try:
        return resolve(base_dir(root, project), rel)
    except PathError as exc:
        raise WorkspaceError(str(exc)) from exc


# ---------------------------------------------------------------- writing


async def _record(
    session: AsyncSession,
    project: WorkspaceProject,
    rel: str,
    content: str,
    *,
    actor: str,
    operation: str,
    deleted: bool = False,
    run_id: uuid.UUID | None = None,
    command_id: uuid.UUID | None = None,
    note: str | None = None,
) -> FileVersion:
    current = await session.scalar(
        select(func.max(FileVersion.version)).where(
            FileVersion.project_id == project.id, FileVersion.path == rel
        )
    )
    row = FileVersion(
        project_id=project.id,
        path=rel,
        version=(current or 0) + 1,
        content=content,
        sha256=_sha(content),
        size=len(content.encode("utf-8")),
        deleted=deleted,
        operation=operation,
        actor=actor[:40],
        run_id=run_id,
        command_id=command_id,
        note=note,
    )
    session.add(row)
    project.updated_at = _now()
    await session.flush()
    return row


def _atomic_write(target: Path, content: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".jarvis-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(content)
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _check_limits(root: Path, project: WorkspaceProject, rel: str, content: str) -> None:
    size = len(content.encode("utf-8"))
    if size > MAX_FILE_BYTES:
        raise WorkspaceError("Files can be at most 1 MB.")
    if "\x00" in content:
        raise WorkspaceError("Only text files can be saved.")
    files = list(walk(base_dir(root, project)))
    existing = {r for r, _ in files}
    if rel not in existing and len(files) >= MAX_FILES:
        raise WorkspaceError(f"A project can hold at most {MAX_FILES} files.")
    total = 0
    for r, p in files:
        if r != rel:
            try:
                total += p.stat().st_size
            except OSError:
                continue
    if total + size > MAX_PROJECT_BYTES:
        raise WorkspaceError("This project would exceed 50 MB.")


async def write_file(
    session: AsyncSession,
    root: Path,
    project: WorkspaceProject,
    raw_path: str,
    content: str,
    *,
    actor: str,
    base_version: int | None = None,
    must_not_exist: bool = False,
    run_id: uuid.UUID | None = None,
) -> FileVersion:
    """Create or replace a file. With `base_version`, refuse with an EditConflict (carrying a three-way
    merge) if the file moved on since that version."""
    rel = _clean(raw_path)
    target = _resolve(root, project, rel)
    async with _locks[project.id]:
        if target.exists() and not target.is_file():
            raise WorkspaceError(f"{rel} is a folder.")
        latest = (await latest_versions(session, project.id)).get(rel)
        on_disk = _read_disk(target) if target.is_file() else None
        if target.is_file() and on_disk is None:
            raise WorkspaceError(f"{rel} is a binary or oversized file; JARVIS will not overwrite it.")
        if must_not_exist and on_disk is not None:
            raise Conflict(f"{rel} already exists.")
        # An edit made outside JARVIS becomes a version first, so nothing is silently lost.
        if on_disk is not None and (latest is None or latest.deleted or latest.sha256 != _sha(on_disk)):
            latest = await _record(
                session, project, rel, on_disk, actor="external", operation="edited" if latest else "created"
            )
        if (
            base_version is not None
            and latest is not None
            and not latest.deleted
            and latest.version != base_version
        ):
            base_row = await session.scalar(
                select(FileVersion).where(
                    FileVersion.project_id == project.id,
                    FileVersion.path == rel,
                    FileVersion.version == base_version,
                )
            )
            merged = merge3(
                base_row.content if base_row else "", content, latest.content, theirs_label=latest.actor
            )
            raise EditConflict(
                path=rel,
                current_version=latest.version,
                current=latest.content,
                merged=merged.text,
                conflicts=merged.conflicts,
                actor=latest.actor,
            )
        if latest is not None and not latest.deleted and latest.sha256 == _sha(content):
            return latest  # nothing changed
        _check_limits(root, project, rel, content)
        operation = "edited" if on_disk is not None else "created"
        row = await _record(session, project, rel, content, actor=actor, operation=operation, run_id=run_id)
        _atomic_write(target, content)
    await events.emit(
        project.id, "file_changed", path=rel, version=row.version, actor=actor, operation=operation
    )
    return row


async def delete_file(
    session: AsyncSession,
    root: Path,
    project: WorkspaceProject,
    raw_path: str,
    *,
    actor: str,
    run_id: uuid.UUID | None = None,
) -> FileVersion:
    rel = _clean(raw_path)
    target = _resolve(root, project, rel)
    async with _locks[project.id]:
        if not target.is_file():
            raise NotFound(f"{rel} does not exist.")
        content = _read_disk(target)
        if content is None:
            raise WorkspaceError(f"{rel} is a binary or oversized file; delete it outside JARVIS.")
        row = await _record(
            session, project, rel, content, actor=actor, operation="deleted", deleted=True, run_id=run_id
        )
        target.unlink()
        _prune_empty(base_dir(root, project), target.parent)
    await events.emit(
        project.id, "file_changed", path=rel, version=row.version, actor=actor, operation="deleted"
    )
    return row


def _prune_empty(base: Path, folder: Path) -> None:
    while folder != base and folder.is_relative_to(base):
        try:
            folder.rmdir()
        except OSError:
            return
        folder = folder.parent


async def rename_file(
    session: AsyncSession, root: Path, project: WorkspaceProject, old: str, new: str, *, actor: str
) -> FileVersion:
    src = _clean(old)
    dst = _clean(new)
    if src == dst:
        raise WorkspaceError("The new name is the same as the old one.")
    _, content, _ = await read_file(session, root, project, src)
    if _resolve(root, project, dst).exists():
        raise Conflict(f"{dst} already exists.")
    row = await write_file(session, root, project, dst, content, actor=actor, must_not_exist=True)
    row.note = f"renamed from {src}"
    await delete_file(session, root, project, src, actor=actor)
    return row


async def restore_version(
    session: AsyncSession, root: Path, project: WorkspaceProject, raw_path: str, version: int, *, actor: str
) -> FileVersion:
    rel = _clean(raw_path)
    old = await session.scalar(
        select(FileVersion).where(
            FileVersion.project_id == project.id, FileVersion.path == rel, FileVersion.version == version
        )
    )
    if old is None:
        raise NotFound("No such version.")
    row = await write_file(session, root, project, rel, old.content, actor=actor)
    if row.version != version:
        row.operation = "restored"
        row.note = f"restored version {version}"
    return row


async def rescan(
    session: AsyncSession,
    root: Path,
    project: WorkspaceProject,
    *,
    actor: str = "external",
    command_id: uuid.UUID | None = None,
) -> list[FileVersion]:
    """Record changes made to the folder outside JARVIS (by a command, an editor, git…)."""
    changed: list[FileVersion] = []
    async with _locks[project.id]:
        latest = await latest_versions(session, project.id)
        seen: set[str] = set()
        for rel, path in walk(base_dir(root, project)):
            seen.add(rel)
            try:
                clean_path(rel)
            except PathError:
                continue
            content = _read_disk(path)
            if content is None:
                continue
            prev = latest.get(rel)
            if prev is None or prev.deleted or prev.sha256 != _sha(content):
                op = "created" if prev is None or prev.deleted else "edited"
                changed.append(
                    await _record(
                        session, project, rel, content, actor=actor, operation=op, command_id=command_id
                    )
                )
        for rel, prev in latest.items():
            if rel not in seen and not prev.deleted:
                changed.append(
                    await _record(
                        session,
                        project,
                        rel,
                        prev.content,
                        actor=actor,
                        operation="deleted",
                        deleted=True,
                        command_id=command_id,
                    )
                )
    for row in changed:
        await events.emit(
            project.id,
            "file_changed",
            path=row.path,
            version=row.version,
            actor=actor,
            operation=row.operation,
        )
    return changed


# ---------------------------------------------------------------- search, history, timeline


def search(root: Path, project: WorkspaceProject, query: str) -> list[dict[str, Any]]:
    needle = query.strip().lower()
    if len(needle) < 2:
        raise WorkspaceError("Search for at least 2 characters.")
    hits: list[dict[str, Any]] = []
    for rel, path in walk(base_dir(root, project)):
        content = _read_disk(path)
        if content is None:
            continue
        for number, line in enumerate(content.splitlines(), start=1):
            if needle in line.lower():
                hits.append({"path": rel, "line": number, "text": line.strip()[:200]})
                if len(hits) >= SEARCH_LIMIT:
                    return hits
    return hits


async def history(session: AsyncSession, project: WorkspaceProject, raw_path: str) -> list[FileVersion]:
    rel = _clean(raw_path)
    rows = await session.execute(
        select(FileVersion)
        .where(FileVersion.project_id == project.id, FileVersion.path == rel)
        .order_by(FileVersion.version.desc())
        .limit(200)
    )
    return list(rows.scalars())


async def diff(
    session: AsyncSession, project: WorkspaceProject, raw_path: str, version: int
) -> dict[str, Any]:
    rel = _clean(raw_path)
    rows = list(
        (
            await session.execute(
                select(FileVersion)
                .where(
                    FileVersion.project_id == project.id,
                    FileVersion.path == rel,
                    FileVersion.version <= version,
                )
                .order_by(FileVersion.version.desc())
                .limit(2)
            )
        ).scalars()
    )
    if not rows or rows[0].version != version:
        raise NotFound("No such version.")
    new = rows[0]
    old = rows[1] if len(rows) > 1 else None
    before = "" if old is None or old.deleted else old.content
    after = "" if new.deleted else new.content
    lines = difflib.unified_diff(
        before.splitlines(keepends=True),
        after.splitlines(keepends=True),
        fromfile=f"{rel} (v{old.version})" if old else "(new file)",
        tofile=f"{rel} (v{new.version})" if not new.deleted else "(deleted)",
    )
    text = "".join(lines)
    added = sum(1 for line in text.splitlines() if line.startswith("+") and not line.startswith("+++"))
    removed = sum(1 for line in text.splitlines() if line.startswith("-") and not line.startswith("---"))
    return {"path": rel, "version": version, "diff": text, "added": added, "removed": removed}


async def timeline(
    session: AsyncSession, project: WorkspaceProject, limit: int = 100
) -> list[dict[str, Any]]:
    from jarvis.modules.agents.models import AgentRun

    items: list[dict[str, Any]] = []
    versions = await session.execute(
        select(FileVersion)
        .where(FileVersion.project_id == project.id)
        .order_by(FileVersion.created_at.desc())
        .limit(limit)
    )
    for v in versions.scalars():
        items.append(
            {
                "kind": "file",
                "at": v.created_at,
                "actor": v.actor,
                "path": v.path,
                "version": v.version,
                "operation": v.operation,
                "note": v.note,
                "run_id": v.run_id,
                "command_id": v.command_id,
            }
        )
    commands = await session.execute(
        select(CommandRun)
        .where(CommandRun.project_id == project.id)
        .order_by(CommandRun.created_at.desc())
        .limit(limit)
    )
    for c in commands.scalars():
        items.append(
            {
                "kind": "command",
                "at": c.created_at,
                "actor": c.actor,
                "command": c.command,
                "status": c.status,
                "exit_code": c.exit_code,
                "id": c.id,
                "run_id": c.run_id,
            }
        )
    runs = await session.execute(
        select(AgentRun)
        .where(AgentRun.project_id == project.id)
        .order_by(AgentRun.created_at.desc())
        .limit(limit)
    )
    for r in runs.scalars():
        items.append(
            {
                "kind": "run",
                "at": r.created_at,
                "actor": "owner",
                "goal": r.goal,
                "status": r.status,
                "id": r.id,
            }
        )
    items.sort(key=lambda i: i["at"], reverse=True)
    return items[:limit]


def project_summary(root: Path, project: WorkspaceProject, max_files: int = 60) -> str:
    """Short text given to agents so they know the project they are working in."""
    files = [rel for rel, _ in walk(base_dir(root, project))]
    listing = "\n".join(f"- {f}" for f in files[:max_files]) or "(no files yet)"
    more = f"\n…and {len(files) - max_files} more" if len(files) > max_files else ""
    return f"Workspace project “{project.name}”. {project.description}\nFiles:\n{listing}{more}"

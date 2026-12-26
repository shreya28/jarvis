"""Safe paths inside a project folder, and the limits every write must respect.

Paths are stored and shown POSIX-style and relative ("src/app.py"). Anything that could escape the project
folder (absolute paths, drive letters, "..", symlinks or junctions on the way) is refused, as are reserved
Windows device names and hidden segments.
"""

from __future__ import annotations

import os
import re
import uuid
from collections.abc import Iterator
from pathlib import Path, PurePosixPath

MAX_FILE_BYTES = 1024 * 1024
MAX_FILES = 2000
MAX_PROJECT_BYTES = 50 * 1024 * 1024
MAX_PATH_LENGTH = 400
MAX_DEPTH = 12

# Folders that are never listed, versioned or searched (dependencies, caches, VCS internals).
IGNORED_DIRS = frozenset(
    {
        ".git",
        "node_modules",
        "__pycache__",
        ".venv",
        "venv",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".next",
        "dist",
        "build",
        ".idea",
        ".vscode",
    }
)
_RESERVED = frozenset(
    {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
)
_SEGMENT = re.compile(r"^[A-Za-z0-9_\-. ()+@=,]+$")


class PathError(ValueError):
    """A path the workspace refuses; the message is safe to show to the owner."""


def clean_path(raw: str) -> str:
    """Normalise a user- or agent-supplied path to "a/b/c.txt", or raise PathError."""
    text = (raw or "").strip().replace("\\", "/")
    if not text:
        raise PathError("A file path is required.")
    if len(text) > MAX_PATH_LENGTH:
        raise PathError("That path is too long.")
    if text.startswith("/") or re.match(r"^[A-Za-z]:", text) or text.startswith("~"):
        raise PathError("Use a path inside the project, like src/app.py.")
    parts = [p for p in PurePosixPath(text).parts if p not in ("", ".")]
    if not parts:
        raise PathError("A file path is required.")
    if len(parts) > MAX_DEPTH:
        raise PathError("That path has too many folders.")
    for part in parts:
        if part == "..":
            raise PathError("Paths cannot go outside the project.")
        if part.startswith("."):
            raise PathError(f"Hidden names like “{part}” are not allowed.")
        if part.endswith((" ", ".")) or not _SEGMENT.match(part):
            raise PathError(f"“{part}” contains characters that are not allowed in a file name.")
        if part.split(".")[0].lower() in _RESERVED:
            raise PathError(f"“{part}” is a reserved name on Windows.")
        if part in IGNORED_DIRS:
            raise PathError(f"“{part}” is a folder JARVIS does not manage.")
    return "/".join(parts)


def project_dir(root: Path, project_id: uuid.UUID) -> Path:
    return root / str(project_id)


def resolve(base: Path, rel: str) -> Path:
    """Absolute path for a cleaned relative path, refusing symlinks/junctions anywhere on the way."""
    target = base.joinpath(*rel.split("/"))
    current = base
    for part in rel.split("/"):
        current = current / part
        if current.is_symlink() or _is_junction(current):
            raise PathError("Links to other places are not allowed in a project.")
    resolved = target.resolve(strict=False)
    if not resolved.is_relative_to(base.resolve()):
        raise PathError("Paths cannot go outside the project.")
    return target


def _is_junction(p: Path) -> bool:
    is_junction = getattr(os.path, "isjunction", None)  # Python 3.12+
    if is_junction is not None:
        return bool(is_junction(p))
    try:
        attributes = int(getattr(os.lstat(p), "st_file_attributes", 0))
    except OSError:
        return False
    return bool(attributes & 0x400)  # FILE_ATTRIBUTE_REPARSE_POINT (junctions, symlinks)


def walk(base: Path) -> Iterator[tuple[str, Path]]:
    """Every managed file in the project as (relative posix path, absolute path); no symlinks followed."""
    if not base.is_dir():
        return
    stack = [base]
    while stack:
        folder = stack.pop()
        try:
            entries = sorted(os.scandir(folder), key=lambda e: e.name)
        except OSError:
            continue
        for entry in entries:
            if entry.is_symlink() or entry.name.startswith("."):
                continue
            path = Path(entry.path)
            if entry.is_dir(follow_symlinks=False):
                if entry.name not in IGNORED_DIRS and not _is_junction(path):
                    stack.append(path)
            elif entry.is_file(follow_symlinks=False):
                yield path.relative_to(base).as_posix(), path


def decode_text(data: bytes) -> str | None:
    """UTF-8 text without NUL bytes, or None for binary files."""
    if b"\x00" in data[:8192]:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


LANGUAGES = {
    ".py": "python",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".json": "json",
    ".md": "markdown",
    ".markdown": "markdown",
    ".html": "html",
    ".htm": "html",
    ".css": "css",
    ".txt": "text",
    ".toml": "toml",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".sql": "sql",
    ".sh": "shell",
    ".ps1": "powershell",
    ".csv": "csv",
}


def language_of(path: str) -> str:
    return LANGUAGES.get(PurePosixPath(path).suffix.lower(), "text")

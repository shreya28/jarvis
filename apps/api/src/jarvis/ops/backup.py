"""Database backups with a tested restore.

    python -m jarvis.ops.backup create [--keep 14]   # dump + manifest (+ copy, if configured)
    python -m jarvis.ops.backup verify [FILE]         # checksum + readable archive
    python -m jarvis.ops.backup restore-check [FILE]  # restore into a scratch database, compare row counts
    python -m jarvis.ops.backup list

Backups are PostgreSQL custom-format dumps (`pg_dump -Fc`) written to JARVIS_BACKUP_DIR (default
`backups/` at the repo root, git-ignored), each with a JSON manifest holding its SHA-256, size, schema
revision and per-table row counts.

- With JARVIS_BACKUP_PASSPHRASE set, the dump is encrypted (AES-256-GCM, scrypt key) before it touches
  the disk: `.dump.jenc`. Keep the passphrase somewhere safe; a lost passphrase means a lost backup.
- With JARVIS_BACKUP_COPY_DIR set (e.g. an external drive), each backup is copied there too.
- Off-site copies (the third leg of 3-2-1) are the owner's choice of location and are not automated.

pg_dump / pg_restore run inside the database container (JARVIS_DB_CONTAINER, default jarvis-postgres),
so nothing needs to be installed on the host. Restoring over the live database is deliberately not
offered here: restore-check only ever writes to a scratch database it creates and drops.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from jarvis.core.config import get_settings
from jarvis.modules.memory import archive

REPO_ROOT = Path(__file__).resolve().parents[5]
SCRATCH_DB = "jarvis_restore_check"
COUNT_TABLES = (
    "users",
    "conversations",
    "messages",
    "memory_items",
    "memory_versions",
    "memory_embeddings",
    "procedures",
    "audit_events",
    "user_settings",
)


class BackupError(Exception):
    pass


def backup_dir() -> Path:
    return Path(os.environ.get("JARVIS_BACKUP_DIR") or REPO_ROOT / "backups")


def _container() -> str:
    return os.environ.get("JARVIS_DB_CONTAINER", "jarvis-postgres")


def _db(url: str | None = None) -> tuple[str, str, str]:
    """(sqlalchemy url, user, database name) of the database to back up (default: the live one)."""
    url = url or get_settings().database_url.get_secret_value()
    u = make_url(url)
    if not u.username or not u.database:
        raise BackupError("JARVIS_DATABASE_URL needs a user and a database name")
    return url, u.username, u.database


def _docker(args: list[str], *, stdin: bytes | None = None) -> bytes:
    if shutil.which("docker") is None:
        raise BackupError("docker is not on PATH; start Docker Desktop first")
    cmd = ["docker", "exec", "-i", _container(), *args]
    proc = subprocess.run(cmd, input=stdin, capture_output=True, check=False)  # noqa: S603 - fixed argv
    if proc.returncode != 0:
        raise BackupError(f"{args[0]} failed: {proc.stderr.decode(errors='replace').strip()[:500]}")
    return proc.stdout


def _row_counts(url: str) -> dict[str, int]:
    engine = create_engine(url)
    counts: dict[str, int] = {}
    with engine.connect() as conn:
        existing = set(
            conn.execute(text("select tablename from pg_tables where schemaname='public'")).scalars()
        )
        for table in COUNT_TABLES:
            if table in existing:
                counts[table] = int(conn.execute(text(f'select count(*) from "{table}"')).scalar_one())  # noqa: S608
        revision = conn.execute(text("select version_num from alembic_version")).scalar_one_or_none()
    engine.dispose()
    counts["_revision"] = revision  # type: ignore[assignment]
    return counts


def _manifest_path(dump: Path) -> Path:
    return dump.with_name(dump.name + ".json")


def _read_dump(path: Path) -> bytes:
    data = path.read_bytes()
    if path.suffix == ".jenc":
        passphrase = os.environ.get("JARVIS_BACKUP_PASSPHRASE")
        if not passphrase:
            raise BackupError("This backup is encrypted; set JARVIS_BACKUP_PASSPHRASE to read it")
        data = archive.decrypt(data, passphrase)
    return data


def create(keep: int | None = None, *, url: str | None = None) -> Path:
    url, user, dbname = _db(url)
    counts = _row_counts(url)
    revision = counts.pop("_revision")
    dump = _docker(["pg_dump", "-U", user, "-d", dbname, "-Fc", "--no-owner"])
    if not dump.startswith(b"PGDMP"):
        raise BackupError("pg_dump produced no archive")
    passphrase = os.environ.get("JARVIS_BACKUP_PASSPHRASE")
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    folder = backup_dir()
    folder.mkdir(parents=True, exist_ok=True)
    name = f"jarvis-{dbname}-{stamp}.dump" + (".jenc" if passphrase else "")
    payload = archive.encrypt(dump, passphrase) if passphrase else dump
    path = folder / name
    path.write_bytes(payload)
    manifest = {
        "file": name,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "database": dbname,
        "schema_revision": revision,
        "encrypted": bool(passphrase),
        "bytes": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest(),
        "dump_sha256": hashlib.sha256(dump).hexdigest(),
        "row_counts": counts,
    }
    _manifest_path(path).write_text(json.dumps(manifest, indent=2))
    copy_dir = os.environ.get("JARVIS_BACKUP_COPY_DIR")
    if copy_dir:
        target = Path(copy_dir)
        target.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target / path.name)
        shutil.copy2(_manifest_path(path), target / _manifest_path(path).name)
    if keep is not None:
        prune(keep)
    return path


def backups() -> list[Path]:
    folder = backup_dir()
    if not folder.exists():
        return []
    return sorted(
        p for p in folder.iterdir() if p.name.startswith("jarvis-") and p.suffix in (".dump", ".jenc")
    )


def prune(keep: int) -> list[Path]:
    """Delete all but the newest `keep` backups made by this tool (local folder only, never the copy)."""
    if keep < 1:
        raise BackupError("--keep must be at least 1")
    removed = []
    for old in backups()[:-keep]:
        old.unlink()
        _manifest_path(old).unlink(missing_ok=True)
        removed.append(old)
    return removed


def _latest() -> Path:
    found = backups()
    if not found:
        raise BackupError(f"No backups in {backup_dir()}")
    return found[-1]


def verify(path: Path | None = None) -> dict[str, Any]:
    path = path or _latest()
    manifest = json.loads(_manifest_path(path).read_text())
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != manifest["sha256"] or len(raw) != manifest["bytes"]:
        raise BackupError(f"{path.name}: checksum mismatch, the file is damaged")
    dump = _read_dump(path)
    if hashlib.sha256(dump).hexdigest() != manifest["dump_sha256"]:
        raise BackupError(f"{path.name}: decrypted dump does not match the manifest")
    listing = _docker(["pg_restore", "--list"], stdin=dump).decode(errors="replace")
    entries = sum(1 for line in listing.splitlines() if line and not line.startswith(";"))
    return {"file": path.name, "ok": True, "entries": entries, "schema_revision": manifest["schema_revision"]}


def restore_check(path: Path | None = None, *, url: str | None = None) -> dict[str, Any]:
    """Restore into a scratch database and compare row counts with the manifest."""
    path = path or _latest()
    verify(path)
    manifest = json.loads(_manifest_path(path).read_text())
    url, user, _ = _db(url)
    _docker(["dropdb", "-U", user, "--if-exists", SCRATCH_DB])
    _docker(["createdb", "-U", user, SCRATCH_DB])
    try:
        _docker(["psql", "-U", user, "-d", SCRATCH_DB, "-q", "-c", "CREATE EXTENSION IF NOT EXISTS vector"])
        _docker(
            ["pg_restore", "-U", user, "-d", SCRATCH_DB, "--no-owner", "--exit-on-error"],
            stdin=_read_dump(path),
        )
        scratch_url = make_url(url).set(database=SCRATCH_DB).render_as_string(hide_password=False)
        restored = _row_counts(scratch_url)
    finally:
        _docker(["dropdb", "-U", user, "--if-exists", SCRATCH_DB])
    revision = restored.pop("_revision")
    expected = manifest["row_counts"]
    mismatches = {
        t: (expected.get(t), restored.get(t)) for t in expected if expected.get(t) != restored.get(t)
    }
    if mismatches or revision != manifest["schema_revision"]:
        raise BackupError(f"Restore differs from the backup: {mismatches or 'schema revision'}")
    return {"file": path.name, "ok": True, "row_counts": restored, "schema_revision": revision}


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create")
    c.add_argument("--keep", type=int, help="afterwards, keep only the newest N local backups")
    for name in ("verify", "restore-check"):
        sub.add_parser(name).add_argument("file", nargs="?", type=Path)
    sub.add_parser("list")
    args = parser.parse_args()
    try:
        if args.cmd == "create":
            path = create(args.keep)
            print(json.dumps(json.loads(_manifest_path(path).read_text()), indent=2))
        elif args.cmd == "verify":
            print(json.dumps(verify(args.file), indent=2))
        elif args.cmd == "restore-check":
            print(json.dumps(restore_check(args.file), indent=2))
        else:
            for p in backups():
                m = json.loads(_manifest_path(p).read_text()) if _manifest_path(p).exists() else {}
                print(f"{p.name}\t{m.get('bytes', '?')} bytes\t{m.get('row_counts', {})}")
    except (BackupError, archive.BundleError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()

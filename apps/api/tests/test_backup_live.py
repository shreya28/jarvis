"""Backup → verify → restore into a scratch database, on the real Postgres container.

Marked live: needs Docker and the jarvis-postgres container (CI's database is a service container that
`docker exec` cannot reach, so CI skips this; run it locally with `pytest -m live`).
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from jarvis.modules.memory import archive
from jarvis.ops import backup
from tests.conftest import register_owner

pytestmark = pytest.mark.live


def _container_up() -> bool:
    if shutil.which("docker") is None:
        return False
    proc = subprocess.run(
        ["docker", "inspect", "-f", "{{.State.Running}}", "jarvis-postgres"],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.stdout.strip() == "true"


@pytest.fixture
def seeded(client: httpx.AsyncClient, app: FastAPI) -> None:
    if not _container_up():
        pytest.skip("jarvis-postgres container is not running")


async def _seed(client: httpx.AsyncClient) -> None:
    h = {"Authorization": f"Bearer {(await register_owner(client))['access_token']}"}
    for i in range(3):
        r = await client.post(
            "/api/v1/memory/items", headers=h, json={"subject": f"sample {i}", "content": f"Sample fact {i}."}
        )
        assert r.status_code == 201
    await client.patch("/api/v1/memory/items/" + r.json()["id"], headers=h, json={"content": "Changed."})


async def test_backup_restore_round_trip(
    seeded: None, client: httpx.AsyncClient, app: FastAPI, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _seed(client)
    url = app.state.settings.effective_database_url
    monkeypatch.setenv("JARVIS_BACKUP_DIR", str(tmp_path / "local"))
    monkeypatch.setenv("JARVIS_BACKUP_COPY_DIR", str(tmp_path / "second"))
    monkeypatch.delenv("JARVIS_BACKUP_PASSPHRASE", raising=False)

    path = backup.create(url=url)
    assert (tmp_path / "second" / path.name).exists()  # copy to the second location
    assert backup.verify(path)["ok"]
    result = backup.restore_check(path, url=url)
    assert result["row_counts"]["memory_items"] == 3 and result["row_counts"]["memory_versions"] == 4
    assert result["row_counts"]["users"] == 1

    # Damage is detected before anything is restored.
    damaged = path.with_name("jarvis-damaged.dump")
    damaged.write_bytes(path.read_bytes()[:-10] + b"0123456789")
    backup._manifest_path(damaged).write_text(backup._manifest_path(path).read_text())
    with pytest.raises(backup.BackupError, match="checksum"):
        backup.verify(damaged)
    damaged.unlink()
    backup._manifest_path(damaged).unlink()

    # Encrypted backups: unreadable without the passphrase, restorable with it.
    monkeypatch.setenv("JARVIS_BACKUP_PASSPHRASE", "a long test passphrase")
    enc = backup.create(url=url, keep=1)
    assert enc.suffix == ".jenc" and b"PGDMP" not in enc.read_bytes()
    assert backup.backups() == [enc]  # --keep 1 pruned the older local backup
    assert backup.restore_check(enc, url=url)["row_counts"]["memory_items"] == 3
    monkeypatch.setenv("JARVIS_BACKUP_PASSPHRASE", "the wrong passphrase")
    with pytest.raises(archive.BundleError):
        backup.verify(enc)

"""Archival layer: encrypted, checksummed memory bundles for export, import and safekeeping.

File format (`.jmem`):  b"JMEM1" | salt (16) | nonce (12) | AES-256-GCM ciphertext
The key comes from the owner's passphrase via scrypt (n=2^15, r=8, p=1). The plaintext is JSON with a
SHA-256 checksum of its payload, checked on import. Nothing here is stored on the server.
"""

from __future__ import annotations

import hashlib
import json
import os
import uuid
from datetime import UTC, date, datetime
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from jarvis.core.errors import JarvisError
from jarvis.modules.memory.models import (
    MEMORY_KINDS,
    MemoryEntity,
    MemoryItem,
    MemoryLink,
    MemoryVersion,
    Procedure,
)
from jarvis.modules.memory.service import EntityRef, SensitiveData, save_memory

MAGIC = b"JMEM1"
FORMAT = "jarvis-memory"
FORMAT_VERSION = 1
MIN_PASSPHRASE = 12


class BundleError(JarvisError):
    status, code, title = 422, "bundle-invalid", "Memory file could not be used"


def _key(passphrase: str, salt: bytes) -> bytes:
    return Scrypt(salt=salt, length=32, n=2**15, r=8, p=1).derive(passphrase.encode())


def encrypt(payload: bytes, passphrase: str) -> bytes:
    if len(passphrase) < MIN_PASSPHRASE:
        raise BundleError(f"Use a passphrase of at least {MIN_PASSPHRASE} characters.")
    salt, nonce = os.urandom(16), os.urandom(12)
    return MAGIC + salt + nonce + AESGCM(_key(passphrase, salt)).encrypt(nonce, payload, MAGIC)


def decrypt(blob: bytes, passphrase: str) -> bytes:
    if not blob.startswith(MAGIC) or len(blob) < len(MAGIC) + 28 + 16:
        raise BundleError("This is not a JARVIS memory file.")
    salt = blob[len(MAGIC) : len(MAGIC) + 16]
    nonce = blob[len(MAGIC) + 16 : len(MAGIC) + 28]
    try:
        return AESGCM(_key(passphrase, salt)).decrypt(nonce, blob[len(MAGIC) + 28 :], MAGIC)
    except InvalidTag as exc:
        raise BundleError("Wrong passphrase, or the file is damaged.") from exc


def _iso(dt: datetime | None) -> str | None:
    return dt.astimezone(UTC).isoformat(timespec="seconds") if dt else None


async def build_bundle(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    items = list(
        (
            await session.execute(
                select(MemoryItem).where(MemoryItem.user_id == user_id).order_by(MemoryItem.created_at)
            )
        ).scalars()
    )
    versions: dict[uuid.UUID, list[dict[str, Any]]] = {}
    if items:
        for v in (
            await session.execute(
                select(MemoryVersion)
                .where(MemoryVersion.item_id.in_([i.id for i in items]))
                .order_by(MemoryVersion.item_id, MemoryVersion.version)
            )
        ).scalars():
            versions.setdefault(v.item_id, []).append(
                {
                    "version": v.version,
                    "subject": v.subject,
                    "content": v.content,
                    "reason": v.reason,
                    "source": v.source,
                    "created_at": _iso(v.created_at),
                }
            )
    links: dict[uuid.UUID, list[dict[str, str]]] = {}
    if items:
        for link, entity in await session.execute(
            select(MemoryLink, MemoryEntity)
            .join(MemoryEntity, MemoryEntity.id == MemoryLink.entity_id)
            .where(MemoryLink.item_id.in_([i.id for i in items]))
            .order_by(MemoryEntity.name)
        ):
            links.setdefault(link.item_id, []).append(
                {"name": entity.name, "type": entity.type, "relation": link.relation}
            )
    procedures = list(
        (
            await session.execute(
                select(Procedure).where(Procedure.user_id == user_id).order_by(Procedure.name)
            )
        ).scalars()
    )
    payload = {
        "memories": [
            {
                "kind": i.kind,
                "subject": i.subject,
                "content": i.content,
                "importance": i.importance,
                "pinned": i.pinned,
                "source": i.source,
                "created_at": _iso(i.created_at),
                "updated_at": _iso(i.updated_at),
                "happened_on": i.happened_on.isoformat() if i.happened_on else None,
                "entities": links.get(i.id, []),
                "history": versions.get(i.id, []),
            }
            for i in items
        ],
        "procedures": [
            {"name": p.name, "description": p.description, "steps": p.steps, "version": p.version}
            for p in procedures
        ],
    }
    body = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return {
        "format": FORMAT,
        "format_version": FORMAT_VERSION,
        "exported_at": _iso(datetime.now(UTC)),
        "sha256": hashlib.sha256(body.encode()).hexdigest(),
        "counts": {"memories": len(items), "procedures": len(procedures)},
        "payload": payload,
    }


def read_bundle(plaintext: bytes) -> dict[str, Any]:
    try:
        bundle = json.loads(plaintext)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise BundleError("The memory file is not valid JSON.") from exc
    if not isinstance(bundle, dict) or bundle.get("format") != FORMAT:
        raise BundleError("This is not a JARVIS memory file.")
    if bundle.get("format_version") != FORMAT_VERSION:
        raise BundleError("This memory file was made by a newer version of JARVIS.")
    payload = bundle.get("payload")
    body = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    if hashlib.sha256(body.encode()).hexdigest() != bundle.get("sha256"):
        raise BundleError("Checksum mismatch: the memory file is damaged.")
    return bundle


async def import_bundle(session: AsyncSession, user_id: uuid.UUID, bundle: dict[str, Any]) -> dict[str, int]:
    """Merge: new subjects are added, changed ones get a new version, identical ones are skipped."""
    counts = {"created": 0, "updated": 0, "unchanged": 0, "skipped": 0, "procedures": 0}
    payload = bundle["payload"]
    for m in payload.get("memories", []):
        try:
            if m.get("kind") not in MEMORY_KINDS:
                raise ValueError("bad kind")
            result = await save_memory(
                session,
                user_id=user_id,
                kind=str(m["kind"]),
                subject=str(m["subject"]),
                content=str(m["content"]),
                importance=int(m.get("importance", 3)),
                pinned=bool(m.get("pinned", False)),
                source="import",
                reason="Imported from a memory file",
                happened_on=date.fromisoformat(m["happened_on"]) if m.get("happened_on") else None,
                entities=[
                    EntityRef(str(e["name"]), str(e.get("type", "thing")), str(e.get("relation", "")))
                    for e in (m.get("entities") or [])[:6]
                    if isinstance(e, dict) and e.get("name")
                ],
            )
        except (SensitiveData, ValueError, KeyError, TypeError):
            counts["skipped"] += 1
            continue
        counts["unchanged" if result.outcome == "duplicate" else result.outcome] += 1
    for p in payload.get("procedures", []):
        try:
            name = str(p["name"]).strip()[:80]
            steps = [str(s)[:500] for s in p.get("steps", [])][:50]
        except (KeyError, TypeError):
            continue
        if not name:
            continue
        from jarvis.modules.memory.procedures import save_procedure  # local import: avoids a cycle

        await save_procedure(
            session, user_id, name=name, description=str(p.get("description", ""))[:2000], steps=steps
        )
        counts["procedures"] += 1
    return counts

"""Procedural memory: named, versioned step lists ("how I like X done").

Phase 5 stores and edits them; agents (Phase 6) will read them as recipes. They are instructions for
JARVIS to follow, never actions that run by themselves.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from jarvis.modules.memory.models import Procedure, ProcedureVersion
from jarvis.modules.memory.service import SensitiveData, sensitive_reason


async def save_procedure(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    name: str,
    description: str,
    steps: list[str],
    procedure: Procedure | None = None,
) -> tuple[Procedure, bool]:
    """Create, or update (new version) when the name exists or `procedure` is given.

    Returns (row, changed).
    """
    name = " ".join(name.split())[:80]
    steps = [" ".join(s.split()) for s in steps if s.strip()]
    why = sensitive_reason(" ".join([name, description, *steps]))
    if why:
        raise SensitiveData(f"Not saved: {why}. JARVIS never stores that kind of data.")
    if procedure is None:
        procedure = (
            await session.execute(
                select(Procedure).where(Procedure.user_id == user_id, Procedure.name == name)
            )
        ).scalar_one_or_none()
    if procedure is None:
        procedure = Procedure(
            id=uuid.uuid4(), user_id=user_id, name=name, description=description, steps=steps
        )
        procedure.version = 1
        session.add(procedure)
        session.add(
            ProcedureVersion(
                procedure_id=procedure.id, version=1, name=name, description=description, steps=steps
            )
        )
        await session.flush()
        return procedure, True
    if procedure.name == name and procedure.description == description and procedure.steps == steps:
        return procedure, False
    procedure.version += 1
    procedure.name, procedure.description, procedure.steps = name, description, steps
    procedure.updated_at = datetime.now(UTC)
    session.add(
        ProcedureVersion(
            procedure_id=procedure.id,
            version=procedure.version,
            name=name,
            description=description,
            steps=steps,
        )
    )
    await session.flush()
    return procedure, True

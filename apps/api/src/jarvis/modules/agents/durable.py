"""Durable agent runs: leases, heartbeats and transient-failure detection.

Every run's state (plan, steps, outputs, tool calls, approvals) is already committed to Postgres as it
happens, so the database *is* the checkpoint. What this module adds is ownership: the worker driving a run
holds a lease and renews it; if the worker dies, the lease lapses and the sweeper resumes the run from the
last committed step. Changes already made are never repeated (see the per-step idempotency in the
orchestrator and the single-use approvals in the gateway).
"""

from __future__ import annotations

import asyncio
import os
import socket
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import or_, update
from sqlalchemy.exc import DBAPIError, InterfaceError, OperationalError

from jarvis.core.logging import get_logger
from jarvis.db.session import Database
from jarvis.modules.agents.models import AgentRun

log = get_logger(__name__)

# One id per process: host, pid and a random suffix (pids are reused).
WORKER_ID = f"{socket.gethostname()[:60]}:{os.getpid()}:{uuid.uuid4().hex[:8]}"


async def claim(
    db: Database, run_id: uuid.UUID, ttl_seconds: int, worker: str = WORKER_ID, *, model: Any = AgentRun
) -> bool:
    """Take (or renew) the lease on a run (or any table with the same lease columns, e.g. Forge builds).
    False if another live worker holds it."""
    now = datetime.now(UTC)
    async with db.sessionmaker() as session:
        result = await session.execute(
            update(model)
            .where(
                model.id == run_id,
                or_(
                    model.lease_owner.is_(None),
                    model.lease_owner == worker,
                    model.lease_expires_at < now,
                ),
            )
            .values(lease_owner=worker, lease_expires_at=now + timedelta(seconds=ttl_seconds))
            .returning(model.id)
        )
        claimed = result.first() is not None
        await session.commit()
        return claimed


async def release(db: Database, run_id: uuid.UUID, worker: str = WORKER_ID, *, model: Any = AgentRun) -> None:
    async with db.sessionmaker() as session:
        await session.execute(
            update(model)
            .where(model.id == run_id, model.lease_owner == worker)
            .values(lease_owner=None, lease_expires_at=None)
        )
        await session.commit()


async def heartbeat(
    db: Database, run_id: uuid.UUID, ttl_seconds: int, worker: str = WORKER_ID, *, model: Any = AgentRun
) -> None:
    """Renew the lease every third of its lifetime until cancelled. A failed renewal is only logged: if the
    database is down the run cannot progress anyway, and the lease simply lapses."""
    interval = max(0.5, ttl_seconds / 3)
    while True:
        await asyncio.sleep(interval)
        try:
            if not await claim(db, run_id, ttl_seconds, worker, model=model):
                log.warning("agent_lease_lost", run_id=str(run_id))
                return
        except Exception as exc:
            log.warning("agent_lease_renew_failed", run_id=str(run_id), error_type=type(exc).__name__)


def is_transient(exc: BaseException) -> bool:
    """Database or network trouble that a later resume can get past (as opposed to a bug)."""
    if isinstance(exc, OperationalError | InterfaceError):
        return True
    if isinstance(exc, DBAPIError) and exc.connection_invalidated:
        return True
    return isinstance(exc, ConnectionError | TimeoutError | OSError)

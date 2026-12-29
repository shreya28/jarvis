"""Background intelligence (ADR 0019): owner-configured monitors, one scheduler, quiet hours that hold.

Monitors are created switched off. A monitor reads only the sources the owner granted, never acts, and
reports through notifications (or only its run history, if the owner chose "feed"). The sweeper claims due
monitors with FOR UPDATE SKIP LOCKED and a lease, so two workers never run the same monitor and a crashed run
is picked up again; missed runs are never replayed.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, time, timedelta
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from jarvis.core.config import Settings
from jarvis.core.errors import Conflict, JarvisError, NotFound
from jarvis.core.logging import get_logger
from jarvis.modules.audit import service as audit
from jarvis.modules.notifications.service import hold_until, notify
from jarvis.modules.proactive import checks
from jarvis.modules.proactive.kinds import KINDS, MAX_WEBSITES, SOURCE_LABELS, SOURCES, spec
from jarvis.modules.proactive.models import Monitor, MonitorRun, ProactivePrefs

log = get_logger(__name__)

LEASE = timedelta(minutes=10)
RUN_TIMEOUT = 60.0
KEEP_RUNS = 30
KEEP_SEEN = 500
CLAIM_BATCH = 20
FAILURE_ALERT_AT = 3
MAX_ITEMS_EACH = 3  # more new items than this in one run become one summary notification


class ProactiveRefused(JarvisError):
    status, code, title = 422, "proactive-refused", "Not done"


class Prefs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    background: bool = True  # master switch: pauses every monitor when off
    sources: dict[str, bool] = Field(default_factory=lambda: dict.fromkeys(SOURCES, False))
    agents_may_propose: bool = True  # agents may propose monitors (each needs your approval)

    def model_post_init(self, _ctx: Any) -> None:
        unknown = set(self.sources) - set(SOURCES)
        if unknown:
            raise ValueError(f"Unknown data source(s): {', '.join(sorted(unknown))}")
        self.sources = {s: bool(self.sources.get(s, False)) for s in SOURCES}


def _now() -> datetime:
    return datetime.now(UTC)


# ============================================================================================== prefs


async def prefs(session: AsyncSession, user_id: uuid.UUID) -> Prefs:
    row = await session.get(ProactivePrefs, user_id)
    return Prefs.model_validate(row.data if row else {})


async def save_prefs(session: AsyncSession, user_id: uuid.UUID, data: dict[str, Any]) -> Prefs:
    current = await prefs(session, user_id)
    merged = current.model_dump()
    if "sources" in data and data["sources"] is not None:
        merged["sources"] = {**merged["sources"], **data["sources"]}
    for key in ("background", "agents_may_propose"):
        if data.get(key) is not None:
            merged[key] = data[key]
    try:
        new = Prefs.model_validate(merged)
    except (ValidationError, ValueError) as exc:
        raise ProactiveRefused(str(exc).splitlines()[0][:200]) from exc
    row = await session.get(ProactivePrefs, user_id)
    if row is None:
        session.add(ProactivePrefs(user_id=user_id, data=new.model_dump()))
    else:
        row.data = new.model_dump()
    changed = {k: v for k, v in new.model_dump().items() if current.model_dump().get(k) != v}
    audit.record(session, "proactive.prefs_updated", user_id, changed=sorted(changed))
    if new.background and not current.background:
        # Back on: due monitors run once at the next sweep; missed runs are not replayed.
        await session.execute(
            update(Monitor)
            .where(Monitor.user_id == user_id, Monitor.enabled.is_(True), Monitor.next_run_at < _now())
            .values(next_run_at=_now())
        )
    await session.commit()
    return new


async def enabled_kinds(session: AsyncSession, user_id: uuid.UUID) -> set[str]:
    """Kinds the owner has switched on (the productivity automations step aside for these)."""
    rows = await session.scalars(
        select(Monitor.kind).where(Monitor.user_id == user_id, Monitor.enabled.is_(True))
    )
    return set(rows)


# ========================================================================================= scheduling


async def _tz(session: AsyncSession, user_id: uuid.UUID) -> Any:
    from jarvis.modules.productivity.service import user_timezone, zone

    return zone(await user_timezone(session, user_id))


def _at(value: str) -> time:
    h, m = value.split(":")
    return time(int(h), int(m))


def next_due(m: Monitor, now: datetime, tz: Any) -> datetime:
    """Daily kinds: the next time-of-day in the owner's timezone. Others: now plus the interval."""
    k = spec(m.kind)
    if k.daily:
        at = _at(str((m.config or {}).get("time") or "08:00"))
        local = now.astimezone(tz)
        candidate = datetime.combine(local.date(), at, tzinfo=tz)
        if candidate <= local:
            candidate = datetime.combine(local.date() + timedelta(days=1), at, tzinfo=tz)
        return candidate.astimezone(UTC)
    return now + timedelta(minutes=m.every_minutes)


def backoff(m: Monitor, now: datetime) -> datetime:
    base = 30 if spec(m.kind).daily else m.every_minutes
    minutes = min(base * 2 ** min(max(m.failures - 1, 0), 4), 1440)
    return now + timedelta(minutes=minutes)


# ======================================================================================== monitor CRUD


def _missing(k: str, p: Prefs) -> list[str]:
    return [s for s in spec(k).sources if not p.sources.get(s)]


def monitor_out(m: Monitor, p: Prefs | None = None) -> dict[str, Any]:
    k = spec(m.kind)
    missing = _missing(m.kind, p) if p else []
    return {
        "id": str(m.id),
        "kind": m.kind,
        "kind_title": k.title,
        "name": m.name,
        "enabled": m.enabled,
        "daily": k.daily,
        "every_minutes": m.every_minutes,
        "delivery": m.delivery,
        "config": m.config,
        "sources": list(k.sources),
        "missing_access": missing,
        "needs": k.needs,
        "created_by": m.created_by,
        "next_run_at": m.next_run_at.isoformat() if (m.enabled and m.next_run_at) else None,
        "last_run_at": m.last_run_at.isoformat() if m.last_run_at else None,
        "last_status": m.last_status,
        "last_message": m.last_message,
        "failures": m.failures,
        "running": bool(m.lease_until and m.lease_until > _now()),
    }


def kinds_out() -> list[dict[str, Any]]:
    return [
        {
            "kind": k.kind,
            "title": k.title,
            "description": k.description,
            "sources": list(k.sources),
            "daily": k.daily,
            "min_minutes": k.min_minutes,
            "max_minutes": k.max_minutes,
            "default_minutes": k.default_minutes,
            "single": k.single,
            "needs": k.needs,
            "defaults": _defaults(k.kind),
        }
        for k in KINDS.values()
    ]


def _defaults(kind: str) -> dict[str, Any]:
    if kind == "website":
        return {"url": "", "contains": ""}
    return spec(kind).cfg().model_dump()


def _config(kind: str, data: dict[str, Any]) -> dict[str, Any]:
    try:
        return spec(kind).cfg.model_validate(data).model_dump()
    except ValidationError as exc:
        raise ProactiveRefused("; ".join(str(e["msg"]) for e in exc.errors())[:300]) from exc


def _minutes(kind: str, value: int | None) -> int:
    k = spec(kind)
    if value is None:
        return k.default_minutes
    if not k.min_minutes <= value <= k.max_minutes:
        raise ProactiveRefused(
            f"{k.title} runs between every {k.min_minutes} and every {k.max_minutes} minutes."
        )
    return value


async def _monitor(session: AsyncSession, user_id: uuid.UUID, monitor_id: uuid.UUID | str) -> Monitor:
    try:
        mid = monitor_id if isinstance(monitor_id, uuid.UUID) else uuid.UUID(str(monitor_id))
    except ValueError as exc:
        raise NotFound("Monitor not found.") from exc
    m = await session.get(Monitor, mid)
    if m is None or m.user_id != user_id:
        raise NotFound("Monitor not found.")
    return m


async def monitors(session: AsyncSession, user_id: uuid.UUID) -> list[dict[str, Any]]:
    p = await prefs(session, user_id)
    rows = await session.scalars(
        select(Monitor).where(Monitor.user_id == user_id).order_by(Monitor.created_at, Monitor.id)
    )
    return [monitor_out(m, p) for m in rows]


async def create(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    kind: str,
    name: str | None = None,
    every_minutes: int | None = None,
    delivery: str = "notify",
    config: dict[str, Any] | None = None,
    created_by: str = "owner",
) -> dict[str, Any]:
    if kind not in KINDS:
        raise ProactiveRefused(f"Unknown monitor kind '{kind}'.")
    k = spec(kind)
    if delivery not in ("notify", "feed"):
        raise ProactiveRefused("Delivery must be 'notify' or 'feed'.")
    existing = int(
        await session.scalar(select(func.count()).where(Monitor.user_id == user_id, Monitor.kind == kind))
        or 0
    )
    if k.single and existing:
        raise Conflict(f"You already have a {k.title.lower()} monitor; change that one instead.")
    if kind == "website" and existing >= MAX_WEBSITES:
        raise Conflict(f"Up to {MAX_WEBSITES} website monitors.")
    cfg = _config(kind, config or {})
    clean = " ".join((name or "").split())[:80] or (
        f"Watch {cfg['url'][:60]}" if kind == "website" else k.title
    )
    m = Monitor(
        id=uuid.uuid4(),
        user_id=user_id,
        kind=kind,
        name=clean,
        enabled=False,  # always created off: the owner turns it on
        every_minutes=_minutes(kind, every_minutes),
        delivery=delivery,
        config=cfg,
        state={},
        created_by=created_by[:40],
    )
    session.add(m)
    audit.record(
        session, "proactive.monitor_created", user_id, kind=kind, monitor_id=str(m.id), actor=created_by
    )
    await session.commit()
    return monitor_out(m, await prefs(session, user_id))


async def update_monitor(
    session: AsyncSession, user_id: uuid.UUID, monitor_id: str, changes: dict[str, Any]
) -> dict[str, Any]:
    m = await _monitor(session, user_id, monitor_id)
    p = await prefs(session, user_id)
    now = _now()
    if changes.get("name") is not None:
        clean = " ".join(str(changes["name"]).split())[:80]
        if not clean:
            raise ProactiveRefused("Give the monitor a name.")
        m.name = clean
    if changes.get("every_minutes") is not None:
        m.every_minutes = _minutes(m.kind, int(changes["every_minutes"]))
        if m.enabled and not spec(m.kind).daily:
            m.next_run_at = min(m.next_run_at or now, now + timedelta(minutes=m.every_minutes))
    if changes.get("delivery") is not None:
        if changes["delivery"] not in ("notify", "feed"):
            raise ProactiveRefused("Delivery must be 'notify' or 'feed'.")
        m.delivery = changes["delivery"]
    if changes.get("config") is not None:
        cfg = _config(m.kind, {**m.config, **changes["config"]})
        if m.kind == "website" and (
            cfg["url"] != m.config.get("url") or cfg["contains"] != m.config.get("contains")
        ):
            m.state = {}  # a different page or phrase starts from a new baseline
        m.config = cfg
        if m.enabled and spec(m.kind).daily:
            m.next_run_at = next_due(m, now, await _tz(session, user_id))
    if changes.get("enabled") is not None and bool(changes["enabled"]) != m.enabled:
        if changes["enabled"]:
            missing = _missing(m.kind, p)
            if missing:
                names = ", ".join(SOURCE_LABELS[s] for s in missing)
                raise Conflict(f"Turn on data access to {names} first (Proactive → Data access).")
            m.enabled = True
            m.failures = 0
            m.next_run_at = next_due(m, now, await _tz(session, user_id)) if spec(m.kind).daily else now
        else:
            m.enabled = False
            m.next_run_at = None
    audit.record(
        session,
        "proactive.monitor_updated",
        user_id,
        monitor_id=str(m.id),
        keys=sorted(k for k in changes if changes[k] is not None),
    )
    await session.commit()
    return monitor_out(m, p)


async def remove(session: AsyncSession, user_id: uuid.UUID, monitor_id: str) -> None:
    m = await _monitor(session, user_id, monitor_id)
    audit.record(session, "proactive.monitor_deleted", user_id, monitor_id=str(m.id), kind=m.kind)
    await session.delete(m)
    await session.commit()


def run_out(r: MonitorRun) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "monitor_id": str(r.monitor_id),
        "trigger": r.trigger,
        "status": r.status,
        "message": r.message,
        "found": r.found,
        "notified": r.notified,
        "held": r.held,
        "items": r.items,
        "started_at": r.started_at.isoformat(),
        "finished_at": r.finished_at.isoformat(),
    }


async def runs(session: AsyncSession, user_id: uuid.UUID, monitor_id: str) -> list[dict[str, Any]]:
    m = await _monitor(session, user_id, monitor_id)
    rows = await session.scalars(
        select(MonitorRun)
        .where(MonitorRun.monitor_id == m.id)
        .order_by(MonitorRun.started_at.desc())
        .limit(KEEP_RUNS)
    )
    return [run_out(r) for r in rows]


async def feed(session: AsyncSession, user_id: uuid.UUID, limit: int = 50) -> list[dict[str, Any]]:
    """Everything the monitors found lately, newest first (including items kept to the feed)."""
    rows = (
        await session.execute(
            select(MonitorRun, Monitor.name, Monitor.kind)
            .join(Monitor, Monitor.id == MonitorRun.monitor_id)
            .where(MonitorRun.user_id == user_id, MonitorRun.found > 0)
            .order_by(MonitorRun.started_at.desc())
            .limit(100)
        )
    ).all()
    out: list[dict[str, Any]] = []
    for run, name, kind in rows:
        for it in run.items:
            out.append({**it, "monitor": name, "kind": kind, "at": run.started_at.isoformat()})
            if len(out) >= limit:
                return out
    return out


async def overview(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    from jarvis.modules.settings.models import UserSettings

    p = await prefs(session, user_id)
    rows = list(await session.scalars(select(Monitor).where(Monitor.user_id == user_id)))
    srow = await session.get(UserSettings, user_id)
    sdata = srow.data if srow else {}
    held = await hold_until(session, user_id)
    return {
        "background": p.background,
        "monitors": len(rows),
        "enabled": sum(1 for m in rows if m.enabled),
        "failing": sum(1 for m in rows if m.enabled and m.failures),
        "quiet_hours": sdata.get("quiet_hours") or {"enabled": False, "start": "22:00", "end": "07:00"},
        "timezone": sdata.get("timezone") or "Asia/Kolkata",
        "in_quiet_hours": held is not None,
        "quiet_until": held.isoformat() if held else None,
    }


# ================================================================================================= runs


async def _deliver(session: AsyncSession, m: Monitor, new: list[checks.Item], held: datetime | None) -> int:
    if m.delivery != "notify" or not new:
        return 0
    if len(new) <= MAX_ITEMS_EACH:
        for it in new:
            notify(
                session,
                m.user_id,
                it.title[:200],
                source="proactive",
                level=it.level if it.level in ("info", "success", "warning", "error") else "info",  # type: ignore[arg-type]
                body=it.body[:1000] or None,
                link=it.link,
                deliver_after=held,
            )
        return len(new)
    worst = "warning" if any(i.level in ("warning", "error") for i in new) else "info"
    notify(
        session,
        m.user_id,
        f"{m.name}: {len(new)} new",
        source="proactive",
        level=worst,  # type: ignore[arg-type]
        body="; ".join(i.title[:80] for i in new[:5]) + ("; …" if len(new) > 5 else ""),
        link="/proactive",
        deliver_after=held,
    )
    return 1


async def run_monitor(
    session: AsyncSession,
    settings: Settings,
    m: Monitor,
    *,
    trigger: str = "schedule",
    now: datetime | None = None,
) -> dict[str, Any]:
    """Run one monitor now and record the run. The caller holds the monitor's lease."""
    started = now or _now()
    p = await prefs(session, m.user_id)
    tz = await _tz(session, m.user_id)
    held = await hold_until(session, m.user_id, started)
    state = dict(m.state or {})
    seen: list[str] = list(state.pop("seen", []) or [])
    ctx = checks.Ctx(
        session=session,
        settings=settings,
        user_id=m.user_id,
        monitor=m,
        cfg=dict(m.config or {}),
        grants=dict(p.sources),
        now=started,
        tz=tz,
        state=state,
        deliver_after=held,
        notify_owner=m.delivery == "notify",
    )
    status, message, notified, new = "ok", "", 0, []
    try:
        for source in spec(m.kind).sources:
            ctx.require(source)
        result = await asyncio.wait_for(checks.CHECKS[m.kind](ctx), RUN_TIMEOUT)
        message = result.message
        known = set(seen)
        new = [i for i in result.items if i.key not in known]
        if result.baseline:
            notified = 0
        elif result.delivered_by_source:
            notified = len(new) if m.delivery == "notify" else 0
        else:
            notified = await _deliver(session, m, new, held)
        seen = (seen + [i.key for i in new])[-KEEP_SEEN:]
        if result.baseline:
            new = []  # remembered, not reported
    except checks.Skip as exc:
        status, message = "skipped", exc.reason
    except TimeoutError:
        status, message = "error", f"The check took longer than {int(RUN_TIMEOUT)} seconds."
    except JarvisError as exc:
        status, message = "error", exc.detail
    except Exception as exc:  # one monitor must never stop the others
        log.warning("proactive_check_failed", kind=m.kind, error_type=type(exc).__name__)
        status, message = "error", f"The check failed ({type(exc).__name__})."
    if status != "ok":
        await session.rollback()  # drop anything the failed check half-did
        await session.refresh(m)
    else:
        state["seen"] = seen
        m.state = state
    finished = _now()
    m.last_run_at = finished
    m.last_status = status
    m.last_message = message[:300]
    m.lease_until = None
    if status == "error":
        m.failures += 1
        if m.enabled:
            m.next_run_at = backoff(m, finished)
        if m.failures == FAILURE_ALERT_AT:
            notify(
                session,
                m.user_id,
                f"'{m.name}' has failed {FAILURE_ALERT_AT} times in a row",
                source="proactive",
                level="warning",
                body=message[:300] + " It keeps trying, less often.",
                link="/proactive",
                deliver_after=held,
            )
    else:
        m.failures = 0
        if m.enabled:
            m.next_run_at = next_due(m, finished, tz)
    run = MonitorRun(
        id=uuid.uuid4(),
        monitor_id=m.id,
        user_id=m.user_id,
        trigger=trigger,
        status=status,
        message=message[:1000],
        found=len(new),
        notified=notified,
        held=notified if held else 0,
        items=[
            {"title": i.title[:200], "body": i.body[:400], "link": i.link, "level": i.level} for i in new[:20]
        ],
        started_at=started,
        finished_at=finished,
    )
    session.add(run)
    await session.flush()
    old = (
        select(MonitorRun.id)
        .where(MonitorRun.monitor_id == m.id)
        .order_by(MonitorRun.started_at.desc())
        .offset(KEEP_RUNS)
    )
    await session.execute(delete(MonitorRun).where(MonitorRun.id.in_(old)))
    await session.commit()
    return run_out(run)


async def run_now(
    session: AsyncSession, settings: Settings, user_id: uuid.UUID, monitor_id: str
) -> dict[str, Any]:
    m = await _monitor(session, user_id, monitor_id)
    now = _now()
    claimed = await session.execute(
        update(Monitor)
        .where(Monitor.id == m.id, or_(Monitor.lease_until.is_(None), Monitor.lease_until < now))
        .values(lease_until=now + LEASE)
    )
    await session.commit()
    if not claimed.rowcount:  # type: ignore[attr-defined]
        raise Conflict("This monitor is running right now.")
    await session.refresh(m)
    audit.record(session, "proactive.monitor_run", user_id, monitor_id=str(m.id), kind=m.kind)
    return await run_monitor(session, settings, m, trigger="manual")


async def claim_due(session: AsyncSession, now: datetime | None = None) -> list[uuid.UUID]:
    """Claim up to CLAIM_BATCH due monitors of owners whose background execution is on."""
    now = now or _now()
    q = (
        select(Monitor.id)
        .outerjoin(ProactivePrefs, ProactivePrefs.user_id == Monitor.user_id)
        .where(
            Monitor.enabled.is_(True),
            Monitor.next_run_at.is_not(None),
            Monitor.next_run_at <= now,
            or_(Monitor.lease_until.is_(None), Monitor.lease_until < now),
            or_(
                ProactivePrefs.user_id.is_(None), ProactivePrefs.data["background"].as_boolean().is_not(False)
            ),
        )
        .order_by(Monitor.next_run_at)
        .limit(CLAIM_BATCH)
        .with_for_update(skip_locked=True, of=Monitor)
    )
    ids = list(await session.scalars(q))
    if ids:
        await session.execute(update(Monitor).where(Monitor.id.in_(ids)).values(lease_until=now + LEASE))
    await session.commit()
    return ids


async def sweep_once(db: Any, settings: Settings, now: datetime | None = None) -> int:
    async with db.sessionmaker() as session:
        ids = await claim_due(session, now)
    for mid in ids:
        async with db.sessionmaker() as session:
            m = await session.get(Monitor, mid)
            if m is None:
                continue
            try:
                await run_monitor(session, settings, m, now=now)
            except Exception as exc:  # the database may be down: the lease lapses and it is retried
                log.warning("proactive_run_failed", error_type=type(exc).__name__)
    return len(ids)


async def sweeper(db: Any, settings: Settings, every: float = 30.0) -> None:
    """Runs due monitors. Sleeps first; nothing runs at startup."""
    while True:
        await asyncio.sleep(every)
        try:
            await sweep_once(db, settings)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("proactive_sweep_failed", error_type=type(exc).__name__)

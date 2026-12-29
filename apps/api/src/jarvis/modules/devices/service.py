"""Pairing phones with a one-time code, and the device token lifecycle (ADR 0018).

A paired device is an ordinary auth session lineage (rotation, reuse detection, expiry, "sign out everywhere"
all apply) whose refresh token travels in the request body instead of a cookie, as native apps need.
"""

from __future__ import annotations

import hashlib
import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import Exists, delete, exists, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from jarvis.core.config import Settings
from jarvis.core.errors import NotAuthenticated, NotFound, RateLimited
from jarvis.core.logging import get_logger
from jarvis.core.redis import RateLimiter
from jarvis.core.security import hash_refresh_token
from jarvis.modules.audit import service as audit
from jarvis.modules.auth import service as auth_service
from jarvis.modules.auth.models import AuthSession, User
from jarvis.modules.devices.models import Device, DevicePairing
from jarvis.modules.notifications.service import notify

log = get_logger(__name__)

# No 0/O, 1/I/L: easy to read off a screen and type on a phone. 31**10 is about 2**49.5.
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 10
PAIRING_TTL = timedelta(minutes=10)
PAIR_WINDOW_S = 15 * 60
PAIR_MAX_FAILS_PER_IP = 10
PAIR_MAX_FAILS_TOTAL = 100  # all addresses together: a distributed guesser still gets nowhere
PLATFORMS = ("android", "ios")


@dataclass(frozen=True)
class Pairing:
    code: str
    expires_at: datetime


@dataclass(frozen=True)
class PairedTokens:
    tokens: auth_service.IssuedTokens
    device: Device


def _format(code: str) -> str:
    return f"{code[:5]}-{code[5:]}"


def normalise_code(raw: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", raw.upper())


def _hash(code: str) -> bytes:
    return hashlib.sha256(code.encode()).digest()


def _now() -> datetime:
    return datetime.now(UTC)


async def create_pairing(session: AsyncSession, user_id: uuid.UUID) -> Pairing:
    """A new code cancels any earlier unused code of this owner."""
    await session.execute(
        delete(DevicePairing).where(DevicePairing.user_id == user_id, DevicePairing.used_at.is_(None))
    )
    code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
    expires = _now() + PAIRING_TTL
    session.add(DevicePairing(id=uuid.uuid4(), user_id=user_id, code_hash=_hash(code), expires_at=expires))
    audit.record(session, "device.pairing_code_created", user_id)
    await session.commit()
    return Pairing(code=_format(code), expires_at=expires)


async def cancel_pairing(session: AsyncSession, user_id: uuid.UUID) -> None:
    await session.execute(
        delete(DevicePairing).where(DevicePairing.user_id == user_id, DevicePairing.used_at.is_(None))
    )
    await session.commit()


async def _throttled(limiter: RateLimiter, ip: str | None) -> bool:
    return (
        await limiter.hits(f"pair:ip:{ip}", PAIR_WINDOW_S) >= PAIR_MAX_FAILS_PER_IP
        or await limiter.hits("pair:all", PAIR_WINDOW_S) >= PAIR_MAX_FAILS_TOTAL
    )


async def pair(
    session: AsyncSession,
    settings: Settings,
    limiter: RateLimiter,
    client: auth_service.ClientInfo,
    raw_code: str,
    name: str,
    platform: str,
) -> PairedTokens:
    if await _throttled(limiter, client.ip):
        raise RateLimited("Too many wrong pairing codes. Wait 15 minutes and try again.")
    code = normalise_code(raw_code)
    pairing = None
    if len(code) == CODE_LENGTH:
        pairing = (
            await session.execute(
                select(DevicePairing).where(DevicePairing.code_hash == _hash(code)).with_for_update()
            )
        ).scalar_one_or_none()
    now = _now()
    if pairing is None or pairing.used_at is not None or pairing.expires_at <= now:
        await limiter.hit(f"pair:ip:{client.ip}", PAIR_WINDOW_S)
        await limiter.hit("pair:all", PAIR_WINDOW_S)
        audit.record(session, "device.pair_failed", None)
        await session.commit()
        raise NotAuthenticated("That pairing code is wrong or has expired. Make a new one in Settings.")

    user = await session.get(User, pairing.user_id)
    if user is None or not user.is_active:
        raise NotAuthenticated("Account unavailable.")
    pairing.used_at = now
    label = f"JARVIS {platform} app · {name}"
    tokens = await auth_service._issue(
        session, user, settings, auth_service.ClientInfo(ip=client.ip, user_agent=label)
    )
    assert tokens.family_id is not None  # noqa: S101 - _issue always sets it
    device = Device(
        id=uuid.uuid4(),
        user_id=user.id,
        name=name,
        platform=platform,
        session_family_id=tokens.family_id,
        last_seen_at=now,
    )
    session.add(device)
    audit.record(session, "device.paired", user.id, device_id=str(device.id), platform=platform)
    notify(
        session,
        user.id,
        f"A phone was paired: {name}",
        source="devices",
        body="If this was not you, remove it in Settings → Phones.",
        link="/settings",
    )
    await session.commit()
    log.info("device_paired", platform=platform)
    return PairedTokens(tokens=tokens, device=device)


async def _device_for_token(session: AsyncSession, refresh_token: str) -> tuple[AuthSession, Device] | None:
    row = (
        await session.execute(
            select(AuthSession, Device)
            .join(Device, Device.session_family_id == AuthSession.family_id)
            .where(AuthSession.refresh_token_hash == hash_refresh_token(refresh_token))
        )
    ).first()
    return (row[0], row[1]) if row else None


async def refresh(
    session: AsyncSession, settings: Settings, client: auth_service.ClientInfo, refresh_token: str
) -> PairedTokens:
    """Rotate a device's refresh token. Only device lineages may refresh this way."""
    found = await _device_for_token(session, refresh_token)
    if found is None:
        raise NotAuthenticated("This device is not paired. Pair it again from Settings → Phones.")
    _, device = found
    if device.revoked_at is not None:
        raise NotAuthenticated("This device was removed. Pair it again from Settings → Phones.")
    label = f"JARVIS {device.platform} app · {device.name}"
    # Reuse detection, expiry and rotation are the auth service's; a reused token ends the lineage.
    tokens = await auth_service.refresh(
        session, settings, auth_service.ClientInfo(ip=client.ip, user_agent=label), refresh_token
    )
    device = await session.get(Device, device.id) or device
    device.last_seen_at = _now()
    await session.commit()
    return PairedTokens(tokens=tokens, device=device)


async def _end(session: AsyncSession, device: Device) -> None:
    now = _now()
    device.revoked_at = device.revoked_at or now
    await session.execute(
        update(AuthSession)
        .where(AuthSession.family_id == device.session_family_id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )


async def unpair_self(session: AsyncSession, refresh_token: str) -> None:
    """The phone signs itself out. Unknown tokens are ignored (the result is the same: not paired)."""
    found = await _device_for_token(session, refresh_token)
    if found is None:
        return
    _, device = found
    await _end(session, device)
    audit.record(session, "device.unpaired", device.user_id, device_id=str(device.id), by="device")
    await session.commit()


def _active_clause(now: datetime) -> Exists:
    return exists().where(
        AuthSession.family_id == Device.session_family_id,
        AuthSession.revoked_at.is_(None),
        AuthSession.expires_at > now,
    )


async def list_devices(session: AsyncSession, user_id: uuid.UUID) -> list[tuple[Device, bool]]:
    """Devices that were not removed, newest first, with whether their session is still alive."""
    now = _now()
    rows = await session.execute(
        select(Device, _active_clause(now))
        .where(Device.user_id == user_id, Device.revoked_at.is_(None))
        .order_by(Device.created_at.desc())
    )
    return [(d, bool(active)) for d, active in rows.all()]


async def remove_device(session: AsyncSession, user_id: uuid.UUID, device_id: uuid.UUID) -> None:
    device = await session.get(Device, device_id)
    if device is None or device.user_id != user_id or device.revoked_at is not None:
        raise NotFound("Device not found.")
    await _end(session, device)
    audit.record(session, "device.removed", user_id, device_id=str(device.id), by="owner")
    await session.commit()

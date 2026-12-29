"""Authentication use-cases. Routers stay thin; all rules live here."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from jarvis.core.config import Settings
from jarvis.core.errors import (
    Conflict,
    Forbidden,
    InvalidCredentials,
    JarvisError,
    NotAuthenticated,
    NotFound,
    RateLimited,
)
from jarvis.core.logging import get_logger
from jarvis.core.redis import RateLimiter
from jarvis.core.security import (
    create_access_token,
    hash_password,
    hash_refresh_token,
    new_refresh_token,
    password_needs_rehash,
    password_problem,
    verify_password,
)
from jarvis.modules.audit import service as audit
from jarvis.modules.auth.models import AuthSession, User
from jarvis.modules.notifications.service import notify

log = get_logger(__name__)

LOGIN_WINDOW_S = 15 * 60
LOGIN_MAX_PER_PAIR = 5
LOGIN_MAX_PER_EMAIL = 10
LOGIN_MAX_PER_IP = 30
REGISTER_WINDOW_S = 60 * 60
REGISTER_MAX_PER_IP = 10
_REGISTRATION_LOCK = 0x4A41525653  # pg advisory lock id ("JARVS")


@dataclass(frozen=True)
class IssuedTokens:
    user: User
    access_token: str
    refresh_token: str
    expires_in: int
    family_id: uuid.UUID | None = None  # the session lineage; paired devices are tied to it


@dataclass(frozen=True)
class ClientInfo:
    ip: str | None
    user_agent: str | None


class ValidationFailed(JarvisError):
    status, code, title = 422, "validation-error", "Validation failed"


class RegistrationClosed(Forbidden):
    code, title = "registration-closed", "Registration is closed"


async def user_count(session: AsyncSession) -> int:
    return int((await session.execute(select(func.count()).select_from(User))).scalar_one())


async def registration_open(session: AsyncSession, settings: Settings) -> bool:
    return settings.allow_registration or await user_count(session) == 0


async def _issue(
    session: AsyncSession,
    user: User,
    settings: Settings,
    client: ClientInfo,
    family_id: uuid.UUID | None = None,
) -> IssuedTokens:
    refresh = new_refresh_token()
    auth_session = AuthSession(
        id=uuid.uuid4(),
        user_id=user.id,
        family_id=family_id or uuid.uuid4(),
        refresh_token_hash=hash_refresh_token(refresh),
        expires_at=datetime.now(UTC) + timedelta(days=settings.refresh_token_ttl_days),
        user_agent=(client.user_agent or "")[:400] or None,
        ip=client.ip,
    )
    session.add(auth_session)
    access = create_access_token(
        user.id, auth_session.id, settings.secret_key.get_secret_value(), settings.access_token_ttl_minutes
    )
    return IssuedTokens(
        user, access, refresh, settings.access_token_ttl_minutes * 60, family_id=auth_session.family_id
    )


async def register(
    session: AsyncSession,
    settings: Settings,
    limiter: RateLimiter,
    client: ClientInfo,
    email: str,
    display_name: str,
    password: str,
) -> IssuedTokens:
    email = email.strip().lower()
    if await limiter.hit(f"register:ip:{client.ip}", REGISTER_WINDOW_S) > REGISTER_MAX_PER_IP:
        raise RateLimited("Too many sign-up attempts. Try again later.")
    problem = password_problem(password, email)
    if problem:
        raise ValidationFailed(problem)

    # Serialise registrations so two simultaneous "first owner" sign-ups cannot both succeed.
    await session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _REGISTRATION_LOCK})
    count = await user_count(session)
    if count > 0 and not settings.allow_registration:
        raise RegistrationClosed("The owner account already exists. Sign in instead.")
    existing = (await session.execute(select(User.id).where(User.email == email))).first()
    if existing:
        raise Conflict("An account with this email already exists.")

    user = User(
        id=uuid.uuid4(),
        email=email,
        display_name=display_name,
        password_hash=hash_password(password),
        role="owner" if count == 0 else "member",
    )
    session.add(user)
    await session.flush()
    tokens = await _issue(session, user, settings, client)
    audit.record(session, "auth.register", user.id, role=user.role)
    notify(
        session,
        user.id,
        "Your JARVIS core is set up",
        source="auth",
        level="success",
        body="Sign-in, sessions and system health are active. More capabilities arrive phase by phase.",
        link="/settings",
    )
    await session.commit()
    log.info("user_registered", user_id=str(user.id), role=user.role)
    return tokens


async def login(
    session: AsyncSession,
    settings: Settings,
    limiter: RateLimiter,
    client: ClientInfo,
    email: str,
    password: str,
) -> IssuedTokens:
    email = email.strip().lower()
    keys = {
        f"login:pair:{client.ip}:{email}": LOGIN_MAX_PER_PAIR,
        f"login:email:{email}": LOGIN_MAX_PER_EMAIL,
        f"login:ip:{client.ip}": LOGIN_MAX_PER_IP,
    }
    for key, limit in keys.items():
        if await limiter.hits(key, LOGIN_WINDOW_S) >= limit:
            audit.record(session, "auth.login_throttled", None, email_domain=email.split("@")[-1])
            await session.commit()
            raise RateLimited("Too many failed sign-in attempts. Wait 15 minutes and try again.")

    user = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
    ok = verify_password(password, user.password_hash if user else None)
    if not ok or user is None or not user.is_active:
        for key in keys:
            await limiter.hit(key, LOGIN_WINDOW_S)
        audit.record(session, "auth.login_failed", user.id if user else None)
        await session.commit()
        raise InvalidCredentials()

    if password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    await limiter.reset(f"login:pair:{client.ip}:{email}")
    tokens = await _issue(session, user, settings, client)
    audit.record(session, "auth.login", user.id)
    await session.commit()
    return tokens


async def refresh(
    session: AsyncSession, settings: Settings, client: ClientInfo, refresh_token: str | None
) -> IssuedTokens:
    if not refresh_token:
        raise NotAuthenticated("No refresh token.")
    current = (
        await session.execute(
            select(AuthSession)
            .where(AuthSession.refresh_token_hash == hash_refresh_token(refresh_token))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if current is None:
        raise NotAuthenticated("Refresh token not recognised.")

    now = datetime.now(UTC)
    if current.revoked_at is not None:
        # A rotated token was presented again: assume theft and end the whole lineage.
        await session.execute(
            update(AuthSession)
            .where(AuthSession.family_id == current.family_id, AuthSession.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        audit.record(
            session, "auth.refresh_reuse_detected", current.user_id, family_id=str(current.family_id)
        )
        notify(
            session,
            current.user_id,
            "A sign-in session was ended for safety",
            source="auth",
            level="warning",
            body="An old session token was reused (it may have been copied). The session was closed.",
            link="/settings",
        )
        await session.commit()
        log.warning("refresh_token_reuse", user_id=str(current.user_id))
        raise NotAuthenticated("Session ended for security reasons. Please sign in again.")
    if current.expires_at <= now:
        raise NotAuthenticated("Session expired. Please sign in again.")

    user = await session.get(User, current.user_id)
    if user is None or not user.is_active:
        raise NotAuthenticated("Account unavailable.")
    current.revoked_at = now
    tokens = await _issue(session, user, settings, client, family_id=current.family_id)
    await session.commit()
    return tokens


async def logout(session: AsyncSession, refresh_token: str | None) -> None:
    if not refresh_token:
        return
    current = (
        await session.execute(
            select(AuthSession).where(AuthSession.refresh_token_hash == hash_refresh_token(refresh_token))
        )
    ).scalar_one_or_none()
    if current is None:
        return
    now = datetime.now(UTC)
    await session.execute(
        update(AuthSession)
        .where(AuthSession.family_id == current.family_id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    audit.record(session, "auth.logout", current.user_id)
    await session.commit()


async def logout_all(session: AsyncSession, user_id: uuid.UUID) -> int:
    result = await session.execute(
        update(AuthSession)
        .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )
    audit.record(session, "auth.logout_all", user_id)
    await session.commit()
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


async def list_sessions(session: AsyncSession, user_id: uuid.UUID) -> list[AuthSession]:
    """Active (not revoked, not expired) sessions, newest first."""
    now = datetime.now(UTC)
    q = (
        select(AuthSession)
        .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None), AuthSession.expires_at > now)
        .order_by(AuthSession.created_at.desc())
    )
    return list((await session.execute(q)).scalars())


async def revoke_session(session: AsyncSession, user_id: uuid.UUID, session_id: uuid.UUID) -> None:
    target = await session.get(AuthSession, session_id)
    if target is None or target.user_id != user_id:
        raise NotFound("Session not found.")
    await session.execute(
        update(AuthSession)
        .where(AuthSession.family_id == target.family_id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )
    audit.record(session, "auth.session_revoked", user_id)
    await session.commit()

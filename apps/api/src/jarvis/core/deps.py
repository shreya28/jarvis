"""FastAPI dependencies shared by all modules."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from jarvis.core.config import Settings
from jarvis.core.errors import NotAuthenticated
from jarvis.core.redis import RateLimiter
from jarvis.core.security import AccessClaims, decode_access_token
from jarvis.db.session import Database
from jarvis.modules.auth.models import AuthSession, User


def get_settings_dep(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_database(request: Request) -> Database:
    db: Database = request.app.state.db
    return db


async def get_session(db: Annotated[Database, Depends(get_database)]) -> AsyncIterator[AsyncSession]:
    async for session in db.session():
        yield session


def get_redis(request: Request) -> Redis:
    redis: Redis = request.app.state.redis
    return redis


def get_rate_limiter(request: Request) -> RateLimiter:
    limiter: RateLimiter = request.app.state.rate_limiter
    return limiter


_bearer = HTTPBearer(auto_error=False)


async def get_current_claims(
    settings: Annotated[Settings, Depends(get_settings_dep)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> AccessClaims:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise NotAuthenticated(headers={"WWW-Authenticate": "Bearer"})
    claims = decode_access_token(credentials.credentials, settings.secret_key.get_secret_value())
    if claims is None:
        raise NotAuthenticated("Access token is invalid or expired.", headers={"WWW-Authenticate": "Bearer"})
    return claims


async def get_current_user(
    claims: Annotated[AccessClaims, Depends(get_current_claims)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> User:
    """Valid token AND the session is still live AND the user is active (logout takes effect at once)."""
    return await user_for_claims(session, claims)


async def user_for_claims(session: AsyncSession, claims: AccessClaims) -> User:
    row = (
        await session.execute(
            select(User, AuthSession.revoked_at)
            .join(AuthSession, AuthSession.user_id == User.id)
            .where(AuthSession.id == claims.session_id, User.id == claims.user_id)
        )
    ).first()
    if row is None:
        raise NotAuthenticated("Session not found.")
    user, revoked_at = row
    if revoked_at is not None or not user.is_active:
        raise NotAuthenticated("Session has ended.")
    return user


SessionDep = Annotated[AsyncSession, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_settings_dep)]
CurrentUser = Annotated[User, Depends(get_current_user)]
CurrentClaims = Annotated[AccessClaims, Depends(get_current_claims)]

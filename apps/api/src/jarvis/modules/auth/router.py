from __future__ import annotations

import ipaddress
import uuid
from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Request, Response, status
from fastapi.responses import JSONResponse

from jarvis.core.config import Settings
from jarvis.core.deps import CurrentClaims, CurrentUser, SessionDep, SettingsDep, get_rate_limiter
from jarvis.core.errors import NotAuthenticated, problem
from jarvis.core.redis import RateLimiter
from jarvis.modules.auth import service
from jarvis.modules.auth.schemas import AuthStatusOut, LoginIn, RegisterIn, SessionOut, TokenOut, UserOut

router = APIRouter(prefix="/auth", tags=["auth"])

REFRESH_COOKIE = "jarvis_refresh"
REFRESH_COOKIE_PATH = "/api/v1/auth"
LimiterDep = Annotated[RateLimiter, Depends(get_rate_limiter)]


def _client(request: Request) -> service.ClientInfo:
    host = request.client.host if request.client else None
    # The API only listens on loopback; a forwarded address is trusted only from a local proxy (Next.js).
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded and host:
        try:
            if ipaddress.ip_address(host).is_loopback:
                candidate = forwarded.split(",")[0].strip()
                ipaddress.ip_address(candidate)
                host = candidate
        except ValueError:
            pass
    return service.ClientInfo(ip=host, user_agent=request.headers.get("user-agent"))


def _set_refresh_cookie(response: Response, token: str, settings: Settings) -> None:
    response.set_cookie(
        REFRESH_COOKIE,
        token,
        max_age=settings.refresh_token_ttl_days * 86400,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=settings.is_production,
        samesite="strict",
    )


def _clear_refresh_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        REFRESH_COOKIE,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=settings.is_production,
        samesite="strict",
    )


def _token_out(tokens: service.IssuedTokens) -> TokenOut:
    return TokenOut(
        access_token=tokens.access_token,
        expires_in=tokens.expires_in,
        user=UserOut.model_validate(tokens.user),
    )


@router.get("/status", response_model=AuthStatusOut)
async def auth_status(session: SessionDep, settings: SettingsDep) -> AuthStatusOut:
    count = await service.user_count(session)
    return AuthStatusOut(
        setup_required=count == 0, registration_open=count == 0 or settings.allow_registration
    )


@router.post("/register", response_model=TokenOut, status_code=status.HTTP_201_CREATED)
async def register(
    body: RegisterIn,
    request: Request,
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
    limiter: LimiterDep,
) -> TokenOut:
    tokens = await service.register(
        session, settings, limiter, _client(request), body.email, body.display_name, body.password
    )
    _set_refresh_cookie(response, tokens.refresh_token, settings)
    return _token_out(tokens)


@router.post("/login", response_model=TokenOut)
async def login(
    body: LoginIn,
    request: Request,
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
    limiter: LimiterDep,
) -> TokenOut:
    tokens = await service.login(session, settings, limiter, _client(request), body.email, body.password)
    _set_refresh_cookie(response, tokens.refresh_token, settings)
    return _token_out(tokens)


@router.post(
    "/refresh",
    response_model=TokenOut,
    responses={
        204: {"description": "No session cookie: not signed in"},
        401: {"description": "Sign in again"},
    },
)
async def refresh(
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    jarvis_refresh: Annotated[str | None, Cookie()] = None,
) -> Response:
    if not jarvis_refresh:
        # Normal "not signed in" answer on app start; not an error.
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    try:
        tokens = await service.refresh(session, settings, _client(request), jarvis_refresh)
    except NotAuthenticated as exc:
        # Do not leave a dead cookie behind; the client must sign in again.
        failed = problem(exc.status, exc.code, exc.title, exc.detail)
        _clear_refresh_cookie(failed, settings)
        return failed
    response = JSONResponse(_token_out(tokens).model_dump(mode="json"))
    _set_refresh_cookie(response, tokens.refresh_token, settings)
    return response


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    session: SessionDep, settings: SettingsDep, jarvis_refresh: Annotated[str | None, Cookie()] = None
) -> Response:
    await service.logout(session, jarvis_refresh)
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    _clear_refresh_cookie(response, settings)
    return response


@router.post("/logout-all", status_code=status.HTTP_204_NO_CONTENT)
async def logout_all(user: CurrentUser, session: SessionDep, settings: SettingsDep) -> Response:
    await service.logout_all(session, user.id)
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    _clear_refresh_cookie(response, settings)
    return response


@router.get("/me", response_model=UserOut)
async def me(user: CurrentUser) -> UserOut:
    return UserOut.model_validate(user)


@router.get("/sessions", response_model=list[SessionOut])
async def list_sessions(user: CurrentUser, claims: CurrentClaims, session: SessionDep) -> list[SessionOut]:
    rows = await service.list_sessions(session, user.id)
    return [
        SessionOut(
            id=s.id,
            created_at=s.created_at,
            expires_at=s.expires_at,
            user_agent=s.user_agent,
            ip=str(s.ip) if s.ip else None,
            current=s.id == claims.session_id,
        )
        for s in rows
    ]


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_session(session_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> Response:
    await service.revoke_session(session, user.id, session_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

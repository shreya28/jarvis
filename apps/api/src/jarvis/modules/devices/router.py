"""Device pairing endpoints (ADR 0018).

`/pair`, `/refresh` and `/unpair` take no cookie and no access token: the pairing code or the device's refresh
token in the JSON body is the credential. Responses carrying tokens are never cached.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, Field, field_validator

from jarvis.core.deps import CurrentUser, SessionDep, SettingsDep, get_rate_limiter
from jarvis.core.redis import RateLimiter
from jarvis.modules.auth.router import _client
from jarvis.modules.auth.schemas import UserOut
from jarvis.modules.devices import service

router = APIRouter(prefix="/devices", tags=["devices"])
LimiterDep = Annotated[RateLimiter, Depends(get_rate_limiter)]
NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}


class PairingOut(BaseModel):
    code: str = Field(description="Type this into the JARVIS app on the phone. Works once.")
    expires_at: datetime


class PairIn(BaseModel):
    code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=60, description="A name you will recognise, e.g. 'Pixel 8'")
    platform: Literal["android", "ios"]

    @field_validator("name")
    @classmethod
    def _clean_name(cls, v: str) -> str:
        cleaned = " ".join("".join(ch for ch in v if ch.isprintable()).split())
        if not cleaned:
            raise ValueError("Give the device a name.")
        return cleaned


class RefreshIn(BaseModel):
    refresh_token: str = Field(min_length=20, max_length=200)


class DeviceTokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105 - OAuth token type, not a secret
    expires_in: int
    refresh_token: str = Field(description="Keep in the platform keystore; it rotates on every refresh")
    device_id: uuid.UUID
    user: UserOut


class DeviceOut(BaseModel):
    id: uuid.UUID
    name: str
    platform: str
    created_at: datetime
    last_seen_at: datetime | None
    active: bool = Field(description="False once its session expired or was signed out")


def _token_out(result: service.PairedTokens) -> DeviceTokenOut:
    t = result.tokens
    return DeviceTokenOut(
        access_token=t.access_token,
        expires_in=t.expires_in,
        refresh_token=t.refresh_token,
        device_id=result.device.id,
        user=UserOut.model_validate(t.user),
    )


@router.post("/pairings", response_model=PairingOut, status_code=status.HTTP_201_CREATED)
async def create_pairing(user: CurrentUser, session: SessionDep, response: Response) -> PairingOut:
    pairing = await service.create_pairing(session, user.id)
    response.headers.update(NO_STORE)
    return PairingOut(code=pairing.code, expires_at=pairing.expires_at)


@router.delete("/pairings", status_code=status.HTTP_204_NO_CONTENT)
async def cancel_pairing(user: CurrentUser, session: SessionDep) -> Response:
    await service.cancel_pairing(session, user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/pair", response_model=DeviceTokenOut, status_code=status.HTTP_201_CREATED)
async def pair(
    body: PairIn,
    request: Request,
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
    limiter: LimiterDep,
) -> DeviceTokenOut:
    result = await service.pair(
        session, settings, limiter, _client(request), body.code, body.name, body.platform
    )
    response.headers.update(NO_STORE)
    return _token_out(result)


@router.post("/refresh", response_model=DeviceTokenOut)
async def refresh(
    body: RefreshIn, request: Request, response: Response, session: SessionDep, settings: SettingsDep
) -> DeviceTokenOut:
    result = await service.refresh(session, settings, _client(request), body.refresh_token)
    response.headers.update(NO_STORE)
    return _token_out(result)


@router.post("/unpair", status_code=status.HTTP_204_NO_CONTENT)
async def unpair(body: RefreshIn, session: SessionDep) -> Response:
    await service.unpair_self(session, body.refresh_token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("", response_model=list[DeviceOut])
async def list_devices(user: CurrentUser, session: SessionDep) -> list[DeviceOut]:
    return [
        DeviceOut(
            id=d.id,
            name=d.name,
            platform=d.platform,
            created_at=d.created_at,
            last_seen_at=d.last_seen_at,
            active=active,
        )
        for d, active in await service.list_devices(session, user.id)
    ]


@router.delete("/{device_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_device(device_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> Response:
    await service.remove_device(session, user.id, device_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

"""Per-user preferences. Unknown keys are rejected; missing keys fall back to defaults."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.dialects.postgresql import insert

from jarvis.core.deps import CurrentUser, SessionDep
from jarvis.modules.audit import service as audit
from jarvis.modules.settings.models import UserSettings

router = APIRouter(prefix="/settings", tags=["settings"])


class QuietHours(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = False
    start: str = Field(default="22:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    end: str = Field(default="07:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")


class SettingsData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    theme: Literal["dark", "light", "system"] = "dark"
    reduced_motion: Literal["system", "on", "off"] = "system"
    density: Literal["comfortable", "compact"] = "comfortable"
    assistant_name: str = Field(default="JARVIS", min_length=1, max_length=40)
    timezone: str = Field(default="Asia/Kolkata", max_length=64)
    quiet_hours: QuietHours = Field(default_factory=QuietHours)
    desktop_notifications: bool = False


class SettingsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    theme: Literal["dark", "light", "system"] | None = None
    reduced_motion: Literal["system", "on", "off"] | None = None
    density: Literal["comfortable", "compact"] | None = None
    assistant_name: str | None = Field(default=None, min_length=1, max_length=40)
    timezone: str | None = Field(default=None, max_length=64)
    quiet_hours: QuietHours | None = None
    desktop_notifications: bool | None = None


async def load(session: SessionDep, user: CurrentUser) -> SettingsData:
    row = await session.get(UserSettings, user.id)
    return SettingsData.model_validate(row.data if row else {})


@router.get("", response_model=SettingsData)
async def get_settings(user: CurrentUser, session: SessionDep) -> SettingsData:
    return await load(session, user)


@router.patch("", response_model=SettingsData)
async def patch_settings(body: SettingsPatch, user: CurrentUser, session: SessionDep) -> SettingsData:
    current = await load(session, user)
    changes = body.model_dump(exclude_none=True)
    merged = SettingsData.model_validate({**current.model_dump(), **changes})
    data = merged.model_dump()
    stmt = insert(UserSettings).values(user_id=user.id, data=data)
    stmt = stmt.on_conflict_do_update(index_elements=[UserSettings.user_id], set_={"data": data})
    await session.execute(stmt)
    audit.record(session, "settings.update", user.id, keys=sorted(changes))
    await session.commit()
    return merged

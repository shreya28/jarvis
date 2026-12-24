"""Per-user preferences. Unknown keys are rejected; missing keys fall back to defaults."""

from __future__ import annotations

import re
from typing import Literal

from fastapi import APIRouter
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy.dialects.postgresql import insert

from jarvis.core.deps import CurrentUser, SessionDep
from jarvis.modules.audit import service as audit
from jarvis.modules.settings.models import UserSettings

router = APIRouter(prefix="/settings", tags=["settings"])

MODEL_REF = r"^(ollama|gemini|openrouter|xai):[^\s]{1,150}$"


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
    default_model: str | None = Field(default=None, max_length=160, pattern=MODEL_REF)
    fallback_models: list[str] = Field(default_factory=list, max_length=3)
    # Voice (Phase 4). The microphone device is chosen per browser and kept there, not here.
    speak_replies: Literal["voice", "always", "never"] = "voice"
    voice_auto_send: bool = True
    wake_word_enabled: bool = False
    # Memory (Phase 5).
    use_memory: bool = True  # give relevant memories to the model
    learn_from_conversations: bool = True  # extract new memories from what the owner says
    # Agents (Phase 6). Reversible (L2) actions such as saving a memory or a reminder run without asking;
    # destructive (L3) and financial/external (L4) actions always need approval, whatever this says.
    agents_auto_reversible: bool = True

    @field_validator("fallback_models")
    @classmethod
    def _check_refs(cls, v: list[str]) -> list[str]:
        for ref in v:
            if not re.fullmatch(MODEL_REF, ref) or len(ref) > 160:
                raise ValueError(f"'{ref}' is not a model reference like 'ollama:model-name'")
        return v


class SettingsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    theme: Literal["dark", "light", "system"] | None = None
    reduced_motion: Literal["system", "on", "off"] | None = None
    density: Literal["comfortable", "compact"] | None = None
    assistant_name: str | None = Field(default=None, min_length=1, max_length=40)
    timezone: str | None = Field(default=None, max_length=64)
    quiet_hours: QuietHours | None = None
    desktop_notifications: bool | None = None
    default_model: str | None = Field(default=None, max_length=160, pattern=MODEL_REF)
    fallback_models: list[str] | None = Field(default=None, max_length=3)
    speak_replies: Literal["voice", "always", "never"] | None = None
    voice_auto_send: bool | None = None
    wake_word_enabled: bool | None = None
    use_memory: bool | None = None
    learn_from_conversations: bool | None = None
    agents_auto_reversible: bool | None = None


async def load(session: SessionDep, user: CurrentUser) -> SettingsData:
    row = await session.get(UserSettings, user.id)
    return SettingsData.model_validate(row.data if row else {})


@router.get("", response_model=SettingsData)
async def get_settings(user: CurrentUser, session: SessionDep) -> SettingsData:
    return await load(session, user)


@router.patch("", response_model=SettingsData)
async def patch_settings(body: SettingsPatch, user: CurrentUser, session: SessionDep) -> SettingsData:
    current = await load(session, user)
    changes = body.model_dump(exclude_unset=True)
    try:
        merged = SettingsData.model_validate({**current.model_dump(), **changes})
    except ValidationError as exc:  # cross-field / list-item rules → 422 like any other bad input
        raise RequestValidationError(exc.errors(include_url=False, include_context=False)) from None
    data = merged.model_dump()
    stmt = insert(UserSettings).values(user_id=user.id, data=data)
    stmt = stmt.on_conflict_do_update(index_elements=[UserSettings.user_id], set_={"data": data})
    await session.execute(stmt)
    audit.record(session, "settings.update", user.id, keys=sorted(changes))
    await session.commit()
    return merged

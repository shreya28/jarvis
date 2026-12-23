from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import text

from jarvis.core.config import __version__
from jarvis.core.deps import CurrentUser, SessionDep, SettingsDep

router = APIRouter(prefix="/system", tags=["system"])


class SystemInfoOut(BaseModel):
    version: str
    environment: str
    migration_revision: str | None


@router.get("/info", response_model=SystemInfoOut)
async def info(_: CurrentUser, session: SessionDep, settings: SettingsDep) -> SystemInfoOut:
    revision = (await session.execute(text("SELECT version_num FROM alembic_version"))).scalar_one_or_none()
    return SystemInfoOut(version=__version__, environment=settings.env.value, migration_revision=revision)

"""Career API (ADR 0016). The owner's own actions; agents go through tools and the gateway."""

from __future__ import annotations

import base64
import binascii
import uuid
from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from jarvis.core.deps import CurrentUser, SessionDep, SettingsDep
from jarvis.modules.career import service as svc

router = APIRouter(prefix="/career", tags=["career"])


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Position(_Body):
    company: str = Field(default="", max_length=160)
    title: str = Field(default="", max_length=160)
    description: str = Field(default="", max_length=3000)
    location: str = Field(default="", max_length=160)
    start: str = Field(default="", max_length=20)
    end: str = Field(default="", max_length=20)


class Education(_Body):
    school: str = Field(min_length=1, max_length=160)
    degree: str = Field(default="", max_length=160)
    start: str = Field(default="", max_length=20)
    end: str = Field(default="", max_length=20)
    notes: str = Field(default="", max_length=600)


class Certification(_Body):
    name: str = Field(min_length=1, max_length=160)
    authority: str = Field(default="", max_length=160)
    start: str = Field(default="", max_length=20)


class ProfileData(_Body):
    name: str = Field(default="", max_length=120)
    headline: str = Field(default="", max_length=220)
    summary: str = Field(default="", max_length=2600)
    location: str = Field(default="", max_length=120)
    positions: list[Position] = Field(default_factory=list, max_length=40)
    education: list[Education] = Field(default_factory=list, max_length=20)
    skills: list[str] = Field(default_factory=list, max_length=200)
    certifications: list[Certification] = Field(default_factory=list, max_length=40)


class Preferences(_Body):
    roles: list[str] = Field(default_factory=list, max_length=12)
    locations: list[str] = Field(default_factory=list, max_length=12)
    work_modes: list[Literal["remote", "hybrid", "onsite"]] = Field(default_factory=list, max_length=3)
    internships_only: bool = True
    min_stipend: int | None = Field(default=None, ge=0, le=10_000_000)


class ProfileIn(_Body):
    data: ProfileData | None = None
    preferences: Preferences | None = None


class ImportIn(_Body):
    filename: str = Field(min_length=1, max_length=200)
    content_base64: str = Field(min_length=1, max_length=28_000_000)  # 20 MB file


class SourceIn(_Body):
    board: str = Field(min_length=1, max_length=300)
    provider: Literal["greenhouse", "lever", "ashby"] | None = None
    company: str | None = Field(default=None, max_length=120)


class AnalyzeIn(_Body):
    text: str = Field(min_length=20, max_length=40_000)
    title: str = Field(default="", max_length=200)


class ManualIn(_Body):
    company: str = Field(min_length=1, max_length=120)
    title: str = Field(min_length=1, max_length=200)
    location: str | None = Field(default=None, max_length=200)
    link: str | None = Field(default=None, max_length=500)
    deadline: date | None = None
    description: str = Field(default="", max_length=40_000)


class ApplicationIn(_Body):
    stage: (
        Literal["discover", "research", "match", "prepare", "review", "approve", "submit", "track"] | None
    ) = None
    outcome: Literal["interviewing", "offer", "rejected", "withdrawn", "no_response"] | None = None
    notes: str | None = Field(default=None, max_length=4000)
    next_action: str | None = Field(default=None, max_length=200)
    next_action_on: date | None = None
    clear_next: bool = False


class GenerateIn(_Body):
    kind: Literal["resume", "cover_letter", "hr_message", "interview_prep"]


class DocumentIn(_Body):
    kind: Literal["resume", "cover_letter", "hr_message", "interview_prep", "note"] = "note"
    title: str = Field(default="", max_length=200)
    body: str = Field(min_length=1, max_length=60_000)
    opportunity_id: uuid.UUID | None = None


class EraseIn(_Body):
    confirm: Literal["ERASE CAREER DATA"]


@router.get("/overview")
async def overview(user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.overview(session, user.id)


@router.get("/profile")
async def get_profile(user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.profile(session, user.id)


@router.put("/profile")
async def put_profile(body: ProfileIn, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.save_profile(
        session,
        user.id,
        body.data.model_dump() if body.data else None,
        body.preferences.model_dump() if body.preferences else None,
    )


@router.post("/profile/import")
async def import_profile(body: ImportIn, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    try:
        raw = base64.b64decode(body.content_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise svc.CareerRefused("The file could not be read (bad encoding).") from exc
    return await svc.import_archive(session, user.id, body.filename, raw)


@router.get("/sources")
async def list_sources(user: CurrentUser, session: SessionDep) -> list[dict[str, Any]]:
    return await svc.sources(session, user.id)


@router.post("/sources", status_code=201)
async def add_source(
    body: SourceIn, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> dict[str, Any]:
    return await svc.add_source(session, settings, user.id, body.board, body.provider, body.company)


@router.post("/sources/refresh")
async def refresh_all(user: CurrentUser, session: SessionDep, settings: SettingsDep) -> dict[str, Any]:
    return await svc.refresh_all(session, settings, user.id)


@router.post("/sources/{source_id}/refresh")
async def refresh_source(
    source_id: uuid.UUID, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> dict[str, Any]:
    return await svc.refresh_source(session, settings, user.id, source_id)


@router.delete("/sources/{source_id}", status_code=204)
async def remove_source(source_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> Response:
    await svc.remove_source(session, user.id, source_id)
    return Response(status_code=204)


@router.get("/opportunities")
async def opportunities(
    user: CurrentUser,
    session: SessionDep,
    q: str | None = Query(default=None, max_length=100),
    internships: bool | None = None,
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    return await svc.recommendations(session, user.id, limit=limit, query=q, internships=internships)


@router.post("/opportunities", status_code=201)
async def add_opportunity(body: ManualIn, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.add_manual(session, user.id, body.model_dump())


@router.get("/opportunities/{opp_id}")
async def get_opportunity(opp_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.opportunity(session, user.id, opp_id)


@router.delete("/opportunities/{opp_id}", status_code=204)
async def remove_opportunity(opp_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> Response:
    await svc.remove_opportunity(session, user.id, opp_id)
    return Response(status_code=204)


@router.post("/analyze")
async def analyze_jd(body: AnalyzeIn, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    p = await svc.profile(session, user.id)
    return svc.analyze_text(body.text, body.title, p["data"], p["preferences"])


@router.get("/research")
async def research(
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
    company: str = Query(min_length=1, max_length=120),
) -> dict[str, Any]:
    return await svc.research(session, settings, user.id, company)


@router.get("/applications")
async def list_applications(user: CurrentUser, session: SessionDep) -> list[dict[str, Any]]:
    return await svc.applications(session, user.id)


@router.post("/opportunities/{opp_id}/track", status_code=201)
async def track(opp_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.track(session, user.id, opp_id)


@router.patch("/applications/{app_id}")
async def update_application(
    app_id: uuid.UUID, body: ApplicationIn, user: CurrentUser, session: SessionDep
) -> dict[str, Any]:
    return await svc.update_application(
        session,
        user.id,
        app_id,
        stage=body.stage,
        outcome=body.outcome,
        notes=body.notes,
        next_action=body.next_action,
        next_action_on=body.next_action_on,
        clear_next=body.clear_next,
    )


@router.delete("/applications/{app_id}", status_code=204)
async def remove_application(app_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> Response:
    await svc.remove_application(session, user.id, app_id)
    return Response(status_code=204)


@router.get("/documents")
async def list_documents(
    user: CurrentUser, session: SessionDep, opportunity_id: uuid.UUID | None = None
) -> list[dict[str, Any]]:
    return await svc.documents(session, user.id, opportunity_id)


@router.post("/opportunities/{opp_id}/documents", status_code=201)
async def generate_document(
    opp_id: uuid.UUID, body: GenerateIn, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> dict[str, Any]:
    return await svc.generate(session, settings, user.id, opp_id, body.kind)


@router.post("/documents", status_code=201)
async def create_document(body: DocumentIn, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.save_document(
        session, user.id, body=body.body, title=body.title, kind=body.kind, opp_id=body.opportunity_id
    )


@router.put("/documents/{doc_id}")
async def update_document(
    doc_id: uuid.UUID, body: DocumentIn, user: CurrentUser, session: SessionDep
) -> dict[str, Any]:
    return await svc.save_document(
        session,
        user.id,
        body=body.body,
        title=body.title,
        kind=body.kind,
        opp_id=body.opportunity_id,
        doc_id=doc_id,
    )


@router.delete("/documents/{doc_id}", status_code=204)
async def remove_document(doc_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> Response:
    await svc.remove_document(session, user.id, doc_id)
    return Response(status_code=204)


@router.post("/erase")
async def erase(body: EraseIn, user: CurrentUser, session: SessionDep) -> dict[str, int]:
    return await svc.erase(session, user.id)

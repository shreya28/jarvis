"""Research and documents API (ADR 0017). The owner's own actions; agents go through tools and the gateway."""

from __future__ import annotations

import base64
import binascii
import uuid
from typing import Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from jarvis.core.deps import CurrentUser, SessionDep
from jarvis.modules.research import service as svc

router = APIRouter(prefix="/research", tags=["research"])


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProjectIn(_Body):
    title: str = Field(min_length=1, max_length=200)
    question: str = Field(default="", max_length=4000)


class ProjectPatch(_Body):
    title: str | None = Field(default=None, max_length=200)
    question: str | None = Field(default=None, max_length=4000)
    notes: str | None = Field(default=None, max_length=20000)


class SearchIn(_Body):
    query: str = Field(min_length=2, max_length=300)
    kind: Literal["papers", "web"] = "papers"
    providers: list[Literal["openalex", "crossref", "arxiv"]] | None = Field(default=None, max_length=3)
    limit: int = Field(default=8, ge=1, le=20)


class SourceIn(_Body):
    ref: str | None = Field(default=None, max_length=20)
    doi: str | None = Field(default=None, max_length=200)
    url: str | None = Field(default=None, max_length=1000)
    title: str | None = Field(default=None, max_length=500)
    authors: list[str] = Field(default_factory=list, max_length=30)
    year: int | None = Field(default=None, ge=1500, le=2200)
    venue: str | None = Field(default=None, max_length=300)
    abstract: str = Field(default="", max_length=20000)


class FileIn(_Body):
    filename: str = Field(min_length=1, max_length=200)
    content_base64: str = Field(min_length=1, max_length=28_000_000)  # 20 MB file


class SourcePatch(_Body):
    notes: str = Field(max_length=10000)


class FindingIn(_Body):
    source_id: uuid.UUID
    quote: str = Field(min_length=8, max_length=3000)
    note: str = Field(default="", max_length=4000)


class GenerateIn(_Body):
    kind: Literal["summary", "literature_review", "comparison", "gaps", "report"]
    instructions: str = Field(default="", max_length=1000)


class DocumentIn(_Body):
    title: str = Field(min_length=1, max_length=300)
    body: str = Field(default="", max_length=600_000)
    project_id: uuid.UUID | None = None


class EraseIn(_Body):
    confirm: Literal["ERASE RESEARCH DATA"]


def _decode(b64: str) -> bytes:
    try:
        return base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise svc.ResearchRefused("The file could not be read (bad encoding).") from exc


@router.get("/overview")
async def overview(user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.overview(session, user.id)


@router.post("/search")
async def search(body: SearchIn, user: CurrentUser) -> dict[str, Any]:
    return await svc.search(user.id, body.query, body.kind, list(body.providers or []) or None, body.limit)


@router.get("/projects")
async def list_projects(user: CurrentUser, session: SessionDep) -> list[dict[str, Any]]:
    return await svc.projects(session, user.id)


@router.post("/projects", status_code=201)
async def create_project(body: ProjectIn, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.create_project(session, user.id, body.title, body.question)


@router.get("/projects/{project_id}")
async def get_project(project_id: str, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.project(session, user.id, project_id)


@router.patch("/projects/{project_id}")
async def patch_project(
    project_id: str, body: ProjectPatch, user: CurrentUser, session: SessionDep
) -> dict[str, Any]:
    return await svc.update_project(session, user.id, project_id, body.model_dump(exclude_unset=True))


@router.delete("/projects/{project_id}")
async def delete_project(project_id: str, user: CurrentUser, session: SessionDep) -> Response:
    await svc.delete_project(session, user.id, project_id)
    return Response(status_code=204)


@router.post("/projects/{project_id}/sources", status_code=201)
async def add_source(
    project_id: str, body: SourceIn, user: CurrentUser, session: SessionDep
) -> dict[str, Any]:
    return await svc.add_source(session, user.id, project_id, body.model_dump(exclude_none=True))


@router.post("/projects/{project_id}/files", status_code=201)
async def add_file(project_id: str, body: FileIn, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.upload(session, user.id, project_id, body.filename, _decode(body.content_base64))


@router.post("/analyze")
async def analyze(body: FileIn, user: CurrentUser) -> dict[str, Any]:
    """Facts about a file without keeping it."""
    del user
    return await svc.analyze_file(body.filename, _decode(body.content_base64))


@router.get("/sources/{source_id}")
async def get_source(source_id: str, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.source_detail(session, user.id, source_id)


@router.post("/sources/{source_id}/fetch")
async def fetch_source(source_id: str, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.fetch_source(session, user.id, source_id)


@router.patch("/sources/{source_id}")
async def patch_source(
    source_id: str, body: SourcePatch, user: CurrentUser, session: SessionDep
) -> dict[str, Any]:
    return await svc.update_source(session, user.id, source_id, body.notes)


@router.delete("/sources/{source_id}")
async def delete_source(source_id: str, user: CurrentUser, session: SessionDep) -> Response:
    await svc.remove_source(session, user.id, source_id)
    return Response(status_code=204)


@router.post("/findings", status_code=201)
async def add_finding(body: FindingIn, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.add_finding(session, user.id, str(body.source_id), body.quote, body.note)


@router.delete("/findings/{finding_id}")
async def delete_finding(finding_id: str, user: CurrentUser, session: SessionDep) -> Response:
    await svc.remove_finding(session, user.id, finding_id)
    return Response(status_code=204)


@router.get("/projects/{project_id}/compare")
async def compare(project_id: str, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.compare(session, user.id, project_id)


@router.get("/projects/{project_id}/gaps")
async def gaps(project_id: str, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.gaps(session, user.id, project_id)


@router.get("/projects/{project_id}/bibliography")
async def bibliography(
    project_id: str,
    user: CurrentUser,
    session: SessionDep,
    style: Literal["apa", "ieee", "bibtex"] = Query(default="apa"),
) -> dict[str, Any]:
    return await svc.bibliography(session, user.id, project_id, style)


@router.post("/projects/{project_id}/reports", status_code=201)
async def generate(
    project_id: str, body: GenerateIn, request: Request, user: CurrentUser, session: SessionDep
) -> dict[str, Any]:
    return await svc.generate(request.app.state, session, user.id, project_id, body.kind, body.instructions)


@router.get("/reports")
async def list_reports(
    user: CurrentUser, session: SessionDep, kind: str | None = Query(default=None, max_length=30)
) -> list[dict[str, Any]]:
    return await svc.reports(session, user.id, kind)


@router.post("/documents", status_code=201)
async def create_document(body: DocumentIn, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.save_document(
        session,
        user.id,
        title=body.title,
        body=body.body,
        project_id=str(body.project_id) if body.project_id else None,
    )


@router.get("/reports/{report_id}")
async def get_report(report_id: str, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.report(session, user.id, report_id)


@router.put("/reports/{report_id}")
async def put_report(
    report_id: str, body: DocumentIn, user: CurrentUser, session: SessionDep
) -> dict[str, Any]:
    return await svc.save_document(session, user.id, title=body.title, body=body.body, report_id=report_id)


@router.delete("/reports/{report_id}")
async def delete_report(report_id: str, user: CurrentUser, session: SessionDep) -> Response:
    await svc.remove_report(session, user.id, report_id)
    return Response(status_code=204)


@router.get("/reports/{report_id}/export")
async def export(
    report_id: str,
    user: CurrentUser,
    session: SessionDep,
    format: Literal["md", "docx", "xlsx", "pptx", "pdf", "html"] = Query(default="md"),
) -> Response:
    data, name, mime = await svc.export(session, user.id, report_id, format)
    headers = {
        "Content-Disposition": f"attachment; filename=\"{name}\"; filename*=UTF-8''{quote(name)}",
        "Cache-Control": "no-store",
    }
    if format == "html":
        headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; sandbox"
    return Response(content=data, media_type=mime, headers=headers)


@router.post("/erase")
async def erase(body: EraseIn, user: CurrentUser, session: SessionDep) -> dict[str, int]:
    del body
    return await svc.erase(session, user.id)

"""Workspace API: projects, files, history, commands, preview and the live project socket (ADR 0009)."""

from __future__ import annotations

import asyncio
import contextlib
import json
import mimetypes
import uuid
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query, Request, Response, WebSocket, WebSocketDisconnect, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from jarvis.core import ws as wsauth
from jarvis.core.config import Settings
from jarvis.core.deps import CurrentUser, SessionDep, SettingsDep, get_rate_limiter
from jarvis.core.errors import NotFound, RateLimited
from jarvis.core.security import create_preview_token, decode_preview_token
from jarvis.db.session import Database
from jarvis.modules.audit import service as audit
from jarvis.modules.workspace import commands, events, service
from jarvis.modules.workspace.models import CommandRun, FileVersion, WorkspaceProject
from jarvis.modules.workspace.paths import PathError, clean_path, project_dir, resolve

router = APIRouter(prefix="/workspace", tags=["workspace"])

WRITE_RATE = (240, 60)
COMMAND_RATE = (30, 60)
PREVIEW_MAX_BYTES = 5 * 1024 * 1024
PREVIEW_CSP = "; ".join(
    [
        "sandbox allow-scripts allow-forms allow-modals",
        "default-src 'self' data: blob:",
        "script-src 'self' 'unsafe-inline'",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data: blob:",
        "font-src 'self' data:",
        "connect-src 'none'",
        "form-action 'none'",
        "frame-ancestors 'self'",
        "base-uri 'none'",
    ]
)


def _root(settings: Settings) -> Path:
    return settings.effective_workspace_root


def _config(settings: Settings) -> commands.RunnerConfig:
    return commands.RunnerConfig(
        root=_root(settings), python=settings.workspace_python, timeout=settings.workspace_command_timeout
    )


async def _limit(request: Request, user_id: uuid.UUID, kind: str, rate: tuple[int, int]) -> None:
    if await get_rate_limiter(request).hit(f"workspace-{kind}:{user_id}", rate[1]) > rate[0]:
        raise RateLimited("Too many workspace changes at once. Wait a minute and try again.")


# ------------------------------------------------------------------------------------------- schemas


class ProjectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    template: Literal["blank", "python", "web", "research"] = "blank"


class ProjectPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)


class ProjectOut(BaseModel):
    id: uuid.UUID
    name: str
    description: str
    created_at: datetime
    updated_at: datetime


class FileOut(BaseModel):
    path: str
    size: int
    language: str
    version: int | None
    text: bool
    modified_at: datetime


class FileContent(BaseModel):
    path: str
    content: str
    version: int
    language: str


class FileWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=1, max_length=400)
    content: str = Field(max_length=1024 * 1024)
    base_version: int | None = Field(default=None, ge=1)
    create: bool = False  # refuse if the file already exists


class FileSaved(BaseModel):
    path: str
    version: int
    operation: str


class RenameIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    from_path: str = Field(alias="from", min_length=1, max_length=400)
    to_path: str = Field(alias="to", min_length=1, max_length=400)


class RestoreIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=1, max_length=400)
    version: int = Field(ge=1)


class VersionOut(BaseModel):
    version: int
    operation: str
    actor: str
    deleted: bool
    size: int
    note: str | None
    run_id: uuid.UUID | None
    command_id: uuid.UUID | None
    created_at: datetime


class CommandIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    command: str = Field(min_length=1, max_length=500)


class CommandOut(BaseModel):
    id: uuid.UUID
    command: str
    actor: str
    status: str
    exit_code: int | None
    output: str
    truncated: bool
    duration_ms: int | None
    run_id: uuid.UUID | None
    created_at: datetime
    finished_at: datetime | None


def _project_out(p: WorkspaceProject) -> dict[str, Any]:
    return {
        "id": p.id,
        "name": p.name,
        "description": p.description,
        "created_at": p.created_at,
        "updated_at": p.updated_at,
    }


def _command_out(c: CommandRun) -> dict[str, Any]:
    return {
        "id": c.id,
        "command": c.command,
        "actor": c.actor,
        "status": c.status,
        "exit_code": c.exit_code,
        "output": c.output,
        "truncated": c.truncated,
        "duration_ms": c.duration_ms,
        "run_id": c.run_id,
        "created_at": c.created_at,
        "finished_at": c.finished_at,
    }


# ------------------------------------------------------------------------------------------ projects


@router.get("/projects", response_model=list[ProjectOut])
async def list_projects(user: CurrentUser, session: SessionDep) -> list[dict[str, Any]]:
    rows = await session.execute(
        select(WorkspaceProject)
        .where(WorkspaceProject.user_id == user.id)
        .order_by(WorkspaceProject.updated_at.desc())
    )
    return [_project_out(p) for p in rows.scalars()]


@router.post("/projects", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
async def create_project(
    body: ProjectIn, request: Request, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> dict[str, Any]:
    await _limit(request, user.id, "write", WRITE_RATE)
    project = await service.create_project(
        session, _root(settings), user.id, body.name, body.description, body.template
    )
    audit.record(
        session, "workspace.project_created", user.id, project_id=str(project.id), template=body.template
    )
    await session.commit()
    await session.refresh(project)
    return _project_out(project)


@router.get("/projects/{project_id}", response_model=ProjectOut)
async def get_project(project_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return _project_out(await service.get_project(session, user.id, project_id))


@router.patch("/projects/{project_id}", response_model=ProjectOut)
async def update_project(
    project_id: uuid.UUID, body: ProjectPatch, user: CurrentUser, session: SessionDep
) -> dict[str, Any]:
    project = await service.get_project(session, user.id, project_id)
    if body.name is not None:
        project.name = body.name.strip()
    if body.description is not None:
        project.description = body.description.strip()
    await session.commit()
    await session.refresh(project)
    return _project_out(project)


@router.delete("/projects/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project(
    project_id: uuid.UUID, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> Response:
    """Permanently deletes the project folder and its whole history. The web app asks for the name first."""
    project = await service.get_project(session, user.id, project_id)
    audit.record(session, "workspace.project_deleted", user.id, project_id=str(project.id), name=project.name)
    await service.delete_project(session, _root(settings), project)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --------------------------------------------------------------------------------------------- files


@router.get("/projects/{project_id}/files", response_model=list[FileOut])
async def list_files(
    project_id: uuid.UUID, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> list[Any]:
    project = await service.get_project(session, user.id, project_id)
    return list(await service.list_files(session, _root(settings), project))


@router.get("/projects/{project_id}/file", response_model=FileContent)
async def read_file(
    project_id: uuid.UUID,
    path: Annotated[str, Query(max_length=400)],
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    project = await service.get_project(session, user.id, project_id)
    rel, content, version = await service.read_file(session, _root(settings), project, path)
    await session.commit()
    from jarvis.modules.workspace.paths import language_of

    return {"path": rel, "content": content, "version": version, "language": language_of(rel)}


@router.put("/projects/{project_id}/file", response_model=FileSaved)
async def write_file(
    project_id: uuid.UUID,
    body: FileWrite,
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
) -> Any:
    await _limit(request, user.id, "write", WRITE_RATE)
    project = await service.get_project(session, user.id, project_id)
    try:
        row = await service.write_file(
            session,
            _root(settings),
            project,
            body.path,
            body.content,
            actor="owner",
            base_version=body.base_version,
            must_not_exist=body.create,
        )
    except service.EditConflict as exc:
        await session.commit()  # keep any "external" version recorded while checking
        return JSONResponse(
            {
                "type": "about:blank",
                "title": exc.title,
                "status": 409,
                "code": exc.code,
                "detail": exc.detail,
                "path": exc.path,
                "current_version": exc.current_version,
                "current": exc.current,
                "merged": exc.merged,
                "conflicts": exc.conflicts,
                "changed_by": exc.actor,
            },
            status_code=409,
            media_type="application/problem+json",
        )
    await session.commit()
    return {"path": row.path, "version": row.version, "operation": row.operation}


@router.delete("/projects/{project_id}/file", response_model=FileSaved)
async def delete_file(
    project_id: uuid.UUID,
    path: Annotated[str, Query(max_length=400)],
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    await _limit(request, user.id, "write", WRITE_RATE)
    project = await service.get_project(session, user.id, project_id)
    row = await service.delete_file(session, _root(settings), project, path, actor="owner")
    await session.commit()
    return {"path": row.path, "version": row.version, "operation": row.operation}


@router.post("/projects/{project_id}/rename", response_model=FileSaved)
async def rename_file(
    project_id: uuid.UUID,
    body: RenameIn,
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    await _limit(request, user.id, "write", WRITE_RATE)
    project = await service.get_project(session, user.id, project_id)
    row = await service.rename_file(
        session, _root(settings), project, body.from_path, body.to_path, actor="owner"
    )
    await session.commit()
    return {"path": row.path, "version": row.version, "operation": "renamed"}


@router.get("/projects/{project_id}/history", response_model=list[VersionOut])
async def file_history(
    project_id: uuid.UUID, path: Annotated[str, Query(max_length=400)], user: CurrentUser, session: SessionDep
) -> list[Any]:
    project = await service.get_project(session, user.id, project_id)
    return list(await service.history(session, project, path))


@router.get("/projects/{project_id}/diff")
async def file_diff(
    project_id: uuid.UUID,
    path: Annotated[str, Query(max_length=400)],
    version: Annotated[int, Query(ge=1)],
    user: CurrentUser,
    session: SessionDep,
) -> dict[str, Any]:
    project = await service.get_project(session, user.id, project_id)
    return await service.diff(session, project, path, version)


@router.get("/projects/{project_id}/version")
async def file_version(
    project_id: uuid.UUID,
    path: Annotated[str, Query(max_length=400)],
    version: Annotated[int, Query(ge=1)],
    user: CurrentUser,
    session: SessionDep,
) -> dict[str, Any]:
    project = await service.get_project(session, user.id, project_id)
    try:
        rel = clean_path(path)
    except PathError as exc:
        raise service.WorkspaceError(str(exc)) from exc
    row = await session.scalar(
        select(FileVersion).where(
            FileVersion.project_id == project.id, FileVersion.path == rel, FileVersion.version == version
        )
    )
    if row is None:
        raise NotFound("No such version.")
    return {
        "path": rel,
        "version": row.version,
        "content": row.content,
        "deleted": row.deleted,
        "actor": row.actor,
    }


@router.post("/projects/{project_id}/restore", response_model=FileSaved)
async def restore(
    project_id: uuid.UUID,
    body: RestoreIn,
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    await _limit(request, user.id, "write", WRITE_RATE)
    project = await service.get_project(session, user.id, project_id)
    row = await service.restore_version(
        session, _root(settings), project, body.path, body.version, actor="owner"
    )
    await session.commit()
    return {"path": row.path, "version": row.version, "operation": row.operation}


@router.post("/projects/{project_id}/rescan")
async def rescan(
    project_id: uuid.UUID, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> dict[str, Any]:
    project = await service.get_project(session, user.id, project_id)
    changed = await service.rescan(session, _root(settings), project, actor="external")
    await session.commit()
    return {"changed": [{"path": v.path, "operation": v.operation, "version": v.version} for v in changed]}


@router.get("/projects/{project_id}/search")
async def search(
    project_id: uuid.UUID,
    q: Annotated[str, Query(min_length=2, max_length=200)],
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    project = await service.get_project(session, user.id, project_id)
    return {"matches": service.search(_root(settings), project, q)}


@router.get("/projects/{project_id}/timeline")
async def timeline(
    project_id: uuid.UUID,
    user: CurrentUser,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=300)] = 100,
) -> dict[str, Any]:
    project = await service.get_project(session, user.id, project_id)
    return {"items": await service.timeline(session, project, limit)}


# ------------------------------------------------------------------------------------------ commands


@router.post(
    "/projects/{project_id}/commands", response_model=CommandOut, status_code=status.HTTP_202_ACCEPTED
)
async def run_command(
    project_id: uuid.UUID,
    body: CommandIn,
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    """Run an allow-listed command typed by the owner. Output streams over the project socket."""
    await _limit(request, user.id, "command", COMMAND_RATE)
    project = await service.get_project(session, user.id, project_id)
    config = _config(settings)
    row, plan = await commands.create(session, project, body.command, config, actor="owner")
    audit.record(
        session,
        "workspace.command",
        user.id,
        project_id=str(project.id),
        command=row.command,
        refused=plan is None,
    )
    await session.commit()
    await session.refresh(row)
    out = _command_out(row)
    if plan is not None:
        db: Database = request.app.state.db
        command_id, pid = row.id, project.id

        async def go() -> None:
            async with db.sessionmaker() as s:
                proj = await s.get(WorkspaceProject, pid)
                cmd = await s.get(CommandRun, command_id)
                if proj is not None and cmd is not None:
                    await commands.execute(s, proj, cmd, plan, config)

        from jarvis.modules.agents import orchestrator

        orchestrator.spawn(request.app.state, go)
    return out


@router.get("/projects/{project_id}/commands", response_model=list[CommandOut])
async def list_commands(
    project_id: uuid.UUID,
    user: CurrentUser,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
) -> list[dict[str, Any]]:
    project = await service.get_project(session, user.id, project_id)
    rows = await session.execute(
        select(CommandRun)
        .where(CommandRun.project_id == project.id)
        .order_by(CommandRun.created_at.desc())
        .limit(limit)
    )
    return [_command_out(c) for c in rows.scalars()]


@router.get("/projects/{project_id}/commands/{command_id}", response_model=CommandOut)
async def get_command(
    project_id: uuid.UUID, command_id: uuid.UUID, user: CurrentUser, session: SessionDep
) -> dict[str, Any]:
    project = await service.get_project(session, user.id, project_id)
    row = await session.get(CommandRun, command_id)
    if row is None or row.project_id != project.id:
        raise NotFound("No such command.")
    return _command_out(row)


@router.get("/commands/help")
async def command_help(user: CurrentUser) -> dict[str, Any]:
    return {"help": commands.HELP, "sandboxed": False}


# ------------------------------------------------------------------------------------------- preview


@router.post("/projects/{project_id}/preview-token")
async def preview_token(
    project_id: uuid.UUID, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> dict[str, Any]:
    project = await service.get_project(session, user.id, project_id)
    token = create_preview_token(user.id, project.id, settings.secret_key.get_secret_value())
    return {"base": f"/api/v1/workspace/preview/{token}/", "expires_in": 600}


@router.get("/preview/{token}/{path:path}", include_in_schema=False)
async def preview_file(token: str, path: str, request: Request) -> Response:
    """Serve a project file to the sandboxed preview frame. No cookies or bearer token: the short-lived
    preview token in the URL is the only credential, and the response is sandboxed by CSP."""
    settings: Settings = request.app.state.settings
    decoded = decode_preview_token(token, settings.secret_key.get_secret_value())
    headers = {
        "Content-Security-Policy": PREVIEW_CSP,
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store",
        "Referrer-Policy": "no-referrer",
        # No Cross-Origin-Resource-Policy: the sandboxed page has an opaque origin, so "same-origin" would
        # block its own style sheets and scripts. Access is limited by the short-lived token instead.
    }
    if decoded is None:
        return Response(
            "This preview link has expired. Reopen the preview.",
            401,
            headers=headers,
            media_type="text/plain",
        )
    user_id, project_id = decoded
    db: Database = request.app.state.db
    async with db.sessionmaker() as session:
        project = await session.get(WorkspaceProject, project_id)
    if project is None or project.user_id != user_id:
        return Response("Not found.", 404, headers=headers, media_type="text/plain")
    try:
        rel = clean_path(path or "index.html")
        target = resolve(project_dir(_root(settings), project.id), rel)
    except PathError:
        return Response("Not found.", 404, headers=headers, media_type="text/plain")
    if target.is_dir():
        target = target / "index.html"
    if not target.is_file() or target.stat().st_size > PREVIEW_MAX_BYTES:
        return Response("Not found.", 404, headers=headers, media_type="text/plain")
    media = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
    if media.startswith("text/") or media in ("application/javascript", "application/json", "image/svg+xml"):
        media += "; charset=utf-8"
    return Response(target.read_bytes(), 200, headers=headers, media_type=media)


# ------------------------------------------------------------------------------------- live socket


@router.websocket("/projects/{project_id}/live")
async def live(ws: WebSocket, project_id: uuid.UUID) -> None:
    """Live project events.

    1. Client connects and, within 5 s, sends {"type": "auth", "token": "<access token>"}.
    2. Server replies {"type": "ready", "presence": [...]}.
    3. Server pushes file_changed, command_started/output/finished and presence events.
    4. Client may send {"type": "presence", "path": "<open file or null>", "label": "Chrome on Windows"}.
    Close codes: 4401 not signed in, 4403 origin refused, 4404 no such project.
    """
    user = await wsauth.accept_and_authenticate(ws)
    if user is None:
        return
    db: Database = ws.app.state.db
    async with db.sessionmaker() as session:
        project = await session.get(WorkspaceProject, project_id)
    if project is None or project.user_id != user.id:
        await wsauth.close(ws, 4404, "No such project")
        return
    hub = events.hub()
    key = str(project_id)
    socket_id = uuid.uuid4().hex[:12]
    queue = hub.subscribe(key)
    hub.presence[key][socket_id] = {"id": socket_id, "who": "owner", "label": "", "path": None}

    async def announce() -> None:
        await hub.publish(key, {"type": "presence", "presence": list(hub.presence.get(key, {}).values())})

    await ws.send_json({"type": "ready", "socket": socket_id, "presence": list(hub.presence[key].values())})
    await announce()

    async def pump() -> None:
        while True:
            event = await queue.get()
            await ws.send_text(json.dumps(event, default=str))

    sender = asyncio.create_task(pump())
    try:
        while True:
            raw = await ws.receive_text()
            try:
                message = json.loads(raw)
            except ValueError:
                continue
            if message.get("type") == "presence":
                path = message.get("path")
                hub.presence[key][socket_id].update(
                    {"path": str(path)[:400] if path else None, "label": str(message.get("label", ""))[:60]}
                )
                await announce()
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        sender.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await sender
        hub.unsubscribe(key, queue)
        hub.presence.get(key, {}).pop(socket_id, None)
        if not hub.presence.get(key):
            hub.presence.pop(key, None)
        with contextlib.suppress(Exception):
            await announce()

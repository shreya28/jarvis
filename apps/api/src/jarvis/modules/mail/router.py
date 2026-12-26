"""Gmail API (ADR 0012): connect, sync, triage views, summaries, threads, drafts, sending, follow-ups."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field

from jarvis.core.deps import CurrentUser, SessionDep, SettingsDep
from jarvis.modules.mail import assist
from jarvis.modules.mail import service as svc
from jarvis.modules.settings.models import UserSettings

router = APIRouter(prefix="/mail", tags=["mail"])


async def _tz(session: SessionDep, user_id: Any) -> str:
    row = await session.get(UserSettings, user_id)
    return str((row.data if row else {}).get("timezone") or "Asia/Kolkata")


class SummaryIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    period: Literal["today", "yesterday", "week"] = "today"


class DraftIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    instructions: str = Field(default="", max_length=2000)
    body: str | None = Field(default=None, max_length=20000)


class DraftUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    subject: str = Field(min_length=1, max_length=500)
    body: str = Field(min_length=1, max_length=20000)


class SendIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: Literal[True]  # the owner's own Send button, after seeing recipient and subject


class FollowUpIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    thread_id: str = Field(min_length=1, max_length=64)
    due_at: datetime
    note: str = Field(default="", max_length=500)


@router.get("/status")
async def status(user: CurrentUser, session: SessionDep, settings: SettingsDep) -> dict[str, Any]:
    return await svc.status(session, settings, user.id)


@router.post("/oauth/start")
async def oauth_start(user: CurrentUser, session: SessionDep, settings: SettingsDep) -> dict[str, str]:
    return {"url": await svc.start_connect(session, settings, user.id)}


@router.get("/oauth/callback", include_in_schema=False)
async def oauth_callback(
    session: SessionDep,
    settings: SettingsDep,
    state: str = Query(default="", max_length=200),
    code: str | None = Query(default=None, max_length=2000),
    error: str | None = Query(default=None, max_length=200),
) -> RedirectResponse:
    """Google sends the browser here. The single-use state identifies the owner; no session cookie is used."""
    _user, outcome = await svc.finish_connect(session, settings, state=state, code=code, error=error)
    return RedirectResponse(f"{settings.web_url.rstrip('/')}/mail?gmail={outcome}", status_code=303)


@router.post("/sync")
async def sync(user: CurrentUser, session: SessionDep, settings: SettingsDep) -> dict[str, Any]:
    return await svc.sync(session, settings, user.id, await _tz(session, user.id))


@router.delete("/account")
async def disconnect(user: CurrentUser, session: SessionDep, settings: SettingsDep) -> dict[str, Any]:
    return await svc.disconnect(session, settings, user.id)


@router.get("/messages")
async def messages(
    user: CurrentUser,
    session: SessionDep,
    category: str | None = Query(default=None, max_length=20),
    priority: Literal["high", "normal", "low"] | None = None,
    q: str | None = Query(default=None, max_length=80),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    from datetime import date

    return {
        "items": await svc.messages(
            session, user.id, category=category, priority=priority, text=q, limit=limit, today=date.today()
        )
    }


@router.get("/attention")
async def attention(user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.attention(session, user.id, await _tz(session, user.id))


@router.post("/summary")
async def summary(
    body: SummaryIn, request: Request, user: CurrentUser, session: SessionDep
) -> dict[str, Any]:
    return await assist.summarise(
        request.app.state, session, user.id, body.period, await _tz(session, user.id)
    )


@router.get("/search")
async def search(
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
    q: str = Query(min_length=1, max_length=200),
) -> dict[str, Any]:
    return {"items": await svc.search(session, settings, user.id, q)}


@router.get("/threads/{thread_id}")
async def thread(
    thread_id: str, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> dict[str, Any]:
    return await svc.thread(session, settings, user.id, thread_id)


@router.post("/threads/{thread_id}/analysis")
async def analysis(
    thread_id: str, request: Request, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> dict[str, Any]:
    return await assist.analyse_thread(request.app.state, session, settings, user.id, thread_id)


@router.post("/threads/{thread_id}/draft", status_code=201)
async def draft(
    thread_id: str,
    body: DraftIn,
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    text = body.body
    if text is None:
        text = await assist.write_reply(
            request.app.state, session, settings, user.id, thread_id, body.instructions
        )
    return await svc.create_reply_draft(session, settings, user.id, thread_id, text, actor="owner")


@router.get("/drafts")
async def drafts(user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return {"items": await svc.drafts(session, user.id)}


@router.put("/drafts/{draft_id}")
async def update_draft(
    draft_id: str, body: DraftUpdate, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> dict[str, Any]:
    return await svc.update_draft(session, settings, user.id, draft_id, subject=body.subject, body=body.body)


@router.delete("/drafts/{draft_id}", status_code=204)
async def discard_draft(draft_id: str, user: CurrentUser, session: SessionDep, settings: SettingsDep) -> None:
    await svc.discard_draft(session, settings, user.id, draft_id)


@router.post("/drafts/{draft_id}/send")
async def send(
    draft_id: str, body: SendIn, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> dict[str, Any]:
    return await svc.send_draft(session, settings, user.id, draft_id, actor="owner")


@router.get("/follow-ups")
async def follow_ups(user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return {"items": await svc.follow_ups(session, user.id)}


@router.post("/follow-ups", status_code=201)
async def add_follow_up(body: FollowUpIn, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.set_follow_up(session, user.id, body.thread_id, body.due_at, body.note, actor="owner")


@router.post("/follow-ups/{follow_up_id}/done", status_code=204)
async def close_follow_up(follow_up_id: str, user: CurrentUser, session: SessionDep) -> None:
    await svc.close_follow_up(session, user.id, follow_up_id)

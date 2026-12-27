"""GitHub API for the owner's page (ADR 0013). The owner's own actions; agents go through the gateway."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from jarvis.core.deps import CurrentUser, SessionDep, SettingsDep
from jarvis.modules.github import service as svc

router = APIRouter(prefix="/github", tags=["github"])
Repo = Query(min_length=3, max_length=201, description="owner/name")


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BranchIn(_In):
    repo: str = Field(min_length=3, max_length=201)
    name: str = Field(min_length=1, max_length=200)
    source: str | None = Field(default=None, max_length=200)


class IssueIn(_In):
    repo: str = Field(min_length=3, max_length=201)
    title: str = Field(min_length=1, max_length=250)
    body: str = Field(default="", max_length=60_000)
    labels: list[str] = Field(default_factory=list, max_length=10)
    confirm: Literal[True]


class CommentIn(_In):
    repo: str = Field(min_length=3, max_length=201)
    body: str = Field(min_length=1, max_length=60_000)
    confirm: Literal[True]


class CloseIn(_In):
    repo: str = Field(min_length=3, max_length=201)
    reason: Literal["completed", "not_planned"] = "completed"
    confirm: Literal[True]


class ReviewIn(_In):
    repo: str = Field(min_length=3, max_length=201)


class PostReviewIn(_In):
    body: str | None = Field(default=None, max_length=60_000)
    confirm: Literal[True]


class MergeIn(_In):
    repo: str = Field(min_length=3, max_length=201)
    head_sha: str = Field(min_length=7, max_length=64)
    method: Literal["merge", "squash", "rebase"] = "squash"
    confirm_branch: str | None = Field(default=None, max_length=200)
    confirm: Literal[True]


class RerunIn(_In):
    repo: str = Field(min_length=3, max_length=201)
    confirm: Literal[True]


class ImportIn(_In):
    repo: str = Field(min_length=3, max_length=201)
    branch: str | None = Field(default=None, max_length=200)


class PrepareIn(_In):
    title: str = Field(default="", max_length=200)
    body: str = Field(default="", max_length=20_000)
    confirm: Literal[True]


@router.get("/status")
async def status(user: CurrentUser, settings: SettingsDep) -> dict[str, Any]:
    return await svc.status(settings)


@router.get("/repos")
async def repos(user: CurrentUser, settings: SettingsDep) -> list[dict[str, Any]]:
    return await svc.repos(settings)


@router.get("/overview")
async def overview(user: CurrentUser, settings: SettingsDep, repo: str = Repo) -> dict[str, Any]:
    return await svc.overview(settings, repo)


@router.get("/file")
async def read_file(
    user: CurrentUser,
    settings: SettingsDep,
    repo: str = Repo,
    path: str = Query(min_length=1, max_length=400),
    ref: str | None = Query(default=None, max_length=200),
) -> dict[str, Any]:
    return await svc.read_file(settings, repo, path, ref)


@router.get("/commits")
async def commits(
    user: CurrentUser,
    settings: SettingsDep,
    repo: str = Repo,
    branch: str | None = Query(default=None, max_length=200),
    days: int = Query(default=30, ge=1, le=365),
) -> dict[str, Any]:
    return await svc.commit_analysis(settings, repo, branch, days)


@router.get("/branches")
async def branches(user: CurrentUser, settings: SettingsDep, repo: str = Repo) -> dict[str, Any]:
    return await svc.branches(settings, repo)


@router.post("/branches", status_code=201)
async def create_branch(
    body: BranchIn, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> dict[str, Any]:
    return await svc.create_branch(
        session, settings, user.id, body.repo, body.name, body.source, actor="owner"
    )


@router.get("/checks")
async def checks(
    user: CurrentUser, settings: SettingsDep, repo: str = Repo, ref: str = Query(min_length=1, max_length=200)
) -> dict[str, Any]:
    return await svc.checks(settings, repo, ref)


@router.get("/runs")
async def runs(
    user: CurrentUser,
    settings: SettingsDep,
    repo: str = Repo,
    branch: str | None = Query(default=None, max_length=200),
) -> list[dict[str, Any]]:
    return await svc.workflow_runs(settings, repo, branch)


@router.post("/runs/{run_id}/rerun-failed")
async def rerun(
    run_id: int, body: RerunIn, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> dict[str, Any]:
    return await svc.rerun_failed(session, settings, user.id, body.repo, run_id, actor="owner")


@router.get("/pulls")
async def pulls(
    user: CurrentUser,
    settings: SettingsDep,
    repo: str = Repo,
    state: Literal["open", "closed", "all"] = "open",
) -> list[dict[str, Any]]:
    return await svc.pulls(settings, repo, state)


@router.get("/pulls/{number}")
async def pull(
    number: int, user: CurrentUser, session: SessionDep, settings: SettingsDep, repo: str = Repo
) -> dict[str, Any]:
    out = await svc.pull(settings, repo, number)
    out["reviews"] = await svc.reviews(session, user.id, repo, number)
    out["merge_blocked"] = svc.merge_refusal(out)
    return out


@router.post("/pulls/{number}/review", status_code=201)
async def review(
    number: int,
    body: ReviewIn,
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    return await svc.prepare_review(
        session, settings, request.app.state, user.id, body.repo, number, actor="owner"
    )


@router.post("/reviews/{review_id}/post")
async def post_review(
    review_id: str, body: PostReviewIn, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> dict[str, Any]:
    return await svc.post_review(session, settings, user.id, review_id, actor="owner", body=body.body)


@router.post("/pulls/{number}/merge")
async def merge(
    number: int, body: MergeIn, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> dict[str, Any]:
    return await svc.merge(
        session,
        settings,
        user.id,
        body.repo,
        number,
        body.head_sha,
        method=body.method,
        actor="owner",
        confirm_branch=body.confirm_branch,
    )


@router.get("/issues")
async def issues(
    user: CurrentUser,
    settings: SettingsDep,
    repo: str = Repo,
    state: Literal["open", "closed", "all"] = "open",
) -> list[dict[str, Any]]:
    return await svc.issues(settings, repo, state)


@router.post("/issues", status_code=201)
async def create_issue(
    body: IssueIn, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> dict[str, Any]:
    return await svc.create_issue(
        session, settings, user.id, body.repo, body.title, body.body, body.labels, actor="owner"
    )


@router.post("/issues/{number}/comments", status_code=201)
async def comment(
    number: int, body: CommentIn, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> dict[str, Any]:
    return await svc.comment_issue(session, settings, user.id, body.repo, number, body.body, actor="owner")


@router.post("/issues/{number}/close")
async def close(
    number: int, body: CloseIn, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> dict[str, Any]:
    return await svc.close_issue(session, settings, user.id, body.repo, number, body.reason, actor="owner")


@router.get("/vulnerabilities")
async def vulnerabilities(user: CurrentUser, settings: SettingsDep, repo: str = Repo) -> dict[str, Any]:
    return await svc.vulnerabilities(settings, repo)


@router.get("/imports")
async def imports(user: CurrentUser, session: SessionDep) -> list[dict[str, Any]]:
    return await svc.imports(session, user.id)


@router.post("/imports", status_code=201)
async def import_repo(
    body: ImportIn, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> dict[str, Any]:
    return await svc.import_repo(session, settings, user.id, body.repo, body.branch, actor="owner")


@router.get("/imports/{project_id}")
async def changes(
    project_id: str, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> dict[str, Any]:
    return await svc.changes(session, settings, user.id, project_id)


@router.post("/imports/{project_id}/readme")
async def readme(
    project_id: str, request: Request, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> dict[str, Any]:
    return await svc.write_readme(session, settings, request.app.state, user.id, project_id, actor="owner")


@router.post("/imports/{project_id}/pull-request", status_code=201)
async def prepare(
    project_id: str, body: PrepareIn, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> dict[str, Any]:
    return await svc.prepare_pull_request(
        session, settings, user.id, project_id, body.title, body.body, actor="owner"
    )

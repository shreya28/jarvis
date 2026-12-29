"""The nine monitor kinds (ADR 0019): configuration, frequency bounds and the data sources each one reads."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

Kind = Literal[
    "briefing", "email", "github", "projects", "deadlines", "internships", "budget", "followups", "website"
]
Source = Literal["mail", "github", "calendar", "finance", "career", "web"]
SOURCES: tuple[str, ...] = ("mail", "github", "calendar", "finance", "career", "web")
SOURCE_LABELS = {
    "mail": "Mail (Gmail)",
    "github": "GitHub",
    "calendar": "Google Calendar",
    "finance": "Finance",
    "career": "Career",
    "web": "Websites",
}
HM = r"^([01]\d|2[0-3]):[0-5]\d$"
REPO = re.compile(r"^[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}$")


class _Cfg(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BriefingCfg(_Cfg):
    time: str = Field(default="08:00", pattern=HM)


class EmailCfg(_Cfg):
    only_high_priority: bool = False  # otherwise: high priority or needs a reply


class GithubCfg(_Cfg):
    repos: list[str] = Field(default_factory=list, max_length=10)  # empty: the repositories you imported
    failed_runs: bool = True
    new_pull_requests: bool = True
    security_alerts: bool = True

    @field_validator("repos")
    @classmethod
    def _repos(cls, v: list[str]) -> list[str]:
        out = []
        for r in v:
            r = r.strip()
            if not REPO.fullmatch(r):
                raise ValueError(f"'{r}' is not a repository like owner/name")
            if r not in out:
                out.append(r)
        return out


class ProjectsCfg(_Cfg):
    stale_hours: int = Field(default=4, ge=1, le=72)  # waiting for you longer than this → one reminder


class DeadlinesCfg(_Cfg):
    time: str = Field(default="08:00", pattern=HM)
    days: int = Field(default=3, ge=1, le=30)


class InternshipsCfg(_Cfg):
    min_match: int = Field(default=60, ge=0, le=100)
    refresh_boards: bool = True  # fetch the boards you follow first


class BudgetCfg(_Cfg):
    pass


class FollowupsCfg(_Cfg):
    time: str = Field(default="18:00", pattern=HM)
    stale_days: int = Field(default=3, ge=1, le=30)  # a task "doing" with no change for this long


class WebsiteCfg(_Cfg):
    url: str = Field(min_length=8, max_length=500)
    contains: str = Field(default="", max_length=100)  # notify when this text appears; empty: any change

    @field_validator("url")
    @classmethod
    def _url(cls, v: str) -> str:
        v = v.strip()
        u = urlparse(v)
        if u.scheme not in ("http", "https") or not u.hostname:
            raise ValueError("Enter a full web address starting with https://")
        if u.username or u.password:
            raise ValueError("Addresses with a user name or password are not monitored")
        return v

    @field_validator("contains")
    @classmethod
    def _contains(cls, v: str) -> str:
        return " ".join(v.split())


@dataclass(frozen=True, slots=True)
class KindSpec:
    kind: str
    title: str
    description: str
    cfg: type[_Cfg]
    sources: tuple[str, ...]  # must be granted before the monitor can be turned on
    daily: bool = False  # runs once a day at config.time
    min_minutes: int = 15
    max_minutes: int = 1440
    default_minutes: int = 60
    single: bool = True  # at most one per owner
    needs: str = ""  # what the owner must set up for live data


KINDS: dict[str, KindSpec] = {
    k.kind: k
    for k in (
        KindSpec(
            "briefing",
            "Morning briefing",
            "Once a day: today's tasks and overdue ones, agents waiting for you, and, for the sources you "
            "allow, calendar events, mail needing a reply, budgets near their limit and closing internships.",
            BriefingCfg,
            (),
            daily=True,
        ),
        KindSpec(
            "email",
            "Email monitoring",
            "New high-priority mail and mail that needs a reply, from a Gmail sync.",
            EmailCfg,
            ("mail",),
            needs="Gmail connected on the Mail page (your own Google OAuth client).",
        ),
        KindSpec(
            "github",
            "GitHub notifications",
            "Failed workflow runs, new pull requests and new security alerts in the repositories you choose.",
            GithubCfg,
            ("github",),
            needs="Your GitHub App installed (see the GitHub page).",
        ),
        KindSpec(
            "projects",
            "Project monitoring",
            "Agent runs that failed, and agent runs or Forge plans waiting for you longer than you set.",
            ProjectsCfg,
            (),
        ),
        KindSpec(
            "deadlines",
            "Deadline reminders",
            "Once a day: tasks, application deadlines and email deadlines due in the next few days.",
            DeadlinesCfg,
            (),
            daily=True,
        ),
        KindSpec(
            "internships",
            "Internship monitoring",
            "New internships on the job boards you follow that match your profile well enough.",
            InternshipsCfg,
            ("career",),
            min_minutes=360,
            max_minutes=10080,
            default_minutes=1440,
            needs="Job boards followed on the Career page.",
        ),
        KindSpec(
            "budget",
            "Budget notifications",
            "A category reaching 80% or 100% of its monthly budget (once per category, level and month).",
            BudgetCfg,
            ("finance",),
            min_minutes=360,
            max_minutes=1440,
            default_minutes=720,
            needs="Budgets set on the Finance page and statements imported.",
        ),
        KindSpec(
            "followups",
            "Task follow-ups",
            "Once a day: tasks that became overdue and tasks marked 'doing' with no change for a while.",
            FollowupsCfg,
            (),
            daily=True,
        ),
        KindSpec(
            "website",
            "Website monitoring",
            "A public web page you choose: tells you when it changes, or when a word or phrase appears. "
            "Respects the site's robots.txt; private and local addresses are refused.",
            WebsiteCfg,
            ("web",),
            min_minutes=60,
            max_minutes=10080,
            default_minutes=360,
            single=False,
        ),
    )
}
MAX_WEBSITES = 10


def spec(kind: str) -> KindSpec:
    if kind not in KINDS:
        raise ValueError(f"Unknown monitor kind '{kind}'")
    return KINDS[kind]


def validate_config(kind: str, data: dict[str, Any]) -> dict[str, Any]:
    """Raises pydantic.ValidationError with field errors for the API to return as 422."""
    return spec(kind).cfg.model_validate(data).model_dump()


def config_errors(kind: str, data: dict[str, Any]) -> list[str]:
    try:
        validate_config(kind, data)
    except ValidationError as exc:
        return [str(e["msg"]) for e in exc.errors()]
    return []

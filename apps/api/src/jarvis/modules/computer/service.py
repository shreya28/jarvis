"""Computer use service (ADR 0011): the owner's switch, sessions, the emergency stop, evidence and checks.

The browser and desktop managers are process-wide (one Chromium thread, one UI Automation thread), set up
by `configure` when the app starts.
"""

from __future__ import annotations

import asyncio
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from jarvis.core.config import Settings
from jarvis.core.errors import JarvisError
from jarvis.core.logging import get_logger
from jarvis.modules.audit import service as audit
from jarvis.modules.computer import policy
from jarvis.modules.computer.browser import BrowserManager
from jarvis.modules.computer.desktop import DesktopManager
from jarvis.modules.computer.models import ComputerAction, ComputerProfile, ComputerSession

log = get_logger(__name__)

MAX_SCREENSHOTS_PER_USER = 300
TESTPAD = Path(__file__).resolve().parents[4] / "tests" / "fixtures" / "testpad.ps1"


class ComputerOff(JarvisError):
    status, code, title = 409, "computer-use-off", "Computer use is off"


@dataclass
class _State:
    settings: Settings
    browser: BrowserManager
    desktop: DesktopManager
    apps: list[str]
    extra_apps: dict[str, policy.App]


_state: _State | None = None


def configure(settings: Settings) -> None:
    global _state
    extra: dict[str, policy.App] = {}
    apps = list(settings.computer_apps)
    if settings.computer_test_app:  # TEST ONLY (refused by config outside JARVIS_ENV=test)
        extra["testpad"] = policy.App(
            "testpad",
            "JARVIS Test Pad",
            ("powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(TESTPAD)),
            ("powershell.exe",),
        )
        apps.append("testpad")
    old = _state
    _browser = old.browser if old else BrowserManager(headless=not settings.computer_browser_headed)
    _browser.allow_local = settings.computer_browser_allow_local
    _state = _State(
        settings=settings,
        browser=_browser,
        desktop=old.desktop if old else DesktopManager(),
        apps=apps,
        extra_apps=extra,
    )


def state() -> _State:
    if _state is None:
        raise JarvisError("Computer use is not configured.")
    return _state


def screens_dir() -> Path:
    return state().settings.effective_computer_dir / "screens"


# ---------------------------------------------------------------------------------------------- profile


async def profile(session: AsyncSession, user_id: uuid.UUID) -> ComputerProfile:
    row = await session.get(ComputerProfile, user_id)
    if row is None:
        row = ComputerProfile(user_id=user_id, enabled=False)
        session.add(row)
        await session.flush()
    return row


async def computer_project(session: AsyncSession, user_id: uuid.UUID) -> uuid.UUID:
    """The owner's "Computer" workspace project: the folder where computer-use files and commands live."""
    from jarvis.modules.workspace.models import WorkspaceProject
    from jarvis.modules.workspace.service import create_project

    prof = await profile(session, user_id)
    if prof.project_id is not None and await session.get(WorkspaceProject, prof.project_id) is not None:
        return prof.project_id
    project = await create_project(
        session,
        state().settings.effective_workspace_root,
        user_id,
        "Computer",
        "Files and commands from computer use (JARVIS Desktop and Browser agents).",
        "blank",
    )
    prof.project_id = project.id
    await session.flush()
    return project.id


async def set_enabled(
    session: AsyncSession, user_id: uuid.UUID, enabled: bool, *, reason: str
) -> ComputerProfile:
    prof = await profile(session, user_id)
    prof.enabled = enabled
    prof.updated_at = datetime.now(UTC)
    audit.record(session, "computer.enabled" if enabled else "computer.disabled", user_id, reason=reason)
    if not enabled:
        await end_sessions(session, user_id, reason)
    await session.commit()
    return prof


async def end_sessions(session: AsyncSession, user_id: uuid.UUID, reason: str) -> int:
    """End active sessions: close the browser and stop controlling JARVIS's windows."""
    st = state()
    # Control ends now; Chromium finishes closing in the background.
    await st.browser.close(user_id, wait=False)
    released = st.desktop.release(user_id)
    result = await session.execute(
        update(ComputerSession)
        .where(ComputerSession.user_id == user_id, ComputerSession.status == "active")
        .values(status="ended", ended_at=datetime.now(UTC), end_reason=reason[:200])
    )
    ended = int(getattr(result, "rowcount", 0) or 0)
    if ended or released:
        log.info("computer_session_ended", reason=reason, windows_released=released)
    return ended


async def active_session(session: AsyncSession, user_id: uuid.UUID) -> ComputerSession:
    """The session to record an action in. Refuses while computer use is off; starts a new session after
    the idle limit."""
    prof = await profile(session, user_id)
    if not prof.enabled:
        raise ComputerOff(
            "Computer use is off. The owner can turn it on in Settings → Computer use; until then JARVIS "
            "will not operate the browser or the desktop."
        )
    current = await session.scalar(
        select(ComputerSession)
        .where(ComputerSession.user_id == user_id, ComputerSession.status == "active")
        .order_by(ComputerSession.started_at.desc())
        .limit(1)
    )
    idle = timedelta(minutes=state().settings.computer_idle_minutes)
    if current is not None and datetime.now(UTC) - current.last_action_at > idle:
        await end_sessions(session, user_id, "ended after being idle")
        current = None
    if current is None:
        current = ComputerSession(user_id=user_id, status="active")
        session.add(current)
        await session.flush()
    return current


async def sweep_idle(db: Any) -> int:
    """End sessions idle past the limit (closes the browser). Called periodically."""
    if _state is None:
        return 0
    cutoff = datetime.now(UTC) - timedelta(minutes=_state.settings.computer_idle_minutes)
    async with db.sessionmaker() as session:
        users = list(
            (
                await session.execute(
                    select(ComputerSession.user_id).where(
                        ComputerSession.status == "active", ComputerSession.last_action_at < cutoff
                    )
                )
            ).scalars()
        )
        for user_id in set(users):
            await end_sessions(session, user_id, "ended after being idle")
        await session.commit()
    return len(set(users))


async def idle_sweeper(db: Any, every: float = 60.0) -> None:
    while True:
        try:
            await sweep_idle(db)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("computer_sweep_failed", error=type(exc).__name__)
        await asyncio.sleep(every)


# ---------------------------------------------------------------------------------------------- evidence


def save_screenshot(user_id: uuid.UUID, data: bytes | None) -> str | None:
    if not data:
        return None
    folder = screens_dir() / str(user_id)
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{datetime.now(UTC).strftime('%Y%m%dT%H%M%S%f')}-{uuid.uuid4().hex[:8]}.png"
    (folder / name).write_bytes(data)
    shots = sorted(folder.glob("*.png"))
    for old in shots[:-MAX_SCREENSHOTS_PER_USER]:
        old.unlink(missing_ok=True)
    return name


def screenshot_path(user_id: uuid.UUID, name: str) -> Path | None:
    if not re.fullmatch(r"[0-9T]+-[0-9a-f]{8}\.png", name):
        return None
    path = screens_dir() / str(user_id) / name
    return path if path.is_file() else None


_SECRETISH = ("text", "content")


def redact(args: dict[str, Any]) -> dict[str, Any]:
    """Arguments as stored: long text shortened (contents live in workspace versions, not in the log)."""
    out: dict[str, Any] = {}
    for key, value in args.items():
        if key in _SECRETISH and isinstance(value, str) and len(value) > 120:
            out[key] = f"{value[:100]}… <{len(value)} characters>"
        else:
            out[key] = value
    return out


def verify(
    observation: dict[str, Any], expect: dict[str, Any] | None
) -> tuple[bool | None, dict[str, Any] | None]:
    """Check an action's expected result against what was observed afterwards. None when nothing to check."""
    if not expect:
        return None, None
    checks: list[dict[str, Any]] = []
    haystack = _observed_text(observation)
    if "text_present" in expect:
        want = str(expect["text_present"])
        checks.append({"check": f"text “{want}” is shown", "ok": want.lower() in haystack.lower()})
    if "text_absent" in expect:
        want = str(expect["text_absent"])
        checks.append({"check": f"text “{want}” is not shown", "ok": want.lower() not in haystack.lower()})
    if "url_contains" in expect:
        want = str(expect["url_contains"])
        checks.append({"check": f"address contains “{want}”", "ok": want in str(observation.get("url", ""))})
    if "title_contains" in expect:
        want = str(expect["title_contains"])
        title = str(observation.get("title") or (observation.get("window") or {}).get("title") or "")
        checks.append({"check": f"title contains “{want}”", "ok": want.lower() in title.lower()})
    if "value_equals" in expect:
        want = str(expect["value_equals"])
        values = [
            str(c.get("value")) for c in observation.get("controls") or observation.get("elements") or []
        ]
        checks.append({"check": f"a field holds “{want}”", "ok": want in values})
    if "exit_code" in expect:
        want_code = int(expect["exit_code"])
        checks.append({"check": f"exit code is {want_code}", "ok": observation.get("exit_code") == want_code})
    if "content_contains" in expect:
        want = str(expect["content_contains"])
        checks.append({"check": f"file contains “{want}”", "ok": want in str(observation.get("content", ""))})
    if not checks:
        return None, {"note": "No known check in expect; nothing was verified."}
    return all(c["ok"] for c in checks), {"checks": checks}


def _observed_text(obs: dict[str, Any]) -> str:
    parts = [str(obs.get("text") or ""), str(obs.get("title") or ""), str(obs.get("output") or "")]
    for item in obs.get("elements") or obs.get("controls") or []:
        parts.append(str(item.get("label") or item.get("name") or ""))
        parts.append(str(item.get("value") or ""))
    if isinstance(obs.get("window"), dict):
        parts.append(str(obs["window"].get("title") or ""))
    return "\n".join(parts)


async def record(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    comp: ComputerSession | None,
    run_id: uuid.UUID | None,
    actor: str,
    tool: str,
    target: str,
    args: dict[str, Any],
    level: int,
    status: str,
    summary: str,
    observation: dict[str, Any] | None = None,
    verified: bool | None = None,
    verification: dict[str, Any] | None = None,
    screenshot: str | None = None,
    error: str | None = None,
) -> ComputerAction:
    row = ComputerAction(
        user_id=user_id,
        session_id=comp.id if comp else None,
        run_id=run_id,
        actor=actor[:40],
        tool=tool,
        target=target,
        arguments=redact(args),
        level=level,
        status=status,
        summary=summary[:500],
        observation=observation,
        verified=verified,
        verification=verification,
        screenshot=screenshot,
        error=(error or None) and error[:2000],
    )
    session.add(row)
    if comp is not None:
        comp.last_action_at = datetime.now(UTC)
        comp.actions = (comp.actions or 0) + 1
    await session.flush()
    return row

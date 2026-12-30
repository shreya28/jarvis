"""Computer-use tools for the Browser and Desktop agents (ADR 0011).

Every tool goes through the permission gateway like any agent tool. Action tools observe again afterwards and
check an optional `expect` condition, so each action has an observable, verified result
(OBSERVE → UNDERSTAND → PLAN → EXECUTE → VERIFY). Every call is recorded with its evidence.

Browser presses are judged on the real element before the gateway decides (`assess`): its label is added to
the arguments, so an approval shows and is bound to exactly what will be pressed.
"""

from __future__ import annotations

import dataclasses
import uuid
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlsplit

from jarvis.core.errors import JarvisError
from jarvis.modules.computer import policy
from jarvis.modules.computer import service as svc
from jarvis.modules.computer.browser import BrowserUnavailable, host_is_public
from jarvis.modules.computer.desktop import DesktopUnavailable
from jarvis.modules.llm import tools as llm

_TEXT = {"type": "string"}
_INT = {"type": "integer"}
_EXPECT = {
    "type": "object",
    "description": "Optional check after the action: text_present, text_absent, url_contains, "
    "title_contains, value_equals, exit_code or content_contains.",
}
AGENTS_ONLY = "Computer use runs only through the Browser and Desktop agents, with the owner's permission."


def _strip(obs: dict[str, Any]) -> tuple[dict[str, Any], bytes | None]:
    shot = obs.pop("_screenshot", None)
    return obs, shot


async def _act(
    ctx: llm.ToolContext,
    tool: str,
    target: str,
    level: int,
    args: dict[str, Any],
    summary: str,
    fn: Callable[[], Awaitable[dict[str, Any]]],
) -> dict[str, Any]:
    if ctx.actor == "chat":
        return {"error": AGENTS_ONLY}
    try:
        comp = await svc.active_session(ctx.session, ctx.user_id)
    except svc.ComputerOff as exc:
        return {"error": exc.detail, "computer_use": "off"}
    try:
        obs = await fn()
    except policy.PolicyError as exc:
        await svc.record(
            ctx.session,
            user_id=ctx.user_id,
            comp=comp,
            run_id=ctx.run_id,
            actor=ctx.actor,
            tool=tool,
            target=target,
            # Text that was refused (a password, a PIN, sensitive content) is never stored.
            args={k: ("<not stored>" if k in ("text", "content") else v) for k, v in args.items()},
            level=level,
            status="refused",
            summary=summary,
            error=str(exc),
        )
        await ctx.session.commit()
        return {"error": str(exc), "refused": True}
    except (BrowserUnavailable, DesktopUnavailable) as exc:
        await ctx.session.rollback()
        return {"error": str(exc)}
    except JarvisError as exc:
        await ctx.session.rollback()
        return {"error": exc.detail}
    except Exception as exc:  # the browser or app misbehaved; record it honestly, never pretend
        await svc.record(
            ctx.session,
            user_id=ctx.user_id,
            comp=comp,
            run_id=ctx.run_id,
            actor=ctx.actor,
            tool=tool,
            target=target,
            args=args,
            level=level,
            status="failed",
            summary=summary,
            error=f"{type(exc).__name__}: {str(exc)[:300]}",
        )
        await ctx.session.commit()
        return {"error": f"The action failed: {type(exc).__name__}: {str(exc)[:300]}"}
    obs, shot = _strip(obs)
    verified, verification = svc.verify(
        obs, args.get("expect") if isinstance(args.get("expect"), dict) else None
    )
    row = await svc.record(
        ctx.session,
        user_id=ctx.user_id,
        comp=comp,
        run_id=ctx.run_id,
        actor=ctx.actor,
        tool=tool,
        target=target,
        args=args,
        level=level,
        status="done",
        summary=summary,
        observation=_compact(obs),
        verified=verified,
        verification=verification,
        screenshot=svc.save_screenshot(ctx.user_id, shot),
    )
    await ctx.session.commit()
    result = {**obs, "action_id": str(row.id)}
    if verified is not None:
        result["verified"] = verified
        result["verification"] = verification
    if obs.get("blockers"):
        result["stop"] = "This page needs the owner (" + "; ".join(obs["blockers"]) + "). Stop and tell them."
    return result


def _compact(obs: dict[str, Any]) -> dict[str, Any]:
    """What is stored as the 'after' state: enough to see what happened, not the whole page."""
    out = {k: v for k, v in obs.items() if k not in ("elements", "controls", "text")}
    if "text" in obs:
        out["text"] = str(obs["text"])[:1500]
    items = obs.get("elements") or obs.get("controls")
    if items:
        out["items"] = items[:40]
    return out


def _ref(args: dict[str, Any]) -> int:
    try:
        return int(args.get("ref"))  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise policy.PolicyError("ref must be the number of an element from the last observation.") from exc


def _handle(args: dict[str, Any]) -> int:
    try:
        return int(args.get("window"))  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise policy.PolicyError("window must be the handle returned by desktop_launch.") from exc


def _element(info: dict[str, Any]) -> policy.Element:
    return policy.Element(
        label=str(info.get("label") or ""),
        role=str(info.get("role") or ""),
        tag=str(info.get("tag") or ""),
        input_type=str(info.get("type") or ""),
        in_form=bool(info.get("in_form")),
    )


# ------------------------------------------------------------------------------------------- browser


async def _browser_open(ctx: llm.ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        url = policy.check_url(str(args.get("url", "")))
        browser = svc.state().browser
        if not browser.allow_local and not await host_is_public(urlsplit(url).hostname or ""):
            raise policy.PolicyError(policy.LOCAL_REFUSED)
        return await browser.open(ctx.user_id, url)

    return await _act(
        ctx, "browser_open", "browser", 1, args, f"Open {policy.short(args.get('url'), 120)}", go
    )


async def _browser_observe(ctx: llm.ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        if not svc.state().browser.is_open(ctx.user_id):
            raise policy.PolicyError("No page is open yet. Use browser_open first.")
        return await svc.state().browser.observe(ctx.user_id)

    return await _act(ctx, "browser_observe", "browser", 1, args, "Look at the page", go)


async def _press_assess(ctx: llm.ToolContext, args: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """Level for pressing an element, judged on the element itself; its label is bound into the args."""
    browser = svc.state().browser
    if not browser.is_open(ctx.user_id):
        return 2, args
    info = await browser.describe(ctx.user_id, _ref(args))
    if info is None:
        return 2, args
    level, _ = policy.press_level(_element(info))
    return level, {**args, "_label": str(info.get("label") or "")}


async def _checked_target(ctx: llm.ToolContext, args: dict[str, Any]) -> policy.Element:
    """At the moment of acting: the element must still be the one assessed, and no riskier than cleared."""
    browser = svc.state().browser
    if not browser.is_open(ctx.user_id):
        raise policy.PolicyError("No page is open yet. Use browser_open first.")
    info = await browser.describe(ctx.user_id, _ref(args))
    if info is None:
        raise policy.PolicyError(f"There is no element {args.get('ref')} on the page; observe it again.")
    el = _element(info)
    if "_label" in args and str(args["_label"]) != el.label:
        raise policy.PolicyError(
            f"The page changed: element {args.get('ref')} is now “{el.label}”, not “{args['_label']}”. "
            "Observe again."
        )
    level, why = policy.press_level(el)
    if level > ctx.cleared_level:
        raise policy.PolicyError(f"Needs the owner's approval first: {why}.")
    return el


async def _browser_click(ctx: llm.ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        await _checked_target(ctx, args)
        return await svc.state().browser.click(ctx.user_id, _ref(args))

    label = args.get("_label") or f"element {args.get('ref')}"
    return await _act(ctx, "browser_click", "browser", ctx.cleared_level, args, f"Press “{label}”", go)


async def _type_assess(ctx: llm.ToolContext, args: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    if not args.get("submit"):
        level, out = 2, args
        browser = svc.state().browser
        if browser.is_open(ctx.user_id):
            info = await browser.describe(ctx.user_id, _ref(args))
            if info is not None:
                out = {**args, "_label": str(info.get("label") or "")}
        return level, out
    level, out = await _press_assess(ctx, args)
    return max(3, level), out  # pressing Enter in a field submits its form


async def _browser_type(ctx: llm.ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    text = args.get("text")

    async def go() -> dict[str, Any]:
        if not isinstance(text, str):
            raise policy.PolicyError("text must be the text to type.")
        browser = svc.state().browser
        if not browser.is_open(ctx.user_id):
            raise policy.PolicyError("No page is open yet. Use browser_open first.")
        info = await browser.describe(ctx.user_id, _ref(args))
        if info is None:
            raise policy.PolicyError(f"There is no element {args.get('ref')} on the page; observe it again.")
        el = _element(info)
        if "_label" in args and str(args["_label"]) != el.label:
            raise policy.PolicyError("The page changed since it was observed. Observe again.")
        refusal = policy.typing_refusal(el, text) or (
            "JARVIS never types into one-time-code or card fields."
            if str(info.get("autocomplete", "")).startswith(
                ("one-time-code", "cc-", "current-password", "new-password")
            )
            else None
        )
        if refusal:
            raise policy.PolicyError(refusal)
        submit = bool(args.get("submit"))
        if submit and ctx.cleared_level < 3:
            raise policy.PolicyError("Submitting a form needs the owner's approval first.")
        return await browser.type(ctx.user_id, _ref(args), text, submit)

    label = args.get("_label") or f"field {args.get('ref')}"
    what = "and submit " if args.get("submit") else ""
    return await _act(
        ctx, "browser_type", "browser", ctx.cleared_level, args, f"Type into {what}“{label}”", go
    )


async def _keys_assess(ctx: llm.ToolContext, args: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    try:
        keys = policy.check_keys(str(args.get("keys", "")))
    except policy.PolicyError:
        return 2, args
    return (3 if keys == ("enter",) else 2), args  # Enter may submit a form


async def _browser_press(ctx: llm.ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        keys = policy.check_keys(str(args.get("keys", "")))
        if keys == ("enter",) and ctx.cleared_level < 3:
            raise policy.PolicyError("Pressing Enter on a page may submit a form; it needs approval.")
        if not svc.state().browser.is_open(ctx.user_id):
            raise policy.PolicyError("No page is open yet. Use browser_open first.")
        return await svc.state().browser.press(ctx.user_id, keys)

    return await _act(
        ctx,
        "browser_press",
        "browser",
        ctx.cleared_level,
        args,
        f"Press {policy.short(args.get('keys'), 40)}",
        go,
    )


async def _browser_back(ctx: llm.ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        if not svc.state().browser.is_open(ctx.user_id):
            raise policy.PolicyError("No page is open yet. Use browser_open first.")
        return await svc.state().browser.back(ctx.user_id)

    return await _act(ctx, "browser_back", "browser", 1, args, "Go back", go)


# ------------------------------------------------------------------------------------------- desktop


async def _desktop_launch(ctx: llm.ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        st = svc.state()
        app = policy.check_app(str(args.get("app", "")), st.apps, st.extra_apps)
        return await st.desktop.launch(ctx.user_id, app)

    return await _act(
        ctx, "desktop_launch", "desktop", 2, args, f"Open {policy.short(args.get('app'), 40)}", go
    )


async def _desktop_observe(ctx: llm.ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        return await svc.state().desktop.observe(ctx.user_id, _handle(args))

    return await _act(ctx, "desktop_observe", "desktop", 1, args, "Look at the window", go)


def _control(info: dict[str, str]) -> policy.Element:
    return policy.Element(label=info.get("label", ""), role=info.get("type", ""))


async def _desktop_describe(ctx: llm.ToolContext, args: dict[str, Any]) -> dict[str, str] | None:
    try:
        return await svc.state().desktop.describe(ctx.user_id, _handle(args), _ref(args))
    except (policy.PolicyError, DesktopUnavailable, ValueError, TypeError):
        return None


async def _desktop_press_assess(ctx: llm.ToolContext, args: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """Clicks in an app are judged on the control itself, like browser buttons: “Send”, “Delete” or “Pay”
    need approval (security audit, Phase 19 follow-up). The control's name is bound into the approval."""
    info = await _desktop_describe(ctx, args)
    if info is None:
        return 2, args
    level, _ = policy.press_level(_control(info))
    return level, {**args, "_label": info.get("label", "")}


async def _desktop_type_assess(ctx: llm.ToolContext, args: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    info = await _desktop_describe(ctx, args)
    return 2, ({**args, "_label": info.get("label", "")} if info is not None else args)


async def _desktop_target(ctx: llm.ToolContext, args: dict[str, Any], *, pressing: bool) -> None:
    """At the moment of acting: the control must still be the one assessed, and no riskier than cleared."""
    info = await svc.state().desktop.describe(ctx.user_id, _handle(args), _ref(args))
    if info is None:
        raise policy.PolicyError(f"There is no control {args.get('ref')} in that window; observe it again.")
    if "_label" in args and str(args["_label"]) != info.get("label", ""):
        raise policy.PolicyError(
            f"The window changed: control {args.get('ref')} is now “{info.get('label', '')}”, not "
            f"“{args['_label']}”. Observe again."
        )
    if pressing:
        level, why = policy.press_level(_control(info))
        if level > ctx.cleared_level:
            raise policy.PolicyError(f"Needs the owner's approval first: {why}.")


async def _desktop_click(ctx: llm.ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        await _desktop_target(ctx, args, pressing=True)
        return await svc.state().desktop.click(ctx.user_id, _handle(args), _ref(args))

    label = args.get("_label") or f"control {args.get('ref')}"
    return await _act(ctx, "desktop_click", "desktop", ctx.cleared_level, args, f"Press “{label}”", go)


async def _desktop_type(ctx: llm.ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    text = args.get("text")

    async def go() -> dict[str, Any]:
        if not isinstance(text, str):
            raise policy.PolicyError("text must be the text to put in the control.")
        await _desktop_target(ctx, args, pressing=False)
        return await svc.state().desktop.type(ctx.user_id, _handle(args), _ref(args), text)

    return await _act(ctx, "desktop_type", "desktop", 2, args, f"Type into control {args.get('ref')}", go)


async def _desktop_keys(ctx: llm.ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        keys = policy.check_keys(str(args.get("keys", "")))
        if keys == ("enter",) and ctx.cleared_level < 3:
            raise policy.PolicyError(
                "Pressing Enter in an app may send or submit something; it needs approval."
            )
        return await svc.state().desktop.keys(ctx.user_id, _handle(args), keys)

    return await _act(
        ctx,
        "desktop_keys",
        "desktop",
        ctx.cleared_level,
        args,
        f"Press {policy.short(args.get('keys'), 40)}",
        go,
    )


async def _desktop_close(ctx: llm.ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        return await svc.state().desktop.close(ctx.user_id, _handle(args))

    return await _act(ctx, "desktop_close", "desktop", 3, args, "Close the window", go)


# ---------------------------------------------------------------------------- files and commands


async def _computer_project(ctx: llm.ToolContext) -> uuid.UUID | None:
    project_id: uuid.UUID = await svc.computer_project(ctx.session, ctx.user_id)
    await ctx.session.commit()
    return project_id


def _in_computer_folder(
    name: str,
    level: int,
    target: str,
    inner: Callable[[llm.ToolContext, dict[str, Any]], Awaitable[dict[str, Any]]],
) -> Callable[[llm.ToolContext, dict[str, Any]], Awaitable[dict[str, Any]]]:
    """Run a workspace tool in the owner's Computer project, recorded as a computer action."""

    async def fn(ctx: llm.ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        async def go() -> dict[str, Any]:
            project_id = await svc.computer_project(ctx.session, ctx.user_id)
            await ctx.session.commit()
            result = await inner(dataclasses.replace(ctx, project_id=project_id), args)
            if "error" in result:
                raise policy.PolicyError(str(result["error"]))
            if name == "computer_write_file":  # read back what is now on disk, so the check is real
                read = await llm._read_file(
                    dataclasses.replace(ctx, project_id=project_id), {"path": result.get("written", "")}
                )
                result = {**result, "content": str(read.get("content", ""))[:2000]}
            return {"target": target, **result}

        what = args.get("path") or args.get("command") or ""
        return await _act(
            ctx, name, target, level, args, f"{name.replace('computer_', '')} {policy.short(what, 120)}", go
        )

    return fn


def computer_tools() -> list[llm.Tool]:
    ref = {"ref": {**_INT, "description": "element number from the last observation"}}
    window = {"window": {**_INT, "description": "window handle returned by desktop_launch"}}
    return [
        llm.Tool(
            "browser_open",
            "Open a web page (http/https) in JARVIS's own isolated browser and return its text and numbered "
            "elements. Never signs in.",
            {"type": "object", "properties": {"url": _TEXT, "expect": _EXPECT}, "required": ["url"]},
            1,
            _browser_open,
            summarize=lambda a: f"Open {policy.short(a.get('url'), 150)}",
        ),
        llm.Tool(
            "browser_observe",
            "Look at the current page again: address, title, visible text and numbered elements.",
            {"type": "object", "properties": {}},
            1,
            _browser_observe,
        ),
        llm.Tool(
            "browser_click",
            "Press element `ref` on the page. Buttons that submit, send, delete, pay or order need the "
            "owner's approval.",
            {"type": "object", "properties": {**ref, "expect": _EXPECT}, "required": ["ref"]},
            2,
            _browser_click,
            summarize=lambda a: f"Press “{policy.short(a.get('_label') or a.get('ref'), 100)}” on the page",
            assess=_press_assess,
        ),
        llm.Tool(
            "browser_type",
            "Type text into field `ref` (replacing what is there). submit=true also presses Enter, which "
            "needs approval. Never for passwords, PINs, OTPs or card details.",
            {
                "type": "object",
                "properties": {**ref, "text": _TEXT, "submit": {"type": "boolean"}, "expect": _EXPECT},
                "required": ["ref", "text"],
            },
            2,
            _browser_type,
            summarize=lambda a: (
                f"Type “{policy.short(a.get('text'), 60)}” into "
                f"“{policy.short(a.get('_label') or a.get('ref'), 60)}”"
                + (" and submit the form" if a.get("submit") else "")
            ),
            assess=_type_assess,
        ),
        llm.Tool(
            "browser_press",
            "Press a key on the page, e.g. Tab, Escape, PageDown or Ctrl+F. Enter needs approval.",
            {"type": "object", "properties": {"keys": _TEXT, "expect": _EXPECT}, "required": ["keys"]},
            2,
            _browser_press,
            summarize=lambda a: f"Press {policy.short(a.get('keys'), 40)} on the page",
            assess=_keys_assess,
        ),
        llm.Tool(
            "browser_back",
            "Go back to the previous page.",
            {"type": "object", "properties": {}},
            1,
            _browser_back,
        ),
        llm.Tool(
            "desktop_launch",
            "Open an allowed app (for example notepad, calculator, paint) and return its window handle and "
            "numbered controls. JARVIS controls only windows it opened itself.",
            {"type": "object", "properties": {"app": _TEXT, "expect": _EXPECT}, "required": ["app"]},
            2,
            _desktop_launch,
            summarize=lambda a: f"Open {policy.short(a.get('app'), 40)}",
        ),
        llm.Tool(
            "desktop_observe",
            "Look at a window JARVIS opened: its numbered controls, their names and values.",
            {"type": "object", "properties": window, "required": ["window"]},
            1,
            _desktop_observe,
        ),
        llm.Tool(
            "desktop_click",
            "Press, toggle or select control `ref` in a window JARVIS opened.",
            {
                "type": "object",
                "properties": {**window, **ref, "expect": _EXPECT},
                "required": ["window", "ref"],
            },
            2,
            _desktop_click,
            summarize=lambda a: f"Press “{policy.short(a.get('_label') or a.get('ref'), 80)}” in the window",
            assess=_desktop_press_assess,
        ),
        llm.Tool(
            "desktop_type",
            "Put text into control `ref` (replacing its text) in a window JARVIS opened.",
            {
                "type": "object",
                "properties": {**window, **ref, "text": _TEXT, "expect": _EXPECT},
                "required": ["window", "ref", "text"],
            },
            2,
            _desktop_type,
            summarize=lambda a: (
                f"Type “{policy.short(a.get('text'), 60)}” into "
                f"“{policy.short(a.get('_label') or a.get('ref'), 60)}”"
            ),
            assess=_desktop_type_assess,
        ),
        llm.Tool(
            "desktop_keys",
            "Press keys in a window JARVIS opened (it must be in front), e.g. Ctrl+S or Enter.",
            {
                "type": "object",
                "properties": {**window, "keys": _TEXT, "expect": _EXPECT},
                "required": ["window", "keys"],
            },
            2,
            _desktop_keys,
            summarize=lambda a: f"Press {policy.short(a.get('keys'), 40)} in the window",
            assess=_keys_assess,
        ),
        llm.Tool(
            "desktop_close",
            "Close a window JARVIS opened. Unsaved work may be lost, so it needs the owner's approval.",
            {"type": "object", "properties": window, "required": ["window"]},
            3,
            _desktop_close,
            summarize=lambda a: f"Close window {a.get('window')} (unsaved work may be lost)",
        ),
        llm.Tool(
            "computer_list_files",
            "List the files in the computer folder.",
            {"type": "object", "properties": {}},
            1,
            _in_computer_folder("computer_list_files", 1, "files", llm._list_files),
        ),
        llm.Tool(
            "computer_read_file",
            "Read a file in the computer folder.",
            {"type": "object", "properties": {"path": _TEXT, "expect": _EXPECT}, "required": ["path"]},
            1,
            _in_computer_folder("computer_read_file", 1, "files", llm._read_file),
        ),
        llm.Tool(
            "computer_write_file",
            "Create or replace a file in the computer folder with the full text; reads it back to check.",
            {
                "type": "object",
                "properties": {"path": _TEXT, "content": _TEXT, "expect": _EXPECT},
                "required": ["path", "content"],
            },
            2,
            _in_computer_folder("computer_write_file", 2, "files", llm._write_file),
            summarize=lambda a: f"Write {policy.short(a.get('path'), 120)} in the computer folder",
        ),
        llm.Tool(
            "computer_delete_file",
            "Delete a file in the computer folder (its history is kept). Needs approval.",
            {"type": "object", "properties": {"path": _TEXT}, "required": ["path"]},
            3,
            _in_computer_folder("computer_delete_file", 3, "files", llm._delete_file),
            summarize=lambda a: f"Delete {policy.short(a.get('path'), 120)} in the computer folder",
        ),
        llm.Tool(
            "computer_run_command",
            "Run one allow-listed command (python, pytest, node, npm test, git, ls, cat) in the computer "
            "folder. No pipes or chaining. Needs approval every time.",
            {"type": "object", "properties": {"command": _TEXT, "expect": _EXPECT}, "required": ["command"]},
            3,
            _in_computer_folder("computer_run_command", 3, "command", llm._run_command),
            summarize=lambda a: llm.command_summary(a, "in the computer folder"),
            assess=llm.command_assess(_computer_project),
        ),
    ]

"""Desktop automation with Windows UI Automation (ADR 0011).

JARVIS controls only windows it opened itself: after launching an allow-listed app it records the new
top-level window that appeared (one that existed before never counts). Input goes to a specific control
through UI Automation patterns (Value, Invoke, Toggle, SelectionItem) rather than global keystrokes; key
presses are sent only when the owned window is in the foreground. All UI Automation calls run on one
COM-initialised thread.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import ctypes
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, TypeVar

from jarvis.core.logging import get_logger
from jarvis.modules.computer import policy

log = get_logger(__name__)
T = TypeVar("T")

MAX_CONTROLS = 150
MAX_DEPTH = 8
LAUNCH_WAIT_SECONDS = 20.0


class DesktopUnavailable(RuntimeError):
    pass


def available() -> tuple[bool, str]:
    if sys.platform != "win32":
        return False, "Desktop automation needs Windows (Windows UI Automation)."
    try:
        import uiautomation  # noqa: F401
    except ImportError:
        return False, "The uiautomation package is not installed."
    return True, "Windows UI Automation"


@dataclass
class _Owned:
    handle: int
    app: str
    pid: int
    refs: dict[int, tuple[int, ...]] = field(default_factory=dict)  # ref -> UI Automation runtime id


def _process_name(pid: int) -> str:
    if sys.platform != "win32":
        return ""
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = ctypes.c_ulong(len(buf))
        if not kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return ""
        return buf.value.rsplit("\\", 1)[-1].lower()
    finally:
        kernel32.CloseHandle(handle)


def _is_window(handle: int) -> bool:
    return sys.platform == "win32" and bool(ctypes.windll.user32.IsWindow(handle))


class DesktopManager:
    """Owned windows per owner, and the UI Automation thread. Safe to call from the API's event loop."""

    def __init__(self, extra_apps: dict[str, policy.App] | None = None) -> None:
        self.extra_apps = extra_apps or {}
        self._pool: concurrent.futures.ThreadPoolExecutor | None = None
        self._owned: dict[uuid.UUID, dict[int, _Owned]] = {}
        self._local = threading.local()

    def _init_thread(self) -> None:
        import uiautomation as auto

        self._local.init = auto.UIAutomationInitializerInThread()

    async def _run(self, fn: Callable[[], T]) -> T:
        ok, why = available()
        if not ok:
            raise DesktopUnavailable(why)
        if self._pool is None:
            self._pool = concurrent.futures.ThreadPoolExecutor(
                max_workers=1, thread_name_prefix="jarvis-desktop", initializer=self._init_thread
            )
        return await asyncio.get_running_loop().run_in_executor(self._pool, fn)

    def owned(self, user_id: uuid.UUID) -> list[dict[str, Any]]:
        return [
            {"handle": o.handle, "app": o.app}
            for o in self._owned.get(user_id, {}).values()
            if _is_window(o.handle)
        ]

    def release(self, user_id: uuid.UUID) -> int:
        """Forget the windows JARVIS opened for this owner: they stay open, JARVIS stops controlling them."""
        return len(self._owned.pop(user_id, {}))

    def _get(self, user_id: uuid.UUID, handle: int) -> _Owned:
        owned = self._owned.get(user_id, {}).get(int(handle))
        if owned is None:
            raise policy.PolicyError(
                "JARVIS controls only windows it opened itself in this session. Open the app with "
                "desktop_launch first."
            )
        if not _is_window(owned.handle):
            self._owned[user_id].pop(owned.handle, None)
            raise policy.PolicyError("That window has been closed.")
        return owned

    # ------------------------------------------------------------------------------------ operations

    async def launch(self, user_id: uuid.UUID, app: policy.App) -> dict[str, Any]:
        def go() -> dict[str, Any]:
            import uiautomation as auto

            before = {c.NativeWindowHandle for c in auto.GetRootControl().GetChildren()}
            flags = 0
            if sys.platform == "win32":
                flags = subprocess.CREATE_NEW_PROCESS_GROUP
            subprocess.Popen(  # noqa: S603 - argv is a fixed allow-listed app, no shell
                list(app.argv),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=flags,
            )
            deadline = time.monotonic() + LAUNCH_WAIT_SECONDS
            existing_match = False
            while time.monotonic() < deadline:
                for c in auto.GetRootControl().GetChildren():
                    handle = c.NativeWindowHandle
                    if not handle:
                        continue
                    proc = _process_name(c.ProcessId)
                    if proc not in app.processes:
                        continue
                    if handle in before:
                        existing_match = True
                        continue
                    if app.key == "testpad" and "JARVIS Test Pad" not in (c.Name or ""):
                        continue
                    owned = _Owned(handle=handle, app=app.key, pid=c.ProcessId)
                    self._owned.setdefault(user_id, {})[handle] = owned
                    time.sleep(0.4)  # let the window finish drawing
                    return self._observe(owned)
                time.sleep(0.25)
            if existing_match:
                raise policy.PolicyError(
                    f"{app.title} opened inside a window that was already open, which JARVIS did not open, "
                    "so JARVIS will not control it. Close that window and try again."
                )
            raise policy.PolicyError(
                f"{app.title} did not open a window within {int(LAUNCH_WAIT_SECONDS)} s."
            )

        return await self._run(go)

    async def observe(self, user_id: uuid.UUID, handle: int) -> dict[str, Any]:
        return await self._run(lambda: self._observe(self._get(user_id, handle)))

    async def describe(self, user_id: uuid.UUID, handle: int, ref: int) -> dict[str, str] | None:
        """What control `ref` says it is right now (name and type), or None if it is gone."""

        def go() -> dict[str, str] | None:
            try:
                ctrl = self._find(self._get(user_id, handle), ref)
            except policy.PolicyError:
                return None
            return {"label": (ctrl.Name or "")[:120], "type": ctrl.ControlTypeName.removesuffix("Control")}

        return await self._run(go)

    async def click(self, user_id: uuid.UUID, handle: int, ref: int) -> dict[str, Any]:
        def go() -> dict[str, Any]:
            import uiautomation as auto

            owned = self._get(user_id, handle)
            ctrl = self._find(owned, ref)
            presses: tuple[tuple[int, Callable[[Any], Any]], ...] = (
                (auto.PatternId.InvokePattern, lambda p: p.Invoke()),
                (auto.PatternId.TogglePattern, lambda p: p.Toggle()),
                (auto.PatternId.SelectionItemPattern, lambda p: p.Select()),
                (auto.PatternId.ExpandCollapsePattern, lambda p: p.Expand()),
            )
            for pattern_id, act in presses:
                pattern = ctrl.GetPattern(pattern_id)
                if pattern is not None:
                    act(pattern)
                    break
            else:
                raise policy.PolicyError(
                    "That control cannot be pressed through UI Automation; JARVIS does not click blindly."
                )
            time.sleep(0.3)
            return self._observe(owned)

        return await self._run(go)

    async def type(self, user_id: uuid.UUID, handle: int, ref: int, text: str) -> dict[str, Any]:
        def go() -> dict[str, Any]:
            import uiautomation as auto

            owned = self._get(user_id, handle)
            ctrl = self._find(owned, ref)
            el = policy.Element(label=ctrl.Name or "", role=ctrl.ControlTypeName)
            refusal = policy.typing_refusal(el, text, is_password=bool(getattr(ctrl, "IsPassword", False)))
            if refusal:
                raise policy.PolicyError(refusal)
            pattern = ctrl.GetPattern(auto.PatternId.ValuePattern)
            if pattern is None or pattern.IsReadOnly:
                raise policy.PolicyError("That control does not accept text.")
            pattern.SetValue(text)
            time.sleep(0.2)
            return self._observe(owned)

        return await self._run(go)

    async def keys(self, user_id: uuid.UUID, handle: int, keys: tuple[str, ...]) -> dict[str, Any]:
        def go() -> dict[str, Any]:
            import uiautomation as auto

            owned = self._get(user_id, handle)
            window = _window(owned.handle)
            window.SetActive()
            time.sleep(0.2)
            if auto.GetForegroundWindow() != owned.handle:
                raise policy.PolicyError(
                    "The window is not in front, so JARVIS will not send key presses (they could land in "
                    "another app)."
                )
            names = {"ctrl": "{Ctrl}", "shift": "{Shift}", "pageup": "{PageUp}", "pagedown": "{PageDown}"}
            seq = "".join(names.get(k, f"{{{k.capitalize()}}}" if len(k) > 1 else k) for k in keys)
            auto.SendKeys(seq, waitTime=0.2)
            return self._observe(owned)

        return await self._run(go)

    async def close(self, user_id: uuid.UUID, handle: int) -> dict[str, Any]:
        def go() -> dict[str, Any]:
            import uiautomation as auto

            owned = self._get(user_id, handle)
            window = _window(owned.handle)
            pattern = window.GetPattern(auto.PatternId.WindowPattern)
            if pattern is None:
                raise policy.PolicyError("That window cannot be closed through UI Automation.")
            pattern.Close()
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and _is_window(owned.handle):
                time.sleep(0.2)
            closed = not _is_window(owned.handle)
            if closed:
                self._owned.get(user_id, {}).pop(owned.handle, None)
                return {
                    "target": "desktop",
                    "window": {"handle": owned.handle, "app": owned.app},
                    "closed": True,
                }
            obs = self._observe(owned)
            obs["closed"] = False
            obs["note"] = "The window is still open (it may be asking whether to save)."
            return obs

        return await self._run(go)

    # --------------------------------------------------------------------------------------- helpers

    def _walk(self, window: Any) -> list[tuple[Any, int]]:
        out: list[tuple[Any, int]] = []
        queue: list[tuple[Any, int]] = [(c, 1) for c in window.GetChildren()]
        while queue and len(out) < MAX_CONTROLS:
            ctrl, depth = queue.pop(0)
            out.append((ctrl, depth))
            if depth < MAX_DEPTH:
                queue.extend((c, depth + 1) for c in ctrl.GetChildren())
        return out

    def _find(self, owned: _Owned, ref: int) -> Any:

        runtime_id = owned.refs.get(int(ref))
        if runtime_id is None:
            raise policy.PolicyError(f"There is no control {ref}; observe the window again.")
        window = _window(owned.handle)
        for ctrl, _ in self._walk(window):
            if tuple(ctrl.GetRuntimeId()) == runtime_id:
                return ctrl
        raise policy.PolicyError("The window changed and that control is gone; observe it again.")

    def _observe(self, owned: _Owned) -> dict[str, Any]:
        import uiautomation as auto

        window = _window(owned.handle)
        owned.refs = {}
        controls = []
        for n, (ctrl, depth) in enumerate(self._walk(window), start=1):
            owned.refs[n] = tuple(ctrl.GetRuntimeId())
            item: dict[str, Any] = {
                "ref": n,
                "depth": depth,
                "type": ctrl.ControlTypeName.removesuffix("Control"),
                "name": (ctrl.Name or "")[:120],
            }
            if ctrl.AutomationId:
                item["automation_id"] = ctrl.AutomationId[:60]
            actions = []
            value = ctrl.GetPattern(auto.PatternId.ValuePattern)
            if value is not None:
                actions.append("type" if not value.IsReadOnly else "read")
                if not getattr(ctrl, "IsPassword", False):
                    item["value"] = (value.Value or "")[:500]
            if ctrl.GetPattern(auto.PatternId.InvokePattern) is not None:
                actions.append("press")
            toggle = ctrl.GetPattern(auto.PatternId.TogglePattern)
            if toggle is not None:
                actions.append("toggle")
                item["checked"] = toggle.ToggleState == 1
            if actions:
                item["actions"] = actions
            if not ctrl.IsEnabled:
                item["disabled"] = True
            controls.append(item)
        return {
            "target": "desktop",
            "window": {"handle": owned.handle, "app": owned.app, "title": window.Name},
            "controls": controls,
            "_screenshot": _screenshot(window),
        }


def _window(handle: int) -> Any:
    import uiautomation as auto

    window = auto.ControlFromHandle(handle)
    if window is None:
        raise policy.PolicyError("That window has been closed.")
    return window


def _screenshot(window: Any) -> bytes | None:
    try:
        import mss
        import mss.tools

        rect = window.BoundingRectangle
        width, height = rect.right - rect.left, rect.bottom - rect.top
        if width <= 0 or height <= 0:
            return None
        grabber = getattr(mss, "MSS", None) or mss.mss  # mss 10 renamed the class
        with grabber() as grab:
            shot = grab.grab({"left": rect.left, "top": rect.top, "width": width, "height": height})
        # mss encodes PNG itself, so no image library is needed (Pillow was dropped over a CVE).
        return mss.tools.to_png(shot.rgb, shot.size)
    except Exception as exc:  # a screenshot is evidence for the owner, never a reason to fail the action
        log.warning("desktop_screenshot_failed", error=type(exc).__name__)
        return None

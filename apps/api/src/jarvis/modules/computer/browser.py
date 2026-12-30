"""Browser automation with Playwright (ADR 0011).

One headless Chromium per owner, in a fresh temporary profile: the owner's own cookies and sign-ins are never
available, downloads are off. Playwright needs a proactor event loop on Windows while the API runs on a
selector loop (psycopg), so all browser work runs on one dedicated thread with its own loop.

Observations are structured: URL, title, visible text and numbered interactive elements. Elements are
numbered in the page (`data-jarvis-ref`) at each observation; an action names an element by that number.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import socket
import sys
import threading
import uuid
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass, field
from typing import Any, TypeVar
from urllib.parse import urlsplit

from jarvis.core.logging import get_logger
from jarvis.modules.computer import policy

log = get_logger(__name__)
T = TypeVar("T")

MAX_TEXT = 4000
MAX_ELEMENTS = 80
NAV_TIMEOUT_MS = 20_000
ACTION_TIMEOUT_MS = 8_000
CLOSE_STEP_SECONDS = 15

# Numbers the visible interactive elements and describes them. Runs in the page.
_COLLECT = r"""
(max) => {
  const sel = 'a[href],button,input,select,textarea,summary,[role=button],[role=link],[role=checkbox],' +
    '[role=radio],[role=tab],[role=menuitem],[role=switch],[contenteditable=true]';
  document.querySelectorAll('[data-jarvis-ref]').forEach(e => e.removeAttribute('data-jarvis-ref'));
  const out = [];
  let n = 0;
  for (const el of document.querySelectorAll(sel)) {
    if (out.length >= max) break;
    const r = el.getBoundingClientRect();
    const st = getComputedStyle(el);
    if (!r.width || !r.height || st.visibility === 'hidden' || st.display === 'none') continue;
    if (el.type === 'hidden') continue;
    n += 1;
    el.setAttribute('data-jarvis-ref', String(n));
    out.push(describe(el, n));
  }
  return out;
  function describe(el, n) {
    const tag = el.tagName.toLowerCase();
    const type = (el.getAttribute('type') || '').toLowerCase();
    const labelled = el.labels && el.labels.length ?
      Array.from(el.labels).map(l => l.innerText).join(' ') : '';
    let label = el.getAttribute('aria-label') || labelled || (tag === 'input' ? '' : el.innerText) ||
      el.getAttribute('placeholder') || el.getAttribute('title') || el.getAttribute('alt') ||
      (['submit', 'button', 'reset'].includes(type) ? el.value : '') || el.getAttribute('name') || '';
    label = label.replace(/\s+/g, ' ').trim().slice(0, 120);
    const role = el.getAttribute('role') || ({a: 'link', button: 'button', select: 'combobox',
      textarea: 'textbox', summary: 'button'})[tag] ||
      (tag === 'input' ? (['submit', 'button', 'reset', 'image'].includes(type) ? 'button' :
        ['checkbox', 'radio'].includes(type) ? type : 'textbox') : tag);
    const item = {ref: n, role, label, tag, type, in_form: !!el.closest('form')};
    if (['input', 'textarea', 'select'].includes(tag) && type !== 'password') {
      item.value = String(el.value || '').slice(0, 200);
    }
    if (type === 'checkbox' || type === 'radio') item.checked = !!el.checked;
    if (el.disabled) item.disabled = true;
    return item;
  }
}
"""

_DESCRIBE = r"""
(ref) => {
  const el = document.querySelector(`[data-jarvis-ref="${ref}"]`);
  if (!el) return null;
  const tag = el.tagName.toLowerCase();
  const type = (el.getAttribute('type') || '').toLowerCase();
  const labelled = el.labels && el.labels.length ? Array.from(el.labels).map(l => l.innerText).join(' ') : '';
  let label = el.getAttribute('aria-label') || labelled || (tag === 'input' ? '' : el.innerText) ||
    el.getAttribute('placeholder') || el.getAttribute('title') || el.getAttribute('alt') ||
    (['submit', 'button', 'reset'].includes(type) ? el.value : '') || el.getAttribute('name') || '';
  label = label.replace(/\s+/g, ' ').trim().slice(0, 120);
  const role = el.getAttribute('role') || tag;
  const ac = (el.getAttribute('autocomplete') || '').toLowerCase();
  return {label, role, tag, type, in_form: !!el.closest('form'), autocomplete: ac};
}
"""


# policy.check_keys names -> Playwright key names
_KEYS = {
    "ctrl": "Control",
    "shift": "Shift",
    "enter": "Enter",
    "tab": "Tab",
    "escape": "Escape",
    "backspace": "Backspace",
    "delete": "Delete",
    "space": " ",
    "up": "ArrowUp",
    "down": "ArrowDown",
    "left": "ArrowLeft",
    "right": "ArrowRight",
    "home": "Home",
    "end": "End",
    "pageup": "PageUp",
    "pagedown": "PageDown",
    "f5": "F5",
}


class BrowserUnavailable(RuntimeError):
    pass


class _Worker:
    """A thread running its own event loop (a proactor loop on Windows), for Playwright."""

    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._main, name="jarvis-browser", daemon=True)
        self._thread.start()
        self._ready.wait(10)

    def _main(self) -> None:
        loop: asyncio.AbstractEventLoop
        if sys.platform == "win32":  # sys.platform so type checkers on Linux skip this branch
            loop = asyncio.ProactorEventLoop()
        else:
            loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        self._ready.set()
        loop.run_forever()

    async def run(self, coro: Coroutine[Any, Any, T]) -> T:
        if self._loop is None:
            coro.close()
            raise BrowserUnavailable("The browser worker did not start.")
        future: concurrent.futures.Future[T] = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return await asyncio.wrap_future(future)

    def submit(self, coro: Coroutine[Any, Any, None]) -> concurrent.futures.Future[None] | None:
        """Start work on the browser thread without waiting (used to finish closing in the background)."""
        if self._loop is None:
            coro.close()
            return None
        return asyncio.run_coroutine_threadsafe(coro, self._loop)


@dataclass
class _Browser:
    playwright: Any
    browser: Any
    context: Any
    page: Any
    shots: int = 0
    console: list[str] = field(default_factory=list)


async def host_is_public(host: str) -> bool:
    """True only when every address the host name resolves to is public (see policy.public_ip)."""
    if not host:
        return False
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host.strip("[]"), None, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        return False
    return bool(infos) and all(policy.public_ip(str(info[4][0])) for info in infos)


class BrowserManager:
    """One isolated browser per owner. Safe to call from the API's event loop."""

    def __init__(self, *, headless: bool = True) -> None:
        self.headless = headless
        # Only automated tests turn this on (config refuses it elsewhere); read on every request.
        self.allow_local = False
        self._worker: _Worker | None = None
        self._sessions: dict[uuid.UUID, _Browser] = {}
        self._lock = asyncio.Lock()

    def _w(self) -> _Worker:
        if self._worker is None:
            self._worker = _Worker()
        return self._worker

    def is_open(self, user_id: uuid.UUID) -> bool:
        return user_id in self._sessions

    async def _call(self, user_id: uuid.UUID, fn: Callable[[_Browser], Awaitable[T]]) -> T:
        async with self._lock:
            worker = self._w()

            async def go() -> T:
                b = self._sessions.get(user_id)
                if b is None:
                    b = await self._launch()
                    self._sessions[user_id] = b
                return await fn(b)

            return await worker.run(go())

    async def _launch(self) -> _Browser:
        try:
            from playwright.async_api import async_playwright
        except ImportError as exc:  # pragma: no cover - a declared dependency
            raise BrowserUnavailable("Playwright is not installed.") from exc
        pw = await async_playwright().start()
        try:
            # No GPU: not needed headless, and with it Chromium took ~40 s to shut down on Windows test PCs.
            browser = await pw.chromium.launch(headless=self.headless, args=["--disable-gpu"])
        except Exception as exc:
            await pw.stop()
            raise BrowserUnavailable(
                "Chromium is not installed for Playwright. Run: python -m playwright install chromium"
            ) from exc
        context = await browser.new_context(
            accept_downloads=False,
            viewport={"width": 1280, "height": 800},
            java_script_enabled=True,
            service_workers="block",
        )
        # Every request the page makes (navigation, redirect, image, script, fetch) is checked: anything that
        # resolves to this computer or a private network is aborted, so a page cannot steer the browser to
        # local services, the router or cloud metadata.
        await context.route("**/*", self._guard)
        context.set_default_timeout(ACTION_TIMEOUT_MS)
        context.set_default_navigation_timeout(NAV_TIMEOUT_MS)
        page = await context.new_page()
        return _Browser(pw, browser, context, page)

    async def _guard(self, route: Any) -> None:
        url = route.request.url
        if self.allow_local or not url.startswith(("http://", "https://")):
            await route.continue_()
            return
        if await host_is_public(urlsplit(url).hostname or ""):
            await route.continue_()
        else:
            log.info("browser_local_request_blocked")
            await route.abort("blockedbyclient")

    async def close(self, user_id: uuid.UUID, *, wait: bool = True) -> bool:
        """Close the owner's browser. The session is gone at once (no further action can use it); with
        wait=False, Chromium finishes shutting down in the background, which on Windows can take a while."""
        async with self._lock:
            b = self._sessions.pop(user_id, None)
            if b is None or self._worker is None:
                return False

            async def go() -> None:
                for step in (b.context.close, b.browser.close, b.playwright.stop):
                    try:
                        # A stop must never hang: give each step a bound, then move on.
                        await asyncio.wait_for(step(), CLOSE_STEP_SECONDS)
                    except Exception as exc:
                        log.warning("browser_close_step_failed", error=type(exc).__name__)

            if wait:
                await self._worker.run(go())
            else:
                self._worker.submit(go())
            return True

    async def close_all(self) -> None:
        for user_id in list(self._sessions):
            await self.close(user_id)

    # ------------------------------------------------------------------------------------ operations

    async def open(self, user_id: uuid.UUID, url: str) -> dict[str, Any]:
        async def go(b: _Browser) -> dict[str, Any]:
            response = await b.page.goto(url, wait_until="domcontentloaded")
            await _settle(b.page)
            obs = await _observe(b)
            obs["http_status"] = response.status if response is not None else None
            return obs

        return await self._call(user_id, go)

    async def observe(self, user_id: uuid.UUID) -> dict[str, Any]:
        return await self._call(user_id, _observe)

    async def describe(self, user_id: uuid.UUID, ref: int) -> dict[str, Any] | None:
        async def go(b: _Browser) -> dict[str, Any] | None:
            result: dict[str, Any] | None = await b.page.evaluate(_DESCRIBE, ref)
            return result

        return await self._call(user_id, go)

    async def click(self, user_id: uuid.UUID, ref: int) -> dict[str, Any]:
        async def go(b: _Browser) -> dict[str, Any]:
            await b.page.locator(f'[data-jarvis-ref="{ref}"]').first.click()
            await _settle(b.page)
            return await _observe(b)

        return await self._call(user_id, go)

    async def type(self, user_id: uuid.UUID, ref: int, text: str, submit: bool) -> dict[str, Any]:
        async def go(b: _Browser) -> dict[str, Any]:
            target = b.page.locator(f'[data-jarvis-ref="{ref}"]').first
            await target.fill(text)
            if submit:
                await target.press("Enter")
                await _settle(b.page)
            return await _observe(b)

        return await self._call(user_id, go)

    async def press(self, user_id: uuid.UUID, keys: tuple[str, ...]) -> dict[str, Any]:
        combo = "+".join(_KEYS.get(k, k) for k in keys)

        async def go(b: _Browser) -> dict[str, Any]:
            await b.page.keyboard.press(combo)
            await _settle(b.page)
            return await _observe(b)

        return await self._call(user_id, go)

    async def back(self, user_id: uuid.UUID) -> dict[str, Any]:
        async def go(b: _Browser) -> dict[str, Any]:
            await b.page.go_back(wait_until="domcontentloaded")
            await _settle(b.page)
            return await _observe(b)

        return await self._call(user_id, go)


async def _settle(page: Any) -> None:
    try:
        await page.wait_for_load_state("domcontentloaded", timeout=5000)
        await page.wait_for_load_state("networkidle", timeout=1500)
    except Exception:  # pages that keep connections open never become idle; that is fine
        return


async def _observe(b: _Browser) -> dict[str, Any]:
    page = b.page
    elements = await page.evaluate(_COLLECT, MAX_ELEMENTS)
    text = await page.evaluate("() => (document.body ? document.body.innerText : '')")
    text = " ".join(str(text).split())
    frames = [f.url for f in page.frames if f != page.main_frame]
    has_password = await page.locator("input[type=password]").count() > 0
    shot = await page.screenshot(type="png", full_page=False)
    b.shots += 1
    return {
        "target": "browser",
        "url": page.url,
        "title": await page.title(),
        "text": text[:MAX_TEXT] + ("…" if len(text) > MAX_TEXT else ""),
        "elements": elements,
        "blockers": policy.blockers(text, frames, has_password),
        "_screenshot": shot,
    }

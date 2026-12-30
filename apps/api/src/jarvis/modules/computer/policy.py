"""Computer-use policy (ADR 0011): pure rules, no I/O.

What a URL may be, how risky pressing an element is (judged on the real element, not on what the model says
about it), what may never be typed, which keys may be pressed and which apps may be opened.
"""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from jarvis.modules.memory.service import sensitive_reason


class PolicyError(ValueError):
    """An action the policy refuses; the message is safe to show to the owner and the model."""


MAX_URL = 2000
MAX_TYPED = 5000


def check_url(raw: str) -> str:
    url = (raw or "").strip()
    if not url:
        raise PolicyError("A web address is required.")
    if len(url) > MAX_URL:
        raise PolicyError("That web address is too long.")
    if "://" not in url:
        # "javascript:", "data:", "mailto:" and the like are schemes, not host names ("host:8080" is a port).
        if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:(?!\d)", url):
            raise PolicyError("Only http and https pages can be opened.")
        url = "https://" + url
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise PolicyError("Only http and https pages can be opened.")
    try:
        _ = parts.port
    except ValueError as exc:
        raise PolicyError("That is not a valid web address.") from exc
    if not parts.hostname:
        raise PolicyError("That is not a valid web address.")
    if parts.username or parts.password:
        raise PolicyError("Web addresses with a user name or password in them are not allowed.")
    return url


LOCAL_REFUSED = (
    "The browser opens public web pages only. Addresses on this computer or your home or office network "
    "(localhost, 192.168.x.x, 10.x.x.x and the like) are blocked."
)


def public_ip(ip: str) -> bool:
    """True for an address on the public internet: not loopback, private, link-local (cloud metadata),
    multicast or reserved."""
    try:
        addr = ipaddress.ip_address(ip.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    return addr.is_global and not addr.is_multicast


# ---------------------------------------------------------------------------------------------- clicks

_L4 = re.compile(
    r"\b(pay|payment|buy|purchase|order|place order|checkout|check out|transfer|send money|donate|"
    r"subscribe and pay|confirm payment|book now)\b",
    re.IGNORECASE,
)
_L3 = re.compile(
    r"\b(submit|send|post|publish|delete|remove|erase|confirm|apply|sign up|signup|register|unsubscribe|"
    r"approve|accept|agree|share|upload|save changes)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class Element:
    """What the page or window says about an element at the moment of acting."""

    label: str
    role: str = ""
    tag: str = ""
    input_type: str = ""
    in_form: bool = False


def press_level(el: Element) -> tuple[int, str]:
    """(level, reason) for clicking/pressing this element."""
    text = " ".join(filter(None, [el.label, el.input_type])).strip()
    if _L4.search(text):
        return 4, f"“{el.label[:80]}” looks like a payment or order"
    submits = el.input_type in ("submit", "image") or (
        el.tag == "button" and el.in_form and not el.input_type
    )
    if _L3.search(text) or (submits and el.in_form):
        return 3, f"“{el.label[:80]}” sends, submits or deletes something"
    return 2, f"press “{el.label[:80]}”"


# ---------------------------------------------------------------------------------------------- typing

_SECRET_FIELD = re.compile(r"password|passcode|otp|one[- ]?time|pin\b|cvv|cvc|card number|cc-", re.IGNORECASE)


def typing_refusal(el: Element, text: str, *, is_password: bool = False) -> str | None:
    """Why this text may not be typed into this field, or None."""
    if len(text) > MAX_TYPED:
        return f"Text is limited to {MAX_TYPED} characters."
    if is_password or el.input_type == "password":
        return "JARVIS never types into password fields. Sign in yourself."
    if _SECRET_FIELD.search(" ".join([el.label, el.input_type])):
        return "JARVIS never types into fields for passwords, PINs, OTPs or card details."
    why = sensitive_reason(text)
    if why:
        return f"Refused by security policy: {why}."
    return None


_CAPTCHA = re.compile(
    r"recaptcha|hcaptcha|turnstile|captcha|i'?m not a robot|verify you are human", re.IGNORECASE
)


def blockers(text: str, frame_urls: list[str], has_password_field: bool) -> list[str]:
    """Things on a page that JARVIS must hand back to the owner instead of acting."""
    found = []
    if _CAPTCHA.search(text) or any(_CAPTCHA.search(u) for u in frame_urls):
        found.append("captcha: this page asks for human verification; JARVIS will not attempt it")
    if has_password_field:
        found.append("sign-in: this page has a password field; JARVIS will not sign in for you")
    return found


# ------------------------------------------------------------------------------------------------ keys

_SINGLE = {
    "enter",
    "tab",
    "escape",
    "backspace",
    "delete",
    "space",
    "up",
    "down",
    "left",
    "right",
    "home",
    "end",
    "pageup",
    "pagedown",
    "f5",
}
_CTRL_LETTERS = set("acvxzysfnb")
_ALIASES = {
    "esc": "escape",
    "return": "enter",
    "del": "delete",
    "arrowup": "up",
    "arrowdown": "down",
    "arrowleft": "left",
    "arrowright": "right",
    "control": "ctrl",
}


def check_keys(raw: str) -> tuple[str, ...]:
    """Normalise "Ctrl+S" style input to ("ctrl", "s"); refuse anything outside the allow-list."""
    parts = tuple(_ALIASES.get(p, p) for p in (raw or "").strip().lower().replace(" ", "").split("+") if p)
    if not parts:
        raise PolicyError("Say which key to press, for example Enter or Ctrl+S.")
    mods, key = parts[:-1], parts[-1]
    if any(m in ("win", "meta", "cmd", "super", "windows") for m in parts):
        raise PolicyError("Windows-key shortcuts are not allowed.")
    if "alt" in mods:
        raise PolicyError("Alt shortcuts are not allowed (use desktop_close to close a window).")
    if set(mods) - {"ctrl", "shift"} or len(mods) != len(set(mods)):
        raise PolicyError(f"“{raw}” is not an allowed key combination.")
    if not mods:
        if key in _SINGLE or (len(key) == 1 and key.isprintable()):
            return parts
        raise PolicyError(f"“{raw}” is not an allowed key.")
    if mods == ("shift",) and key == "tab":
        return parts
    if "ctrl" in mods and len(key) == 1 and key in _CTRL_LETTERS:
        return parts
    raise PolicyError(f"“{raw}” is not an allowed key combination.")


# ------------------------------------------------------------------------------------------------ apps


@dataclass(frozen=True, slots=True)
class App:
    key: str
    title: str
    argv: tuple[str, ...]
    processes: tuple[str, ...]  # lower-case executable names that may own its window


APPS: dict[str, App] = {
    "notepad": App("notepad", "Notepad", ("notepad.exe",), ("notepad.exe",)),
    "calculator": App(
        "calculator", "Calculator", ("calc.exe",), ("calculatorapp.exe", "applicationframehost.exe")
    ),
    "paint": App("paint", "Paint", ("mspaint.exe",), ("mspaint.exe",)),
}


def check_app(raw: str, allowed: list[str], extra: dict[str, App] | None = None) -> App:
    key = (raw or "").strip().lower()
    known = {**APPS, **(extra or {})}
    app = known.get(key)
    if app is None or key not in allowed:
        names = ", ".join(sorted(k for k in allowed if k in known)) or "none"
        raise PolicyError(f"“{raw}” is not on the list of apps JARVIS may open ({names}).")
    return app


def short(value: object, limit: int = 200) -> str:
    text = str(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"

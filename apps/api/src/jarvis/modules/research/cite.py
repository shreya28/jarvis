"""Citations (ADR 0017): reference lists in APA, IEEE or BibTeX built only from stored fields, and the checks
run on
any written report: citation numbers must point at real sources, and quoted text must really be in the cited
source. Missing fields are left out of a reference, never filled in.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

STYLES = ("apa", "ieee", "bibtex")


def _norm(text: str) -> str:
    t = unicodedata.normalize("NFKC", text or "")
    for fancy, plain in (("\u201c", '"'), ("\u201d", '"'), ("\u2018", "'"), ("\u2019", "'"), ("\u2013", "-")):
        t = t.replace(fancy, plain)
    t = re.sub(r"-\s+", "-", t)  # words split across PDF lines
    return " ".join(t.lower().split())


def find_quote(quote: str, text: str, pages: list[str] | None = None) -> tuple[bool, str | None]:
    """Is the quote really in the text? Returns (found, location such as 'p. 3')."""
    q = _norm(quote).strip(" .,;:\"'")
    if len(q) < 8:
        return False, None
    if pages:
        for n, page in enumerate(pages, 1):
            if q in _norm(page):
                return True, f"p. {n}"
    return (q in _norm(text)), None


def _surname(name: str) -> str:
    parts = name.replace(",", " ").split()
    return parts[-1] if parts else name


def _initials(name: str) -> str:
    parts = name.replace(",", " ").split()
    return " ".join(f"{p[0]}." for p in parts[:-1] if p[:1].isalpha())


def apa(s: dict[str, Any]) -> str:
    authors = s.get("authors") or []
    if not authors:
        who = ""
    else:
        names = [f"{_surname(a)}, {_initials(a)}".strip(", ") for a in authors[:20]]
        who = names[0] if len(names) == 1 else ", ".join(names[:-1]) + ", & " + names[-1]
    year = f"({s['year']})." if s.get("year") else "(n.d.)."
    title = (s.get("title") or "").rstrip(".") + "."
    venue = f" *{s['venue']}*." if s.get("venue") else ""
    link = f" https://doi.org/{s['doi']}" if s.get("doi") else (f" {s['url']}" if s.get("url") else "")
    return " ".join(x for x in (who, year, title) if x) + venue + link


def ieee(n: int, s: dict[str, Any]) -> str:
    authors = s.get("authors") or []
    names = [f"{_initials(a)} {_surname(a)}".strip() for a in authors[:6]]
    who = (", ".join(names) + (" et al." if len(authors) > 6 else "")) if names else ""
    parts = [f"[{n}]"]
    if who:
        parts.append(who + ",")
    parts.append(f"“{(s.get('title') or '').rstrip('.')},”")
    if s.get("venue"):
        parts.append(f"*{s['venue']}*,")
    if s.get("year"):
        parts.append(f"{s['year']}.")
    if s.get("doi"):
        parts.append(f"doi: {s['doi']}.")
    elif s.get("url"):
        parts.append(f"[Online]. Available: {s['url']}")
    return " ".join(parts)


def _bib_escape(v: str) -> str:
    return re.sub(r"([{}\\])", r"\\\1", v)


def bibtex(s: dict[str, Any]) -> str:
    first = _surname((s.get("authors") or ["source"])[0]).lower()
    key = (
        re.sub(r"[^a-z0-9]", "", first)
        + str(s.get("year") or "nd")
        + re.sub(r"[^a-z]", "", (s.get("title") or "x").split()[0].lower())[:12]
    )
    kind = "article" if s.get("kind") == "paper" else "misc"
    fields = {
        "title": s.get("title"),
        "author": " and ".join(s.get("authors") or []) or None,
        "year": s.get("year"),
        "journal" if kind == "article" else "howpublished": s.get("venue"),
        "doi": s.get("doi"),
        "url": s.get("url"),
    }
    body = ",\n".join(f"  {k} = {{{_bib_escape(str(v))}}}" for k, v in fields.items() if v)
    return f"@{kind}{{{key},\n{body}\n}}"


def bibliography(sources: list[dict[str, Any]], style: str) -> str:
    if style == "bibtex":
        return "\n\n".join(bibtex(s) for s in sources)
    if style == "ieee":
        return "\n".join(ieee(n, s) for n, s in enumerate(sources, 1))
    return "\n".join(
        f"- {apa(s)}"
        for s in sorted(sources, key=lambda s: (_surname((s.get("authors") or ["~"])[0]), s.get("year") or 0))
    )


_CITE = re.compile(r"\[(\d{1,3}(?:\s*[,\u2013-]\s*\d{1,3})*)\]")
_QUOTE = re.compile(r"[\"“]([^\"“”]{20,600})[\"”]\s*(?:\(([^)]{0,40})\)\s*)?\[(\d{1,3})")


def _numbers(group: str) -> list[int]:
    out: list[int] = []
    for part in re.split(r"\s*,\s*", group):
        m = re.match(r"(\d+)\s*[\u2013-]\s*(\d+)", part)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            out += list(range(a, min(b, a + 50) + 1))
        elif part.strip().isdigit():
            out.append(int(part))
    return out


def check(text: str, sources: list[dict[str, Any]]) -> tuple[str, dict[str, Any]]:
    """Clean a written report against its numbered sources (1-based, in order).

    Citation numbers that point at no source are removed. A quotation followed by a citation is looked up in
    that source's text; one that is not there is marked "(quote not found in source n)". Returns the text and
    a
    record of what was checked.
    """
    count = len(sources)
    removed: list[int] = []
    used: set[int] = set()

    def fix(m: re.Match[str]) -> str:
        nums = _numbers(m.group(1))
        good = [n for n in nums if 1 <= n <= count]
        removed.extend(n for n in nums if not 1 <= n <= count)
        used.update(good)
        return "[" + ", ".join(str(n) for n in good) + "]" if good else ""

    text = _CITE.sub(fix, text)
    verified, unverified = 0, 0

    def quote(m: re.Match[str]) -> str:
        nonlocal verified, unverified
        n = int(m.group(3))
        if not 1 <= n <= count:
            return m.group(0)
        s = sources[n - 1]
        ok, _loc = find_quote(m.group(1), f"{s.get('abstract', '')}\n{s.get('content', '')}", s.get("pages"))
        if ok:
            verified += 1
            return m.group(0)
        unverified += 1
        return m.group(0).replace(f"[{n}", f"(quote not found in source {n}) [{n}", 1)

    text = _QUOTE.sub(quote, text)
    sentences = [
        x for x in re.split(r"(?<=[.!?])\s+", re.sub(r"(?m)^#+ .*$", "", text)) if len(x.split()) >= 6
    ]
    uncited = sum(1 for x in sentences if not _CITE.search(x))
    return text, {
        "sources": count,
        "cited": sorted(used),
        "uncited_sources": [n for n in range(1, count + 1) if n not in used],
        "removed_citations": sorted(set(removed)),
        "quotes_verified": verified,
        "quotes_not_found": unverified,
        "sentences": len(sentences),
        "sentences_without_citation": uncited,
    }

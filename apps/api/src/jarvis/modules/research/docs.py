"""Documents (ADR 0017): one Markdown subset in, PDF / DOCX / XLSX / PPTX / HTML / Markdown out; and text out
of
PDF / DOCX / XLSX / PPTX / Markdown / HTML files for analysis.

Writing: Markdown is parsed into blocks (headings, paragraphs, lists, tables, quotes, code, rules) with simple
inline marks (bold, italic, code, links), and each writer renders those blocks. DOCX uses python-docx, XLSX
openpyxl, PDF prints HTML with the Chromium JARVIS already ships for computer use, and PPTX is written here
directly (Office Open XML in a zip) because python-pptx needs Pillow, which has an unfixed advisory.

Reading: files are size-checked, Office zips are checked for zip bombs before opening, and nothing is
executed:
no macros, formulas are read as their saved values, and links are not followed.
"""

from __future__ import annotations

import contextlib
import html
import io
import re
import zipfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from html.parser import HTMLParser
from typing import Any, ClassVar
from xml.etree import ElementTree
from xml.sax.saxutils import escape as xml_escape

MAX_FILE = 20 * 1024 * 1024
MAX_UNZIPPED = 120 * 1024 * 1024
MAX_TEXT = 400_000
MAX_PAGES = 400
FORMATS = ("md", "docx", "xlsx", "pptx", "pdf", "html")
MIME = {
    "md": "text/markdown; charset=utf-8",
    "html": "text/html; charset=utf-8",
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}
READABLE = ("pdf", "docx", "xlsx", "pptx", "md", "markdown", "txt", "html", "htm")


class DocumentError(Exception):
    """A file JARVIS will not read or a document it cannot write; the message is for the owner."""


# ============================================================================================ blocks


@dataclass(slots=True)
class Block:
    kind: str  # heading | para | bullets | numbers | table | quote | code | rule
    text: str = ""
    level: int = 0
    items: list[tuple[int, str]] = field(default_factory=list)  # (indent level, text) for lists
    rows: list[list[str]] = field(default_factory=list)  # tables: first row is the header


_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")
_BULLET = re.compile(r"^(\s*)[-*+]\s+(.*)$")
_NUMBER = re.compile(r"^(\s*)\d{1,3}[.)]\s+(.*)$")


def _cells(line: str) -> list[str]:
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|"):
        line = line[:-1]
    return [c.strip() for c in line.split("|")]


def parse(markdown: str) -> list[Block]:
    """The Markdown subset JARVIS writes and accepts. Anything unrecognised stays a paragraph."""
    lines = markdown.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[Block] = []
    para: list[str] = []
    i = 0

    def flush() -> None:
        if para:
            out.append(Block("para", " ".join(x.strip() for x in para)))
            para.clear()

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            flush()
            i += 1
            continue
        if stripped.startswith("```"):
            flush()
            body = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                body.append(lines[i])
                i += 1
            out.append(Block("code", "\n".join(body)))
            i += 1
            continue
        m = re.match(r"^(#{1,6})\s+(.*?)\s*#*\s*$", stripped)
        if m:
            flush()
            out.append(Block("heading", m.group(2), level=len(m.group(1))))
            i += 1
            continue
        if re.match(r"^(\*\s*){3,}$|^(-\s*){3,}$|^(_\s*){3,}$", stripped):
            flush()
            out.append(Block("rule"))
            i += 1
            continue
        if "|" in stripped and i + 1 < len(lines) and _TABLE_SEP.match(lines[i + 1]):
            flush()
            rows = [_cells(stripped)]
            i += 2
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                rows.append(_cells(lines[i]))
                i += 1
            width = len(rows[0])
            out.append(Block("table", rows=[(r + [""] * width)[:width] for r in rows]))
            continue
        if stripped.startswith(">"):
            flush()
            body = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                body.append(lines[i].strip()[1:].strip())
                i += 1
            out.append(Block("quote", " ".join(body)))
            continue
        bm, nm = _BULLET.match(line), _NUMBER.match(line)
        if bm or nm:
            flush()
            kind = "bullets" if bm else "numbers"
            pat = _BULLET if bm else _NUMBER
            items: list[tuple[int, str]] = []
            while i < len(lines):
                mm = pat.match(lines[i])
                if mm:
                    items.append((min(len(mm.group(1).replace("\t", "  ")) // 2, 3), mm.group(2).strip()))
                elif lines[i].startswith("  ") and lines[i].strip() and items:
                    lvl, txt = items[-1]
                    items[-1] = (lvl, f"{txt} {lines[i].strip()}")
                else:
                    break
                i += 1
            out.append(Block(kind, items=items))
            continue
        para.append(line)
        i += 1
    flush()
    return out


_INLINE = re.compile(r"(\*\*[^*]+\*\*|__[^_]+__|\*[^*\s][^*]*\*|_[^_\s][^_]*_|`[^`]+`|\[[^\]]+\]\([^)\s]+\))")


@dataclass(slots=True)
class Span:
    text: str
    bold: bool = False
    italic: bool = False
    code: bool = False
    href: str | None = None


def spans(text: str) -> list[Span]:
    out: list[Span] = []
    pos = 0
    for m in _INLINE.finditer(text):
        if m.start() > pos:
            out.append(Span(text[pos : m.start()]))
        tok = m.group(0)
        if tok.startswith(("**", "__")):
            out.append(Span(tok[2:-2], bold=True))
        elif tok.startswith("`"):
            out.append(Span(tok[1:-1], code=True))
        elif tok.startswith("["):
            label, url = re.match(r"\[([^\]]+)\]\(([^)\s]+)\)", tok).groups()  # type: ignore[union-attr]
            safe = url if re.match(r"^https?://", url, re.I) else None
            out.append(Span(label, href=safe))
        else:
            out.append(Span(tok[1:-1], italic=True))
        pos = m.end()
    if pos < len(text):
        out.append(Span(text[pos:]))
    return out


def plain(text: str) -> str:
    return "".join(s.text + (f" ({s.href})" if s.href and s.href != s.text else "") for s in spans(text))


# ============================================================================================ writers


def _head(title: str, markdown: str) -> tuple[str, list[Block]]:
    """The document title and its body: a leading "# Heading" is the title, never repeated."""
    blocks = parse(markdown)
    if blocks and blocks[0].kind == "heading" and blocks[0].level == 1:
        return plain(blocks[0].text) or title, blocks[1:]
    return title, blocks


def to_markdown(title: str, markdown: str) -> bytes:
    body = markdown.strip()
    if title and not body.lstrip().startswith("# "):
        body = f"# {title}\n\n{body}"
    return (body + "\n").encode("utf-8")


def _inline_html(text: str) -> str:
    parts = []
    for s in spans(text):
        t = html.escape(s.text)
        if s.code:
            t = f"<code>{t}</code>"
        if s.bold:
            t = f"<strong>{t}</strong>"
        if s.italic:
            t = f"<em>{t}</em>"
        if s.href:
            t = f'<a href="{html.escape(s.href, quote=True)}" rel="noopener noreferrer">{t}</a>'
        parts.append(t)
    return "".join(parts)


def _list_html(items: list[tuple[int, str]], tag: str) -> str:
    out, depth = [f"<{tag}>"], 0
    for lvl, txt in items:
        while depth < lvl:
            out.append(f"<{tag}>")
            depth += 1
        while depth > lvl:
            out.append(f"</{tag}>")
            depth -= 1
        out.append(f"<li>{_inline_html(txt)}</li>")
    out += [f"</{tag}>"] * (depth + 1)
    return "".join(out)


CSS = """
body{font-family:"Segoe UI","Noto Sans","Noto Sans Tamil","Nirmala UI",Arial,sans-serif;font-size:11pt;
line-height:1.5;color:#1f2328;margin:0}
h1{font-size:20pt;margin:0 0 8pt}h2{font-size:15pt;margin:16pt 0 6pt}h3{font-size:12.5pt;margin:12pt 0 4pt}
p{margin:0 0 8pt}table{border-collapse:collapse;margin:6pt 0 10pt;width:100%}
th,td{border:1px solid #c8ccd1;padding:4pt 6pt;text-align:left;vertical-align:top}th{background:#f0f2f4}
blockquote{border-left:3px solid #c8ccd1;margin:0 0 8pt;padding:2pt 10pt;color:#424a53}
pre{background:#f6f8fa;padding:8pt;white-space:pre-wrap;font-size:9.5pt}code{font-family:Consolas,monospace}
hr{border:0;border-top:1px solid #d0d7de;margin:12pt 0}.meta{color:#57606a;font-size:9pt;margin-bottom:12pt}
a{color:#0b57d0}
"""


def to_html(title: str, markdown: str, *, meta: str = "") -> bytes:
    body = []
    title, blocks = _head(title, markdown)
    if title:
        body.append(f"<h1>{html.escape(title)}</h1>")
    if meta:
        body.append(f'<p class="meta">{html.escape(meta)}</p>')
    for b in blocks:
        if b.kind == "heading":
            lvl = min(b.level, 6)
            body.append(f"<h{lvl}>{_inline_html(b.text)}</h{lvl}>")
        elif b.kind == "para":
            body.append(f"<p>{_inline_html(b.text)}</p>")
        elif b.kind in ("bullets", "numbers"):
            body.append(_list_html(b.items, "ul" if b.kind == "bullets" else "ol"))
        elif b.kind == "quote":
            body.append(f"<blockquote>{_inline_html(b.text)}</blockquote>")
        elif b.kind == "code":
            body.append(f"<pre><code>{html.escape(b.text)}</code></pre>")
        elif b.kind == "rule":
            body.append("<hr>")
        elif b.kind == "table":
            head = "".join(f"<th>{_inline_html(c)}</th>" for c in b.rows[0])
            rows = "".join(
                "<tr>" + "".join(f"<td>{_inline_html(c)}</td>" for c in r) + "</tr>" for r in b.rows[1:]
            )
            body.append(f"<table><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table>")
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src '
        "'unsafe-inline'\">"
        f"<title>{html.escape(title)}</title><style>{CSS}</style></head><body>{''.join(body)}</body></html>"
    ).encode()


def to_docx(title: str, markdown: str, *, meta: str = "") -> bytes:
    from docx import Document
    from docx.shared import Pt

    doc = Document()
    title, blocks = _head(title, markdown)
    doc.core_properties.title = title[:250]
    doc.core_properties.author = "JARVIS"
    if title:
        doc.add_heading(title, level=0)
    if meta:
        p = doc.add_paragraph()
        r = p.add_run(meta)
        r.italic = True
        r.font.size = Pt(9)

    def runs(par: Any, text: str) -> None:
        for s in spans(text):
            r = par.add_run(s.text + (f" ({s.href})" if s.href and s.href != s.text else ""))
            r.bold, r.italic = s.bold or None, s.italic or None
            if s.code:
                r.font.name = "Consolas"

    for b in blocks:
        if b.kind == "heading":
            runs(doc.add_heading("", level=min(b.level, 4)), b.text)
        elif b.kind == "para":
            runs(doc.add_paragraph(), b.text)
        elif b.kind in ("bullets", "numbers"):
            base = "List Bullet" if b.kind == "bullets" else "List Number"
            for lvl, txt in b.items:
                runs(doc.add_paragraph(style=base if lvl == 0 else f"{base} {min(lvl + 1, 3)}"), txt)
        elif b.kind == "quote":
            runs(doc.add_paragraph(style="Quote"), b.text)
        elif b.kind == "code":
            r = doc.add_paragraph().add_run(b.text)
            r.font.name = "Consolas"
            r.font.size = Pt(9)
        elif b.kind == "rule":
            doc.add_paragraph("―" * 20)
        elif b.kind == "table":
            t = doc.add_table(rows=len(b.rows), cols=len(b.rows[0]))
            t.style = "Table Grid"
            for ri, row in enumerate(b.rows):
                for ci, cell in enumerate(row):
                    par = t.cell(ri, ci).paragraphs[0]
                    runs(par, cell)
                    if ri == 0:
                        for r in par.runs:
                            r.bold = True
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _safe_cell(value: str) -> Any:
    """Numbers stay numbers; text that a spreadsheet would run as a formula is written as text."""
    v = plain(value).strip()
    leading_zero = len(v) > 1 and v.startswith("0") and not v.startswith("0.")  # ids like 007 stay text
    if re.fullmatch(r"-?\d{1,15}(\.\d+)?", v.replace(",", "")) and not leading_zero:
        try:
            n = float(v.replace(",", ""))
            return int(n) if n.is_integer() else n
        except ValueError:
            pass
    if v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return v


def to_xlsx(title: str, markdown: str, *, meta: str = "") -> bytes:
    """Every Markdown table becomes a sheet; the text goes on an "Notes" sheet."""
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    title, blocks = _head(title, markdown)
    tables = [b for b in blocks if b.kind == "table"]
    notes = wb.active
    notes.title = "Notes"
    notes.append([_safe_cell(title)])
    notes["A1"].font = Font(bold=True, size=14)
    if meta:
        notes.append([_safe_cell(meta)])
    heading = ""
    used: set[str] = {"Notes"}
    for b in blocks:
        if b.kind == "heading":
            heading = plain(b.text)
            notes.append([])
            notes.append([_safe_cell(heading)])
            notes.cell(row=notes.max_row, column=1).font = Font(bold=True)
        elif b.kind in ("para", "quote", "code"):
            notes.append([_safe_cell(b.text)])
        elif b.kind in ("bullets", "numbers"):
            for n, (_lvl, txt) in enumerate(b.items, 1):
                notes.append([_safe_cell(("• " if b.kind == "bullets" else f"{n}. ") + txt)])
        elif b.kind == "table":
            name = re.sub(r"[\[\]:*?/\\]", "", heading or f"Table {len(used)}")[:28] or f"Table {len(used)}"
            base, k = name, 2
            while name in used:
                name, k = f"{base[:25]} {k}", k + 1
            used.add(name)
            ws = wb.create_sheet(name)
            for r in b.rows:
                ws.append([_safe_cell(c) for c in r])
            for c in ws[1]:
                c.font = Font(bold=True)
            for col in ws.columns:
                width = max(len(str(c.value or "")) for c in col)
                ws.column_dimensions[col[0].column_letter].width = min(max(10, width + 2), 60)
            notes.append([f"(table on the sheet “{name}”)"])
    notes.column_dimensions["A"].width = 100
    if tables:
        wb.active = 1
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ---- PPTX, written directly ---------------------------------------------------------------------

_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
_NS = f'xmlns:a="{_A}" xmlns:r="{_R}" xmlns:p="{_P}"'
_W, _H = 12192000, 6858000  # 16:9

_THEME = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<a:theme xmlns:a="{_A}" name="JARVIS"><a:themeElements>
<a:clrScheme name="JARVIS"><a:dk1><a:srgbClr val="1F2328"/></a:dk1><a:lt1><a:srgbClr val="FFFFFF"/></a:lt1>
<a:dk2><a:srgbClr val="24292F"/></a:dk2><a:lt2><a:srgbClr val="F6F8FA"/></a:lt2>
<a:accent1><a:srgbClr val="0B57D0"/></a:accent1><a:accent2><a:srgbClr val="1A7F37"/></a:accent2>
<a:accent3><a:srgbClr val="9A6700"/></a:accent3><a:accent4><a:srgbClr val="CF222E"/></a:accent4>
<a:accent5><a:srgbClr val="8250DF"/></a:accent5><a:accent6><a:srgbClr val="57606A"/></a:accent6>
<a:hlink><a:srgbClr val="0B57D0"/></a:hlink><a:folHlink><a:srgbClr val="8250DF"/></a:folHlink></a:clrScheme>
<a:fontScheme name="JARVIS"><a:majorFont><a:latin typeface="Segoe UI Semibold"/><a:ea typeface=""/>
<a:cs typeface=""/></a:majorFont><a:minorFont><a:latin typeface="Segoe UI"/><a:ea typeface=""/>
<a:cs typeface=""/></a:minorFont></a:fontScheme>
<a:fmtScheme name="JARVIS"><a:fillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill>
<a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill>
</a:fillStyleLst><a:lnStyleLst><a:ln w="6350"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln>
<a:ln w="12700"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln>
<a:ln w="19050"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln></a:lnStyleLst>
<a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle><a:effectStyle><a:effectLst/></a:effectStyle>
<a:effectStyle><a:effectLst/></a:effectStyle></a:effectStyleLst><a:bgFillStyleLst>
<a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill>
<a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:bgFillStyleLst></a:fmtScheme>
</a:themeElements></a:theme>"""

_GROUP = (
    '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
    '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/>'
    '<a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
)
_CLRMAP = (
    '<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" '
    'accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" '
    'folHlink="folHlink"/>'
)


def _rels(items: list[tuple[str, str, str]]) -> str:
    body = "".join(f'<Relationship Id="{i}" Type="{t}" Target="{xml_escape(g)}"/>' for i, t, g in items)
    return (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships '
        f'xmlns="{_REL}">{body}</Relationships>'
    )


def _xml_text(text: str) -> str:
    return xml_escape(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text))


def _runs_xml(text: str, size: int, bold: bool = False) -> str:
    out = []
    for s in spans(text):
        b = ' b="1"' if (bold or s.bold) else ""
        it = ' i="1"' if s.italic else ""
        label = s.text + (f" ({s.href})" if s.href and s.href != s.text else "")
        out.append(
            f'<a:r><a:rPr lang="en-IN" sz="{size}"{b}{it} dirty="0"/><a:t>{_xml_text(label)}</a:t></a:r>'
        )
    return "".join(out) or f'<a:endParaRPr lang="en-IN" sz="{size}"/>'


def _box(sid: int, name: str, x: int, y: int, w: int, h: int, paras: str) -> str:
    return (
        f'<p:sp><p:nvSpPr><p:cNvPr id="{sid}" name="{name}"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>'
        f'<p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{w}" cy="{h}"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/></p:spPr>'
        '<p:txBody><a:bodyPr wrap="square" rtlCol="0"><a:normAutofit/></a:bodyPr><a:lstStyle/>'
        f"{paras}</p:txBody></p:sp>"
    )


def _slide_xml(title: str, lines: list[tuple[int, str]], *, cover: bool = False, sub: str = "") -> str:
    if cover:
        shapes = _box(
            2, "Title", 685800, 2286000, _W - 1371600, 1371600, f"<a:p>{_runs_xml(title, 4000, True)}</a:p>"
        )
        if sub:
            shapes += _box(
                3, "Subtitle", 685800, 3810000, _W - 1371600, 914400, f"<a:p>{_runs_xml(sub, 1800)}</a:p>"
            )
    else:
        paras = (
            "".join(
                f'<a:p><a:pPr marL="{285750 + lvl * 342900}" indent="-285750"><a:buFont typeface="Arial"/>'
                f'<a:buChar char="•"/></a:pPr>{_runs_xml(t, 2000 if lvl == 0 else 1800)}</a:p>'
                if lvl >= 0
                else f"<a:p>{_runs_xml(t, 1800)}</a:p>"
                for lvl, t in lines
            )
            or '<a:p><a:endParaRPr lang="en-IN"/></a:p>'
        )
        shapes = _box(
            2, "Title", 609600, 365760, _W - 1219200, 1005840, f"<a:p>{_runs_xml(title, 3200, True)}</a:p>"
        )
        shapes += _box(3, "Content", 609600, 1508760, _W - 1219200, _H - 2057400, paras)
    return (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><p:sld {_NS}><p:cSld><p:spTree>{_GROUP}'
        f"{shapes}</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>"
    )


def _slides_from(
    title: str, blocks: list[Block], meta: str
) -> list[tuple[str, list[tuple[int, str]], bool, str]]:
    slides: list[tuple[str, list[tuple[int, str]], bool, str]] = [(title or "Document", [], True, meta)]
    cur_title = ""
    cur: list[tuple[int, str]] = []

    def push() -> None:
        nonlocal cur
        if cur_title or cur:
            for n in range(0, max(len(cur), 1), 10):  # at most 10 lines a slide
                part = cur[n : n + 10]
                slides.append(((cur_title or "Overview") + (" (continued)" if n else ""), part, False, ""))
        cur = []

    for b in blocks:
        if b.kind == "heading" and b.level <= 2:
            push()
            cur_title = plain(b.text)
        elif b.kind == "heading":
            cur.append((0, f"**{b.text}**"))
        elif b.kind in ("para", "quote"):
            cur.append((-1, b.text[:600]))
        elif b.kind in ("bullets", "numbers"):
            cur += [(lvl, t) for lvl, t in b.items]
        elif b.kind == "table":
            cur += [(0, " | ".join(r)) for r in b.rows[:12]]
        elif b.kind == "code":
            cur += [(-1, ln) for ln in b.text.splitlines()[:10]]
    push()
    return slides[:120]


def to_pptx(title: str, markdown: str, *, meta: str = "") -> bytes:
    title, blocks = _head(title, markdown)
    slides = _slides_from(title, blocks, meta)
    n = len(slides)
    buf = io.BytesIO()
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    ct_slides = "".join(
        f'<Override PartName="/ppt/slides/slide{i}.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
        for i in range(1, n + 1)
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/ppt/presentation.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>'
        '<Override PartName="/ppt/slideMasters/slideMaster1.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>'
        '<Override PartName="/ppt/slideLayouts/slideLayout1.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>'
        '<Override PartName="/ppt/theme/theme1.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>'
        f"{ct_slides}"
        '<Override PartName="/docProps/core.xml" '
        'ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
        '<Override PartName="/docProps/app.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/></Types>'
    )
    od = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    sld_ids = "".join(f'<p:sldId id="{255 + i}" r:id="rId{i + 2}"/>' for i in range(1, n + 1))
    presentation = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><p:presentation {_NS} saveSubsetFonts="1">'
        '<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
        f'<p:sldIdLst>{sld_ids}</p:sldIdLst><p:sldSz cx="{_W}" cy="{_H}"/><p:notesSz cx="6858000" '
        f'cy="9144000"/>'
        "</p:presentation>"
    )
    pres_rels = _rels(
        [
            ("rId1", f"{od}/slideMaster", "slideMasters/slideMaster1.xml"),
            ("rId2", f"{od}/theme", "theme/theme1.xml"),
        ]
        + [(f"rId{i + 2}", f"{od}/slide", f"slides/slide{i}.xml") for i in range(1, n + 1)]
    )
    master = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><p:sldMaster '
        f'{_NS}><p:cSld><p:bg><p:bgRef idx="1001">'
        f'<a:schemeClr val="bg1"/></p:bgRef></p:bg><p:spTree>{_GROUP}</p:spTree></p:cSld>{_CLRMAP}'
        '<p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst></p:sldMaster>'
    )
    layout = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><p:sldLayout {_NS} type="blank" '
        f'preserve="1">'
        f'<p:cSld name="Blank"><p:spTree>{_GROUP}</p:spTree></p:cSld>'
        "<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sldLayout>"
    )
    core = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><cp:coreProperties '
        'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
        f"<dc:title>{_xml_text(title[:250])}</dc:title><dc:creator>JARVIS</dc:creator>"
        f'<dcterms:created xsi:type="dcterms:W3CDTF">{now}</dcterms:created>'
        f'<dcterms:modified xsi:type="dcterms:W3CDTF">{now}</dcterms:modified></cp:coreProperties>'
    )
    app = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Properties '
        'xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
        f"<Application>JARVIS</Application><Slides>{n}</Slides></Properties>"
    )
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr(
            "_rels/.rels",
            _rels(
                [
                    ("rId1", f"{od}/officeDocument", "ppt/presentation.xml"),
                    (
                        "rId2",
                        "http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties",
                        "docProps/core.xml",
                    ),
                    ("rId3", f"{od}/extended-properties", "docProps/app.xml"),
                ]
            ),
        )
        z.writestr("docProps/core.xml", core)
        z.writestr("docProps/app.xml", app)
        z.writestr("ppt/presentation.xml", presentation)
        z.writestr("ppt/_rels/presentation.xml.rels", pres_rels)
        z.writestr("ppt/theme/theme1.xml", _THEME)
        z.writestr("ppt/slideMasters/slideMaster1.xml", master)
        z.writestr(
            "ppt/slideMasters/_rels/slideMaster1.xml.rels",
            _rels(
                [
                    ("rId1", f"{od}/slideLayout", "../slideLayouts/slideLayout1.xml"),
                    ("rId2", f"{od}/theme", "../theme/theme1.xml"),
                ]
            ),
        )
        z.writestr("ppt/slideLayouts/slideLayout1.xml", layout)
        z.writestr(
            "ppt/slideLayouts/_rels/slideLayout1.xml.rels",
            _rels([("rId1", f"{od}/slideMaster", "../slideMasters/slideMaster1.xml")]),
        )
        for i, (st, lines, cover, sub) in enumerate(slides, 1):
            z.writestr(f"ppt/slides/slide{i}.xml", _slide_xml(st, lines, cover=cover, sub=sub))
            z.writestr(
                f"ppt/slides/_rels/slide{i}.xml.rels",
                _rels([("rId1", f"{od}/slideLayout", "../slideLayouts/slideLayout1.xml")]),
            )
    return buf.getvalue()


async def to_pdf(title: str, markdown: str, *, meta: str = "") -> bytes:
    """Print the HTML rendering with headless Chromium (already installed for computer use).

    The page has no network access and runs no scripts: JavaScript is off and every request is aborted.
    Playwright needs a loop that can start subprocesses (a proactor loop on Windows, where the API runs a
    selector loop), so printing runs on a short-lived worker thread with its own loop.
    """
    import asyncio

    page_html = to_html(title, markdown, meta=meta).decode("utf-8")
    try:
        return await asyncio.to_thread(_print_in_thread, page_html)
    except Exception as exc:  # a missing browser is the usual cause; say what to do
        raise DocumentError(
            "PDF needs the Chromium that JARVIS uses for computer use. Install it with "
            "'python -m playwright install chromium' in apps/api, or export as DOCX instead."
        ) from exc


def _print_in_thread(page_html: str) -> bytes:
    import asyncio
    import sys

    loop: asyncio.AbstractEventLoop
    if sys.platform == "win32":  # sys.platform so type checkers on Linux skip this branch
        loop = asyncio.ProactorEventLoop()
    else:
        loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(_print(page_html))
    finally:
        loop.close()


async def _print(page_html: str) -> bytes:
    from playwright.async_api import async_playwright

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True, args=["--disable-gpu"])
        try:
            context = await browser.new_context(java_script_enabled=False, offline=True)
            await context.route("**/*", lambda route: route.abort())
            page = await context.new_page()
            await page.set_content(page_html, wait_until="domcontentloaded", timeout=30_000)
            pdf: bytes = await page.pdf(
                format="A4",
                margin={"top": "18mm", "bottom": "18mm", "left": "16mm", "right": "16mm"},
                print_background=True,
            )
            return pdf
        finally:
            await browser.close()


async def render(fmt: str, title: str, markdown: str, *, meta: str = "") -> bytes:
    if fmt not in FORMATS:
        raise DocumentError(f"Unknown format '{fmt}'. Choose one of: {', '.join(FORMATS)}.")
    if len(markdown) > 600_000:
        raise DocumentError("The document is too long to export (600,000 characters at most).")
    if fmt == "md":
        return to_markdown(title, markdown)
    if fmt == "html":
        return to_html(title, markdown, meta=meta)
    if fmt == "docx":
        return to_docx(title, markdown, meta=meta)
    if fmt == "xlsx":
        return to_xlsx(title, markdown, meta=meta)
    if fmt == "pptx":
        return to_pptx(title, markdown, meta=meta)
    return await to_pdf(title, markdown, meta=meta)


def filename(title: str, fmt: str) -> str:
    base = re.sub(r"[^A-Za-z0-9 _-]+", "", title).strip().replace(" ", "-")[:80] or "document"
    return f"{base}.{fmt}"


# ============================================================================================ readers


@dataclass(slots=True)
class Extracted:
    kind: str
    text: str
    pages: list[str] = field(default_factory=list)  # PDF pages / slides / sheets, for "p. N" locations
    title: str = ""
    notes: list[str] = field(default_factory=list)  # what was skipped and why


class _Text(HTMLParser):
    SKIP: ClassVar[set[str]] = {"script", "style", "noscript", "template", "svg", "head"}
    BREAK: ClassVar[set[str]] = {
        "p",
        "div",
        "br",
        "li",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "tr",
        "section",
        "article",
        "pre",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag == "title":
            self._in_title = True
        if tag in self.SKIP:
            self.skip += 1
        elif tag in self.BREAK:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        elif tag in self.BREAK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
        if not self.skip:
            self.parts.append(data)


def html_text(raw: str) -> tuple[str, str]:
    p = _Text()
    with contextlib.suppress(Exception):  # malformed markup: keep what was read
        p.feed(raw[:5_000_000])
        p.close()
    text = re.sub(r"[ \t\r\f\v]+", " ", "".join(p.parts))
    text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
    return text[:MAX_TEXT], " ".join(p.title.split())[:300]


def _zip_checked(raw: bytes) -> zipfile.ZipFile:
    try:
        z = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile as exc:
        raise DocumentError("This file is damaged or not really an Office document.") from exc
    total = sum(i.file_size for i in z.infolist())
    if total > MAX_UNZIPPED or len(z.infolist()) > 5000:
        raise DocumentError(
            "This file expands to far more data than its size suggests; JARVIS will not open it."
        )
    if any(i.filename.lower().endswith(("vbaproject.bin",)) for i in z.infolist()):
        pass  # macros are never run; the text is still read
    return z


def _pdf(raw: bytes) -> Extracted:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(raw))
        if reader.is_encrypted:
            raise DocumentError("This PDF is password-protected. JARVIS does not ask for PDF passwords.")
        pages, notes = [], []
        for n, page in enumerate(reader.pages):
            if n >= MAX_PAGES:
                notes.append(f"Only the first {MAX_PAGES} pages were read.")
                break
            raw_text = page.extract_text() or ""
            pages.append("\n".join(" ".join(ln.split()) for ln in raw_text.splitlines() if ln.strip()))
        meta: Any = reader.metadata or {}
        title = str(meta.get("/Title") or "")[:300]
    except DocumentError:
        raise
    except (PdfReadError, ValueError, KeyError, TypeError) as exc:
        raise DocumentError("This PDF could not be read.") from exc
    text = "\n\n".join(pages)
    if len(text.strip()) < 20:
        notes.append("Almost no text was found: this may be a scanned PDF (JARVIS does not do OCR).")
    return Extracted("pdf", text[:MAX_TEXT], pages, title, notes)


def _docx(raw: bytes) -> Extracted:
    from docx import Document

    _zip_checked(raw)
    try:
        doc = Document(io.BytesIO(raw))
    except Exception as exc:
        raise DocumentError("This Word file could not be read.") from exc
    parts = [p.text for p in doc.paragraphs if p.text.strip()]
    for t in doc.tables:
        for row in t.rows:
            parts.append(" | ".join(c.text.strip() for c in row.cells))
    return Extracted("docx", "\n".join(parts)[:MAX_TEXT], title=str(doc.core_properties.title or "")[:300])


def _xlsx(raw: bytes) -> Extracted:
    from openpyxl import load_workbook

    _zip_checked(raw)
    try:
        wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    except Exception as exc:
        raise DocumentError("This spreadsheet could not be read.") from exc
    sheets, notes, size = [], [], 0
    for ws in wb.worksheets[:30]:
        rows = []
        for n, row in enumerate(ws.iter_rows(values_only=True)):
            if n >= 5000:
                notes.append(f"Sheet “{ws.title}”: only the first 5,000 rows were read.")
                break
            cells = ["" if v is None else str(v) for v in row]
            if any(cells):
                rows.append(" | ".join(cells).rstrip(" |"))
                size += len(rows[-1])
            if size > MAX_TEXT:
                break
        sheets.append(f"## {ws.title}\n" + "\n".join(rows))
    wb.close()
    return Extracted("xlsx", "\n\n".join(sheets)[:MAX_TEXT], sheets, notes=notes)


def _pptx(raw: bytes) -> Extracted:
    z = _zip_checked(raw)
    names = sorted(
        (n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
        key=lambda n: int(re.findall(r"\d+", n)[-1]),
    )
    slides = []
    for name in names[:500]:
        try:
            # Python's expat (2.4+) refuses entity-expansion bombs and never loads external entities.
            root = ElementTree.fromstring(z.read(name))  # noqa: S314
        except ElementTree.ParseError:
            continue
        paras = []
        for p in root.iter(f"{{{_A}}}p"):
            t = "".join(x.text or "" for x in p.iter(f"{{{_A}}}t")).strip()
            if t:
                paras.append(t)
        slides.append("\n".join(paras))
    if not names:
        raise DocumentError("No slides were found in this presentation.")
    return Extracted("pptx", "\n\n".join(slides)[:MAX_TEXT], slides)


def extract(name: str, raw: bytes) -> Extracted:
    """Text from a file the owner gave. Raises DocumentError with a reason for anything else."""
    if len(raw) > MAX_FILE:
        raise DocumentError("Files can be at most 20 MB.")
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in READABLE:
        raise DocumentError("JARVIS reads PDF, DOCX, XLSX, PPTX, Markdown, text and HTML files.")
    if ext == "pdf":
        if not raw.startswith(b"%PDF"):
            raise DocumentError("This is not a PDF file.")
        return _pdf(raw)
    if ext == "docx":
        return _docx(raw)
    if ext == "xlsx":
        return _xlsx(raw)
    if ext == "pptx":
        return _pptx(raw)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    if ext in ("html", "htm"):
        body, title = html_text(text)
        return Extracted("html", body, title=title)
    title = next((ln[2:].strip() for ln in text.splitlines() if ln.startswith("# ")), "")
    return Extracted("md" if ext in ("md", "markdown") else "txt", text[:MAX_TEXT], title=title[:300])


def stats(text: str, pages: list[str] | None = None) -> dict[str, Any]:
    """Plain facts about a text, for PDF and document analysis. Counted, not estimated."""
    words = re.findall(r"[A-Za-z\u0900-\u0DFF][\w'\u0900-\u0DFF-]*", text)
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", text) if len(s.split()) >= 3]
    lower = text.lower()
    heads = [
        h
        for h in (
            "abstract",
            "introduction",
            "related work",
            "background",
            "method",
            "methods",
            "methodology",
            "results",
            "discussion",
            "limitations",
            "conclusion",
            "future work",
            "references",
        )
        if re.search(rf"(^|\n|\s)(\d+(\.\d+)*\s+)?{h}\b", lower)
    ]
    refs = len(re.findall(r"^\s*\[\d{1,3}\]\s", text, re.M)) or len(re.findall(r"\bdoi:\s*10\.\d{4,}", lower))
    stop = set(
        [
            "the",
            "a",
            "an",
            "and",
            "or",
            "of",
            "to",
            "in",
            "for",
            "on",
            "with",
            "by",
            "is",
            "are",
            "was",
            "were",
            "be",
            "been",
            "this",
            "that",
            "these",
            "those",
            "as",
            "at",
            "from",
            "it",
            "its",
            "we",
            "our",
            "their",
            "they",
            "can",
            "may",
            "also",
            "which",
            "using",
            "use",
            "used",
            "than",
            "such",
            "into",
            "more",
            "most",
            "other",
            "between",
            "both",
            "each",
            "not",
            "but",
            "have",
            "has",
            "had",
            "will",
            "would",
            "should",
            "could",
            "do",
            "does",
            "been",
            "over",
            "under",
            "all",
            "any",
            "one",
            "two",
            "three",
        ]
    )
    counts: dict[str, int] = {}
    for w in words:
        lw = w.lower()
        if len(lw) > 3 and lw not in stop:
            counts[lw] = counts.get(lw, 0) + 1
    top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:12]
    return {
        "pages": len(pages) if pages else None,
        "words": len(words),
        "sentences": len(sentences),
        "reading_minutes": max(1, round(len(words) / 220)) if words else 0,
        "sections_found": heads,
        "references_found": refs,
        "frequent_terms": [{"term": t, "count": c} for t, c in top],
    }

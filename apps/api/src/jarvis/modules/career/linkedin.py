"""Read the owner's own LinkedIn data archive (Settings & Privacy → Data privacy → Get a copy of your data).

This is LinkedIn's authorised way for a member to take their profile elsewhere: the self-serve API gives
only name, email and photo, and profile and job APIs are partner-only (ADR 0016). We read Profile.csv,
Positions.csv, Education.csv, Skills.csv and Certifications.csv from the ZIP (or the CSVs on their own) and
ignore every other file (connections, messages, invitations): those are other people's data and are never
opened.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from typing import Any

MAX_BYTES = 20 * 1024 * 1024
WANTED = {
    "profile.csv": "profile",
    "positions.csv": "positions",
    "education.csv": "education",
    "skills.csv": "skills",
    "certifications.csv": "certifications",
}


class ArchiveError(ValueError):
    pass


def _clean(v: Any, n: int = 400) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()[:n]


def _rows(text: str) -> list[dict[str, str]]:
    """CSV rows keyed by header. LinkedIn sometimes puts a few note lines before the header."""
    lines = text.lstrip("\ufeff").splitlines()
    start = 0
    for i, line in enumerate(lines[:10]):
        if "," in line and not line.lower().startswith("notes"):
            start = i
            break
    reader = csv.DictReader(io.StringIO("\n".join(lines[start:])))
    out = []
    for row in reader:
        out.append({_clean(k, 60).lower(): str(v or "") for k, v in row.items() if k})
        if len(out) >= 500:
            break
    return out


def _get(row: dict[str, str], *names: str, n: int = 400) -> str:
    for name in names:
        if row.get(name.lower()):
            return _clean(row[name.lower()], n)
    return ""


def _year(text: str) -> int | None:
    m = re.search(r"(19|20)\d{2}", text or "")
    return int(m.group(0)) if m else None


def parse_files(files: dict[str, str]) -> dict[str, Any]:
    """`files` maps lower-case file names to their text. Returns the profile data, and what was found."""
    data: dict[str, Any] = {
        "name": "",
        "headline": "",
        "summary": "",
        "location": "",
        "positions": [],
        "education": [],
        "skills": [],
        "certifications": [],
    }
    found: list[str] = []
    if "profile.csv" in files:
        rows = _rows(files["profile.csv"])
        if rows:
            r = rows[0]
            data["name"] = " ".join(x for x in (_get(r, "First Name"), _get(r, "Last Name")) if x)[:120]
            data["headline"] = _get(r, "Headline", n=220)
            data["summary"] = _get(r, "Summary", n=2600)
            data["location"] = _get(r, "Geo Location", "Location", n=120)
            found.append("profile")
    if "positions.csv" in files:
        for r in _rows(files["positions.csv"])[:40]:
            company, title = _get(r, "Company Name", n=120), _get(r, "Title", n=160)
            if not (company or title):
                continue
            data["positions"].append(
                {
                    "company": company,
                    "title": title,
                    "description": _get(r, "Description", n=3000),
                    "location": _get(r, "Location", n=120),
                    "start": _get(r, "Started On", n=20),
                    "end": _get(r, "Finished On", n=20),
                }
            )
        found.append("positions")
    if "education.csv" in files:
        for r in _rows(files["education.csv"])[:20]:
            school = _get(r, "School Name", n=160)
            if not school:
                continue
            data["education"].append(
                {
                    "school": school,
                    "degree": _get(r, "Degree Name", n=160),
                    "start": _get(r, "Start Date", n=20),
                    "end": _get(r, "End Date", n=20),
                    "notes": _get(r, "Notes", "Activities", n=600),
                }
            )
        found.append("education")
    if "skills.csv" in files:
        seen: set[str] = set()
        for r in _rows(files["skills.csv"])[:200]:
            name = _get(r, "Name", n=60)
            if name and name.lower() not in seen:
                seen.add(name.lower())
                data["skills"].append(name)
        found.append("skills")
    if "certifications.csv" in files:
        for r in _rows(files["certifications.csv"])[:40]:
            name = _get(r, "Name", n=160)
            if name:
                data["certifications"].append(
                    {
                        "name": name,
                        "authority": _get(r, "Authority", n=120),
                        "start": _get(r, "Started On", n=20),
                    }
                )
        found.append("certifications")
    return {"data": data, "found": found}


def read_upload(filename: str, raw: bytes) -> dict[str, Any]:
    """A ZIP archive, or one of the wanted CSVs on its own."""
    if not raw:
        raise ArchiveError("The file is empty.")
    if len(raw) > MAX_BYTES:
        raise ArchiveError("The file is larger than 20 MB. Choose the smaller archive or the CSV files only.")
    name = filename.lower().rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    files: dict[str, str] = {}
    if raw[:2] == b"PK":
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                for info in zf.infolist():
                    base = info.filename.lower().rsplit("/", 1)[-1]
                    if base in WANTED and info.file_size <= 5 * 1024 * 1024:
                        files[base] = zf.read(info).decode("utf-8", errors="replace")
        except zipfile.BadZipFile as exc:
            raise ArchiveError("That ZIP file could not be opened.") from exc
    elif name in WANTED:
        files[name] = raw.decode("utf-8", errors="replace")
    else:
        raise ArchiveError(
            "Choose the ZIP LinkedIn emailed you, or one of Profile.csv, Positions.csv, Education.csv, "
            "Skills.csv, Certifications.csv."
        )
    if not files:
        raise ArchiveError(
            "No profile files were found in that archive. Request the larger archive (it includes positions "
            "and education) or choose the CSV files."
        )
    return parse_files(files)


def experience_years(positions: list[dict[str, Any]], this_year: int) -> float:
    """Total years across positions with a start year (overlaps not merged: an upper bound shown as such)."""
    total = 0.0
    for p in positions:
        start = _year(str(p.get("start") or ""))
        if start is None:
            continue
        end = _year(str(p.get("end") or "")) or this_year
        total += max(0, end - start) or 0.5
    return round(total, 1)


def graduation_year(education: list[dict[str, Any]]) -> int | None:
    years = [y for e in education if (y := _year(str(e.get("end") or "")))]
    return max(years) if years else None

"""Local, explainable email triage (ADR 0012): category, deadlines, priority and "needs a reply".

Pure functions over a message's headers, Gmail labels and text. Every decision carries plain-words reasons, so
the owner can see why something is "high". No model is involved; the model only writes summaries and drafts.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

# ------------------------------------------------------------------------------------------- categories

CATEGORY_LABELS = {
    "careers": "Careers",
    "academic": "Academic",
    "finance": "Finance",
    "events": "Events",
    "newsletter": "Newsletter",
    "promotions": "Promotions",
    "social": "Social",
    "updates": "Updates",
    "personal": "Personal",
    "other": "Other",
}

_KEYWORDS: dict[str, tuple[str, ...]] = {
    "careers": (
        "internship", "intern", "job", "hiring", "recruit", "interview", "placement", "offer letter",
        "stipend", "shortlisted", "resume", "career", "position", "vacancy", "hr team",
    ),
    "academic": (
        "assignment", "exam", "lecture", "course", "semester", "professor", "university", "college",
        "grade", "marks", "submission", "thesis", "syllabus", "timetable", "coordinator", "lab record",
    ),
    "finance": (
        "invoice", "payment", "receipt", "bank", "transaction", "statement", "refund", "upi", "₹",
        "rs.", "inr", "bill", "emi", "salary",
    ),
    "events": ("meeting", "webinar", "invitation", "rsvp", "workshop", "hackathon", "seminar", "event"),
}  # fmt: skip

_WORD = {k: [re.compile(rf"(?<![a-z]){re.escape(w)}(?![a-z])") for w in ws] for k, ws in _KEYWORDS.items()}

NOREPLY = re.compile(r"(no[-_.]?reply|do[-_.]?not[-_.]?reply|notifications?@|alerts?@|mailer-daemon)", re.I)


def is_automated(from_addr: str) -> bool:
    return bool(NOREPLY.search(from_addr or ""))


def category(subject: str, text: str, from_addr: str, labels: list[str], bulk: bool) -> tuple[str, list[str]]:
    """(category, reasons)."""
    subj, body = (subject or "").lower(), (text or "").lower()[:4000]
    scores: dict[str, int] = {}
    for name, patterns in _WORD.items():
        score = sum(2 for p in patterns if p.search(subj)) + sum(1 for p in patterns if p.search(body))
        if score:
            scores[name] = score
    if "CATEGORY_PROMOTIONS" in labels:
        return "promotions", ["Gmail marked it as a promotion"]
    if scores:
        best = max(scores, key=lambda k: scores[k])
        if scores[best] >= 2:
            return best, [f"Mentions {CATEGORY_LABELS[best].lower()} topics"]
    if bulk:
        return "newsletter", ["Mailing list (has an unsubscribe link)"]
    if "CATEGORY_SOCIAL" in labels:
        return "social", ["Gmail marked it as social"]
    if "CATEGORY_UPDATES" in labels or is_automated(from_addr):
        return "updates", ["Automated message"]
    if from_addr:
        return "personal", ["From a person"]
    return "other", []


# -------------------------------------------------------------------------------------------- deadlines

_MONTHS = {
    m: i + 1
    for i, names in enumerate(
        [
            ("jan", "january"),
            ("feb", "february"),
            ("mar", "march"),
            ("apr", "april"),
            ("may",),
            ("jun", "june"),
            ("jul", "july"),
            ("aug", "august"),
            ("sep", "sept", "september"),
            ("oct", "october"),
            ("nov", "november"),
            ("dec", "december"),
        ]
    )
    for m in names
}
_MONTH = (
    r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?"
    r"|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
_ORD = r"(?:st|nd|rd|th)?"
_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")

_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("iso", re.compile(r"\b(20\d\d)-(\d{1,2})-(\d{1,2})\b")),
    # Day first, as written in India: 31/12/2026, 31-12-26, 31.12.2026.
    ("dmy", re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](20\d\d|\d\d)\b")),
    ("d_month", re.compile(rf"\b(\d{{1,2}}){_ORD}\s+(?:of\s+)?{_MONTH}\.?,?(?:\s+(20\d\d))?\b")),
    ("month_d", re.compile(rf"\b{_MONTH}\.?\s+(\d{{1,2}}){_ORD}(?!\d),?(?:\s+(20\d\d))?\b")),
    ("relative", re.compile(r"\b(today|tonight|tomorrow|end of (?:the )?day|eod)\b")),
    (
        "weekday",
        re.compile(r"\b(?:by|on|before|until|till|this|next|due|is)\s+(" + "|".join(_WEEKDAYS) + r")\b"),
    ),
]
_CUE = re.compile(
    r"(deadline|due|\bby\b|before|last date|submit|submission|until|till|expire|close|closing|register|"
    r"apply|respond|reply|rsvp|latest|no later than|on or before|ends)"
)


@dataclass(frozen=True, slots=True)
class Deadline:
    on: date
    phrase: str

    def as_dict(self) -> dict[str, str]:
        return {"date": self.on.isoformat(), "phrase": self.phrase}


def _year_for(month: int, day: int, year: int | None, sent: date) -> date | None:
    try:
        if year is not None:
            return date(year, month, day)
        d = date(sent.year, month, day)
        if d < sent - timedelta(days=1):  # "5 January" written in December means next year
            d = date(sent.year + 1, month, day)
        return d
    except ValueError:
        return None


def _resolve(kind: str, m: re.Match[str], sent: date) -> date | None:
    g = m.groups()
    if kind == "iso":
        return _year_for(int(g[1]), int(g[2]), int(g[0]), sent)
    if kind == "dmy":
        year = int(g[2]) + (2000 if len(g[2]) == 2 else 0)
        return _year_for(int(g[1]), int(g[0]), year, sent)
    if kind == "d_month":
        return _year_for(_MONTHS[g[1]], int(g[0]), int(g[2]) if g[2] else None, sent)
    if kind == "month_d":
        return _year_for(_MONTHS[g[0]], int(g[1]), int(g[2]) if g[2] else None, sent)
    if kind == "relative":
        return sent + timedelta(days=1) if g[0] == "tomorrow" else sent
    if kind == "weekday":
        target = _WEEKDAYS.index(g[0])
        return sent + timedelta(days=(target - sent.weekday()) % 7 or 7)  # the coming one
    return None


def _phrase(text: str, start: int, end: int) -> str:
    left = max(text.rfind(".", 0, start), text.rfind("\n", 0, start), start - 70)
    right_candidates = [i for i in (text.find(".", end), text.find("\n", end)) if i != -1]
    right = min([*right_candidates, end + 50])
    return " ".join(text[left + 1 : right].split())[:140]


def deadlines(subject: str, text: str, sent: date, limit: int = 3) -> list[Deadline]:
    """Dates the message asks something to happen by, resolved against the day it was sent.

    A date only counts when a cue ("due", "by", "deadline", "last date", "submit"…) appears just before it, so
    "Sent on 3 March" or a newsletter date is not a deadline. Past dates, and dates over 400 days out, are
    dropped.
    """
    source = f"{subject or ''}\n{text or ''}"[:8000]
    low = source.lower()
    found: dict[date, Deadline] = {}
    spans: list[tuple[int, int]] = []
    for kind, pattern in _PATTERNS:
        for m in pattern.finditer(low):
            if any(s <= m.start() < e for s, e in spans):
                continue  # already read as part of a longer date
            window = low[max(0, m.start() - 60) : m.end()]
            if not _CUE.search(window):
                continue
            on = _resolve(kind, m, sent)
            if on is None or on < sent or on > sent + timedelta(days=400):
                continue
            spans.append((m.start(), m.end()))
            found.setdefault(on, Deadline(on, _phrase(source, m.start(), m.end())))
    return sorted(found.values(), key=lambda d: d.on)[:limit]


# ------------------------------------------------------------------------------------- priority, reply

_REQUEST = re.compile(
    r"(\?|please|kindly|could you|can you|would you|let me know|confirm|respond|reply|send me|share|"
    r"waiting for your|at the earliest|asap|urgent)",
    re.I,
)
_URGENT = re.compile(r"\b(urgent|asap|immediately|important|action required|final reminder)\b", re.I)


@dataclass(slots=True)
class Triage:
    category: str
    priority: str  # high | normal | low
    score: int
    reasons: list[str] = field(default_factory=list)
    deadlines: list[Deadline] = field(default_factory=list)
    needs_reply: bool = False


def triage(
    *,
    subject: str,
    text: str,
    from_addr: str,
    to: list[str],
    cc: list[str],
    labels: list[str],
    bulk: bool,
    sent_at: datetime,
    me: str,
    known_contacts: set[str],
    today: date,
) -> Triage:
    me = (me or "").lower()
    sender = (from_addr or "").lower()
    cat, reasons = category(subject, text, sender, labels, bulk)
    found = deadlines(subject, text, sent_at.date())
    automated = is_automated(sender) or bulk
    direct = me in {a.lower() for a in to}
    score = 0

    upcoming = [d for d in found if d.on >= today]
    if upcoming:
        days = (upcoming[0].on - today).days
        when = "today" if days == 0 else "tomorrow" if days == 1 else f"in {days} days"
        if days <= 3:
            score += 3
            reasons.append(f"Deadline {when}")
        elif days <= 7:
            score += 2
            reasons.append(f"Deadline {when}")
        else:
            score += 1
            reasons.append(f"Deadline on {upcoming[0].on.strftime('%d %b')}")
    if direct and not automated:
        score += 2
        reasons.append("Sent to you directly")
    elif me in {a.lower() for a in cc}:
        reasons.append("You are in copy")
    if sender in known_contacts:
        score += 2
        reasons.append("Someone you have written to")
    asks = bool(_REQUEST.search(f"{subject} {text[:3000]}"))
    if asks and not automated:
        score += 1
        reasons.append("Asks you something")
    if _URGENT.search(subject or ""):
        score += 1
        reasons.append("Marked urgent")
    if "IMPORTANT" in labels:
        score += 1
        reasons.append("Gmail marked it important")
    if cat in ("newsletter", "promotions"):
        score -= 3
    elif automated:
        score -= 2
    priority = "high" if score >= 5 else "low" if score <= 0 else "normal"
    needs_reply = direct and not automated and asks and sender != me
    if needs_reply:
        reasons.append("Probably needs your reply")
    return Triage(cat, priority, score, reasons, found, needs_reply)

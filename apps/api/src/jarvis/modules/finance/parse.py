"""Statement parsing (ADR 0014): CSV and text PDFs from Indian banks and payment apps, read in memory only.

Every parser returns `Parsed(format, rows, skipped)`. A row is date, signed direction, amount in paise and the
raw narration; masking and categorisation happen later. Nothing here guesses silently: a row whose direction
could not be worked out is marked for review, and an unknown layout raises `StatementError` with a reason.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

MAX_ROWS = 5000

_MONTHS = {
    m: i
    for i, m in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1
    )
}
_MONTHS["sept"] = 9


class StatementError(ValueError):
    """The file cannot be read as a statement; the message says why and what to do."""


@dataclass(slots=True)
class Row:
    date: date
    direction: str  # debit | credit
    amount: int  # paise
    description: str
    line: int
    needs_review: str = ""  # why the row needs the owner's check, or ""


@dataclass(slots=True)
class Parsed:
    format: str
    rows: list[Row] = field(default_factory=list)
    skipped: list[dict[str, Any]] = field(default_factory=list)

    def skip(self, line: int, reason: str, text: str = "") -> None:
        if len(self.skipped) < 50:
            self.skipped.append({"line": line, "reason": reason, "text": mask(text)[:120]})


# ------------------------------------------------------------------------------------------ values

_NUMBER = re.compile(r"^(?:\d{1,3}(?:,\d{2,3})+|\d+)(?:\.\d{1,2})?$")
_CURRENCY = re.compile(r"₹|\brs\.?|\binr\b", re.I)


def parse_amount(text: str) -> tuple[int, str | None] | None:
    """'1,23,456.50 Dr' → (12345650, 'debit'). A minus, brackets or Dr/Cr give the direction."""
    s = _CURRENCY.sub("", str(text or "")).replace("\u00a0", " ").strip()
    if not s:
        return None
    direction: str | None = None
    marker = re.search(r"\s*(cr|dr)\.?$", s, re.I)
    if marker:
        direction = "credit" if marker.group(1).lower() == "cr" else "debit"
        s = s[: marker.start()].strip()
    if s.startswith("(") and s.endswith(")"):
        s, direction = s[1:-1].strip(), "debit"
    if s.startswith("-"):
        s, direction = s[1:].strip(), "debit"
    elif s.startswith("+"):
        s = s[1:].strip()
    s = s.replace(" ", "")
    if not _NUMBER.match(s):
        return None
    whole, _, frac = s.replace(",", "").partition(".")
    paise = int(whole) * 100 + int((frac or "0").ljust(2, "0"))
    return (paise, direction) if paise > 0 else None


_DATE_PATTERNS = [
    (re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})"), "ymd"),
    (re.compile(r"^(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})"), "dmy"),
    (re.compile(r"^(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2})(?!\d)"), "dmy2"),
    (re.compile(r"^(\d{1,2})[\s\-/]([A-Za-z]{3,4})[a-z]*[\s\-/,]+(\d{4}|\d{2})(?!\d)"), "dmony"),
    (re.compile(r"^([A-Za-z]{3,4})[a-z]*\s+(\d{1,2}),?\s+(\d{4})"), "mondy"),
]


def parse_date(text: str) -> date | None:
    """Day-first, as Indian statements write them: 05/11/2026, 05-11-26, 05 Nov 2026, 2026-11-05."""
    s = str(text or "").strip()
    for pattern, kind in _DATE_PATTERNS:
        m = pattern.match(s)
        if not m:
            continue
        try:
            if kind == "ymd":
                return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            if kind == "dmy":
                return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
            if kind == "dmy2":
                return date(2000 + int(m.group(3)), int(m.group(2)), int(m.group(1)))
            if kind == "dmony":
                month = _MONTHS.get(m.group(2).lower()[:4]) or _MONTHS.get(m.group(2).lower()[:3])
                year = int(m.group(3))
                if month:
                    return date(year + 2000 if year < 100 else year, month, int(m.group(1)))
            if kind == "mondy":
                month = _MONTHS.get(m.group(1).lower()[:3])
                if month:
                    return date(int(m.group(3)), month, int(m.group(2)))
        except ValueError:
            return None
    return None


# ------------------------------------------------------------------------------------------ masking

_LONG_DIGITS = re.compile(r"(?<![\d])(?:\d[\s-]?){5,}\d(?![\d])")
_HANDLE = re.compile(r"\b([A-Za-z0-9._]{1,64})@([A-Za-z][A-Za-z0-9.]{1,63})\b")


def mask(text: str) -> str:
    """Hide account, reference and phone numbers (keep the last 4) and the start of UPI IDs and emails."""

    def digits(m: re.Match[str]) -> str:
        d = re.sub(r"\D", "", m.group(0))
        return "XX" + d[-4:]

    def handle(m: re.Match[str]) -> str:
        local = m.group(1)
        return f"{local[:2]}***@{m.group(2)}"

    return _HANDLE.sub(handle, _LONG_DIGITS.sub(digits, str(text or "")))


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


_NOISE = {
    "upi",
    "dr",
    "cr",
    "p2a",
    "p2m",
    "p2p",
    "payment",
    "pay",
    "imps",
    "neft",
    "rtgs",
    "ach",
    "nach",
    "ecs",
    "pos",
    "ecom",
    "vps",
    "vin",
    "mmt",
    "inb",
    "ib",
    "mb",
    "bil",
    "billpay",
    "bbps",
    "to",
    "from",
    "by",
    "transfer",
    "trf",
    "txn",
    "ref",
    "upiintent",
    "collect",
    "request",
    "sent",
    "received",
    "paid",
    "debit",
    "credit",
    "card",
    "wdl",
    "ind",
    "in",
    "india",
    "ltd",
    "pvt",
    "private",
    "limited",
    "na",
    "nan",
    "order",
    "orders",
    "purchase",
    "online",
    "via",
    "the",
    "and",
    "for",
    "of",
    "no",
}
# Bank codes that appear as their own token in UPI narrations (the first four letters of an IFSC).
_BANKS = {
    "YESB",
    "HDFC",
    "ICIC",
    "SBIN",
    "UTIB",
    "KKBK",
    "PUNB",
    "BARB",
    "CNRB",
    "IDIB",
    "IOBA",
    "UBIN",
    "INDB",
    "FDRL",
    "IDFB",
    "AIRP",
    "PYTM",
    "AUBL",
    "RATN",
    "BKID",
    "MAHB",
    "CBIN",
    "UCBA",
    "KARB",
    "SIBL",
    "DBSS",
    "CITI",
    "HSBC",
    "SCBL",
    "JAKA",
    "ESFB",
    "USFB",
    "FINO",
    "NSPB",
}
_SPLIT = re.compile(r"[/|\\:*]|(?<=\w)-(?=\w)|\s{2,}")


def merchant_of(description: str) -> str:
    """The payee or merchant from a narration: 'UPI/DR/XX8901/SWIGGY/YESB/sw***@ybl/Order' → 'Swiggy'."""
    text = clean(description)
    if not text:
        return "Unknown"
    if re.match(r"^(atm|nwd|eaw)\b", text, re.I) or re.search(r"\bcash withdrawal\b", text, re.I):
        return "ATM withdrawal"
    for token in _SPLIT.split(text):
        if "@" in token or token.strip().upper() in _BANKS:
            continue
        words = [
            w.strip(".,#()-")
            for w in token.split()
            if not re.search(r"[\d*]", w) and w.strip(".,#()-").lower() not in _NOISE and w.strip(".,#()-")
        ]
        name = " ".join(w for w in words if len(re.sub(r"[^A-Za-z]", "", w)) >= 2)
        if len(re.sub(r"[^A-Za-z]", "", name)) < 3:
            continue
        return name.title()[:60]
    return text[:40].title()


def merchant_key(merchant: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", merchant.lower()).strip()[:80] or "unknown"


# --------------------------------------------------------------------------------------------- CSV

_COLUMNS: dict[str, tuple[str, ...]] = {
    "date": (
        "txn date",
        "transaction date",
        "tran date",
        "date",
        "posting date",
        "value date",
        "value dt",
        "txn dt",
    ),
    "description": (
        "narration",
        "description",
        "particulars",
        "transaction remarks",
        "remarks",
        "details",
        "transaction details",
        "transaction description",
        "merchant",
        "payee",
        "name",
    ),
    "debit": (
        "withdrawal amt",
        "withdrawal amount",
        "withdrawal",
        "withdrawals",
        "debit",
        "debit amount",
        "dr amount",
        "amount debited",
        "debits",
        "paid out",
        "money out",
    ),
    "credit": (
        "deposit amt",
        "deposit amount",
        "deposit",
        "deposits",
        "credit",
        "credit amount",
        "cr amount",
        "amount credited",
        "credits",
        "paid in",
        "money in",
    ),
    "amount": ("amount", "transaction amount", "txn amount", "amount inr", "amt"),
    "type": ("dr cr", "cr dr", "type", "transaction type", "debit credit", "txn type", "dr/cr", "cr/dr"),
    "balance": ("balance", "closing balance", "running balance", "available balance"),
}


def _norm_header(h: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z/ ]", " ", str(h or "").lower())).strip()


def _map_columns(header: list[str]) -> dict[str, int]:
    found: dict[str, int] = {}
    names = [_norm_header(h) for h in header]
    for key, synonyms in _COLUMNS.items():
        for syn in synonyms:  # synonyms are in order of preference (Txn Date before Value Date)
            hits = [
                i for i, n in enumerate(names) if n == syn or n.replace("/", " ") == syn.replace("/", " ")
            ]
            if not hits:
                hits = [i for i, n in enumerate(names) if n.startswith(syn + " ") and i not in found.values()]
            if hits and hits[0] not in found.values():
                found[key] = hits[0]
                break
    return found


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    raise StatementError("The file is not text. Save the statement as CSV and import that.")


def parse_csv(data: bytes) -> Parsed:
    text = _decode(data)
    if "\x00" in text:
        raise StatementError(
            "This looks like a spreadsheet (XLS/XLSX), not CSV. Save it as CSV and import that."
        )
    sample = text[:8000]
    try:
        dialect: Any = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    table = list(csv.reader(io.StringIO(text), dialect))
    header_at, columns = -1, {}
    for i, row in enumerate(table[:30]):
        cols = _map_columns(row)
        if "date" in cols and ("debit" in cols or "credit" in cols or "amount" in cols):
            header_at, columns = i, cols
            break
    if header_at < 0:
        raise StatementError(
            "JARVIS could not find the column headings (a date column and amount, debit or credit columns) "
            "in the first 30 lines. Check it is a transaction statement saved as CSV."
        )
    if "description" not in columns:
        raise StatementError(
            "The statement has no narration or description column, so transactions cannot be named."
        )
    parsed = Parsed(format=_csv_format(table[header_at]))
    # One signed "Amount" column: when some amounts carry a minus (money out), the unsigned ones are money in.
    signed = (
        "amount" in columns
        and "type" not in columns
        and any(
            (parse_amount(r[columns["amount"]]) or (0, None))[1] == "debit"
            for r in table[header_at + 1 :]
            if columns["amount"] < len(r)
        )
    )

    def cell(row: list[str], key: str) -> str:
        i = columns.get(key)
        return row[i].strip() if i is not None and i < len(row) else ""

    for n, row in enumerate(table[header_at + 1 :], start=header_at + 2):
        if not any(c.strip() for c in row):
            continue
        if len(parsed.rows) >= MAX_ROWS:
            parsed.skip(n, f"More than {MAX_ROWS} transactions: split the statement into smaller periods.")
            break
        raw = ",".join(row)
        d = parse_date(cell(row, "date"))
        if d is None:
            parsed.skip(n, "No transaction date (heading, total or footer line).", raw)
            continue
        description = clean(cell(row, "description"))
        debit = parse_amount(cell(row, "debit")) if "debit" in columns else None
        credit = parse_amount(cell(row, "credit")) if "credit" in columns else None
        review = ""
        if debit and credit:
            parsed.skip(n, "Both a debit and a credit amount on one line.", raw)
            continue
        if debit:
            amount, direction = debit[0], "debit"
        elif credit:
            amount, direction = credit[0], "credit"
        elif "amount" in columns and (value := parse_amount(cell(row, "amount"))):
            amount, marked = value
            kind = cell(row, "type").lower()
            if kind.startswith(("dr", "debit", "d", "withdraw", "paid", "sent")) and kind:
                direction = "debit"
            elif kind.startswith(("cr", "credit", "c", "deposit", "received")) and kind:
                direction = "credit"
            elif marked:
                direction = marked
            elif signed:
                direction = "credit"
            else:
                direction, review = "debit", "The statement did not say whether this was money in or out."
        else:
            parsed.skip(n, "No amount.", raw)
            continue
        parsed.rows.append(Row(d, direction, amount, description or "(no narration)", n, review))
    if not parsed.rows:
        raise StatementError("No transactions were found under the column headings.")
    return parsed


def _csv_format(header: list[str]) -> str:
    names = {_norm_header(h) for h in header}
    if {"narration", "withdrawal amt", "deposit amt"} <= names:
        return "CSV (HDFC-style columns)"
    if {"transaction remarks"} & names and any(n.startswith("withdrawal amount") for n in names):
        return "CSV (ICICI-style columns)"
    if {"txn date", "description", "debit", "credit"} <= names:
        return "CSV (SBI-style columns)"
    return "CSV (columns matched by name)"


# --------------------------------------------------------------------------------------------- PDF

_PDF_LINE_DATE = re.compile(
    r"^\s*(\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4}|\d{4}-\d{2}-\d{2}|\d{1,2}[\s\-][A-Za-z]{3,4}[a-z]*[\s\-,]+\d{2,4})\b"
)
_PDF_AMOUNT = re.compile(r"(?<![\w.])(?:₹\s?)?\d{1,3}(?:,\d{2,3})*\.\d{2}(?:\s?(?:Cr|Dr|CR|DR))?(?![\w.])")
_OPENING = re.compile(r"opening\s+balance", re.I)
_PAGE_NOISE = re.compile(
    r"^(page \d+|statement of account|account statement|date\s+(narration|description|particulars)|"
    r"closing balance|total|generated on|this is a computer)",
    re.I,
)
_CREDIT_WORDS = re.compile(
    r"\b(salary|stipend|refund|reversal|cashback|interest|dividend|received|by transfer|credit)\b", re.I
)


def pdf_text(data: bytes) -> list[str]:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(data))
    except (PdfReadError, ValueError, OSError) as exc:
        raise StatementError(f"The PDF could not be opened ({type(exc).__name__}).") from exc
    if reader.is_encrypted:
        raise StatementError(
            "This PDF is password-protected. JARVIS does not ask for statement passwords (they are often "
            "your date of birth or customer ID). Open it in your PDF viewer, save or print a copy without "
            "a password, and import that copy."
        )
    if len(reader.pages) > 60:
        raise StatementError("The PDF has more than 60 pages: download a shorter period.")
    lines: list[str] = []
    for page in reader.pages:
        lines.extend((page.extract_text() or "").splitlines())
    if sum(len(x.strip()) for x in lines) < 40:
        raise StatementError(
            "The PDF has no text layer (it is probably scanned). JARVIS has no OCR: download the statement "
            "as "
            "CSV or as a text PDF from your bank."
        )
    return lines


def parse_pdf(data: bytes) -> Parsed:
    lines = pdf_text(data)
    parsed = Parsed(format="PDF (text lines with balance)")
    balance: int | None = None
    for line in lines:
        if _OPENING.search(line):
            amounts = _PDF_AMOUNT.findall(line)
            if amounts and (value := parse_amount(amounts[-1])):
                balance = value[0] if value[1] != "debit" else -value[0]
            break
    pending: Row | None = None
    for n, raw in enumerate(lines, start=1):
        line = clean(raw)
        if not line:
            continue
        m = _PDF_LINE_DATE.match(line)
        if not m:
            if pending is not None and not _PAGE_NOISE.match(line) and not _PDF_AMOUNT.search(line):
                pending.description = clean(f"{pending.description} {line}")[:300]
            continue
        d = parse_date(m.group(1))
        if d is None:
            continue
        rest = line[m.end() :]
        rest = re.sub(
            r"^\s*(\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4}|\d{1,2}[\s\-][A-Za-z]{3}[\s\-]\d{2,4})\s+", "", rest
        )
        amounts = _PDF_AMOUNT.findall(rest)
        if not amounts:
            if _OPENING.search(rest):
                continue
            parsed.skip(n, "A dated line without an amount.", line)
            continue
        description = clean(_PDF_AMOUNT.sub(" ", rest))
        if _OPENING.search(description):
            continue
        if len(parsed.rows) >= MAX_ROWS:
            parsed.skip(n, f"More than {MAX_ROWS} transactions: split the statement into smaller periods.")
            break
        review = ""
        if len(amounts) >= 2:
            value, new_balance = parse_amount(amounts[-2]), parse_amount(amounts[-1])
            if value is None or new_balance is None:
                parsed.skip(n, "Amounts could not be read.", line)
                continue
            new_bal = -new_balance[0] if new_balance[1] == "debit" else new_balance[0]
            if value[1]:
                direction = value[1]
            elif balance is not None:
                delta = new_bal - balance
                if abs(abs(delta) - value[0]) <= 1:
                    direction = "credit" if delta > 0 else "debit"
                else:
                    direction = "credit" if _CREDIT_WORDS.search(description) else "debit"
                    review = "The balance change does not match the amount; check the direction."
            else:
                direction = "credit" if _CREDIT_WORDS.search(description) else "debit"
                review = "No opening balance to check money in or out against."
            balance = new_bal
            amount = value[0]
        else:
            value = parse_amount(amounts[0])
            if value is None:
                parsed.skip(n, "Amount could not be read.", line)
                continue
            amount = value[0]
            if value[1]:
                direction = value[1]
            elif _CREDIT_WORDS.search(description):
                direction, review = "credit", "Direction inferred from the narration."
            else:
                direction, review = "debit", "Direction inferred: no balance or Dr/Cr on the line."
        pending = Row(d, direction, amount, description or "(no narration)", n, review)
        parsed.rows.append(pending)
    if not parsed.rows:
        raise StatementError(
            "No transaction lines were found (a line starting with a date and ending with amounts). This PDF "
            "layout is not supported yet: download the statement as CSV instead."
        )
    return parsed


def parse_statement(filename: str, data: bytes) -> tuple[str, Parsed]:
    name = filename.lower()
    if data[:5] == b"%PDF-" or name.endswith(".pdf"):
        return "pdf", parse_pdf(data)
    if name.endswith((".xls", ".xlsx")) or data[:4] in (b"PK\x03\x04", b"\xd0\xcf\x11\xe0"):
        raise StatementError(
            "Spreadsheets (XLS/XLSX) are not read directly: save the statement as CSV and import that."
        )
    return "csv", parse_csv(data)


def month_of(d: date | datetime) -> str:
    return f"{d.year:04d}-{d.month:02d}"

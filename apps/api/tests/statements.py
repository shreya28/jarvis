"""Synthetic bank statements for the finance tests (Phase 13). Every name, number and UPI ID is invented.

The layouts follow the column headings Indian banks commonly use (HDFC-, SBI-style) and a signed-amount
export; they are not copies of any real statement. PDFs are written by hand (one text line per row) so the
tests need no PDF library beyond pypdf, which JARVIS already uses to read them.
"""

from __future__ import annotations

import io
from datetime import date

# (day, narration, debit rupees, credit rupees) per month; months are counted back from the current one.
_MONTHLY: list[tuple[int, str, float, float]] = [
    (1, "NEFT CR-HDFC0000001-ACME TECHNOLOGIES PVT LTD-SALARY", 0, 85000),
    (3, "UPI-SWIGGY-swiggy.order@ybl-YESB0000001-412345678901-Order", 0, 0),  # amount varies, below
    (5, "ACH D- NETFLIX ENTERTAINMENT-1234567", 649, 0),
    (7, "UPI-RAVI KUMAR-ravik99@okaxis-SBIN0001234-612345678912-house rent", 18000, 0),
    (10, "POS 4321XXXXXXXX9876 BIGBASKET", 0, 0),
    (12, "POS 4321XXXXXXXX9876 AMAZON PAY IN", 1200, 0),
    (15, "UPI-UBER INDIA-uber.rides@axisbank-UTIB0000001-512345678901-ride", 0, 0),
    (20, "UPI-ZOMATO-zomato.pay@hdfcbank-HDFC0000001-712345678901-Order", 0, 0),
    (25, "POS 4321XXXXXXXX9876 AMAZON PAY IN", 1100, 0),
]
# Amounts that differ month to month (oldest month first), so they are not mistaken for recurring payments.
_VARYING = {
    "SWIGGY": [450, 380, 620],
    "BIGBASKET": [2300, 3100, 1800],
    "UBER": [320, 190, 410],
    "ZOMATO": [600, 240, 910],
}


def month_back(today: date, n: int) -> tuple[int, int]:
    m = today.month - 1 - n
    return today.year + m // 12, m % 12 + 1


def rows(today: date) -> list[tuple[date, str, float, float]]:
    """Three full months before `today`'s month; the last one also has a large one-off purchase."""
    out: list[tuple[date, str, float, float]] = []
    for i, back in enumerate((3, 2, 1)):
        y, m = month_back(today, back)
        for day, text, debit, credit in _MONTHLY:
            key = next((k for k in _VARYING if k in text), None)
            if key:
                debit = _VARYING[key][i]
            out.append((date(y, m, day), text, debit, credit))
        if back == 1:
            out.append((date(y, m, 18), "POS 4321XXXXXXXX9876 CROMA RETAIL", 45000, 0))
            out.append((date(y, m, 28), "IMPS-612345678901-Self-own account transfer", 10000, 0))
    return sorted(out, key=lambda r: r[0])


def _money(v: float) -> str:
    return f"{v:,.2f}" if v else ""


def hdfc_csv(today: date, opening: float = 50000) -> bytes:
    lines = [
        "Example Bank Ltd,,,,,,",
        "Statement of account,,,,,,",
        "Account holder : SAMPLE OWNER,,,,,,",
        ",,,,,,",
        "Date,Narration,Chq./Ref.No.,Value Dt,Withdrawal Amt.,Deposit Amt.,Closing Balance",
    ]
    bal = opening
    for d, text, debit, credit in rows(today):
        bal += credit - debit
        ds = d.strftime("%d/%m/%y")
        lines.append(
            f'{ds},"{text}",0000{d.day:02d}1234,{ds},"{_money(debit)}","{_money(credit)}","{bal:,.2f}"'
        )
    lines += [",,,,,,", "STATEMENT SUMMARY,,,,,,", f"Closing balance,,,,,,{bal:,.2f}"]
    return ("\r\n".join(lines) + "\r\n").encode()


def sbi_csv(today: date) -> bytes:
    y, m = month_back(today, 1)
    mon = date(y, m, 1).strftime("%b")
    body = [
        "Txn Date,Value Date,Description,Ref No./Cheque No.,Debit,Credit,Balance",
        f"2 {mon} {y},2 {mon} {y},BY TRANSFER-INB-Self-own account transfer,TRF001,,10000.00,30000.00",
        f"4 {mon} {y},4 {mon} {y},"
        "TO TRANSFER-UPI/DR/412345678999/AIRTEL/YESB/airtel@ybl/recharge,UPI01,299.00,,29701.00",
        f"9 {mon} {y},9 {mon} {y},ATM WDL 12345678 MG ROAD,ATM01,2000.00,,27701.00",
        f"14 {mon} {y},14 {mon} {y},"
        "TO TRANSFER-UPI/DR/412345678998/APOLLO PHARMACY/HDFC/apollo@hdfc/med,UPI02,"
        "540.00,,27161.00",
        f"21 {mon} {y},21 {mon} {y},BY TRANSFER-NEFT-REFUND FROM AMAZON,NEFT9,,1100.00,28261.00",
    ]
    return ("\n".join(body) + "\n").encode()


def signed_csv(today: date) -> bytes:
    y, m = month_back(today, 1)
    return (
        "Date,Description,Amount\n"
        f"{y}-{m:02d}-06,Paid to Asha Stores,-250.00\n"
        f"{y}-{m:02d}-11,Received from Sample Friend,1500.00\n"
        f"{y}-{m:02d}-16,Paid to Metro card recharge,-500.00\n"
    ).encode()


def _pdf_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def pdf(lines: list[str]) -> bytes:
    """A one-page PDF with each string on its own text line (Helvetica, ASCII only)."""
    ops = ["BT", "/F1 9 Tf", "11 TL", "36 806 Td"]
    for line in lines:
        ops.append(f"({_pdf_escape(line)}) Tj T*")
    ops.append("ET")
    stream = "\n".join(ops).encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> "
        b"/Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    buf = io.BytesIO()
    buf.write(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(buf.tell())
        buf.write(f"{i} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = buf.tell()
    buf.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for off in offsets:
        buf.write(f"{off:010d} 00000 n \n".encode())
    buf.write(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return buf.getvalue()


def statement_pdf(today: date) -> bytes:
    """A text PDF in the common 'date, narration, amount, balance' layout, with no Dr/Cr column."""
    y, m = month_back(today, 1)
    d = lambda day: f"{day:02d}/{m:02d}/{y}"  # noqa: E731
    return pdf(
        [
            "Example Co-operative Bank",
            "Statement of Account",
            f"Period: 01/{m:02d}/{y} to 28/{m:02d}/{y}",
            "Date Narration Withdrawals Deposits Balance",
            "Opening Balance 20,000.00",
            f"{d(1)} NEFT CR ACME TECHNOLOGIES SALARY 42,000.00 62,000.00",
            f"{d(4)} UPI/DR/412345678901/DOMINOS PIZZA/YESB 512.00 61,488.00",
            "Order for team lunch",
            f"{d(9)} UPI/DR/412345678902/JIO PREPAID/ICIC 349.00 61,139.00",
            f"{d(13)} INTEREST CREDIT 81.00 61,220.00",
            f"{d(22)} UPI/DR/412345678903/IRCTC/SBIN 1,245.50 59,974.50",
            "Page 1 of 1",
            "Closing Balance 59,974.50",
        ]
    )


def encrypted_pdf() -> bytes:
    from pypdf import PdfWriter

    w = PdfWriter()
    w.add_blank_page(width=200, height=200)
    w.encrypt("sample-password", algorithm="RC4-128")
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def scanned_pdf() -> bytes:
    return pdf([])

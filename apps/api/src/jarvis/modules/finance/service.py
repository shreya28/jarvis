"""Finance service (ADR 0014): imports, the ledger, categories, budgets and alerts, analytics, recurring
payments, savings goals and prepared payments. JARVIS never moves money and never stores credentials.
"""

from __future__ import annotations

import csv
import hashlib
import io
import itertools
import re
import statistics
import uuid
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import Select, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from jarvis.core.errors import JarvisError, NotFound
from jarvis.modules.audit import service as audit
from jarvis.modules.finance import categorise as cat
from jarvis.modules.finance import parse
from jarvis.modules.finance.models import (
    FinAccount,
    FinAlert,
    FinBudget,
    FinGoal,
    FinImport,
    FinPayment,
    FinRecurring,
    FinRule,
    FinTransaction,
)
from jarvis.modules.notifications.service import notify
from jarvis.modules.settings.models import UserSettings

MAX_FILE_BYTES = 5 * 1024 * 1024
ACCOUNT_KINDS = ("bank", "card", "upi", "wallet", "cash")
CADENCES = {"weekly": 7, "monthly": 30, "quarterly": 91, "yearly": 365}
NO_ADVICE = (
    "JARVIS is not a licensed financial adviser: these are figures from your own statements, not investment "
    "advice."
)


# Secrets that must never be typed into JARVIS (spec: never collect a UPI PIN, banking password, OTP or
# payment authentication secret). Narrower than memory's list: "credit card payment" is ordinary.
_SECRETS = re.compile(
    r"\b(pass\s?words?|passcodes?|passwd|otps?|one[- ]time (?:pass)?code|(?:upi |atm |card )?pin(?! ?code)"
    r"(?: number)?|mpin|cvv|cvc|net ?banking (?:login|password|id))\b",
    re.I,
)


class FinanceRefused(JarvisError):
    status, code, title = 422, "finance-refused", "Not possible"


# ------------------------------------------------------------------------------------------ helpers


def inr(paise: int) -> str:
    """₹1,23,456 or ₹1,234.50 (Indian digit grouping)."""
    negative = paise < 0
    rupees, rem = divmod(abs(int(paise)), 100)
    s = str(rupees)
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        head = ",".join(re.findall(r"\d{1,2}", head[::-1]))[::-1] if head else ""
        s = f"{head},{tail}"
    out = f"₹{s}" + (f".{rem:02d}" if rem else "")
    return f"-{out}" if negative else out


def to_paise(rupees: float | int | str) -> int:
    try:
        value = round(float(rupees) * 100)
    except (TypeError, ValueError) as exc:
        raise FinanceRefused("The amount must be a number of rupees.") from exc
    if value <= 0 or value > 10**12:
        raise FinanceRefused("The amount must be more than ₹0 and less than ₹1,000 crore.")
    return value


def check_month(month: str) -> str:
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month or ""):
        raise FinanceRefused("Months are written YYYY-MM, for example 2026-11.")
    return month


def month_range(month: str) -> tuple[date, date]:
    y, m = int(month[:4]), int(month[5:])
    start = date(y, m, 1)
    end = date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)
    return start, end


def shift_month(month: str, n: int) -> str:
    y, m = int(month[:4]), int(month[5:]) - 1 + n
    return f"{y + m // 12:04d}-{m % 12 + 1:02d}"


def _safe_text(text: str, what: str, limit: int) -> str:
    text = parse.clean(text)[:limit]
    if _SECRETS.search(text):
        raise FinanceRefused(
            f"The {what} mentions a PIN, OTP, password or card details. JARVIS never stores those."
        )
    return parse.mask(text)


async def today(session: AsyncSession, user_id: uuid.UUID) -> date:
    row = await session.get(UserSettings, user_id)
    name = str((row.data if row else {}).get("timezone") or "Asia/Kolkata")
    try:
        tz = ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        tz = ZoneInfo("Asia/Kolkata")
    return datetime.now(tz).date()


def tx_out(t: FinTransaction, accounts: dict[uuid.UUID, str] | None = None) -> dict[str, Any]:
    return {
        "id": str(t.id),
        "date": t.date.isoformat(),
        "amount": t.amount,
        "direction": t.direction,
        "description": t.description,
        "merchant": t.merchant,
        "category": t.category,
        "category_source": t.category_source,
        "category_reason": t.category_reason,
        "note": t.note,
        "source": t.source,
        "account": (accounts or {}).get(t.account_id) if t.account_id else None,
        "account_id": str(t.account_id) if t.account_id else None,
        "import_id": str(t.import_id) if t.import_id else None,
        "needs_review": t.needs_review,
        "review_reason": t.review_reason,
        "possible_duplicate": t.duplicate_of is not None,
    }


async def _account_names(session: AsyncSession, user_id: uuid.UUID) -> dict[uuid.UUID, str]:
    rows = (
        await session.execute(select(FinAccount.id, FinAccount.name).where(FinAccount.user_id == user_id))
    ).all()
    return {r[0]: r[1] for r in rows}


async def _rules(session: AsyncSession, user_id: uuid.UUID) -> dict[str, str]:
    rows = (
        await session.execute(select(FinRule.merchant, FinRule.category).where(FinRule.user_id == user_id))
    ).all()
    return {r[0]: r[1] for r in rows}


def _fingerprint(account: uuid.UUID | None, d: date, direction: str, amount: int, desc: str, n: int) -> str:
    norm = re.sub(r"[^a-z0-9]", "", desc.lower())
    raw = f"{account}|{d.isoformat()}|{direction}|{amount}|{norm}|{n}"
    return hashlib.sha256(raw.encode()).hexdigest()


def _check_category(name: str) -> str:
    for c in cat.CATEGORIES:
        if c.lower() == name.strip().lower():
            return c
    raise FinanceRefused(f"Unknown category “{name}”. Categories: {', '.join(cat.CATEGORIES)}.")


# ----------------------------------------------------------------------------------------- accounts


async def accounts(session: AsyncSession, user_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            select(FinAccount, func.count(FinTransaction.id))
            .outerjoin(FinTransaction, FinTransaction.account_id == FinAccount.id)
            .where(FinAccount.user_id == user_id)
            .group_by(FinAccount.id)
            .order_by(FinAccount.name)
        )
    ).all()
    return [{"id": str(a.id), "name": a.name, "kind": a.kind, "transactions": n} for a, n in rows]


async def ensure_account(
    session: AsyncSession, user_id: uuid.UUID, name: str, kind: str = "bank"
) -> FinAccount:
    name = parse.clean(name)[:60]
    if not name:
        raise FinanceRefused("Give the account a name, for example “HDFC savings” or “Google Pay”.")
    if re.search(r"\d{5,}", name) or _SECRETS.search(name):
        raise FinanceRefused("Use a nickname for the account, without account numbers, PINs or passwords.")
    if kind not in ACCOUNT_KINDS:
        raise FinanceRefused(f"The account kind must be one of: {', '.join(ACCOUNT_KINDS)}.")
    row = (
        await session.execute(
            select(FinAccount).where(
                FinAccount.user_id == user_id, func.lower(FinAccount.name) == name.lower()
            )
        )
    ).scalar_one_or_none()
    if row is None:
        row = FinAccount(id=uuid.uuid4(), user_id=user_id, name=name, kind=kind)
        session.add(row)
        await session.flush()
    return row


async def delete_account(session: AsyncSession, user_id: uuid.UUID, account_id: uuid.UUID) -> dict[str, Any]:
    row = await session.get(FinAccount, account_id)
    if row is None or row.user_id != user_id:
        raise NotFound("Account not found.")
    n = await session.scalar(
        select(func.count(FinTransaction.id)).where(FinTransaction.account_id == account_id)
    )
    await session.delete(row)
    audit.record(session, "finance.account.deleted", user_id, transactions=int(n or 0))
    await session.commit()
    return {"deleted": True, "transactions": int(n or 0)}


# ------------------------------------------------------------------------------------------ imports


async def import_statement(
    session: AsyncSession,
    user_id: uuid.UUID,
    filename: str,
    data: bytes,
    *,
    account_name: str,
    account_kind: str = "bank",
    dry_run: bool = True,
    actor: str = "owner",
) -> dict[str, Any]:
    if not data:
        raise FinanceRefused("The file is empty.")
    if len(data) > MAX_FILE_BYTES:
        raise FinanceRefused("The file is larger than 5 MB: download a shorter period.")
    filename = re.sub(r"[^\w .()\-]", "_", filename or "statement")[:200]
    try:
        kind, parsed = parse.parse_statement(filename, data)
    except parse.StatementError as exc:
        raise FinanceRefused(str(exc)) from exc
    account = await ensure_account(session, user_id, account_name, account_kind)
    rules = await _rules(session, user_id)

    occurrences: Counter[tuple[Any, ...]] = Counter()
    candidates: list[tuple[parse.Row, str, str, cat.Category, str]] = []
    for row in parsed.rows:
        description = parse.mask(row.description)[:300]
        key = (row.date, row.direction, row.amount, re.sub(r"[^a-z0-9]", "", description.lower()))
        occurrences[key] += 1
        fp = _fingerprint(account.id, row.date, row.direction, row.amount, description, occurrences[key])
        merchant = parse.merchant_of(description)
        candidates.append(
            (row, description, merchant, cat.categorise(merchant, description, row.direction, rules), fp)
        )

    fps = [c[4] for c in candidates]
    existing: set[str] = set()
    for i in range(0, len(fps), 500):
        chunk = fps[i : i + 500]
        existing |= set(
            (
                await session.execute(
                    select(FinTransaction.fingerprint).where(
                        FinTransaction.user_id == user_id, FinTransaction.fingerprint.in_(chunk)
                    )
                )
            ).scalars()
        )
    fresh = [c for c in candidates if c[4] not in existing]
    first = min((c[0].date for c in candidates), default=None)
    last = max((c[0].date for c in candidates), default=None)
    manual: list[FinTransaction] = []
    if fresh and first and last:
        manual = list(
            (
                await session.execute(
                    select(FinTransaction).where(
                        FinTransaction.user_id == user_id,
                        FinTransaction.source.in_(("manual", "payment")),
                        FinTransaction.date >= first - timedelta(days=2),
                        FinTransaction.date <= last + timedelta(days=2),
                    )
                )
            ).scalars()
        )

    def manual_match(row: parse.Row) -> FinTransaction | None:
        for m in manual:
            if m.amount == row.amount and m.direction == row.direction and abs((m.date - row.date).days) <= 2:
                return m
        return None

    preview = [
        {
            "date": r.date.isoformat(),
            "amount": r.amount,
            "direction": r.direction,
            "description": desc,
            "merchant": merchant,
            "category": c.name,
            "category_reason": c.reason,
            "duplicate": fp in existing,
            "possible_duplicate": fp not in existing and manual_match(r) is not None,
            "needs_review": r.needs_review,
        }
        for r, desc, merchant, c, fp in candidates[:200]
    ]
    result: dict[str, Any] = {
        "dry_run": dry_run,
        "file": filename,
        "kind": kind,
        "format": parsed.format,
        "account": account.name,
        "rows": len(candidates),
        "new": len(fresh),
        "duplicates": len(candidates) - len(fresh),
        "needs_review": sum(1 for c in fresh if c[0].needs_review),
        "possible_duplicates": sum(1 for c in fresh if manual_match(c[0]) is not None),
        "skipped": parsed.skipped,
        "first_date": first.isoformat() if first else None,
        "last_date": last.isoformat() if last else None,
        "preview": preview,
    }
    if dry_run:
        await session.rollback()  # the account is created only when something is imported
        return result
    imp = FinImport(
        id=uuid.uuid4(),
        user_id=user_id,
        account_id=account.id,
        filename=filename,
        kind=kind,
        format=parsed.format,
        rows=len(candidates),
        added=len(fresh),
        duplicates=len(candidates) - len(fresh),
        skipped=parsed.skipped,
        first_date=first,
        last_date=last,
    )
    session.add(imp)
    await session.flush()
    for row, description, merchant, c, fp in fresh:
        match = manual_match(row)
        session.add(
            FinTransaction(
                id=uuid.uuid4(),
                user_id=user_id,
                account_id=account.id,
                import_id=imp.id,
                date=row.date,
                amount=row.amount,
                direction=row.direction,
                description=description,
                merchant=merchant,
                category=c.name,
                category_source=c.source,
                category_reason=c.reason[:200],
                source=kind,
                needs_review=bool(row.needs_review),
                review_reason=row.needs_review[:200],
                duplicate_of=match.id if match else None,
                fingerprint=fp,
                created_by=actor,
            )
        )
    audit.record(
        session, "finance.imported", user_id, kind=kind, rows=len(candidates), added=len(fresh), actor=actor
    )
    await session.commit()
    await check_alerts(session, user_id)
    result["import_id"] = str(imp.id)
    result["added"] = len(fresh)
    return result


async def imports(session: AsyncSession, user_id: uuid.UUID) -> list[dict[str, Any]]:
    names = await _account_names(session, user_id)
    rows = (
        await session.execute(
            select(FinImport)
            .where(FinImport.user_id == user_id)
            .order_by(FinImport.created_at.desc())
            .limit(50)
        )
    ).scalars()
    return [
        {
            "id": str(i.id),
            "file": i.filename,
            "kind": i.kind,
            "format": i.format,
            "account": names.get(i.account_id),
            "rows": i.rows,
            "added": i.added,
            "duplicates": i.duplicates,
            "skipped": len(i.skipped),
            "first_date": i.first_date.isoformat() if i.first_date else None,
            "last_date": i.last_date.isoformat() if i.last_date else None,
            "created_at": i.created_at.isoformat(),
        }
        for i in rows
    ]


async def undo_import(session: AsyncSession, user_id: uuid.UUID, import_id: uuid.UUID) -> dict[str, Any]:
    imp = await session.get(FinImport, import_id)
    if imp is None or imp.user_id != user_id:
        raise NotFound("Import not found.")
    n = await session.scalar(
        select(func.count(FinTransaction.id)).where(FinTransaction.import_id == import_id)
    )
    await session.delete(imp)  # its transactions go with it (ON DELETE CASCADE)
    audit.record(session, "finance.import.undone", user_id, transactions=int(n or 0))
    await session.commit()
    return {"undone": True, "deleted": int(n or 0)}


# ----------------------------------------------------------------------------------------- the ledger


async def add_transaction(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    when: date,
    amount: int,
    direction: str,
    description: str,
    account_name: str = "",
    category: str = "",
    note: str = "",
    actor: str = "owner",
    source: str = "manual",
    merchant: str = "",
) -> dict[str, Any]:
    if direction not in ("debit", "credit"):
        raise FinanceRefused("Say whether this was money out (debit) or money in (credit).")
    if when > (await today(session, user_id)) + timedelta(days=1):
        raise FinanceRefused("The date is in the future.")
    description = _safe_text(description, "description", 300)
    if not description:
        raise FinanceRefused("Describe the transaction, for example “Lunch at canteen”.")
    note = _safe_text(note, "note", 300)
    account = await ensure_account(session, user_id, account_name, "cash") if account_name.strip() else None
    merchant = merchant[:80] or parse.merchant_of(description)
    if category:
        chosen = cat.Category(
            _check_category(category), "owner" if actor == "owner" else "keyword", "Chosen when added."
        )
    else:
        chosen = cat.categorise(merchant, description, direction, await _rules(session, user_id))
    match = (
        await session.execute(
            select(FinTransaction.id).where(
                FinTransaction.user_id == user_id,
                FinTransaction.amount == amount,
                FinTransaction.direction == direction,
                FinTransaction.date.between(when - timedelta(days=2), when + timedelta(days=2)),
                FinTransaction.source.in_(("csv", "pdf")),
            )
        )
    ).first()
    t = FinTransaction(
        id=uuid.uuid4(),
        user_id=user_id,
        account_id=account.id if account else None,
        date=when,
        amount=amount,
        direction=direction,
        description=description,
        merchant=merchant,
        category=chosen.name,
        category_source=chosen.source,
        category_reason=chosen.reason[:200],
        note=note,
        source=source,
        duplicate_of=match[0] if match else None,
        fingerprint=uuid.uuid4().hex,  # manual entries are never merged automatically
        created_by=actor,
    )
    session.add(t)
    audit.record(session, "finance.transaction.added", user_id, source=source, actor=actor)
    await session.commit()
    await check_alerts(session, user_id)
    return tx_out(t, await _account_names(session, user_id))


def _filtered(
    user_id: uuid.UUID,
    *,
    month: str | None = None,
    start: date | None = None,
    end: date | None = None,
    category: str | None = None,
    q: str | None = None,
    account_id: uuid.UUID | None = None,
    direction: str | None = None,
    review: bool | None = None,
) -> Select[Any]:
    stmt = select(FinTransaction).where(FinTransaction.user_id == user_id)
    if month:
        s, e = month_range(check_month(month))
        stmt = stmt.where(FinTransaction.date.between(s, e))
    if start:
        stmt = stmt.where(FinTransaction.date >= start)
    if end:
        stmt = stmt.where(FinTransaction.date <= end)
    if category:
        stmt = stmt.where(FinTransaction.category == category)
    if q:
        like = f"%{q.strip()[:100]}%"
        stmt = stmt.where(
            or_(
                FinTransaction.description.ilike(like),
                FinTransaction.merchant.ilike(like),
                FinTransaction.note.ilike(like),
            )
        )
    if account_id:
        stmt = stmt.where(FinTransaction.account_id == account_id)
    if direction in ("debit", "credit"):
        stmt = stmt.where(FinTransaction.direction == direction)
    if review is True:
        stmt = stmt.where(
            or_(FinTransaction.needs_review.is_(True), FinTransaction.duplicate_of.is_not(None))
        )
    return stmt


async def transactions(
    session: AsyncSession, user_id: uuid.UUID, *, limit: int = 100, offset: int = 0, **filters: Any
) -> dict[str, Any]:
    stmt = _filtered(user_id, **filters)
    total = await session.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = (
        await session.execute(
            stmt.order_by(FinTransaction.date.desc(), FinTransaction.created_at.desc())
            .limit(min(max(limit, 1), 500))
            .offset(max(offset, 0))
        )
    ).scalars()
    names = await _account_names(session, user_id)
    return {"total": int(total or 0), "items": [tx_out(t, names) for t in rows]}


async def _own_tx(session: AsyncSession, user_id: uuid.UUID, tx_id: uuid.UUID) -> FinTransaction:
    t = await session.get(FinTransaction, tx_id)
    if t is None or t.user_id != user_id:
        raise NotFound("Transaction not found.")
    return t


async def update_transaction(
    session: AsyncSession,
    user_id: uuid.UUID,
    tx_id: uuid.UUID,
    *,
    category: str | None = None,
    note: str | None = None,
    similar: bool = False,
    reviewed: bool = False,
    actor: str = "owner",
) -> dict[str, Any]:
    t = await _own_tx(session, user_id, tx_id)
    changed = 0
    if category is not None:
        name = _check_category(category)
        who = "You" if actor == "owner" else "The Finance Agent"
        t.category, t.category_source, t.category_reason = name, "owner", f"{who} chose {name}."
        if similar:
            key = parse.merchant_key(t.merchant)
            rule = (
                await session.execute(
                    select(FinRule).where(FinRule.user_id == user_id, FinRule.merchant == key)
                )
            ).scalar_one_or_none()
            if rule is None:
                session.add(FinRule(id=uuid.uuid4(), user_id=user_id, merchant=key, category=name))
            else:
                rule.category = name
            others = (
                await session.execute(
                    select(FinTransaction).where(
                        FinTransaction.user_id == user_id,
                        FinTransaction.id != t.id,
                        FinTransaction.category_source != "owner",
                    )
                )
            ).scalars()
            for o in others:
                if parse.merchant_key(o.merchant) == key:
                    o.category, o.category_source = name, "rule"
                    o.category_reason = f"Your rule: {t.merchant} → {name}."
                    changed += 1
    if note is not None:
        t.note = _safe_text(note, "note", 300)
    if reviewed:
        t.needs_review, t.review_reason, t.duplicate_of = False, "", None
    audit.record(session, "finance.transaction.updated", user_id, similar=changed, actor=actor)
    await session.commit()
    await check_alerts(session, user_id)
    return {**tx_out(t, await _account_names(session, user_id)), "also_changed": changed}


async def delete_transaction(session: AsyncSession, user_id: uuid.UUID, tx_id: uuid.UUID) -> None:
    t = await _own_tx(session, user_id, tx_id)
    await session.delete(t)
    audit.record(session, "finance.transaction.deleted", user_id)
    await session.commit()


async def erase_all(session: AsyncSession, user_id: uuid.UUID) -> dict[str, int]:
    counts: dict[str, int] = {}
    for model in (
        FinPayment,
        FinGoal,
        FinRecurring,
        FinAlert,
        FinBudget,
        FinRule,
        FinTransaction,
        FinImport,
        FinAccount,
    ):
        result = await session.execute(delete(model).where(model.user_id == user_id))
        counts[model.__tablename__] = int(getattr(result, "rowcount", 0) or 0)
    audit.record(session, "finance.erased", user_id, **counts)
    await session.commit()
    return counts


# ---------------------------------------------------------------------------------- budgets & alerts


async def set_budget(
    session: AsyncSession,
    user_id: uuid.UUID,
    category: str,
    amount: int,
    month: str | None = None,
    actor: str = "owner",
) -> dict[str, Any]:
    name = _check_category(category)
    if name in (cat.INCOME, cat.TRANSFERS, cat.REFUNDS):
        raise FinanceRefused(f"Budgets are for spending; {name} is not spending.")
    if month:
        check_month(month)
    row = (
        await session.execute(
            select(FinBudget).where(
                FinBudget.user_id == user_id,
                FinBudget.category == name,
                FinBudget.month.is_(None) if month is None else FinBudget.month == month,
            )
        )
    ).scalar_one_or_none()
    if amount <= 0:
        if row is not None:
            await session.delete(row)
    elif row is None:
        session.add(FinBudget(id=uuid.uuid4(), user_id=user_id, category=name, month=month, amount=amount))
    else:
        row.amount = amount
    audit.record(session, "finance.budget.set", user_id, category=name, month=month, actor=actor)
    await session.commit()
    await check_alerts(session, user_id)
    return {"category": name, "month": month, "amount": max(amount, 0)}


async def _spending_by_category(
    session: AsyncSession, user_id: uuid.UUID, start: date, end: date
) -> dict[str, int]:
    rows = (
        await session.execute(
            select(FinTransaction.category, FinTransaction.direction, func.sum(FinTransaction.amount))
            .where(FinTransaction.user_id == user_id, FinTransaction.date.between(start, end))
            .group_by(FinTransaction.category, FinTransaction.direction)
        )
    ).all()
    out: dict[str, int] = defaultdict(int)
    for category, direction, total in rows:
        if cat.counts_as_spending(category, direction):
            out[category] += int(total or 0)
    return dict(out)


async def _budget_map(session: AsyncSession, user_id: uuid.UUID, month: str) -> dict[str, int]:
    rows = (
        await session.execute(
            select(FinBudget).where(
                FinBudget.user_id == user_id, or_(FinBudget.month.is_(None), FinBudget.month == month)
            )
        )
    ).scalars()
    out: dict[str, int] = {}
    for b in sorted(rows, key=lambda b: b.month is not None):  # a month's own budget overrides the default
        out[b.category] = b.amount
    return out


async def budgets(session: AsyncSession, user_id: uuid.UUID, month: str | None = None) -> dict[str, Any]:
    month = check_month(month) if month else parse.month_of(await today(session, user_id))
    start, end = month_range(month)
    spent = await _spending_by_category(session, user_id, start, end)
    plan = await _budget_map(session, user_id, month)
    defaults = {
        b.category: b.amount
        for b in (
            await session.execute(
                select(FinBudget).where(FinBudget.user_id == user_id, FinBudget.month.is_(None))
            )
        ).scalars()
    }
    items = []
    for category, amount in sorted(plan.items()):
        used = spent.get(category, 0)
        pct = round(used * 100 / amount) if amount else 0
        items.append(
            {
                "category": category,
                "budget": amount,
                "every_month": defaults.get(category) == amount,
                "spent": used,
                "remaining": amount - used,
                "percent": pct,
                "state": "over" if pct >= 100 else "warning" if pct >= 80 else "ok",
            }
        )
    return {
        "month": month,
        "items": items,
        "total_budget": sum(plan.values()),
        "total_spent_in_budgeted": sum(spent.get(c, 0) for c in plan),
        "unbudgeted_spending": sum(v for c, v in spent.items() if c not in plan),
    }


async def check_alerts(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    notify_owner: bool = True,
    deliver_after: datetime | None = None,
) -> list[str]:
    """Budget alerts for the current month: one notification per category, threshold (80%, 100%) and month.

    The budget monitor (ADR 0019) may keep them to its feed (notify_owner=False) or hold them for
    quiet hours."""
    month = parse.month_of(await today(session, user_id))
    status = await budgets(session, user_id, month)
    sent = {
        (a.category, a.threshold)
        for a in (
            await session.execute(
                select(FinAlert).where(FinAlert.user_id == user_id, FinAlert.month == month)
            )
        ).scalars()
    }
    created: list[str] = []
    for item in status["items"]:
        for threshold in (80, 100):
            if item["percent"] >= threshold and (item["category"], threshold) not in sent:
                if threshold == 80 and item["percent"] >= 100 and (item["category"], 100) not in sent:
                    sent.add((item["category"], 80))
                    session.add(
                        FinAlert(
                            id=uuid.uuid4(),
                            user_id=user_id,
                            month=month,
                            category=item["category"],
                            threshold=80,
                        )
                    )
                    continue  # straight past 100%: one alert, the 100% one
                over = threshold == 100
                title = (
                    f"{item['category']} budget exceeded"
                    if over
                    else f"{item['category']}: {item['percent']}% of the budget used"
                )
                if notify_owner:
                    notify(
                        session,
                        user_id,
                        title,
                        source="finance",
                        level="warning" if over else "info",
                        body=f"{inr(item['spent'])} of {inr(item['budget'])} spent in {month}.",
                        link="/finance",
                        deliver_after=deliver_after,
                    )
                session.add(
                    FinAlert(
                        id=uuid.uuid4(),
                        user_id=user_id,
                        month=month,
                        category=item["category"],
                        threshold=threshold,
                    )
                )
                sent.add((item["category"], threshold))
                created.append(title)
    if created or session.new:
        await session.commit()
    return created


# ---------------------------------------------------------------------------------------- analytics


async def _month_rows(
    session: AsyncSession, user_id: uuid.UUID, start: date, end: date
) -> list[FinTransaction]:
    return list(
        (
            await session.execute(
                select(FinTransaction).where(
                    FinTransaction.user_id == user_id, FinTransaction.date.between(start, end)
                )
            )
        ).scalars()
    )


def _totals(rows: list[FinTransaction]) -> dict[str, int]:
    income = sum(t.amount for t in rows if cat.counts_as_income(t.category, t.direction))
    spent = sum(t.amount for t in rows if cat.counts_as_spending(t.category, t.direction))
    refunds = sum(t.amount for t in rows if t.direction == "credit" and t.category == cat.REFUNDS)
    return {"income": income, "spent": spent, "refunds": refunds, "net_spent": max(spent - refunds, 0)}


async def summary(session: AsyncSession, user_id: uuid.UUID, month: str | None = None) -> dict[str, Any]:
    month = check_month(month) if month else parse.month_of(await today(session, user_id))
    start, end = month_range(month)
    rows = await _month_rows(session, user_id, start, end)
    prev_start, prev_end = month_range(shift_month(month, -1))
    prev_rows = await _month_rows(session, user_id, prev_start, prev_end)
    totals, prev = _totals(rows), _totals(prev_rows)
    net = totals["income"] - totals["net_spent"]
    by_cat: dict[str, int] = defaultdict(int)
    prev_cat: dict[str, int] = defaultdict(int)
    merchants: dict[str, int] = defaultdict(int)
    daily: dict[str, int] = defaultdict(int)
    for t in rows:
        if cat.counts_as_spending(t.category, t.direction):
            by_cat[t.category] += t.amount
            merchants[t.merchant] += t.amount
            daily[t.date.isoformat()] += t.amount
    for t in prev_rows:
        if cat.counts_as_spending(t.category, t.direction):
            prev_cat[t.category] += t.amount
    plan = await _budget_map(session, user_id, month)
    categories: list[dict[str, Any]] = [
        {
            "category": c,
            "spent": v,
            "share": round(v * 100 / totals["spent"]) if totals["spent"] else 0,
            "previous": prev_cat.get(c, 0),
            "budget": plan.get(c),
        }
        for c, v in sorted(by_cat.items(), key=lambda kv: -kv[1])
    ]
    unusual = await _unusual(session, user_id, rows, start)
    insights: list[str] = []
    if totals["income"]:
        rate = round(net * 100 / totals["income"])
        insights.append(
            f"You kept {rate}% of your income ({inr(net)}) this month."
            if net >= 0
            else f"You spent {inr(-net)} more than you earned this month."
        )
    for c in categories[:5]:
        if c["previous"] and c["spent"] >= 50000:
            change = round((c["spent"] - c["previous"]) * 100 / c["previous"])
            if abs(change) >= 25:
                word = "more" if change > 0 else "less"
                insights.append(
                    f"{c['category']}: {abs(change)}% {word} than last month ({inr(c['spent'])} vs "
                    f"{inr(c['previous'])})."
                )
    for c in categories:
        if c["budget"] and c["spent"] > c["budget"]:
            insights.append(f"{c['category']} is over budget by {inr(c['spent'] - c['budget'])}.")
    review = sum(1 for t in rows if t.needs_review or t.duplicate_of is not None)
    if review:
        insights.append(
            f"{review} transaction(s) need your check (direction unclear or a possible duplicate)."
        )
    return {
        "month": month,
        "transactions": len(rows),
        **totals,
        "net": net,
        "savings_rate": round(net * 100 / totals["income"]) if totals["income"] else None,
        "previous": {"month": shift_month(month, -1), **prev},
        "categories": categories,
        "top_merchants": [
            {"merchant": m, "spent": v} for m, v in sorted(merchants.items(), key=lambda kv: -kv[1])[:8]
        ],
        "daily": [{"date": d, "spent": v} for d, v in sorted(daily.items())],
        "unusual": unusual,
        "largest": [
            tx_out(t)
            for t in sorted(
                (t for t in rows if cat.counts_as_spending(t.category, t.direction)), key=lambda t: -t.amount
            )[:5]
        ],
        "needs_review": review,
        "insights": insights,
        "note": NO_ADVICE,
    }


async def _unusual(
    session: AsyncSession, user_id: uuid.UUID, rows: list[FinTransaction], start: date
) -> list[dict[str, Any]]:
    """A debit over 3 times the usual (median) amount for its category in the 90 days before, ≥ ₹2,000."""
    history = (
        await session.execute(
            select(FinTransaction.category, FinTransaction.amount).where(
                FinTransaction.user_id == user_id,
                FinTransaction.direction == "debit",
                FinTransaction.date.between(start - timedelta(days=90), start - timedelta(days=1)),
            )
        )
    ).all()
    by_cat: dict[str, list[int]] = defaultdict(list)
    for c, a in history:
        by_cat[c].append(int(a))
    out = []
    for t in rows:
        past = by_cat.get(t.category, [])
        if not cat.counts_as_spending(t.category, t.direction) or len(past) < 3 or t.amount < 200000:
            continue
        usual = statistics.median(past)
        if t.amount > 3 * usual:
            out.append(
                {
                    **tx_out(t),
                    "usual": int(usual),
                    "why": f"About {round(t.amount / usual)} times the usual {t.category} payment.",
                }
            )
    return sorted(out, key=lambda x: -int(x["amount"]))[:5]


async def trend(session: AsyncSession, user_id: uuid.UUID, months: int = 6) -> list[dict[str, Any]]:
    current = parse.month_of(await today(session, user_id))
    out = []
    for i in range(months - 1, -1, -1):
        m = shift_month(current, -i)
        s, e = month_range(m)
        t = _totals(await _month_rows(session, user_id, s, e))
        out.append({"month": m, **t, "net": t["income"] - t["net_spent"]})
    return out


# ------------------------------------------------------------------------------------------ recurring


def _cadence(gaps: list[int]) -> str | None:
    g = statistics.median(gaps)
    if 6 <= g <= 8:
        return "weekly"
    if 26 <= g <= 35:
        return "monthly"
    if 85 <= g <= 97:
        return "quarterly"
    if 355 <= g <= 375:
        return "yearly"
    return None


def monthly_cost(amount: int, cadence: str) -> int:
    return round(
        {"weekly": amount * 52 / 12, "monthly": amount, "quarterly": amount / 3, "yearly": amount / 12}[
            cadence
        ]
    )


async def recurring(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    now = await today(session, user_id)
    rows = (
        await session.execute(
            select(FinTransaction)
            .where(
                FinTransaction.user_id == user_id,
                FinTransaction.direction == "debit",
                FinTransaction.date >= now - timedelta(days=400),
            )
            .order_by(FinTransaction.date)
        )
    ).scalars()
    groups: dict[str, list[FinTransaction]] = defaultdict(list)
    for t in rows:
        if t.category in cat.NEUTRAL or t.category == "Cash withdrawal":
            continue
        groups[parse.merchant_key(t.merchant)].append(t)
    stored = {
        r.merchant: r
        for r in (
            await session.execute(select(FinRecurring).where(FinRecurring.user_id == user_id))
        ).scalars()
    }
    items: list[dict[str, Any]] = []
    for key, txs in groups.items():
        if key in stored:
            continue
        dates = sorted({t.date for t in txs})
        if len(dates) < 2:
            continue
        gaps = [(b - a).days for a, b in itertools.pairwise(dates)]
        cadence = _cadence(gaps)
        if cadence is None or (len(dates) < 3 and cadence != "yearly"):
            continue
        amounts = [t.amount for t in txs]
        typical = int(statistics.median(amounts))
        if max(amounts) > typical * 1.15 or min(amounts) < typical * 0.85:
            continue
        if any(abs(g - CADENCES[cadence]) > max(4, CADENCES[cadence] * 0.15) for g in gaps):
            continue
        last = dates[-1]
        next_due = last + timedelta(days=round(statistics.median(gaps)))
        category = Counter(t.category for t in txs).most_common(1)[0][0]
        items.append(
            {
                "id": None,
                "key": key,
                "name": txs[-1].merchant,
                "amount": typical,
                "cadence": cadence,
                "monthly_cost": monthly_cost(typical, cadence),
                "category": category,
                "kind": "subscription" if category == "Subscriptions" else "recurring",
                "payments": len(dates),
                "last_date": last.isoformat(),
                "next_due": next_due.isoformat(),
                "overdue": next_due < now - timedelta(days=5),
                "source": "detected",
                "why": f"{len(dates)} payments about every {round(statistics.median(gaps))} days, "
                "amounts within 15%.",
            }
        )
    for r in stored.values():
        if r.status != "active":
            continue
        items.append(
            {
                "id": str(r.id),
                "key": r.merchant,
                "name": r.name,
                "amount": r.amount,
                "cadence": r.cadence,
                "monthly_cost": monthly_cost(r.amount, r.cadence),
                "category": r.category,
                "kind": "subscription" if r.category == "Subscriptions" else "recurring",
                "payments": None,
                "last_date": None,
                "next_due": r.next_due.isoformat() if r.next_due else None,
                "overdue": bool(r.next_due and r.next_due < now),
                "source": "manual",
                "why": "Added by you.",
            }
        )
    items.sort(key=lambda x: -int(x["monthly_cost"]))
    subs = [i for i in items if i["kind"] == "subscription"]
    return {
        "items": items,
        "monthly_total": sum(int(i["monthly_cost"]) for i in items),
        "subscriptions_monthly": sum(int(i["monthly_cost"]) for i in subs),
        "ignored": [r.name for r in stored.values() if r.status == "ignored"],
    }


async def ignore_recurring(session: AsyncSession, user_id: uuid.UUID, key: str, name: str) -> None:
    key = parse.merchant_key(key)
    row = (
        await session.execute(
            select(FinRecurring).where(FinRecurring.user_id == user_id, FinRecurring.merchant == key)
        )
    ).scalar_one_or_none()
    if row is None:
        session.add(
            FinRecurring(
                id=uuid.uuid4(), user_id=user_id, merchant=key, name=name[:80] or key, status="ignored"
            )
        )
    else:
        row.status = "ignored"
    await session.commit()


async def add_recurring(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    name: str,
    amount: int,
    cadence: str,
    next_due: date | None,
    category: str = "Subscriptions",
) -> dict[str, Any]:
    if cadence not in CADENCES:
        raise FinanceRefused(f"How often: one of {', '.join(CADENCES)}.")
    name = _safe_text(name, "name", 80)
    if not name:
        raise FinanceRefused("Give it a name, for example “Netflix” or “Rent”.")
    key = parse.merchant_key(name)
    row = (
        await session.execute(
            select(FinRecurring).where(FinRecurring.user_id == user_id, FinRecurring.merchant == key)
        )
    ).scalar_one_or_none()
    if row is None:
        row = FinRecurring(id=uuid.uuid4(), user_id=user_id, merchant=key, name=name, status="active")
        session.add(row)
    row.name, row.amount, row.cadence, row.next_due = name, amount, cadence, next_due
    row.category, row.status = _check_category(category), "active"
    await session.commit()
    return {"id": str(row.id), "name": row.name}


async def delete_recurring(session: AsyncSession, user_id: uuid.UUID, rec_id: uuid.UUID) -> None:
    row = await session.get(FinRecurring, rec_id)
    if row is None or row.user_id != user_id:
        raise NotFound("Recurring payment not found.")
    await session.delete(row)
    await session.commit()


# ---------------------------------------------------------------------------------------------- goals


async def _monthly_savings(session: AsyncSession, user_id: uuid.UUID) -> int | None:
    """Average net savings of the last 3 complete months that have any income."""
    current = parse.month_of(await today(session, user_id))
    nets = []
    for i in range(1, 4):
        s, e = month_range(shift_month(current, -i))
        t = _totals(await _month_rows(session, user_id, s, e))
        if t["income"]:
            nets.append(t["income"] - t["net_spent"])
    return round(sum(nets) / len(nets)) if nets else None


async def goals(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    now = await today(session, user_id)
    pace = await _monthly_savings(session, user_id)
    out = []
    for g in (
        await session.execute(select(FinGoal).where(FinGoal.user_id == user_id).order_by(FinGoal.created_at))
    ).scalars():
        remaining = max(g.target - g.saved, 0)
        months_left = None
        per_month = None
        if g.target_date:
            months_left = max((g.target_date.year - now.year) * 12 + g.target_date.month - now.month, 1)
            per_month = -(-remaining // months_left)
        state = "done" if remaining == 0 else "no date"
        if remaining and per_month is not None:
            state = "unknown" if pace is None else "on track" if pace >= per_month else "behind"
        out.append(
            {
                "id": str(g.id),
                "name": g.name,
                "target": g.target,
                "saved": g.saved,
                "remaining": remaining,
                "percent": min(round(g.saved * 100 / g.target), 100) if g.target else 0,
                "target_date": g.target_date.isoformat() if g.target_date else None,
                "months_left": months_left,
                "per_month": per_month,
                "state": state,
            }
        )
    return {"items": out, "average_monthly_savings": pace, "note": NO_ADVICE}


async def add_goal(
    session: AsyncSession,
    user_id: uuid.UUID,
    name: str,
    target: int,
    target_date: date | None,
    saved: int = 0,
) -> dict[str, Any]:
    name = _safe_text(name, "goal name", 80)
    if not name:
        raise FinanceRefused("Name the goal, for example “Laptop” or “Emergency fund”.")
    if target_date and target_date <= await today(session, user_id):
        raise FinanceRefused("The target date must be in the future.")
    g = FinGoal(
        id=uuid.uuid4(),
        user_id=user_id,
        name=name,
        target=target,
        saved=max(saved, 0),
        target_date=target_date,
    )
    session.add(g)
    await session.commit()
    return {"id": str(g.id), "name": g.name}


async def contribute(
    session: AsyncSession, user_id: uuid.UUID, goal_id: uuid.UUID, amount: int
) -> dict[str, Any]:
    g = await session.get(FinGoal, goal_id)
    if g is None or g.user_id != user_id:
        raise NotFound("Goal not found.")
    g.saved = max(g.saved + amount, 0)
    await session.commit()
    return {"id": str(g.id), "saved": g.saved}


async def delete_goal(session: AsyncSession, user_id: uuid.UUID, goal_id: uuid.UUID) -> None:
    g = await session.get(FinGoal, goal_id)
    if g is None or g.user_id != user_id:
        raise NotFound("Goal not found.")
    await session.delete(g)
    await session.commit()


# ------------------------------------------------------------------------------------------- payments

_VPA = re.compile(r"^[A-Za-z0-9.\-_]{2,256}@[A-Za-z][A-Za-z0-9]{1,63}$")


def upi_link(p: FinPayment) -> str | None:
    """NPCI's standard UPI intent: opens the owner's UPI app, where they check the payee and approve."""
    if not p.upi_id:
        return None
    params = [
        ("pa", p.upi_id),
        ("pn", p.payee),
        ("am", f"{p.amount // 100}.{p.amount % 100:02d}"),
        ("cu", "INR"),
    ]
    if p.note:
        params.append(("tn", p.note))
    return "upi://pay?" + "&".join(f"{k}={quote(v, safe='@.-_')}" for k, v in params)


def payment_out(p: FinPayment) -> dict[str, Any]:
    return {
        "id": str(p.id),
        "payee": p.payee,
        "upi_id": p.upi_id,
        "amount": p.amount,
        "note": p.note,
        "due_date": p.due_date.isoformat() if p.due_date else None,
        "status": p.status,
        "created_by": p.created_by,
        "upi_link": upi_link(p) if p.status == "prepared" else None,
        "transaction_id": str(p.transaction_id) if p.transaction_id else None,
        "how": "Open the link on your phone, or pay in your UPI app. Check the payee name there before "
        "entering your PIN. JARVIS never sees your PIN and cannot complete the payment.",
    }


async def prepare_payment(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    payee: str,
    amount: int,
    upi_id: str = "",
    note: str = "",
    due_date: date | None = None,
    actor: str = "owner",
) -> dict[str, Any]:
    payee = _safe_text(payee, "payee", 80)
    if not payee:
        raise FinanceRefused("Who is the payment for?")
    upi_id = upi_id.strip()
    if upi_id and not _VPA.match(upi_id):
        raise FinanceRefused("That does not look like a UPI ID (name@bank).")
    note = re.sub(r"[^\w .,\-/]", "", _safe_text(note, "note", 80))
    p = FinPayment(
        id=uuid.uuid4(),
        user_id=user_id,
        payee=payee,
        upi_id=upi_id,
        amount=amount,
        note=note,
        due_date=due_date,
        status="prepared",
        created_by=actor,
    )
    session.add(p)
    audit.record(session, "finance.payment.prepared", user_id, actor=actor)
    await session.commit()
    return payment_out(p)


async def payments(session: AsyncSession, user_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            select(FinPayment)
            .where(FinPayment.user_id == user_id)
            .order_by(FinPayment.created_at.desc())
            .limit(50)
        )
    ).scalars()
    return [payment_out(p) for p in rows]


async def settle_payment(
    session: AsyncSession,
    user_id: uuid.UUID,
    pay_id: uuid.UUID,
    *,
    paid: bool,
    record: bool,
    account_name: str = "",
) -> dict[str, Any]:
    p = await session.get(FinPayment, pay_id)
    if p is None or p.user_id != user_id:
        raise NotFound("Payment not found.")
    if p.status != "prepared":
        raise FinanceRefused(f"This payment is already {p.status}.")
    if not paid:
        p.status = "cancelled"
        await session.commit()
        return payment_out(p)
    p.status, p.paid_at = "paid", datetime.now(UTC)
    await session.commit()
    if record:
        t = await add_transaction(
            session,
            user_id,
            when=await today(session, user_id),
            amount=p.amount,
            direction="debit",
            description=f"Paid to {p.payee}" + (f" ({p.note})" if p.note else ""),
            account_name=account_name,
            source="payment",
            merchant=p.payee,
        )
        p.transaction_id = uuid.UUID(t["id"])
        await session.commit()
    return payment_out(p)


# -------------------------------------------------------------------------------------------- reports


def _cell(value: Any) -> str:
    s = str(value)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s  # no formula injection in spreadsheets


async def export_csv(session: AsyncSession, user_id: uuid.UUID, start: date | None, end: date | None) -> str:
    stmt = _filtered(user_id, start=start, end=end).order_by(FinTransaction.date, FinTransaction.created_at)
    names = await _account_names(session, user_id)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(
        ["Date", "Account", "Description", "Merchant", "Category", "Money out (₹)", "Money in (₹)", "Note"]
    )
    for t in (await session.execute(stmt)).scalars():
        rupees = f"{t.amount // 100}.{t.amount % 100:02d}"
        w.writerow(
            [
                t.date.isoformat(),
                _cell(names.get(t.account_id, "") if t.account_id else ""),
                _cell(t.description),
                _cell(t.merchant),
                t.category,
                rupees if t.direction == "debit" else "",
                rupees if t.direction == "credit" else "",
                _cell(t.note),
            ]
        )
    return buf.getvalue()


async def overview(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    """Counts for the page and the Finance Agent: what data exists at all."""
    n = await session.scalar(select(func.count(FinTransaction.id)).where(FinTransaction.user_id == user_id))
    first = await session.scalar(
        select(func.min(FinTransaction.date)).where(FinTransaction.user_id == user_id)
    )
    last = await session.scalar(
        select(func.max(FinTransaction.date)).where(FinTransaction.user_id == user_id)
    )
    return {
        "transactions": int(n or 0),
        "first_date": first.isoformat() if first else None,
        "last_date": last.isoformat() if last else None,
        "accounts": await accounts(session, user_id),
        "categories": list(cat.CATEGORIES),
        "today": (await today(session, user_id)).isoformat(),
    }

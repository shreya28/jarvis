"""Finance tools for the Finance Agent and (read-only ones) chat (ADR 0014).

L1 read; L2 add a transaction, set a budget, recategorise; L3 prepare a UPI payment for the owner to make in
their own app. There is no tool that moves money, imports files or deletes anything.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from jarvis.core.errors import JarvisError
from jarvis.modules.finance import service as svc
from jarvis.modules.llm import tools as llm

_TEXT = {"type": "string"}
_MONTH = {"type": "string", "description": "YYYY-MM; omit for the current month"}
_RUPEES = {"type": "number", "description": "rupees, e.g. 5000"}


def _s(a: dict[str, Any], key: str, n: int = 80) -> str:
    return str(a.get(key) or "")[:n].strip()


async def _guard(fn: Any) -> dict[str, Any]:
    try:
        out = await fn()
        return out if isinstance(out, dict) else {"items": out}
    except JarvisError as exc:
        return {"error": exc.detail}


def _date(a: dict[str, Any], key: str) -> date | None:
    raw = _s(a, key, 10)
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError as exc:
        raise svc.FinanceRefused(f"{key} must be a date written YYYY-MM-DD.") from exc


def _money(a: dict[str, Any], key: str = "amount") -> int:
    return svc.to_paise(a.get(key) or 0)


def _rupees(a: dict[str, Any], key: str = "amount") -> str:
    try:
        return svc.inr(round(float(a.get(key) or 0) * 100))
    except (TypeError, ValueError):
        return "an amount"


# --------------------------------------------------------------------------------------------------- L1


async def _summary(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    async def run() -> dict[str, Any]:
        data = await svc.summary(ctx.session, ctx.user_id, _s(a, "month", 7) or None)
        info = await svc.overview(ctx.session, ctx.user_id)
        keep = (
            "month",
            "transactions",
            "income",
            "spent",
            "refunds",
            "net_spent",
            "net",
            "savings_rate",
            "previous",
            "categories",
            "top_merchants",
            "unusual",
            "insights",
            "needs_review",
            "note",
        )
        out = {k: data[k] for k in keep}
        out["unusual"] = [{k: u[k] for k in ("date", "merchant", "amount", "why")} for u in data["unusual"]]
        out["amounts_are"] = "paise (divide by 100 for rupees)"
        out["data_available"] = {
            "from": info["first_date"],
            "to": info["last_date"],
            "total": info["transactions"],
        }
        return out

    return await _guard(run)


async def _transactions(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    async def run() -> dict[str, Any]:
        category = _s(a, "category", 40) or None
        data = await svc.transactions(
            ctx.session,
            ctx.user_id,
            limit=min(int(a.get("limit") or 25), 50),
            month=_s(a, "month", 7) or None,
            start=_date(a, "start"),
            end=_date(a, "end"),
            category=svc._check_category(category) if category else None,
            q=_s(a, "search", 100) or None,
            direction=_s(a, "direction", 6) or None,
        )
        fields = ("id", "date", "amount", "direction", "merchant", "category", "description", "account")
        return {
            "total": data["total"],
            "amounts_are": "paise (divide by 100 for rupees)",
            "items": [{k: t[k] for k in fields} for t in data["items"]],
        }

    return await _guard(run)


async def _budgets(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    return await _guard(lambda: _with_unit(svc.budgets(ctx.session, ctx.user_id, _s(a, "month", 7) or None)))


async def _recurring(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    return await _guard(lambda: _with_unit(svc.recurring(ctx.session, ctx.user_id)))


async def _goals(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    return await _guard(lambda: _with_unit(svc.goals(ctx.session, ctx.user_id)))


async def _with_unit(coro: Any) -> dict[str, Any]:
    out = await coro
    return {"amounts_are": "paise (divide by 100 for rupees)", **out}


# --------------------------------------------------------------------------------------------------- L2


async def _add(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    async def run() -> dict[str, Any]:
        when = _date(a, "date") or await svc.today(ctx.session, ctx.user_id)
        direction = "credit" if _s(a, "direction", 6) == "credit" else "debit"
        t = await svc.add_transaction(
            ctx.session,
            ctx.user_id,
            when=when,
            amount=_money(a),
            direction=direction,
            description=_s(a, "description", 300),
            category=_s(a, "category", 40),
            account_name=_s(a, "account", 60),
            actor=ctx.actor,
        )
        return {
            "added": True,
            **{k: t[k] for k in ("id", "date", "amount", "direction", "merchant", "category")},
        }

    return await _guard(run)


async def _set_budget(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    async def run() -> dict[str, Any]:
        amount = round(float(a.get("amount") or 0) * 100)
        month = _s(a, "month", 7) or None
        return await svc.set_budget(
            ctx.session, ctx.user_id, _s(a, "category", 40), amount, month, actor=ctx.actor
        )

    return await _guard(run)


async def _recategorise(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    async def run() -> dict[str, Any]:
        import uuid

        try:
            tx_id = uuid.UUID(_s(a, "transaction_id", 36))
        except ValueError as exc:
            raise svc.FinanceRefused("transaction_id must be an id from finance_transactions.") from exc
        out = await svc.update_transaction(
            ctx.session,
            ctx.user_id,
            tx_id,
            category=_s(a, "category", 40),
            similar=bool(a.get("similar")),
            actor=ctx.actor,
        )
        return {
            "updated": True,
            "merchant": out["merchant"],
            "category": out["category"],
            "also_changed": out["also_changed"],
        }

    return await _guard(run)


# --------------------------------------------------------------------------------------------------- L3


async def _prepare_payment(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    async def run() -> dict[str, Any]:
        out = await svc.prepare_payment(
            ctx.session,
            ctx.user_id,
            payee=_s(a, "payee", 80),
            amount=_money(a),
            upi_id=_s(a, "upi_id", 120),
            note=_s(a, "note", 80),
            due_date=_date(a, "due_date"),
            actor=ctx.actor,
        )
        return {
            "prepared": True,
            "paid": False,
            "id": out["id"],
            "upi_link": out["upi_link"],
            "next_step": "The owner opens the link or their UPI app, checks the payee and approves it there "
            "with their PIN. JARVIS cannot complete the payment. It is listed under Finance → Payments.",
        }

    return await _guard(run)


def _payment_summary(a: dict[str, Any]) -> str:
    who = _s(a, "payee") or "someone"
    upi = _s(a, "upi_id", 120)
    upi_text = f" ({upi})" if upi and re.fullmatch(r"[\w.\-]+@[\w]+", upi) else ""
    return f"Prepare a UPI payment of {_rupees(a)} to {who}{upi_text} for you to pay in your own UPI app"


def finance_tools() -> list[llm.Tool]:
    month_only = {"type": "object", "properties": {"month": _MONTH}}
    return [
        llm.Tool(
            "finance_summary",
            "Spending summary for a month from the owner's imported statements and entries: income, "
            "spending, "
            "savings, categories with last month's figures and budgets, top merchants, unusual payments and "
            "plain insights. Read-only. Amounts are in paise.",
            month_only,
            1,
            _summary,
        ),
        llm.Tool(
            "finance_transactions",
            "Find transactions: by month (YYYY-MM) or start/end dates, category, search words (merchant or "
            "narration) and direction (debit = money out, credit = money in). Read-only. Amounts are in "
            "paise.",
            {
                "type": "object",
                "properties": {
                    "month": _MONTH,
                    "start": _TEXT,
                    "end": _TEXT,
                    "category": _TEXT,
                    "search": _TEXT,
                    "direction": {"type": "string", "enum": ["debit", "credit"]},
                    "limit": {"type": "integer"},
                },
            },
            1,
            _transactions,
        ),
        llm.Tool(
            "finance_budgets",
            "Monthly budgets with spent, remaining and percent used per category. Read-only.",
            month_only,
            1,
            _budgets,
        ),
        llm.Tool(
            "finance_recurring",
            "Recurring payments and subscriptions detected in the statements (or added by the owner), with "
            "monthly cost and next due date. Read-only.",
            {"type": "object", "properties": {}},
            1,
            _recurring,
        ),
        llm.Tool(
            "finance_goals",
            "Savings goals with progress, the monthly amount needed and whether recent savings keep pace. "
            "Read-only.",
            {"type": "object", "properties": {}},
            1,
            _goals,
        ),
        llm.Tool(
            "finance_add_transaction",
            "Record a cash or other transaction the statements do not show. direction: debit (money out, the "
            "default) or credit (money in). Never record PINs, OTPs or passwords.",
            {
                "type": "object",
                "properties": {
                    "amount": _RUPEES,
                    "description": _TEXT,
                    "date": {"type": "string", "description": "YYYY-MM-DD; omit for today"},
                    "direction": {"type": "string", "enum": ["debit", "credit"]},
                    "category": _TEXT,
                    "account": _TEXT,
                },
                "required": ["amount", "description"],
            },
            2,
            _add,
            summarize=lambda a: (
                f"Record {_rupees(a)} "
                + ("received" if _s(a, "direction") == "credit" else "spent")
                + f" on “{_s(a, 'description', 80)}”"
            ),
        ),
        llm.Tool(
            "finance_set_budget",
            "Set a monthly budget for a spending category in rupees (0 removes it). Optional month (YYYY-MM) "
            "sets it for that month only; otherwise it applies every month.",
            {
                "type": "object",
                "properties": {"category": _TEXT, "amount": _RUPEES, "month": _MONTH},
                "required": ["category", "amount"],
            },
            2,
            _set_budget,
            summarize=lambda a: (
                f"Set the {_s(a, 'category', 40)} budget to {_rupees(a)} a month"
                + (f" for {_s(a, 'month', 7)}" if _s(a, "month", 7) else "")
            ),
        ),
        llm.Tool(
            "finance_recategorise",
            "Change a transaction's category. similar=true also creates a rule for the same merchant and "
            "updates its other transactions.",
            {
                "type": "object",
                "properties": {"transaction_id": _TEXT, "category": _TEXT, "similar": {"type": "boolean"}},
                "required": ["transaction_id", "category"],
            },
            2,
            _recategorise,
            summarize=lambda a: (
                f"Move a transaction to {_s(a, 'category', 40)}"
                + (" and make a rule for that merchant" if a.get("similar") else "")
            ),
        ),
        llm.Tool(
            "finance_prepare_payment",
            "Prepare a UPI payment for the owner to make themselves: returns a upi://pay link for their own "
            "UPI "
            "app, where they check the payee and approve with their PIN. JARVIS never makes the payment and "
            "never asks for a PIN, OTP or password.",
            {
                "type": "object",
                "properties": {
                    "payee": _TEXT,
                    "amount": _RUPEES,
                    "upi_id": {"type": "string", "description": "name@bank, if known"},
                    "note": _TEXT,
                    "due_date": {"type": "string", "description": "YYYY-MM-DD"},
                },
                "required": ["payee", "amount"],
            },
            3,
            _prepare_payment,
            summarize=_payment_summary,
        ),
    ]

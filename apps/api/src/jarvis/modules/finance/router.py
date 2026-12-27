"""Finance API (ADR 0014): statement import, ledger, budgets, analytics, recurring, goals, payments."""

from __future__ import annotations

import base64
import binascii
import uuid
from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from jarvis.core.deps import CurrentUser, SessionDep
from jarvis.modules.finance import service as svc

router = APIRouter(prefix="/finance", tags=["finance"])

_RUPEES = Field(gt=0, le=10_000_000_000)


class ImportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filename: str = Field(min_length=1, max_length=200)
    content_base64: str = Field(min_length=1, max_length=7_200_000)  # 5 MB file
    account: str = Field(min_length=1, max_length=60)
    account_kind: Literal["bank", "card", "upi", "wallet", "cash"] = "bank"
    dry_run: bool = True


class TransactionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    date: date
    amount: float = _RUPEES
    direction: Literal["debit", "credit"]
    description: str = Field(min_length=1, max_length=300)
    account: str = Field(default="", max_length=60)
    category: str = Field(default="", max_length=40)
    note: str = Field(default="", max_length=300)


class TransactionPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: str | None = Field(default=None, max_length=40)
    note: str | None = Field(default=None, max_length=300)
    similar: bool = False
    reviewed: bool = False


class BudgetIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: str = Field(min_length=1, max_length=40)
    amount: float = Field(ge=0, le=10_000_000_000)  # 0 removes the budget
    month: str | None = Field(default=None, max_length=7)


class RecurringIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)
    amount: float = _RUPEES
    cadence: Literal["weekly", "monthly", "quarterly", "yearly"] = "monthly"
    next_due: date | None = None
    category: str = Field(default="Subscriptions", max_length=40)


class IgnoreIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(min_length=1, max_length=80)
    name: str = Field(default="", max_length=80)


class GoalIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)
    target: float = _RUPEES
    saved: float = Field(default=0, ge=0, le=10_000_000_000)
    target_date: date | None = None


class ContributionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amount: float = Field(ge=-10_000_000_000, le=10_000_000_000)


class PaymentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    payee: str = Field(min_length=1, max_length=80)
    amount: float = _RUPEES
    upi_id: str = Field(default="", max_length=120)
    note: str = Field(default="", max_length=80)
    due_date: date | None = None


class SettleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    paid: bool
    record: bool = True
    account: str = Field(default="", max_length=60)


class ConfirmIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: Literal[True]


class EraseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: Literal["DELETE"]  # typed by the owner


def _paise(rupees: float) -> int:
    return round(rupees * 100)


@router.get("/overview")
async def overview(user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.overview(session, user.id)


@router.post("/imports")
async def import_statement(body: ImportIn, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    try:
        data = base64.b64decode(body.content_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise svc.FinanceRefused("The file could not be read (bad encoding).") from exc
    return await svc.import_statement(
        session,
        user.id,
        body.filename,
        data,
        account_name=body.account,
        account_kind=body.account_kind,
        dry_run=body.dry_run,
    )


@router.get("/imports")
async def imports(user: CurrentUser, session: SessionDep) -> list[dict[str, Any]]:
    return await svc.imports(session, user.id)


@router.post("/imports/{import_id}/undo")
async def undo_import(
    import_id: uuid.UUID, body: ConfirmIn, user: CurrentUser, session: SessionDep
) -> dict[str, Any]:
    return await svc.undo_import(session, user.id, import_id)


@router.get("/transactions")
async def transactions(
    user: CurrentUser,
    session: SessionDep,
    month: str | None = Query(default=None, max_length=7),
    start: date | None = None,
    end: date | None = None,
    category: str | None = Query(default=None, max_length=40),
    q: str | None = Query(default=None, max_length=100),
    account_id: uuid.UUID | None = None,
    direction: Literal["debit", "credit"] | None = None,
    review: bool | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    return await svc.transactions(
        session,
        user.id,
        limit=limit,
        offset=offset,
        month=month,
        start=start,
        end=end,
        category=category,
        q=q,
        account_id=account_id,
        direction=direction,
        review=review,
    )


@router.post("/transactions", status_code=201)
async def add_transaction(body: TransactionIn, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.add_transaction(
        session,
        user.id,
        when=body.date,
        amount=_paise(body.amount),
        direction=body.direction,
        description=body.description,
        account_name=body.account,
        category=body.category,
        note=body.note,
    )


@router.patch("/transactions/{tx_id}")
async def update_transaction(
    tx_id: uuid.UUID, body: TransactionPatch, user: CurrentUser, session: SessionDep
) -> dict[str, Any]:
    return await svc.update_transaction(
        session,
        user.id,
        tx_id,
        category=body.category,
        note=body.note,
        similar=body.similar,
        reviewed=body.reviewed,
    )


@router.delete("/transactions/{tx_id}", status_code=204)
async def delete_transaction(tx_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> Response:
    await svc.delete_transaction(session, user.id, tx_id)
    return Response(status_code=204)


@router.delete("/accounts/{account_id}")
async def delete_account(
    account_id: uuid.UUID, body: ConfirmIn, user: CurrentUser, session: SessionDep
) -> dict[str, Any]:
    return await svc.delete_account(session, user.id, account_id)


@router.get("/summary")
async def summary(
    user: CurrentUser, session: SessionDep, month: str | None = Query(default=None, max_length=7)
) -> dict[str, Any]:
    return await svc.summary(session, user.id, month)


@router.get("/trend")
async def trend(
    user: CurrentUser, session: SessionDep, months: int = Query(default=6, ge=2, le=24)
) -> list[dict[str, Any]]:
    return await svc.trend(session, user.id, months)


@router.get("/budgets")
async def budgets(
    user: CurrentUser, session: SessionDep, month: str | None = Query(default=None, max_length=7)
) -> dict[str, Any]:
    return await svc.budgets(session, user.id, month)


@router.put("/budgets")
async def set_budget(body: BudgetIn, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.set_budget(session, user.id, body.category, _paise(body.amount), body.month or None)


@router.get("/recurring")
async def recurring(user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.recurring(session, user.id)


@router.post("/recurring", status_code=201)
async def add_recurring(body: RecurringIn, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.add_recurring(
        session,
        user.id,
        name=body.name,
        amount=_paise(body.amount),
        cadence=body.cadence,
        next_due=body.next_due,
        category=body.category,
    )


@router.post("/recurring/ignore", status_code=204)
async def ignore_recurring(body: IgnoreIn, user: CurrentUser, session: SessionDep) -> Response:
    await svc.ignore_recurring(session, user.id, body.key, body.name)
    return Response(status_code=204)


@router.delete("/recurring/{rec_id}", status_code=204)
async def delete_recurring(rec_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> Response:
    await svc.delete_recurring(session, user.id, rec_id)
    return Response(status_code=204)


@router.get("/goals")
async def goals(user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.goals(session, user.id)


@router.post("/goals", status_code=201)
async def add_goal(body: GoalIn, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.add_goal(
        session, user.id, body.name, _paise(body.target), body.target_date, _paise(body.saved)
    )


@router.post("/goals/{goal_id}/contributions")
async def contribute(
    goal_id: uuid.UUID, body: ContributionIn, user: CurrentUser, session: SessionDep
) -> dict[str, Any]:
    return await svc.contribute(session, user.id, goal_id, _paise(body.amount))


@router.delete("/goals/{goal_id}", status_code=204)
async def delete_goal(goal_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> Response:
    await svc.delete_goal(session, user.id, goal_id)
    return Response(status_code=204)


@router.get("/payments")
async def payments(user: CurrentUser, session: SessionDep) -> list[dict[str, Any]]:
    return await svc.payments(session, user.id)


@router.post("/payments", status_code=201)
async def prepare_payment(body: PaymentIn, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.prepare_payment(
        session,
        user.id,
        payee=body.payee,
        amount=_paise(body.amount),
        upi_id=body.upi_id,
        note=body.note,
        due_date=body.due_date,
    )


@router.post("/payments/{pay_id}/settle")
async def settle_payment(
    pay_id: uuid.UUID, body: SettleIn, user: CurrentUser, session: SessionDep
) -> dict[str, Any]:
    return await svc.settle_payment(
        session, user.id, pay_id, paid=body.paid, record=body.record, account_name=body.account
    )


@router.get("/export.csv")
async def export_csv(
    user: CurrentUser, session: SessionDep, start: date | None = None, end: date | None = None
) -> Response:
    text = await svc.export_csv(session, user.id, start, end)
    return Response(
        content="\ufeff" + text,  # BOM so Excel reads ₹ and Indian names correctly
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="jarvis-transactions.csv"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/erase")
async def erase(body: EraseIn, user: CurrentUser, session: SessionDep) -> dict[str, int]:
    return await svc.erase_all(session, user.id)

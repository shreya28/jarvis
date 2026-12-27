"""Finance (Phase 13, ADR 0014): a local ledger from imported statements and manual entries.

Minimum data (DPDP): accounts are a name and a kind only (no account numbers or credentials); amounts are
paise with a direction; narrations are masked; uploaded files are never kept. Erase-all deletes
every row here.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from jarvis.db.base import Base


def _now() -> Any:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


def _owner() -> Any:
    return mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)


class FinAccount(Base):
    __tablename__ = "fin_accounts"
    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_fin_accounts_name"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = _owner()
    name: Mapped[str] = mapped_column(String(60), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # bank | card | upi | wallet | cash
    created_at: Mapped[datetime] = _now()


class FinImport(Base):
    __tablename__ = "fin_imports"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = _owner()
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("fin_accounts.id", ondelete="CASCADE"), nullable=False
    )
    filename: Mapped[str] = mapped_column(String(200), nullable=False)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)  # csv | pdf
    format: Mapped[str] = mapped_column(String(60), nullable=False)  # what the parser recognised
    rows: Mapped[int] = mapped_column(Integer, nullable=False)
    added: Mapped[int] = mapped_column(Integer, nullable=False)
    duplicates: Mapped[int] = mapped_column(Integer, nullable=False)
    skipped: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    first_date: Mapped[date | None] = mapped_column(Date)
    last_date: Mapped[date | None] = mapped_column(Date)
    created_at: Mapped[datetime] = _now()


class FinTransaction(Base):
    __tablename__ = "fin_transactions"
    __table_args__ = (
        UniqueConstraint("user_id", "fingerprint", name="uq_fin_transactions_fingerprint"),
        Index("ix_fin_transactions_user_date", "user_id", "date"),
        Index("ix_fin_transactions_user_merchant", "user_id", "merchant"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = _owner()
    account_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("fin_accounts.id", ondelete="CASCADE")
    )
    import_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("fin_imports.id", ondelete="CASCADE")
    )
    date: Mapped[date] = mapped_column(Date, nullable=False)
    amount: Mapped[int] = mapped_column(BigInteger, nullable=False)  # paise, always positive
    direction: Mapped[str] = mapped_column(String(6), nullable=False)  # debit | credit
    description: Mapped[str] = mapped_column(String(300), nullable=False)  # masked narration
    merchant: Mapped[str] = mapped_column(String(80), nullable=False)
    category: Mapped[str] = mapped_column(String(40), nullable=False)
    category_source: Mapped[str] = mapped_column(
        String(10), nullable=False
    )  # rule | keyword | default | owner
    category_reason: Mapped[str] = mapped_column(String(200), nullable=False)
    note: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    source: Mapped[str] = mapped_column(String(10), nullable=False)  # manual | csv | pdf | payment
    needs_review: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    review_reason: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    duplicate_of: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by: Mapped[str] = mapped_column(String(40), nullable=False, default="owner")
    created_at: Mapped[datetime] = _now()


class FinRule(Base):
    """The owner's categorisation rules, learned when they recategorise a merchant "and similar"."""

    __tablename__ = "fin_rules"
    __table_args__ = (UniqueConstraint("user_id", "merchant", name="uq_fin_rules_merchant"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = _owner()
    merchant: Mapped[str] = mapped_column(String(80), nullable=False)  # lower-case merchant key
    category: Mapped[str] = mapped_column(String(40), nullable=False)
    created_at: Mapped[datetime] = _now()


class FinBudget(Base):
    """A monthly budget per category. `month` None = every month; "YYYY-MM" overrides one month."""

    __tablename__ = "fin_budgets"
    __table_args__ = (UniqueConstraint("user_id", "category", "month", name="uq_fin_budgets"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = _owner()
    category: Mapped[str] = mapped_column(String(40), nullable=False)
    month: Mapped[str | None] = mapped_column(String(7))
    amount: Mapped[int] = mapped_column(BigInteger, nullable=False)  # paise
    created_at: Mapped[datetime] = _now()


class FinAlert(Base):
    """A budget alert already sent: one per category, threshold and month."""

    __tablename__ = "fin_alerts"
    __table_args__ = (UniqueConstraint("user_id", "month", "category", "threshold", name="uq_fin_alerts"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = _owner()
    month: Mapped[str] = mapped_column(String(7), nullable=False)
    category: Mapped[str] = mapped_column(String(40), nullable=False)
    threshold: Mapped[int] = mapped_column(Integer, nullable=False)  # 80 | 100
    created_at: Mapped[datetime] = _now()


class FinRecurring(Base):
    """A recurring payment the owner added by hand, or a detected one they dismissed (status ignored)."""

    __tablename__ = "fin_recurring"
    __table_args__ = (UniqueConstraint("user_id", "merchant", name="uq_fin_recurring_merchant"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = _owner()
    merchant: Mapped[str] = mapped_column(String(80), nullable=False)  # lower-case merchant key
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    amount: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    cadence: Mapped[str] = mapped_column(String(10), nullable=False, default="monthly")
    next_due: Mapped[date | None] = mapped_column(Date)
    category: Mapped[str] = mapped_column(String(40), nullable=False, default="Subscriptions")
    status: Mapped[str] = mapped_column(String(10), nullable=False)  # active | ignored
    created_at: Mapped[datetime] = _now()


class FinGoal(Base):
    __tablename__ = "fin_goals"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = _owner()
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    target: Mapped[int] = mapped_column(BigInteger, nullable=False)  # paise
    saved: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    target_date: Mapped[date | None] = mapped_column(Date)
    created_at: Mapped[datetime] = _now()


class FinPayment(Base):
    """A payment JARVIS prepared for the owner to make in their own UPI app. JARVIS never makes it."""

    __tablename__ = "fin_payments"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = _owner()
    payee: Mapped[str] = mapped_column(String(80), nullable=False)
    upi_id: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    amount: Mapped[int] = mapped_column(BigInteger, nullable=False)
    note: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    due_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(10), nullable=False)  # prepared | paid | cancelled
    transaction_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_by: Mapped[str] = mapped_column(String(40), nullable=False, default="owner")
    created_at: Mapped[datetime] = _now()
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    detail: Mapped[str] = mapped_column(Text, nullable=False, default="")

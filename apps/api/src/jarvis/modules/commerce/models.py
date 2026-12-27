"""Commerce tables (ADR 0015). Only what JARVIS needs: the Swiggy connection (sealed tokens, the chosen
delivery
address's id and label, never the address itself), shopping lists, and orders placed through JARVIS."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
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
    return mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )


class CommerceAccount(Base):
    """The owner's Swiggy connection. Tokens are AES-GCM sealed and never returned by the API."""

    __tablename__ = "commerce_accounts"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    client_id: Mapped[str] = mapped_column(String(200), nullable=False)  # from dynamic registration
    access_token: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    refresh_token: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    access_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    scope: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="connected")  # | reconnect
    address_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    address_label: Mapped[str | None] = mapped_column(String(60), nullable=True)
    connected_at: Mapped[datetime] = _now()
    last_error: Mapped[str | None] = mapped_column(String(300), nullable=True)


class CommerceOAuthState(Base):
    """A pending "Connect Swiggy": state hash, owner, sealed PKCE verifier, registered client. 10 minutes."""

    __tablename__ = "commerce_oauth_states"

    state_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = _owner()
    verifier: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    client_id: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = _now()


class ShoppingList(Base):
    __tablename__ = "commerce_lists"
    __table_args__ = (UniqueConstraint("user_id", "name"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = _owner()
    name: Mapped[str] = mapped_column(String(60), nullable=False)
    provider: Mapped[str] = mapped_column(String(20), nullable=False, default="instamart")
    created_at: Mapped[datetime] = _now()


class ShoppingItem(Base):
    __tablename__ = "commerce_list_items"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    list_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("commerce_lists.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID] = _owner()
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)
    done: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # The product the owner picked for this item, as Swiggy returned it (with when it was fetched).
    product: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_by: Mapped[str] = mapped_column(String(40), nullable=False, default="owner")
    created_at: Mapped[datetime] = _now()


class CommerceOrder(Base):
    """An order placed through JARVIS (Swiggy keeps the full history; this is what JARVIS did)."""

    __tablename__ = "commerce_orders"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = _owner()
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    order_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status: Mapped[str] = mapped_column(String(40), nullable=False, default="placed")
    total: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # paise, as shown at checkout
    items: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    placed_by: Mapped[str] = mapped_column(String(40), nullable=False, default="owner")
    placed_at: Mapped[datetime] = _now()
    note: Mapped[str | None] = mapped_column(Text, nullable=True)

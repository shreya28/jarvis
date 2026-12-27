"""Commerce API (ADR 0015). Every purchase is confirmed by the owner for one specific cart."""

from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Query, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field

from jarvis.core.deps import CurrentUser, SessionDep, SettingsDep
from jarvis.modules.commerce import service as svc

router = APIRouter(prefix="/commerce", tags=["commerce"])
Store = Literal["instamart", "food"]


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AddressIn(_Body):
    address_id: str = Field(min_length=1, max_length=120)


class CartItem(_Body):
    name: str = Field(min_length=1, max_length=160)
    ids: dict[str, str | int] = Field(default_factory=dict, max_length=12)
    quantity: int = Field(default=1, ge=1, le=20)


class CartIn(_Body):
    items: list[CartItem] = Field(min_length=1, max_length=40)


class CheckoutIn(_Body):
    fingerprint: str = Field(min_length=8, max_length=64)
    confirm: Literal["PLACE ORDER"]


class ListIn(_Body):
    name: str = Field(min_length=1, max_length=60)
    store: Store = "instamart"


class ProductIn(_Body):
    # A search row can be sent as is: live-only fields (rating, availability...) are dropped, not stored.
    model_config = ConfigDict(extra="ignore")

    provider: str = Field(default="", max_length=20)
    name: str = Field(min_length=1, max_length=160)
    brand: str | None = Field(default=None, max_length=60)
    price: int | None = Field(default=None, ge=0)
    mrp: int | None = Field(default=None, ge=0)
    quantity: str | None = Field(default=None, max_length=40)
    unit_price: dict[str, Any] | None = None
    ids: dict[str, str | int] = Field(default_factory=dict, max_length=12)
    fetched_at: str | None = Field(default=None, max_length=40)


class ItemIn(_Body):
    name: str = Field(min_length=1, max_length=120)
    quantity: int = Field(default=1, ge=1, le=50)
    note: str | None = Field(default=None, max_length=200)
    product: ProductIn | None = None


class ItemPatch(_Body):
    done: bool | None = None
    quantity: int | None = Field(default=None, ge=1, le=50)
    note: str | None = Field(default=None, max_length=200)
    product: ProductIn | None = None
    clear_product: bool = False


class EraseIn(_Body):
    confirm: Literal["DELETE"]


@router.get("/status")
async def status(user: CurrentUser, session: SessionDep, settings: SettingsDep) -> dict[str, Any]:
    return await svc.status(session, settings, user.id)


@router.post("/oauth/start")
async def oauth_start(user: CurrentUser, session: SessionDep, settings: SettingsDep) -> dict[str, str]:
    return {"url": await svc.start_connect(session, settings, user.id)}


@router.get("/oauth/callback", include_in_schema=False)
async def oauth_callback(
    session: SessionDep,
    settings: SettingsDep,
    state: str = Query(default="", max_length=200),
    code: str | None = Query(default=None, max_length=2000),
    error: str | None = Query(default=None, max_length=200),
) -> RedirectResponse:
    """Swiggy sends the browser here. The single-use state identifies the owner."""
    _user, outcome = await svc.finish_connect(session, settings, state=state, code=code, error=error)
    return RedirectResponse(f"{settings.web_url.rstrip('/')}/shopping?swiggy={outcome}", status_code=303)


@router.delete("/account")
async def disconnect(user: CurrentUser, session: SessionDep, settings: SettingsDep) -> dict[str, Any]:
    return await svc.disconnect(session, settings, user.id)


@router.get("/addresses")
async def addresses(user: CurrentUser, session: SessionDep, settings: SettingsDep) -> dict[str, Any]:
    return {"items": await svc.addresses(session, settings, user.id)}


@router.put("/address")
async def select_address(
    body: AddressIn, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> dict[str, Any]:
    return await svc.select_address(session, settings, user.id, body.address_id)


@router.get("/search")
async def search(
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
    store: Store = "instamart",
    q: str = Query(min_length=2, max_length=80),
) -> dict[str, Any]:
    return await svc.search(session, settings, user.id, store, q)


@router.get("/cart")
async def cart(
    user: CurrentUser, session: SessionDep, settings: SettingsDep, store: Store = "instamart"
) -> dict[str, Any]:
    return await svc.cart(session, settings, user.id, store)


@router.put("/cart")
async def prepare_cart(
    body: CartIn, user: CurrentUser, session: SessionDep, settings: SettingsDep, store: Store = "instamart"
) -> dict[str, Any]:
    return await svc.prepare_cart(session, settings, user.id, store, [i.model_dump() for i in body.items])


@router.delete("/cart")
async def clear_cart(
    user: CurrentUser, session: SessionDep, settings: SettingsDep, store: Store = "instamart"
) -> dict[str, Any]:
    return await svc.clear_cart(session, settings, user.id, store)


@router.post("/checkout")
async def checkout(
    body: CheckoutIn,
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
    store: Store = "instamart",
) -> dict[str, Any]:
    return await svc.checkout(session, settings, user.id, store, fingerprint=body.fingerprint)


@router.post("/orders/{ref}/payment")
async def check_payment(
    ref: str, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> dict[str, Any]:
    return await svc.check_payment(session, settings, user.id, ref[:120])


@router.get("/orders")
async def orders(user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return {"items": await svc.jarvis_orders(session, user.id)}


@router.get("/history")
async def history(
    user: CurrentUser, session: SessionDep, settings: SettingsDep, store: Store = "instamart"
) -> dict[str, Any]:
    return await svc.history(session, settings, user.id, store)


@router.get("/track")
async def track(
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
    order_id: str = Query(min_length=1, max_length=120),
    store: Store = "instamart",
) -> dict[str, Any]:
    return await svc.track(session, settings, user.id, store, order_id)


@router.get("/lists")
async def lists(user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return {"items": await svc.lists(session, user.id)}


@router.post("/lists", status_code=201)
async def create_list(body: ListIn, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.create_list(session, user.id, body.name, body.store)


@router.delete("/lists/{list_id}", status_code=204)
async def delete_list(list_id: str, user: CurrentUser, session: SessionDep) -> Response:
    await svc.delete_list(session, user.id, list_id)
    return Response(status_code=204)


@router.post("/lists/{list_id}/items", status_code=201)
async def add_item(list_id: str, body: ItemIn, user: CurrentUser, session: SessionDep) -> dict[str, Any]:
    return await svc.add_item(
        session,
        user.id,
        list_ref=list_id,
        name=body.name,
        quantity=body.quantity,
        note=body.note,
        product=body.product.model_dump() if body.product else None,
    )


@router.post("/lists/{list_id}/cart")
async def list_to_cart(
    list_id: str, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> dict[str, Any]:
    return await svc.list_to_cart(session, settings, user.id, list_id)


@router.patch("/items/{item_id}")
async def update_item(
    item_id: uuid.UUID, body: ItemPatch, user: CurrentUser, session: SessionDep
) -> dict[str, Any]:
    changes = body.model_dump(exclude_unset=True, exclude={"clear_product"})
    if body.product is not None:
        changes["product"] = body.product.model_dump()
    if body.clear_product:
        changes["product"] = None
    return await svc.update_item(session, user.id, str(item_id), changes)


@router.delete("/items/{item_id}", status_code=204)
async def delete_item(item_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> Response:
    await svc.delete_item(session, user.id, str(item_id))
    return Response(status_code=204)


@router.get("/recommendations")
async def recommendations(user: CurrentUser, session: SessionDep, settings: SettingsDep) -> dict[str, Any]:
    return await svc.recommendations(session, settings, user.id)


@router.post("/erase")
async def erase(
    body: EraseIn, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> dict[str, Any]:
    return await svc.erase_all(session, settings, user.id)

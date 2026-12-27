"""Phase 14 — Commerce (ADR 0015): Swiggy's official MCP servers, tested against tests/fake_swiggy.py.

The stand-in uses Swiggy's documented tool names with INVENTED schemas and catalogue, so these tests prove
JARVIS's side: OAuth with PKCE and dynamic registration, the MCP client (sessions, SSE answers, 401 refresh,
429), schema-driven arguments, honest normalisation ("not given" instead of guesses), comparisons, cart
preparation, checkout bound to the confirmed cart, payment status, orders, tracking, lists, recommendations,
erase, and the Commerce Agent answering the spec's requests (Checkpoint 14).
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy import select

from jarvis.core.config import Settings
from jarvis.core.reliability import reset_breakers
from jarvis.main import create_app
from jarvis.modules.agents.registry import REGISTRY
from jarvis.modules.commerce import mcp
from jarvis.modules.commerce import normalize as norm
from jarvis.modules.commerce import service as svc
from jarvis.modules.commerce.models import CommerceAccount, CommerceOrder
from jarvis.modules.llm.tools import COMMERCE_TOOLS, TOOLS, tool_schemas
from jarvis.modules.notifications.models import Notification
from tests.conftest import _test_settings, _truncate
from tests.fake_llm import tool_call_reply
from tests.fake_swiggy import CATALOGUE, SPIN_MILK_1L, FakeSwiggy
from tests.test_agents import AP, Script, detail, local_models, out, second_user, start, use  # noqa: F401
from tests.test_computer import last_tool_result, tools_done
from tests.test_memory_api import drain, owner

C = "/api/v1/commerce"
REDIRECT = "http://localhost:3040/api/v1/commerce/oauth/callback"


# ------------------------------------------------------------------------------------------- fixtures


@pytest.fixture
def fake() -> Iterator[FakeSwiggy]:
    f = FakeSwiggy()
    f.start()
    svc._TOOL_CACHE.clear()
    yield f
    f.stop()


@pytest.fixture
async def app(migrated_db: str, fake: FakeSwiggy) -> AsyncIterator[FastAPI]:
    _truncate(migrated_db)
    reset_breakers()
    application = create_app(_test_settings(swiggy_mcp_url=fake.base, swiggy_redirect_uri=REDIRECT))
    async with application.router.lifespan_context(application):
        await application.state.redis.flushdb()
        yield application


async def connect(
    client: httpx.AsyncClient, h: dict[str, str], fake: FakeSwiggy, *, address: bool = True
) -> None:
    url = (await client.post(f"{C}/oauth/start", headers=h)).json()["url"]
    async with httpx.AsyncClient() as browser:
        r = await browser.get(url)  # the stand-in signs the test user in and redirects straight back
    assert r.status_code == 302, r.text
    back = urlparse(r.headers["location"])
    assert f"http://{back.netloc}{back.path}" == REDIRECT
    r = await client.get(f"{C}/oauth/callback", params=parse_qs(back.query))
    assert r.status_code == 303 and r.headers["location"].endswith("/shopping?swiggy=connected")
    if address:
        r = await client.put(f"{C}/address", headers=h, json={"address_id": "addr-home-1"})
        assert r.status_code == 200, r.text


async def connected(client: httpx.AsyncClient, fake: FakeSwiggy) -> dict[str, str]:
    h = await owner(client)
    await connect(client, h, fake)
    return h


async def uid_of(client: httpx.AsyncClient, h: dict[str, str]) -> uuid.UUID:
    return uuid.UUID((await client.get("/api/v1/auth/me", headers=h)).json()["id"])


# ---------------------------------------------------------------------------------------------- units


def test_prices_quantities_and_unit_prices() -> None:
    assert norm.to_paise(29) == 2900 and norm.to_paise(54.5) == 5450
    assert norm.to_paise("₹1,234.50") == 123450 and norm.to_paise({"value": 45}) == 4500
    assert (
        norm.to_paise({"paise": 999}) == 999 and norm.to_paise("free") is None and norm.to_paise(True) is None
    )
    assert norm.parse_quantity("2 x 500 ml") == {"amount": 1000.0, "unit": "ml"}
    assert norm.parse_quantity("1 L") == {"amount": 1000.0, "unit": "ml"}
    assert norm.parse_quantity("400 g") == {"amount": 400.0, "unit": "g"}
    assert norm.parse_quantity("6 pcs") == {"amount": 6.0, "unit": "piece"}
    assert norm.parse_quantity("Family pack") is None
    assert norm.unit_price(5400, {"amount": 1000.0, "unit": "ml"}) == {
        "paise": 540,
        "per": "per 100 ml",
        "unit": "ml",
    }
    assert norm.unit_price(None, {"amount": 1.0, "unit": "piece"}) is None


def test_products_are_read_without_inventing_fields() -> None:
    rows = norm.products({"data": {"products": CATALOGUE[:3]}}, provider="instamart")
    assert [(r["name"], r["quantity"]) for r in rows] == [
        ("Meadowlane Toned Milk", "500 ml"),
        ("Meadowlane Toned Milk", "1 L"),
        ("Sunpeak Full Cream Milk", "2 x 500 ml"),
        ("Greenfield Organic Milk", "1 L"),
    ]
    one_litre = rows[1]
    assert (one_litre["price"], one_litre["mrp"], one_litre["discount_percent"]) == (5400, 6000, 10)
    assert (one_litre["rating"], one_litre["reviews"], one_litre["available"]) == (4.4, 2100, True)
    assert one_litre["ids"] == {"spinId": SPIN_MILK_1L}
    organic = rows[3]
    assert organic["rating"] is None and organic["reviews"] is None  # not given → not invented
    assert organic["available"] is False
    cmp = norm.compare(rows)
    assert cmp["picks"]["best_value"]["name"] == "Meadowlane Toned Milk"
    assert cmp["picks"]["best_value"]["quantity"] == "1 L"
    assert "per 100 ml" in cmp["picks"]["best_value"]["why"]
    assert cmp["picks"]["lowest_price"]["name"] == "Meadowlane Toned Milk"
    assert cmp["picks"]["best_rated"]["why"].startswith("highest rating (4.4)")
    # The out-of-stock organic milk has the biggest discount but is never picked.
    assert cmp["picks"]["biggest_discount"]["name"] == "Meadowlane Toned Milk"
    assert cmp["not_given"] == []
    bare = norm.compare(norm.products([{"name": "Loose onions", "price": 40}], provider="x"))
    assert set(bare["not_given"]) == {"pack size", "rating", "review count", "availability", "MRP"}
    assert "best_rated" not in bare["picks"]


def test_schema_args_use_only_listed_properties() -> None:
    tool = {
        "name": "search_products",
        "inputSchema": {
            "type": "object",
            "properties": {"searchTerm": {}, "addressId": {}},
            "required": ["searchTerm", "addressId"],
        },
    }
    assert mcp.schema_args(tool, {"query": "milk", "address_id": "a1", "page": 2}) == {
        "searchTerm": "milk",
        "addressId": "a1",
    }
    with pytest.raises(mcp.SchemaMismatch, match="delivery address"):
        mcp.schema_args(tool, {"query": "milk"})
    odd = {"name": "x", "inputSchema": {"properties": {"storeCode": {}}, "required": ["storeCode"]}}
    with pytest.raises(mcp.SchemaMismatch, match="needs storeCode"):
        mcp.schema_args(odd, {"query": "milk"})


def test_sse_answers_and_tool_errors() -> None:
    msgs = mcp._sse_messages('event: message\ndata: {"jsonrpc":"2.0","id":3,"result":{}}\n\n: ping\n\n')
    assert msgs == [{"jsonrpc": "2.0", "id": 3, "result": {}}]
    assert mcp.tool_output({"structuredContent": {"a": 1}, "content": []}) == {"a": 1}
    assert mcp.tool_output({"content": [{"type": "text", "text": '{"b": 2}'}]}) == {"b": 2}
    assert mcp.tool_output({"content": [{"type": "text", "text": "plain"}]}) == {"text": "plain"}
    with pytest.raises(mcp.SwiggyError, match="Cart is empty"):
        mcp.tool_output({"isError": True, "content": [{"type": "text", "text": "Cart is empty"}]})


def test_url_override_is_for_tests_only(settings: Settings) -> None:
    data = settings.model_dump(by_alias=True)
    data.update({"JARVIS_ENV": "development", "JARVIS_SWIGGY_MCP_URL": "http://evil.example"})
    data = {
        k: (v.get_secret_value() if isinstance(v, SecretStr) else v) for k, v in data.items() if v is not None
    }
    with pytest.raises(ValueError, match="Swiggy MCP URL can only be changed"):
        Settings.model_validate(data)


# -------------------------------------------------------------------------------------- connection


async def test_not_connected_and_blinkit_blocked(client: httpx.AsyncClient) -> None:
    h = await owner(client)
    st = (await client.get(f"{C}/status", headers=h)).json()
    assert st["connected"] is False
    blinkit = next(p for p in st["providers"] if p["key"] == "blinkit")
    assert blinkit["available"] is False and "official API" in blinkit["why"]
    r = await client.get(f"{C}/search", headers=h, params={"q": "milk"})
    assert r.status_code == 409 and "Connect it" in r.json()["detail"]
    assert (
        await client.get(f"{C}/search", headers=h, params={"q": "milk", "store": "blinkit"})
    ).status_code == 422
    with pytest.raises(svc.Unavailable, match="does not scrape"):
        svc.provider("blinkit")


async def test_connect_with_pkce_registration_and_single_use_state(
    app: FastAPI, client: httpx.AsyncClient, fake: FakeSwiggy
) -> None:
    h = await owner(client)
    url = (await client.post(f"{C}/oauth/start", headers=h)).json()["url"]
    q = parse_qs(urlparse(url).query)
    assert q["code_challenge_method"] == ["S256"] and q["scope"] == ["mcp:tools"]
    assert q["redirect_uri"] == [REDIRECT] and q["client_id"][0] in fake.clients
    async with httpx.AsyncClient() as browser:
        back = urlparse((await browser.get(url)).headers["location"])
    params = parse_qs(back.query)
    r = await client.get(f"{C}/oauth/callback", params=params)
    assert r.headers["location"].endswith("swiggy=connected")
    r = await client.get(f"{C}/oauth/callback", params=params)  # replayed
    assert r.headers["location"].endswith("swiggy=expired")
    st = (await client.get(f"{C}/status", headers=h)).json()
    assert st["connected"] and not st["address_selected"]
    async with app.state.db.sessionmaker() as s:
        acc = (await s.execute(select(CommerceAccount))).scalar_one()
        assert acc.access_token and b"at_" not in acc.access_token  # sealed, never stored in clear
    # Denied at Swiggy.
    url = (await client.post(f"{C}/oauth/start", headers=h)).json()["url"]
    state = parse_qs(urlparse(url).query)["state"][0]
    r = await client.get(f"{C}/oauth/callback", params={"state": state, "error": "access_denied"})
    assert r.headers["location"].endswith("swiggy=denied")


async def test_addresses_and_search_needs_an_address_first(
    client: httpx.AsyncClient, fake: FakeSwiggy
) -> None:
    h = await owner(client)
    await connect(client, h, fake, address=False)
    r = await client.get(f"{C}/search", headers=h, params={"q": "milk"})
    assert r.status_code == 422 and "delivery address" in r.json()["detail"]
    items = (await client.get(f"{C}/addresses", headers=h)).json()["items"]
    assert [(a["id"], a["label"]) for a in items] == [("addr-home-1", "Home"), ("addr-work-2", "Work")]
    r = await client.put(f"{C}/address", headers=h, json={"address_id": "addr-nowhere"})
    assert r.status_code == 422
    r = await client.put(f"{C}/address", headers=h, json={"address_id": "addr-work-2"})
    assert r.json() == {"address_label": "Work"}
    assert (await client.get(f"{C}/status", headers=h)).json()["address_label"] == "Work"


# ------------------------------------------------------------------------------- search, cart, checkout


async def test_live_search_compares_and_says_what_is_missing(
    client: httpx.AsyncClient, fake: FakeSwiggy
) -> None:
    h = await connected(client, fake)
    res = (await client.get(f"{C}/search", headers=h, params={"q": "milk"})).json()
    assert res["store_name"] == "Swiggy Instamart" and len(res["results"]) == 4
    assert res["comparison"]["picks"]["best_value"]["quantity"] == "1 L"
    assert res["untrusted"] and res["fetched_at"]
    call = next(c for c in fake.calls if c[0] == "im/search_products")
    assert call[1] == {"query": "milk", "addressId": "addr-home-1"}  # only schema properties were sent
    empty = (await client.get(f"{C}/search", headers=h, params={"q": "unicorn"})).json()
    assert empty["results"] == [] and "no products" in empty["empty_note"]


async def test_cart_is_prepared_then_checkout_is_bound_to_the_confirmed_cart(
    app: FastAPI, client: httpx.AsyncClient, fake: FakeSwiggy
) -> None:
    h = await connected(client, fake)
    res = (await client.get(f"{C}/search", headers=h, params={"q": "milk"})).json()
    litre = next(r for r in res["results"] if r["quantity"] == "1 L" and r["available"])
    r = await client.put(
        f"{C}/cart", headers=h, json={"items": [{"name": litre["name"], "ids": litre["ids"], "quantity": 2}]}
    )
    assert r.status_code == 200, r.text
    cart = r.json()
    assert fake.cart == {SPIN_MILK_1L: 2}
    assert cart["total"] == (54 * 2 + 25) * 100 and cart["items"][0]["count"] == 2
    # Confirmation is required and must name this exact cart.
    r = await client.post(f"{C}/checkout", headers=h, json={"fingerprint": cart["fingerprint"]})
    assert r.status_code == 422
    r = await client.post(
        f"{C}/checkout", headers=h, json={"fingerprint": "0" * 24, "confirm": "PLACE ORDER"}
    )
    assert r.status_code == 422 and "changed" in r.json()["detail"]
    assert len(fake.orders) == 1  # nothing placed
    r = await client.post(
        f"{C}/checkout", headers=h, json={"fingerprint": cart["fingerprint"], "confirm": "PLACE ORDER"}
    )
    assert r.status_code == 200, r.text
    placed = r.json()
    assert placed["pending_payment"] is False and placed["order"]["order_id"] == "IM-2001"
    assert placed["order"]["total"] == 13300 and fake.cart == {}
    async with app.state.db.sessionmaker() as s:
        row = (await s.execute(select(CommerceOrder))).scalar_one()
        assert row.placed_by == "owner" and row.items[0]["name"] == "Meadowlane Toned Milk"
        note = (await s.execute(select(Notification).where(Notification.source == "commerce"))).scalar_one()
        assert "order placed" in note.title
    mine = (await client.get(f"{C}/orders", headers=h)).json()["items"]
    assert [o["order_id"] for o in mine] == ["IM-2001"]
    # An empty cart cannot be ordered.
    empty = (await client.get(f"{C}/cart", headers=h)).json()
    r = await client.post(
        f"{C}/checkout", headers=h, json={"fingerprint": empty["fingerprint"], "confirm": "PLACE ORDER"}
    )
    assert r.status_code == 422 and "empty" in r.json()["detail"]


async def test_cart_change_after_confirmation_is_refused(client: httpx.AsyncClient, fake: FakeSwiggy) -> None:
    h = await connected(client, fake)
    res = (await client.get(f"{C}/search", headers=h, params={"q": "bread"})).json()
    bread = res["results"][0]
    cart = (
        await client.put(
            f"{C}/cart", headers=h, json={"items": [{"name": bread["name"], "ids": bread["ids"]}]}
        )
    ).json()
    fake.cart[SPIN_MILK_1L] = 1  # changed in Swiggy's app after the owner looked
    r = await client.post(
        f"{C}/checkout", headers=h, json={"fingerprint": cart["fingerprint"], "confirm": "PLACE ORDER"}
    )
    assert r.status_code == 422 and "changed" in r.json()["detail"] and len(fake.orders) == 1
    cleared = (await client.delete(f"{C}/cart", headers=h)).json()
    assert cleared["items"] == [] and fake.cart == {}


async def test_payment_pending_is_completed_by_the_owner(client: httpx.AsyncClient, fake: FakeSwiggy) -> None:
    h = await connected(client, fake)
    fake.payment = "upi"
    eggs = (await client.get(f"{C}/search", headers=h, params={"q": "eggs"})).json()["results"][0]
    cart = (
        await client.put(f"{C}/cart", headers=h, json={"items": [{"name": eggs["name"], "ids": eggs["ids"]}]})
    ).json()
    placed = (
        await client.post(
            f"{C}/checkout", headers=h, json={"fingerprint": cart["fingerprint"], "confirm": "PLACE ORDER"}
        )
    ).json()
    assert placed["pending_payment"] is True and "own payment app" in placed["next_step"]
    oid = placed["order"]["order_id"]
    r = (await client.post(f"{C}/orders/{oid}/payment", headers=h)).json()
    assert r["paid"] is False and r["order"]["status"] == "pending_payment"
    fake.paid.add(oid)  # the owner paid in their own app
    r = (await client.post(f"{C}/orders/{oid}/payment", headers=h)).json()
    assert r["paid"] is True and r["order"]["status"] == "placed"
    assert fake.orders[0]["status"] == "CONFIRMED"


async def test_history_and_tracking(client: httpx.AsyncClient, fake: FakeSwiggy) -> None:
    h = await connected(client, fake)
    hist = (await client.get(f"{C}/history", headers=h)).json()
    assert hist["orders"][0]["order_id"] == "IM-1001" and hist["orders"][0]["total"] == 13300
    assert hist["orders"][0]["items"] == ["Meadowlane Toned Milk"]
    tr = (await client.get(f"{C}/track", headers=h, params={"order_id": "IM-1001"})).json()
    assert tr["status"] == "DELIVERED" and tr["eta"] == "12 mins"
    assert (await client.get(f"{C}/track", headers=h, params={"order_id": "IM-404"})).status_code == 502


async def test_food_search_cart_and_order(client: httpx.AsyncClient, fake: FakeSwiggy) -> None:
    h = await connected(client, fake)
    res = (await client.get(f"{C}/search", headers=h, params={"q": "dosa", "store": "food"})).json()
    dosa = res["results"][0]
    assert (dosa["name"], dosa["price"], dosa["rating"], dosa["reviews"]) == ("Masala Dosa", 12000, 4.6, 1000)
    assert dosa["ids"] == {"restaurantId": "rest-202", "itemId": "dish-9002"}
    cart = (
        await client.put(
            f"{C}/cart",
            headers=h,
            params={"store": "food"},
            json={"items": [{"name": dosa["name"], "ids": dosa["ids"]}]},
        )
    ).json()
    assert cart["total"] == 16000  # ₹120 + ₹40 delivery, read from Swiggy's text
    r = await client.post(
        f"{C}/checkout",
        headers=h,
        params={"store": "food"},
        json={"fingerprint": cart["fingerprint"], "confirm": "PLACE ORDER"},
    )
    assert r.json()["order"]["order_id"] == "FD-3001"


async def test_expired_token_is_refreshed_and_revoked_sign_in_asks_to_reconnect(
    client: httpx.AsyncClient, fake: FakeSwiggy
) -> None:
    h = await connected(client, fake)
    fake.expire_tokens()
    assert (await client.get(f"{C}/search", headers=h, params={"q": "milk"})).status_code == 200  # refreshed
    fake.expire_tokens()
    fake.refresh.clear()  # Swiggy revoked the session
    r = await client.get(f"{C}/search", headers=h, params={"q": "milk"})
    assert r.status_code == 409 and "Connect Swiggy again" in r.json()["detail"]
    assert (await client.get(f"{C}/status", headers=h)).json()["needs_reconnect"] is True


async def test_rate_limit_and_missing_tool_are_explained(client: httpx.AsyncClient, fake: FakeSwiggy) -> None:
    h = await connected(client, fake)
    fake.rate_limit_next = True
    r = await client.get(f"{C}/search", headers=h, params={"q": "milk"})
    assert (
        r.status_code == 502
        and "limiting requests" in r.json()["detail"]
        and "30 seconds" in r.json()["detail"]
    )
    svc._TOOL_CACHE.clear()
    fake.hidden = {"your_go_to_items"}
    rec = (await client.get(f"{C}/recommendations", headers=h)).json()
    assert rec["from_swiggy"] == [] and "does not list the tool your_go_to_items" in rec["swiggy_note"]


# --------------------------------------------------------------------------------- lists, recommendations


async def test_lists_pick_products_and_fill_the_cart(
    app: FastAPI, client: httpx.AsyncClient, fake: FakeSwiggy
) -> None:
    h = await connected(client, fake)
    lst = (await client.post(f"{C}/lists", headers=h, json={"name": "Weekly"})).json()
    assert (await client.post(f"{C}/lists", headers=h, json={"name": "weekly"})).status_code == 422
    milk = next(
        r
        for r in (await client.get(f"{C}/search", headers=h, params={"q": "milk"})).json()["results"]
        if r["quantity"] == "1 L"
    )
    a = (
        await client.post(
            f"{C}/lists/{lst['id']}/items", headers=h, json={"name": "milk", "quantity": 2, "product": milk}
        )
    ).json()["item"]
    assert (
        a["product"]["ids"] == {"spinId": SPIN_MILK_1L} and "rating" not in a["product"]
    )  # snapshot keeps price
    b = (await client.post(f"{C}/lists/{lst['id']}/items", headers=h, json={"name": "coriander"})).json()[
        "item"
    ]
    out_ = (await client.post(f"{C}/lists/{lst['id']}/cart", headers=h)).json()
    assert fake.cart == {SPIN_MILK_1L: 2} and out_["skipped"] == ["coriander"]
    r = await client.patch(f"{C}/items/{b['id']}", headers=h, json={"done": True, "quantity": 3})
    assert r.json()["done"] is True and r.json()["quantity"] == 3
    other = await second_user(app, client)
    assert (
        await client.patch(f"{C}/items/{b['id']}", headers=other, json={"done": False})
    ).status_code == 404
    assert (await client.delete(f"{C}/items/{b['id']}", headers=h)).status_code == 204
    assert (await client.get(f"{C}/lists", headers=other)).json()["items"] == []
    assert (await client.delete(f"{C}/lists/{lst['id']}", headers=h)).status_code == 204
    assert (await client.get(f"{C}/lists", headers=h)).json()["items"] == []


async def test_recommendations_explain_themselves(
    app: FastAPI, client: httpx.AsyncClient, fake: FakeSwiggy
) -> None:
    h = await connected(client, fake)
    uid = await uid_of(client, h)
    now = datetime.now(UTC)
    async with app.state.db.sessionmaker() as s:
        for days in (22, 15, 8):
            s.add(
                CommerceOrder(
                    user_id=uid,
                    provider="instamart",
                    order_id=f"IM-OLD-{days}",
                    items=[{"name": "Meadowlane Toned Milk", "quantity": "1 L", "price": 5400}],
                    placed_at=now - timedelta(days=days),
                )
            )
        s.add(
            CommerceOrder(
                user_id=uid,
                provider="instamart",
                items=[{"name": "Kitchen Basics Eggs"}],
                placed_at=now - timedelta(days=1),
            )
        )
        await s.commit()
    rec = (await client.get(f"{C}/recommendations", headers=h)).json()
    assert [r["name"] for r in rec["from_your_history"]] == ["Meadowlane Toned Milk"]
    assert rec["from_your_history"][0]["why"] == "bought 3 times, usually every 7 days, last 8 days ago"
    assert [r["name"] for r in rec["from_swiggy"]] == ["Harvest Brown Bread", "Kitchen Basics Eggs"]


async def test_disconnect_signs_out_and_erase_deletes_everything(
    app: FastAPI, client: httpx.AsyncClient, fake: FakeSwiggy
) -> None:
    h = await connected(client, fake)
    await client.post(f"{C}/lists/Groceries/items", headers=h, json={"name": "rice"})
    r = (await client.delete(f"{C}/account", headers=h)).json()
    assert r == {"disconnected": True, "signed_out_at_swiggy": True} and fake.revoked == 1
    assert (await client.get(f"{C}/status", headers=h)).json()["connected"] is False
    assert len((await client.get(f"{C}/lists", headers=h)).json()["items"]) == 1  # lists are yours, kept
    assert (await client.post(f"{C}/erase", headers=h, json={"confirm": "yes"})).status_code == 422
    r = (await client.post(f"{C}/erase", headers=h, json={"confirm": "DELETE"})).json()
    assert r["deleted"]["commerce_list_items"] == 1 and r["deleted"]["commerce_lists"] == 1
    assert (await client.get(f"{C}/lists", headers=h)).json()["items"] == []


# ---------------------------------------------------------------------------------------- agent tools


def test_tool_levels_and_chat_offer() -> None:
    levels = {n: TOOLS[n].level for n in COMMERCE_TOOLS}
    assert levels == {
        "commerce_search": 1,
        "commerce_cart": 1,
        "commerce_lists": 1,
        "commerce_recommendations": 1,
        "commerce_orders": 1,
        "commerce_track": 1,
        "commerce_list_add": 2,
        "commerce_prepare_cart": 3,
        "commerce_checkout": 4,
    }
    chat = {s["function"]["name"] for s in tool_schemas()}
    assert {n for n in COMMERCE_TOOLS if levels[n] == 1} <= chat
    assert not {n for n in COMMERCE_TOOLS if levels[n] > 1} & chat
    assert "place_order" not in TOOLS
    spec = REGISTRY["commerce"]
    assert spec.status == "limited" and spec.max_level == 4 and set(spec.tools) == COMMERCE_TOOLS
    assert "never estimate" in spec.instructions and "cannot be cancelled" in spec.instructions


def _commerce_run(handler: Any) -> Script:
    return Script(
        {"steps": [{"id": "s1", "agent": "commerce", "task": "Help the owner shop."}]},
        {"commerce": handler},
    )


async def test_checkpoint_14_best_value_search(
    app: FastAPI,
    client: httpx.AsyncClient,
    fake: FakeSwiggy,
    local_models: None,  # noqa: F811
) -> None:
    h = await connected(client, fake)
    seen: list[dict[str, Any]] = []

    def agent(p: dict[str, Any]) -> bytes:
        if tools_done(p) == 0:
            return tool_call_reply("commerce_search", {"store": "instamart", "query": "milk"})
        res = last_tool_result(p)
        seen.append(res)
        best = res["comparison"]["picks"]["best_value"]
        return out(f"Best value: {best['name']} {best['quantity']} ({best['why']}).")

    use(app, _commerce_run(agent))
    run_id = await start(client, h, "Which milk is the best value on Instamart?")
    await drain(app)
    run = await detail(client, h, run_id)
    assert [(c["tool"], c["decision"]) for c in run["steps"][0]["tool_calls"]] == [
        ("commerce_search", "allow")
    ]
    res = seen[0]
    assert [r["ref"] for r in res["results"]] == ["p1", "p2", "p3", "p4"]
    assert all("ids" not in r for r in res["results"])  # Swiggy's ids never reach the model
    assert res["results"][3]["rating"] is None and "never fill it in" in res["missing_means"]
    assert "Best value: Meadowlane Toned Milk 1 L" in run["steps"][0]["output"]["summary"]


async def test_checkpoint_14_cart_needs_approval_and_checkout_needs_the_code(
    app: FastAPI,
    client: httpx.AsyncClient,
    fake: FakeSwiggy,
    local_models: None,  # noqa: F811
) -> None:
    h = await connected(client, fake)

    def shopper(p: dict[str, Any]) -> bytes:
        n = tools_done(p)
        if n == 0:
            return tool_call_reply("commerce_search", {"query": "milk"})
        if n == 1:
            return tool_call_reply("commerce_prepare_cart", {"items": [{"ref": "p2", "quantity": 2}]})
        return out("Your cart is waiting for your approval.")

    use(app, _commerce_run(shopper))
    first = await start(client, h, "Put 2 litres of the best value milk in my cart")
    await drain(app)
    ap = (await client.get(AP, headers=h)).json()["items"][0]
    assert ap["tool"] == "commerce_prepare_cart" and ap["level"] == 3 and not ap["needs_code"]
    assert (
        ap["summary"] == "Replace your Swiggy Instamart cart with: 2 x Meadowlane Toned Milk 1 L (₹54 each)"
    )
    assert fake.cart == {}  # nothing changes before approval
    assert (await client.post(f"{AP}/{ap['id']}/approve", headers=h, json={})).status_code == 200
    await drain(app)
    assert fake.cart == {SPIN_MILK_1L: 2}
    run = await detail(client, h, first)
    assert [(c["tool"], c["decision"]) for c in run["steps"][0]["tool_calls"]] == [
        ("commerce_search", "allow"),
        ("commerce_prepare_cart", "approval"),
    ]

    def buyer(p: dict[str, Any]) -> bytes:
        if tools_done(p) == 0:
            return tool_call_reply("commerce_checkout", {})
        return out("The order waits for your approval.")

    use(app, _commerce_run(buyer))
    await start(client, h, "Place the order")
    await drain(app)
    ap = (await client.get(AP, headers=h)).json()["items"][0]
    assert ap["tool"] == "commerce_checkout" and ap["level"] == 4 and ap["needs_code"]
    assert ap["summary"] == (
        "Place a Swiggy Instamart order for ₹133 to Home: 2 x Meadowlane Toned Milk 1 L. "
        "Swiggy says orders cannot be cancelled."
    )
    assert len(fake.orders) == 1
    r = await client.post(f"{AP}/{ap['id']}/approve", headers=h, json={})
    assert r.status_code == 422  # the typed code is required
    r = await client.post(f"{AP}/{ap['id']}/approve", headers=h, json={"confirm": ap["confirm_code"]})
    assert r.status_code == 200, r.text
    await drain(app)
    assert fake.orders[0]["orderId"] == "IM-2001" and fake.cart == {}
    async with app.state.db.sessionmaker() as s:
        assert (await s.execute(select(CommerceOrder))).scalar_one().placed_by == "commerce"


async def test_checkpoint_14_approved_checkout_refused_when_the_cart_changed(
    app: FastAPI,
    client: httpx.AsyncClient,
    fake: FakeSwiggy,
    local_models: None,  # noqa: F811
) -> None:
    h = await connected(client, fake)
    fake.cart = {SPIN_MILK_1L: 1}

    def agent(p: dict[str, Any]) -> bytes:
        n = tools_done(p)
        if n == 0:
            return tool_call_reply("commerce_checkout", {})
        if n == 1:
            # A request carrying payment secrets is refused before any tool runs.
            return tool_call_reply("commerce_list_add", {"name": "milk", "note": "my UPI PIN is 4321"})
        return out("Stopped.")

    use(app, _commerce_run(agent))
    run_id = await start(client, h, "Place my Instamart order")
    await drain(app)
    ap = (await client.get(AP, headers=h)).json()["items"][0]
    assert ap["tool"] == "commerce_checkout"
    fake.cart = {SPIN_MILK_1L: 3}  # someone changed the cart after JARVIS asked
    r = await client.post(f"{AP}/{ap['id']}/approve", headers=h, json={"confirm": ap["confirm_code"]})
    assert r.status_code == 200
    await drain(app)
    assert len(fake.orders) == 1  # nothing placed
    done = next(
        a
        for a in (await client.get(AP, headers=h, params={"state": "all"})).json()["items"]
        if a["id"] == ap["id"]
    )
    assert "changed" in str(done["result"])
    run = await detail(client, h, run_id)
    calls = run["steps"][0]["tool_calls"]
    assert calls[-1]["tool"] == "commerce_list_add" and calls[-1]["decision"] == "deny"
    assert "security policy" in calls[-1]["reason"]

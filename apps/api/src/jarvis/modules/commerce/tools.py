"""Commerce tools for the Commerce Agent and (read-only ones) chat (ADR 0015).

L1 read live from Swiggy or local lists; L2 add to a shopping list; L3 change the Swiggy cart (approval);
L4 place an order (approval plus a typed code), bound to the exact cart and total that were approved.
"""

from __future__ import annotations

from typing import Any

from jarvis.core.errors import JarvisError
from jarvis.modules.commerce import service as svc
from jarvis.modules.llm import tools as llm

_TEXT = {"type": "string"}
_STORE = {"type": "string", "enum": ["instamart", "food"], "description": "instamart (groceries) or food"}
_AMOUNTS = "paise (divide by 100 for rupees)"


def _s(a: dict[str, Any], key: str, n: int = 80) -> str:
    return str(a.get(key) or "")[:n].strip()


def _store(a: dict[str, Any]) -> str:
    return _s(a, "store", 20) or "instamart"


async def _guard(fn: Any) -> dict[str, Any]:
    try:
        out = await fn()
        return out if isinstance(out, dict) else {"items": out}
    except JarvisError as exc:
        return {"error": exc.detail}


def _inr(paise: Any) -> str:
    if not isinstance(paise, int):
        return "an unknown amount"
    from jarvis.modules.finance.service import inr

    return inr(paise)


_ROW = (
    "name",
    "brand",
    "price",
    "mrp",
    "discount_percent",
    "quantity",
    "unit_price",
    "rating",
    "reviews",
    "available",
)


async def _search(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        out = await svc.search(ctx.session, svc.settings(), ctx.user_id, _store(a), _s(a, "query"))
        return {
            "store": out["store_name"],
            "query": out["query"],
            "results": [
                {"ref": ref, **{k: r.get(k) for k in _ROW}}
                for ref, r in zip(
                    svc.remember(ctx.user_id, out["store"], out["results"][:15]), out["results"], strict=False
                )
            ],
            "comparison": out["comparison"],
            "fetched_at": out["fetched_at"],
            "amounts_are": _AMOUNTS,
            "untrusted": out["untrusted"],
            "missing_means": "Swiggy did not give that field; never fill it in.",
        }

    return await _guard(go)


async def _cart(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        out = await svc.cart(ctx.session, svc.settings(), ctx.user_id, _store(a))
        return {
            "store": out["store_name"],
            "items": [{k: r.get(k) for k in ("name", "quantity", "price")} for r in out["items"]],
            "total": out["total"],
            "fetched_at": out["fetched_at"],
            "amounts_are": _AMOUNTS,
        }

    return await _guard(go)


async def _lists(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        return {"lists": await svc.lists(ctx.session, ctx.user_id)}

    return await _guard(go)


async def _recs(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        out = await svc.recommendations(ctx.session, svc.settings(), ctx.user_id)
        out["from_swiggy"] = [
            {k: r.get(k) for k in ("name", "price", "quantity")} for r in out["from_swiggy"]
        ]
        out["amounts_are"] = _AMOUNTS
        return out

    return await _guard(go)


async def _orders(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        out: dict[str, Any] = {"placed_through_jarvis": await svc.jarvis_orders(ctx.session, ctx.user_id)}
        if a.get("store"):
            out["swiggy_history"] = await svc.history(ctx.session, svc.settings(), ctx.user_id, _store(a))
        out["amounts_are"] = _AMOUNTS
        return out

    return await _guard(go)


async def _track(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        return await svc.track(ctx.session, svc.settings(), ctx.user_id, _store(a), _s(a, "order_id", 120))

    return await _guard(go)


async def _list_add(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        try:
            qty = int(a.get("quantity") or 1)
        except (TypeError, ValueError):
            qty = 1
        return await svc.add_item(
            ctx.session,
            ctx.user_id,
            list_ref=_s(a, "list", 60) or "Groceries",
            name=_s(a, "name", 120),
            quantity=qty,
            note=_s(a, "note", 200) or None,
            actor=ctx.actor,
        )

    return await _guard(go)


def _picks(a: dict[str, Any]) -> list[dict[str, Any]]:
    return [it for it in (a.get("items") or [])[:40] if isinstance(it, dict) and it.get("ref")]


async def _prepare_assess(ctx: llm.ToolContext, a: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """L3. Resolve the refs from the agent's last search into the real products and bind them."""
    try:
        wanted = svc.resolve(ctx.user_id, _store(a), _picks(a))
    except JarvisError as exc:
        return 3, {**a, "_refused": exc.detail}
    if not wanted:
        return 3, {**a, "_refused": "Choose at least one product from the last search."}
    return 3, {**a, "_wanted": wanted}


async def _prepare(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        if a.get("_refused"):
            raise svc.CommerceRefused(str(a["_refused"]))
        wanted = a.get("_wanted")
        if not isinstance(wanted, list) or not wanted:
            raise svc.CommerceRefused("Changing the cart needs the owner's approval of specific products.")
        out = await svc.prepare_cart(
            ctx.session, svc.settings(), ctx.user_id, _store(a), wanted, actor=ctx.actor
        )
        return {
            "cart": [{k: r.get(k) for k in ("name", "quantity", "price")} for r in out["items"]],
            "total": out["total"],
            "amounts_are": _AMOUNTS,
            "next_step": "The owner reviews the cart; placing the order needs their separate confirmation.",
        }

    return await _guard(go)


def _prepare_summary(a: dict[str, Any]) -> str:
    raw = a.get("_wanted")
    wanted: list[dict[str, Any]] = raw if isinstance(raw, list) else []
    items = ", ".join(
        f"{w['quantity']} x {w['name']}"
        + (f" {w['pack']}" if w.get("pack") else "")
        + (f" ({_inr(w.get('price'))} each)" if isinstance(w.get("price"), int) else "")
        for w in wanted[:8]
    )
    store = "Swiggy Food" if _store(a) == "food" else "Swiggy Instamart"
    return f"Replace your {store} cart with: {items or 'the chosen products'}"


async def _checkout_assess(ctx: llm.ToolContext, a: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """Always L4. Bind the cart's fingerprint, total and items so the approval covers exactly this cart."""
    try:
        cart = await svc.cart(ctx.session, svc.settings(), ctx.user_id, _store(a))
    except JarvisError as exc:
        return 4, {**a, "_refused": exc.detail}
    bound = {
        **a,
        "_fingerprint": cart["fingerprint"],
        "_total": cart["total"],
        "_items": [
            (f"{r['count']} x " if r.get("count") else "")
            + f"{r.get('name') or ''} {r.get('quantity') or ''}".strip()[:80]
            for r in cart["items"][:10]
        ],
        "_address": cart["address_label"] or "",
    }
    if not cart["items"]:
        bound["_refused"] = "The cart is empty."
    return 4, bound


def _checkout_summary(a: dict[str, Any]) -> str:
    store = "Swiggy Food" if _store(a) == "food" else "Swiggy Instamart"
    items = "; ".join(a.get("_items") or []) or "the current cart"
    to = f" to {a['_address']}" if a.get("_address") else ""
    return (
        f"Place a {store} order for {_inr(a.get('_total'))}{to}: {items}. "
        "Swiggy says orders cannot be cancelled."
    )


async def _checkout(ctx: llm.ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        if a.get("_refused"):
            raise svc.CommerceRefused(str(a["_refused"]))
        if not a.get("_fingerprint"):
            raise svc.CommerceRefused("Placing an order needs the owner's approval of a specific cart.")
        return await svc.checkout(
            ctx.session,
            svc.settings(),
            ctx.user_id,
            _store(a),
            fingerprint=str(a["_fingerprint"]),
            actor=ctx.actor,
        )

    return await _guard(go)


def commerce_tools() -> list[llm.Tool]:
    item = {
        "type": "object",
        "properties": {
            "ref": {"type": "string", "description": "a product ref from the last commerce_search, e.g. p2"},
            "quantity": {"type": "integer", "minimum": 1, "maximum": 20},
        },
        "required": ["ref"],
    }
    return [
        llm.Tool(
            "commerce_search",
            "Search Swiggy Instamart or Swiggy Food live and compare price, pack size, unit price, rating, "
            "reviews, "
            "availability and discount. Only shows what Swiggy returned.",
            {"type": "object", "properties": {"store": _STORE, "query": _TEXT}, "required": ["query"]},
            1,
            _search,
        ),
        llm.Tool(
            "commerce_cart",
            "Show the current Swiggy cart and its total, fetched live.",
            {"type": "object", "properties": {"store": _STORE}},
            1,
            _cart,
        ),
        llm.Tool(
            "commerce_lists",
            "Show the owner's shopping lists.",
            {"type": "object", "properties": {}},
            1,
            _lists,
        ),
        llm.Tool(
            "commerce_recommendations",
            "Suggest items the owner may be due to buy again, with reasons from their own history, plus "
            "Swiggy's "
            "go-to items.",
            {"type": "object", "properties": {}},
            1,
            _recs,
        ),
        llm.Tool(
            "commerce_orders",
            "Orders placed through JARVIS, and Swiggy's order history for a store when store is given.",
            {"type": "object", "properties": {"store": _STORE}},
            1,
            _orders,
        ),
        llm.Tool(
            "commerce_track",
            "Track a Swiggy order by its order id.",
            {"type": "object", "properties": {"store": _STORE, "order_id": _TEXT}, "required": ["order_id"]},
            1,
            _track,
        ),
        llm.Tool(
            "commerce_list_add",
            "Add an item to a shopping list (created if missing; default list Groceries).",
            {
                "type": "object",
                "properties": {
                    "list": _TEXT,
                    "name": _TEXT,
                    "quantity": {"type": "integer", "minimum": 1, "maximum": 50},
                    "note": _TEXT,
                },
                "required": ["name"],
            },
            2,
            _list_add,
            summarize=lambda a: (
                f"Add {a.get('quantity') or 1} x “{_s(a, 'name')}” to the list "
                f"“{_s(a, 'list', 60) or 'Groceries'}”"
            ),
        ),
        llm.Tool(
            "commerce_prepare_cart",
            "Replace the Swiggy cart with products from the last commerce_search (by ref). Needs the owner's "
            "approval. Does "
            "not place an order.",
            {
                "type": "object",
                "properties": {"store": _STORE, "items": {"type": "array", "items": item, "maxItems": 40}},
                "required": ["items"],
            },
            3,
            _prepare,
            summarize=_prepare_summary,
            assess=_prepare_assess,
        ),
        llm.Tool(
            "commerce_checkout",
            "Place the order for the current Swiggy cart. Needs the owner's approval and typed code for the "
            "exact "
            "cart and total; refused if the cart changes. Orders cannot be cancelled.",
            {"type": "object", "properties": {"store": _STORE}},
            4,
            _checkout,
            summarize=_checkout_summary,
            assess=_checkout_assess,
        ),
    ]

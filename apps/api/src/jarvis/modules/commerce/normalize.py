"""Turn whatever product data Swiggy returns into rows JARVIS can compare, inventing nothing (ADR 0015).

Swiggy does not publish its result shapes, so fields are looked up by common names. A field that is not found
stays None and is shown as "not given". Prices are kept in paise. Comparisons only use fields that are present
and say how they were made.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

NAME = ("name", "displayName", "display_name", "title", "productName", "product_name", "itemName")
PRICE = (
    "offerPrice",
    "offer_price",
    "sellingPrice",
    "selling_price",
    "finalPrice",
    "final_price",
    "discountedPrice",
    "price",
    "storePrice",
)
MRP = ("mrp", "MRP", "originalPrice", "original_price", "markedPrice", "marked_price", "listPrice")
QUANTITY = ("quantity", "packSize", "pack_size", "weight", "unit", "size", "quantityDescription", "variant")
RATING = ("rating", "avgRating", "avg_rating", "averageRating", "ratingValue", "stars")
REVIEWS = (
    "ratingCount",
    "rating_count",
    "reviewCount",
    "review_count",
    "totalRatings",
    "ratingsCount",
    "reviews",
)
AVAILABLE = ("available", "inStock", "in_stock", "isAvailable", "is_available", "availability", "stockStatus")
BRAND = ("brand", "brandName", "brand_name")
COUNT = ("count", "cartQuantity", "cart_quantity", "qty", "itemCount", "units")
ID_HINT = re.compile(r"(^id$|Id$|_id$|ID$)")
VARIANTS = ("variants", "variations", "skus", "options")

_NUMBER = re.compile(r"(\d+(?:[.,]\d+)?)")
_QTY = re.compile(
    r"(?:(\d+)\s*[x\u00d7]\s*)?(\d+(?:\.\d+)?)\s*(kg|kgs|g|gm|gms|gram|grams|l|ltr|litre|liter|ml|pc|pcs|piece|pieces|"
    r"pack|packs|unit|units|n)\b",
    re.I,
)
_UNITS = {
    "kg": ("g", 1000),
    "kgs": ("g", 1000),
    "g": ("g", 1),
    "gm": ("g", 1),
    "gms": ("g", 1),
    "gram": ("g", 1),
    "grams": ("g", 1),
    "l": ("ml", 1000),
    "ltr": ("ml", 1000),
    "litre": ("ml", 1000),
    "liter": ("ml", 1000),
    "ml": ("ml", 1),
}


def _first(d: dict[str, Any], keys: tuple[str, ...]) -> Any:
    for k in keys:
        v = d.get(k)
        if v not in (None, "", [], {}):
            return v
    return None


def to_paise(value: Any) -> int | None:
    """Rupees (number or "₹1,234.50" text) to paise; dicts such as {"value": 45} are read too."""
    if isinstance(value, dict):
        if "paise" in value:
            try:
                return int(value["paise"])
            except (TypeError, ValueError):
                return None
        value = _first(value, ("value", "amount", "price", "units"))
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int | float):
        try:
            return int((Decimal(str(value)) * 100).quantize(Decimal(1)))
        except InvalidOperation:
            return None
    m = _NUMBER.search(str(value).replace(",", ""))
    if not m:
        return None
    try:
        return int((Decimal(m.group(1)) * 100).quantize(Decimal(1)))
    except InvalidOperation:
        return None


def _rating(v: Any) -> float | None:
    if isinstance(v, dict):
        v = _first(v, ("value", "average", "avg", "rating"))
    try:
        r = float(str(v).split("/")[0])
    except (TypeError, ValueError):
        return None
    return round(r, 1) if 0 <= r <= 5 else None


def _count(v: Any) -> int | None:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, int):
        return v if v >= 0 else None
    text = str(v).lower().replace(",", "").replace("+", "").strip()
    m = re.match(r"(\d+(?:\.\d+)?)\s*(k|l|lakh)?", text)
    if not m:
        return None
    n = float(m.group(1))
    mult = {"k": 1_000, "l": 100_000, "lakh": 100_000}.get(m.group(2) or "", 1)
    return int(n * mult)


def _available(v: Any) -> bool | None:
    if isinstance(v, bool):
        return v
    if v is None:
        return None
    text = str(v).strip().lower()
    if text in {"in_stock", "instock", "in stock", "available", "true", "yes"}:
        return True
    if text in {"out_of_stock", "outofstock", "out of stock", "unavailable", "sold out", "false", "no"}:
        return False
    return None


def parse_quantity(text: str | None) -> dict[str, Any] | None:
    """ "2 x 200 g" → {"amount": 400, "unit": "g"}; "6 pcs" → {"amount": 6, "unit": "piece"}."""
    if not text:
        return None
    m = _QTY.search(str(text))
    if not m:
        return None
    count = int(m.group(1)) if m.group(1) else 1
    amount = float(m.group(2)) * count
    unit = m.group(3).lower()
    if unit in _UNITS:
        base, factor = _UNITS[unit]
        return {"amount": amount * factor, "unit": base}
    return {"amount": amount, "unit": "piece"}


def unit_price(price: int | None, qty: dict[str, Any] | None) -> dict[str, Any] | None:
    """Price per 100 g, per 100 ml or per piece, in paise."""
    if price is None or not qty or not qty.get("amount"):
        return None
    per = {"g": 100, "ml": 100, "piece": 1}[qty["unit"]]
    value = round(price * per / qty["amount"])
    label = {"g": "per 100 g", "ml": "per 100 ml", "piece": "per piece"}[qty["unit"]]
    return {"paise": value, "per": label, "unit": qty["unit"]}


def _ids(d: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in d.items() if ID_HINT.search(k) and isinstance(v, str | int) and str(v)}


def product(
    raw: dict[str, Any], *, provider: str, fetched_at: str, parent: dict[str, Any] | None = None
) -> dict[str, Any]:
    """One comparable product row. `parent` gives the product's name and brand when `raw` is a variant."""
    base = parent or {}
    name = _first(raw, NAME) or _first(base, NAME)
    price = to_paise(_first(raw, PRICE))
    mrp = to_paise(_first(raw, MRP))
    qty_text = _first(raw, QUANTITY)
    if isinstance(qty_text, dict):
        qty_text = " ".join(str(v) for v in qty_text.values())
    qty = parse_quantity(str(qty_text)) if qty_text is not None else None
    discount = None
    if price is not None and mrp and mrp > price:
        discount = round((mrp - price) * 100 / mrp)
    return {
        "provider": provider,
        "name": str(name)[:160] if name else None,
        "brand": (str(_first(raw, BRAND) or _first(base, BRAND) or "")[:60] or None),
        "price": price,
        "mrp": mrp,
        "discount_percent": discount,
        "quantity": str(qty_text)[:40] if qty_text is not None else None,
        "unit_price": unit_price(price, qty),
        "rating": _rating(_first(raw, RATING) if _first(raw, RATING) is not None else _first(base, RATING)),
        "reviews": _count(
            _first(raw, REVIEWS) if _first(raw, REVIEWS) is not None else _first(base, REVIEWS)
        ),
        "available": _available(_first(raw, AVAILABLE)),
        "count": _count(_first(raw, COUNT)),
        "ids": {**_ids(base), **_ids(raw)},
        "fetched_at": fetched_at,
    }


def _looks_like_product(d: dict[str, Any]) -> bool:
    return bool(_first(d, NAME)) and (
        _first(d, PRICE) is not None or any(isinstance(d.get(v), list) for v in VARIANTS)
    )


def products(data: Any, *, provider: str, limit: int = 40) -> list[dict[str, Any]]:
    """Every product found anywhere in a tool result, variants flattened (each pack size is its own row)."""
    fetched = datetime.now(UTC).isoformat(timespec="seconds")
    out: list[dict[str, Any]] = []

    def walk(node: Any, depth: int) -> None:
        if len(out) >= limit or depth > 6:
            return
        if isinstance(node, list):
            for x in node:
                walk(x, depth + 1)
            return
        if not isinstance(node, dict):
            return
        if _looks_like_product(node):
            variants = next((node[v] for v in VARIANTS if isinstance(node.get(v), list) and node[v]), None)
            if variants:
                for var in variants:
                    if isinstance(var, dict) and len(out) < limit:
                        out.append(product(var, provider=provider, fetched_at=fetched, parent=node))
            else:
                out.append(product(node, provider=provider, fetched_at=fetched))
            return
        for v in node.values():
            walk(v, depth + 1)

    walk(data, 0)
    return out


def compare(rows: list[dict[str, Any]], *, min_reviews: int = 20) -> dict[str, Any]:
    """Picks with reasons, from the fields Swiggy gave. Nothing is picked on a field no row has."""
    picks: dict[str, Any] = {}
    available = [r for r in rows if r.get("available") is not False]
    priced = [r for r in available if r.get("price") is not None]
    if priced:
        cheapest = min(priced, key=lambda r: r["price"])
        picks["lowest_price"] = {
            "name": cheapest["name"],
            "why": "lowest price among items not marked out of stock",
        }
    by_unit: dict[str, list[dict[str, Any]]] = {}
    for r in available:
        if r.get("unit_price"):
            by_unit.setdefault(r["unit_price"]["unit"], []).append(r)
    if by_unit:
        _unit, group = max(by_unit.items(), key=lambda kv: len(kv[1]))
        best = min(group, key=lambda r: r["unit_price"]["paise"])
        picks["best_value"] = {
            "name": best["name"],
            "quantity": best["quantity"],
            "why": f"lowest price {best['unit_price']['per']} among {len(group)} comparable pack sizes",
        }
    rated = [r for r in available if r.get("rating") is not None and (r.get("reviews") or 0) >= min_reviews]
    if rated:
        top = max(rated, key=lambda r: (r["rating"], r["reviews"] or 0))
        picks["best_rated"] = {
            "name": top["name"],
            "why": f"highest rating ({top['rating']}) with at least {min_reviews} reviews",
        }
    discounted = [r for r in available if r.get("discount_percent")]
    if discounted:
        d = max(discounted, key=lambda r: r["discount_percent"])
        picks["biggest_discount"] = {"name": d["name"], "why": f"{d['discount_percent']}% below MRP"}
    missing = [
        label
        for label, key in (
            ("price", "price"),
            ("pack size", "quantity"),
            ("rating", "rating"),
            ("review count", "reviews"),
            ("availability", "available"),
            ("MRP", "mrp"),
        )
        if rows and all(r.get(key) is None for r in rows)
    ]
    return {
        "picks": picks,
        "not_given": missing,
        "note": "Computed by JARVIS from what Swiggy returned; fields Swiggy did not give are left out.",
    }


ITEM_ID = (
    "spinId",
    "spin_id",
    "skuId",
    "sku_id",
    "variantId",
    "variant_id",
    "productId",
    "product_id",
    "itemId",
    "item_id",
    "id",
)
ITEM_QTY = ("quantity", "qty", "count")


def cart_items(tool: dict[str, Any], wanted: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    """(property, items) for a cart tool, shaped like its schema's item objects. `wanted` rows carry the
    product's
        `ids` (as Swiggy named them) and a quantity."""
    from jarvis.modules.commerce.mcp import SYNONYMS, SchemaMismatch

    props: dict[str, Any] = (tool.get("inputSchema") or {}).get("properties") or {}
    key = next((k for k in SYNONYMS["items"] if k in props), None)
    if key is None:
        raise SchemaMismatch(
            f"Swiggy's {tool.get('name')} does not take a list of items JARVIS understands.", 422
        )
    item_schema = (props[key].get("items") or {}) if isinstance(props[key], dict) else {}
    iprops: dict[str, Any] = item_schema.get("properties") or {}
    required = [str(r) for r in item_schema.get("required") or []]
    out: list[dict[str, Any]] = []
    for w in wanted:
        ids: dict[str, Any] = w.get("ids") or {}
        item: dict[str, Any] = {}
        for name in iprops:
            if name in ids:
                item[name] = ids[name]
        if not any(n in item for n in ITEM_ID if n in iprops):
            for n in ITEM_ID:
                if n in iprops and n not in item:
                    found = next((ids[k] for k in ITEM_ID if k in ids), None)
                    if found is not None:
                        item[n] = found
                    break
        qty_key = next((n for n in ITEM_QTY if n in iprops), None)
        if qty_key:
            item[qty_key] = int(w.get("quantity") or 1)
        missing = [r for r in required if r not in item]
        if missing:
            raise SchemaMismatch(
                f"Swiggy's {tool.get('name')} needs {', '.join(missing)} for “{w.get('name')}”, which the "
                "search "
                "result did not include.",
                422,
            )
        out.append(item)
    return key, out


TOTAL = (
    "toPay",
    "to_pay",
    "grandTotal",
    "grand_total",
    "totalAmount",
    "total_amount",
    "finalAmount",
    "total",
    "billTotal",
    "amount",
)


def bill_total(data: Any) -> int | None:
    """The amount to pay in a cart or bill result, looked up by common names (depth-first, first match)."""

    def walk(node: Any, depth: int) -> int | None:
        if depth > 5:
            return None
        if isinstance(node, dict):
            for k in TOTAL:
                if k in node and not isinstance(node[k], list):
                    value = to_paise(node[k])
                    if value is not None:
                        return value
            for v in node.values():
                found = walk(v, depth + 1)
                if found is not None:
                    return found
        elif isinstance(node, list):
            for v in node:
                found = walk(v, depth + 1)
                if found is not None:
                    return found
        return None

    return walk(data, 0)


ORDER_ID = ("orderId", "order_id", "orderID", "id")
STATUS = ("status", "orderStatus", "order_status", "state", "deliveryStatus")


def order_id_of(data: Any) -> str | None:
    if isinstance(data, dict):
        for k in ORDER_ID:
            if isinstance(data.get(k), str | int) and str(data[k]):
                return str(data[k])[:120]
        for v in data.values():
            if isinstance(v, dict):
                found = order_id_of(v)
                if found:
                    return found
    return None


def status_of(data: Any) -> str | None:
    if isinstance(data, dict):
        for k in STATUS:
            if isinstance(data.get(k), str) and data[k]:
                return str(data[k])[:40]
        for v in data.values():
            if isinstance(v, dict):
                found = status_of(v)
                if found:
                    return found
    return None

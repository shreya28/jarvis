"""TEST ONLY: a local stand-in for Swiggy's MCP servers and their OAuth 2.1 endpoints (ADR 0015).

It implements the documented parts JARVIS uses: authorisation-server metadata, dynamic client registration,
authorisation code + PKCE (S256), token and refresh, logout, and MCP over Streamable HTTP (initialize,
tools/list, tools/call, Mcp-Session-Id, JSON and SSE answers) at /im and /food. Tool NAMES match Swiggy's
documentation; their input SCHEMAS and every product, price, address and order are INVENTED, because
Swiggy does not publish them. It proves JARVIS's side only; it is not Swiggy.

The authorise endpoint signs the test user in at once (no phone number or OTP is ever involved).
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

SPIN_MILK_500 = "8800120034567"  # long numeric ids, like many real catalogues use
SPIN_MILK_1L = "8800120034568"


def _s(t: str) -> dict[str, Any]:
    return {"type": t}


def _obj(props: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": required or []}


ITEMS_SCHEMA = {
    "type": "array",
    "items": _obj({"spinId": _s("string"), "quantity": _s("integer")}, ["spinId", "quantity"]),
}
FOOD_ITEMS_SCHEMA = {
    "type": "array",
    "items": _obj(
        {"itemId": _s("string"), "restaurantId": _s("string"), "quantity": _s("integer")},
        ["itemId", "restaurantId", "quantity"],
    ),
}

IM_TOOLS = [
    ("get_addresses", "List saved delivery addresses.", _obj({"page": _s("integer")})),
    ("create_address", "Add an address.", _obj({"address": _s("string")}, ["address"])),
    ("delete_address", "Delete an address.", _obj({"addressId": _s("string")}, ["addressId"])),
    (
        "search_products",
        "Returns products with variants (e.g., different pack sizes, quantities).",
        _obj({"query": _s("string"), "addressId": _s("string")}, ["query", "addressId"]),
    ),
    ("your_go_to_items", "Items you order often.", _obj({"addressId": _s("string")}, ["addressId"])),
    ("get_cart", "Cart items and bill breakdown.", _obj({"addressId": _s("string")})),
    (
        "update_cart",
        "Supply the complete desired grocery item list.",
        _obj({"addressId": _s("string"), "items": ITEMS_SCHEMA}, ["addressId", "items"]),
    ),
    ("clear_cart", "Empty the cart.", _obj({})),
    ("get_payment_options", "Payment options.", _obj({})),
    ("check_payment_status", "Poll an in-flight payment.", _obj({"orderId": _s("string")}, ["orderId"])),
    (
        "confirm_order",
        "Complete an order after payment succeeds.",
        _obj({"orderId": _s("string")}, ["orderId"]),
    ),
    (
        "checkout",
        "Place and confirm a Swiggy Instamart order from the current cart.",
        _obj({"addressId": _s("string")}, ["addressId"]),
    ),
    ("track_order", "Track an order.", _obj({"orderId": _s("string")}, ["orderId"])),
    (
        "get_delivery_status",
        "Delivery status.",
        _obj({"orderId": _s("string"), "addressId": _s("string")}, ["orderId"]),
    ),
    ("get_orders", "Order history.", _obj({"page": _s("integer")})),
    ("report_error", "Report a problem.", _obj({"message": _s("string")}, ["message"])),
]

FOOD_TOOLS = [
    ("get_addresses", "List saved delivery addresses.", _obj({})),
    (
        "search_menu",
        "Search dishes.",
        _obj({"query": _s("string"), "addressId": _s("string")}, ["query", "addressId"]),
    ),
    ("search_restaurants", "Search restaurants.", _obj({"query": _s("string")}, ["query"])),
    ("get_food_cart", "Show the food cart.", _obj({"addressId": _s("string")})),
    (
        "update_food_cart",
        "Add items to food delivery cart or update cart contents.",
        _obj({"addressId": _s("string"), "items": FOOD_ITEMS_SCHEMA}, ["addressId", "items"]),
    ),
    ("flush_food_cart", "Empty the food cart.", _obj({})),
    (
        "place_food_order",
        "Place food delivery order and confirm order placement.",
        _obj({"addressId": _s("string")}, ["addressId"]),
    ),
    ("get_food_orders", "Order history.", _obj({})),
    ("track_food_order", "Track an order.", _obj({"orderId": _s("string")}, ["orderId"])),
]

ADDRESSES = [
    {"addressId": "addr-home-1", "annotation": "Home", "area": "Example Nagar, Chennai"},
    {"addressId": "addr-work-2", "annotation": "Work", "area": "Sample Park, Chennai"},
]

CATALOGUE: list[dict[str, Any]] = [
    {
        "displayName": "Meadowlane Toned Milk",
        "brand": "Meadowlane",
        "rating": 4.4,
        "ratingCount": "2.1k",
        "variants": [
            {"spinId": SPIN_MILK_500, "quantity": "500 ml", "offerPrice": 29, "mrp": 30, "inStock": True},
            {"spinId": SPIN_MILK_1L, "quantity": "1 L", "offerPrice": 54, "mrp": 60, "inStock": True},
        ],
    },
    {
        "displayName": "Sunpeak Full Cream Milk",
        "brand": "Sunpeak",
        "rating": 4.1,
        "ratingCount": 340,
        "variants": [
            {
                "spinId": "8800220011111",
                "quantity": "2 x 500 ml",
                "offerPrice": 70,
                "mrp": 70,
                "inStock": True,
            }
        ],
    },
    {
        "displayName": "Greenfield Organic Milk",
        "brand": "Greenfield",
        # no rating given: JARVIS must show "not given", never a number
        "variants": [
            {"spinId": "8800330022222", "quantity": "1 L", "offerPrice": 95, "mrp": 110, "inStock": False}
        ],
    },
    {
        "displayName": "Harvest Brown Bread",
        "brand": "Harvest",
        "rating": 4.2,
        "ratingCount": "1.2k",
        "variants": [
            {"spinId": "8800440033333", "quantity": "400 g", "offerPrice": 45, "mrp": 50, "inStock": True}
        ],
    },
    {
        "displayName": "Kitchen Basics Eggs",
        "brand": "Kitchen Basics",
        "rating": 4.5,
        "ratingCount": 980,
        "variants": [
            {"spinId": "8800550044444", "quantity": "6 pcs", "offerPrice": 48, "mrp": 54, "inStock": True}
        ],
    },
]

DISHES: list[dict[str, Any]] = [
    {
        "name": "Paneer Butter Masala",
        "restaurantName": "Example Kitchen",
        "restaurantId": "rest-101",
        "itemId": "dish-9001",
        "price": "₹249",
        "rating": "4.3",
        "ratingCount": "500+",
    },
    {
        "name": "Masala Dosa",
        "restaurantName": "Sample Tiffin Centre",
        "restaurantId": "rest-202",
        "itemId": "dish-9002",
        "price": "₹120.00",
        "rating": "4.6",
        "ratingCount": "1k+",
    },
]


def _variant(spin: str) -> tuple[dict[str, Any], dict[str, Any]] | None:
    for p in CATALOGUE:
        for v in p["variants"]:
            if v["spinId"] == spin:
                return p, v
    return None


class FakeSwiggy:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.server: ThreadingHTTPServer | None = None
        self.base = ""
        self.reset()

    def reset(self) -> None:
        with self.lock:
            self.clients: dict[str, list[str]] = {}
            self.codes: dict[str, dict[str, Any]] = {}
            self.tokens: dict[str, float] = {}  # access token → expiry (epoch)
            self.refresh: dict[str, str] = {}  # refresh token → client id
            self.sessions: set[str] = set()
            self.cart: dict[str, int] = {}
            self.food_cart: dict[str, int] = {}
            self.orders: list[dict[str, Any]] = [
                {
                    "orderId": "IM-1001",
                    "status": "DELIVERED",
                    "orderedAt": "2026-12-20T10:15:00+05:30",
                    "totalAmount": 133,
                    "items": [{"displayName": "Meadowlane Toned Milk", "quantity": "1 L", "offerPrice": 54}],
                }
            ]
            self.paid: set[str] = set()
            self.expires_in = 432000
            self.payment = "cod"  # or "upi": checkout answers PENDING_PAYMENT
            self.calls: list[tuple[str, dict[str, Any]]] = []
            self.hidden: set[str] = set()
            self.rate_limit_next = False
            self.revoked = 0

    # ------------------------------------------------------------------------------------------ helpers

    def expire_tokens(self) -> None:
        with self.lock:
            for t in self.tokens:
                self.tokens[t] = 0

    def _issue(self, client_id: str) -> dict[str, Any]:
        access, refresh = "at_" + secrets.token_urlsafe(24), "rt_" + secrets.token_urlsafe(24)
        self.tokens[access] = time.time() + self.expires_in
        self.refresh[refresh] = client_id
        return {
            "access_token": access,
            "token_type": "Bearer",
            "expires_in": self.expires_in,
            "refresh_token": refresh,
            "scope": "mcp:tools",
        }

    def _cart_view(self) -> dict[str, Any]:
        items = []
        total = 0
        for spin, qty in self.cart.items():
            found = _variant(spin)
            if not found:
                continue
            p, v = found
            items.append(
                {
                    "displayName": p["displayName"],
                    "quantity": v["quantity"],
                    "count": qty,
                    "offerPrice": v["offerPrice"],
                    "spinId": spin,
                }
            )
            total += v["offerPrice"] * qty
        fee = 25 if items else 0
        return {"items": items, "bill": {"itemTotal": total, "deliveryFee": fee, "toPay": total + fee}}

    def _food_view(self) -> dict[str, Any]:
        items, total = [], 0
        for item_id, qty in self.food_cart.items():
            d = next(x for x in DISHES if x["itemId"] == item_id)
            price = int(float(d["price"].replace("₹", "")))
            items.append({"name": d["name"], "quantity": f"{qty}", "price": d["price"], "itemId": item_id})
            total += price * qty
        return {"cartItems": items, "billing": {"grandTotal": f"₹{total + (40 if items else 0)}"}}

    # --------------------------------------------------------------------------------------------- tools

    def call(self, server: str, name: str, args: dict[str, Any]) -> tuple[Any, bool]:
        """(result, is_error)."""
        with self.lock:
            self.calls.append((f"{server}/{name}", args))
            spec = {t[0]: t[2] for t in (IM_TOOLS if server == "im" else FOOD_TOOLS)}
            if name not in spec or name in self.hidden:
                return f"Unknown tool {name}", True
            missing = [r for r in spec[name]["required"] if r not in args]
            if missing:
                return f"Missing required argument(s): {', '.join(missing)}", True
            extra = [k for k in args if k not in spec[name]["properties"]]
            if extra:
                return f"Unknown argument(s): {', '.join(extra)}", True
            if "addressId" in args and args["addressId"] not in {a["addressId"] for a in ADDRESSES}:
                return "Unknown address", True
            if name == "get_addresses":
                return {"addresses": ADDRESSES}, False
            if server == "im":
                return self._im(name, args)
            return self._food(name, args)

    def _im(self, name: str, args: dict[str, Any]) -> tuple[Any, bool]:
        if name == "search_products":
            q = str(args["query"]).lower()
            hits = [p for p in CATALOGUE if any(w in p["displayName"].lower() for w in q.split())]
            return {"data": {"products": hits, "query": args["query"]}}, False
        if name == "your_go_to_items":
            return {"items": [CATALOGUE[3], CATALOGUE[4]]}, False
        if name == "get_cart":
            return self._cart_view(), False
        if name == "update_cart":
            new: dict[str, int] = {}
            for it in args["items"]:
                if not isinstance(it, dict) or "spinId" not in it or "quantity" not in it:
                    return "Each item needs spinId and quantity", True
                if not _variant(str(it["spinId"])):
                    return f"Unknown product {it['spinId']}", True
                new[str(it["spinId"])] = int(it["quantity"])
            self.cart = new
            return self._cart_view(), False
        if name == "clear_cart":
            self.cart = {}
            return {"ok": True}, False
        if name == "checkout":
            if not self.cart:
                return "Cart is empty", True
            view = self._cart_view()
            oid = f"IM-{2000 + len(self.orders)}"
            status = "PENDING_PAYMENT" if self.payment == "upi" else "PLACED"
            self.orders.insert(
                0,
                {
                    "orderId": oid,
                    "status": status,
                    "orderedAt": "2026-12-27T12:00:00+05:30",
                    "totalAmount": view["bill"]["toPay"],
                    "items": view["items"],
                },
            )
            self.cart = {}
            return {"orderId": oid, "status": status, "paymentMethod": self.payment.upper()}, False
        if name == "check_payment_status":
            return {
                "orderId": args["orderId"],
                "status": "SUCCESS" if args["orderId"] in self.paid else "PENDING",
            }, False
        if name == "confirm_order":
            for o in self.orders:
                if o["orderId"] == args["orderId"]:
                    o["status"] = "CONFIRMED"
            return {"orderId": args["orderId"], "status": "CONFIRMED"}, False
        if name == "get_orders":
            return {"orders": self.orders}, False
        if name in ("track_order", "get_delivery_status"):
            o = next((o for o in self.orders if o["orderId"] == args["orderId"]), None)
            if o is None:
                return "Order not found", True
            state = "DELIVERED" if o["status"] == "DELIVERED" else "OUT_FOR_DELIVERY"
            return {"orderId": o["orderId"], "status": state, "eta": "12 mins"}, False
        return {"ok": True}, False

    def _food(self, name: str, args: dict[str, Any]) -> tuple[Any, bool]:
        if name in ("search_menu", "search_restaurants"):
            q = str(args["query"]).lower()
            return {"dishes": [d for d in DISHES if any(w in d["name"].lower() for w in q.split())]}, False
        if name == "get_food_cart":
            return self._food_view(), False
        if name == "update_food_cart":
            new: dict[str, int] = {}
            for it in args["items"]:
                if not any(
                    d["itemId"] == it.get("itemId") and d["restaurantId"] == it.get("restaurantId")
                    for d in DISHES
                ):
                    return "Unknown dish", True
                new[it["itemId"]] = int(it["quantity"])
            self.food_cart = new
            return self._food_view(), False
        if name == "flush_food_cart":
            self.food_cart = {}
            return {"ok": True}, False
        if name == "place_food_order":
            if not self.food_cart:
                return "Cart is empty", True
            self.food_cart = {}
            return {"orderId": "FD-3001", "status": "PLACED"}, False
        if name == "get_food_orders":
            return {"orders": []}, False
        if name == "track_food_order":
            return {"orderId": args["orderId"], "status": "PREPARING", "eta": "30 mins"}, False
        return {"ok": True}, False

    # -------------------------------------------------------------------------------------------- server

    def start(self, port: int = 0) -> str:
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: object) -> None:
                return

            def _send(self, status: int, body: Any = None, headers: dict[str, str] | None = None) -> None:
                raw = b"" if body is None else json.dumps(body).encode()
                self.send_response(status)
                if body is not None:
                    self.send_header("Content-Type", "application/json")
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _body(self) -> dict[str, Any]:
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n).decode() if n else ""
                if "application/json" in (self.headers.get("Content-Type") or ""):
                    return json.loads(raw or "{}")
                return {k: v[0] for k, v in parse_qs(raw).items()}

            def do_GET(self) -> None:
                url = urlparse(self.path)
                if url.path == "/.well-known/oauth-authorization-server":
                    self._send(
                        200,
                        {
                            "issuer": fake.base,
                            "authorization_endpoint": f"{fake.base}/auth/authorize",
                            "token_endpoint": f"{fake.base}/auth/token",
                            "registration_endpoint": f"{fake.base}/auth/register",
                            "code_challenge_methods_supported": ["S256"],
                            "scopes_supported": ["mcp:tools", "mcp:resources", "mcp:prompts"],
                        },
                    )
                    return
                if url.path == "/auth/authorize":
                    q = {k: v[0] for k, v in parse_qs(url.query).items()}
                    with fake.lock:
                        uris = fake.clients.get(q.get("client_id", ""))
                    if not uris or q.get("redirect_uri") not in uris:
                        self._send(
                            400,
                            {"error": "invalid_request", "error_description": "unknown client or redirect"},
                        )
                        return
                    if q.get("code_challenge_method") != "S256" or not q.get("code_challenge"):
                        self._send(
                            400, {"error": "invalid_request", "error_description": "PKCE S256 required"}
                        )
                        return
                    code = secrets.token_urlsafe(16)
                    with fake.lock:
                        fake.codes[code] = {
                            "client_id": q["client_id"],
                            "redirect_uri": q["redirect_uri"],
                            "challenge": q["code_challenge"],
                            "at": time.time(),
                        }
                    target = q["redirect_uri"] + "?" + urlencode({"code": code, "state": q.get("state", "")})
                    self._send(302, None, {"Location": target})
                    return
                if url.path == "/_test/state":
                    with fake.lock:
                        self._send(200, {"cart": fake.cart, "orders": fake.orders, "calls": fake.calls[-30:]})
                    return
                self._send(404, {"error": "not found"})

            def do_POST(self) -> None:
                url = urlparse(self.path)
                if url.path == "/auth/register":
                    body = self._body()
                    uris = body.get("redirect_uris") or []
                    if not uris or body.get("token_endpoint_auth_method") != "none":
                        self._send(400, {"error": "invalid_client_metadata"})
                        return
                    cid = "cl_" + secrets.token_hex(8)
                    with fake.lock:
                        fake.clients[cid] = list(uris)
                    self._send(201, {"client_id": cid, "redirect_uris": uris})
                    return
                if url.path == "/auth/token":
                    self._token(self._body())
                    return
                if url.path == "/auth/logout":
                    token = (self.headers.get("Authorization") or "").removeprefix("Bearer ")
                    with fake.lock:
                        if fake.tokens.pop(token, None) is not None:
                            fake.revoked += 1
                    self._send(200, {"ok": True})
                    return
                if url.path == "/_test/config":
                    body = self._body()
                    with fake.lock:
                        for k in ("expires_in", "payment", "rate_limit_next"):
                            if k in body:
                                setattr(fake, k, body[k])
                        if "hide" in body:
                            fake.hidden = set(body["hide"])
                        if "pay" in body:
                            fake.paid.add(body["pay"])
                    self._send(200, {"ok": True})
                    return
                if url.path == "/_test/reset":
                    fake.reset()
                    self._send(200, {"ok": True})
                    return
                if url.path in ("/im", "/food"):
                    self._mcp(url.path.strip("/"))
                    return
                self._send(404, {"error": "not found"})

            def _token(self, body: dict[str, Any]) -> None:
                with fake.lock:
                    if body.get("grant_type") == "authorization_code":
                        c = fake.codes.pop(str(body.get("code")), None)
                        verifier = str(body.get("code_verifier") or "")
                        digest = (
                            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
                            .decode()
                            .rstrip("=")
                        )
                        if (
                            c is None
                            or time.time() - c["at"] > 120
                            or c["client_id"] != body.get("client_id")
                            or c["redirect_uri"] != body.get("redirect_uri")
                            or c["challenge"] != digest
                        ):
                            self._send(400, {"error": "invalid_grant"})
                            return
                        self._send(200, fake._issue(c["client_id"]))
                        return
                    if body.get("grant_type") == "refresh_token":
                        cid = fake.refresh.pop(str(body.get("refresh_token")), None)
                        if cid is None or cid != body.get("client_id"):
                            self._send(400, {"error": "invalid_grant"})
                            return
                        self._send(200, fake._issue(cid))
                        return
                self._send(400, {"error": "unsupported_grant_type"})

            def _mcp(self, server: str) -> None:
                token = (self.headers.get("Authorization") or "").removeprefix("Bearer ")
                with fake.lock:
                    valid = fake.tokens.get(token, 0) > time.time()
                    limited = fake.rate_limit_next
                    fake.rate_limit_next = False
                if not valid:
                    self._send(
                        401, {"error": "invalid_token"}, {"WWW-Authenticate": 'Bearer error="invalid_token"'}
                    )
                    return
                if limited:
                    self._send(429, {"error": "rate limited"}, {"Retry-After": "30"})
                    return
                msg = self._body()
                method, mid = msg.get("method"), msg.get("id")
                if mid is None:  # notification
                    self._send(202)
                    return
                if method == "initialize":
                    sid = secrets.token_hex(8)
                    with fake.lock:
                        fake.sessions.add(sid)
                    result = {
                        "protocolVersion": msg["params"]["protocolVersion"],
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": f"fake-swiggy-{server}", "version": "test"},
                    }
                    self._send(200, {"jsonrpc": "2.0", "id": mid, "result": result}, {"Mcp-Session-Id": sid})
                    return
                with fake.lock:
                    known = self.headers.get("Mcp-Session-Id") in fake.sessions
                if not known:
                    self._send(
                        400, {"jsonrpc": "2.0", "id": mid, "error": {"code": -32600, "message": "no session"}}
                    )
                    return
                if method == "tools/list":
                    tools = IM_TOOLS if server == "im" else FOOD_TOOLS
                    with fake.lock:
                        listed = [
                            {"name": n, "description": d, "inputSchema": s}
                            for n, d, s in tools
                            if n not in fake.hidden
                        ]
                    self._send(200, {"jsonrpc": "2.0", "id": mid, "result": {"tools": listed}})
                    return
                if method == "tools/call":
                    params = msg.get("params") or {}
                    out, is_error = fake.call(server, str(params.get("name")), params.get("arguments") or {})
                    result = {
                        "content": [{"type": "text", "text": out if is_error else json.dumps(out)}],
                        "isError": is_error,
                    }
                    # Answer tool calls as a server-sent event stream, like Streamable HTTP servers may.
                    message = json.dumps({"jsonrpc": "2.0", "id": mid, "result": result})
                    raw = f"event: message\ndata: {message}\n\n"
                    data = raw.encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                self._send(
                    200, {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "unknown method"}}
                )

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self.base

    def stop(self) -> None:
        if self.server:
            self.server.shutdown()
            self.server.server_close()


if __name__ == "__main__":  # E2E: python tests/fake_swiggy.py 11530
    import sys

    fake = FakeSwiggy()
    print(
        f"Fake Swiggy (TEST ONLY) on {fake.start(int(sys.argv[1]) if len(sys.argv) > 1 else 11530)}",
        flush=True,
    )
    threading.Event().wait()

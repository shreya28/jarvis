# ADR 0015 — Commerce through Swiggy's official MCP servers

_Status: accepted · 2026-12-27 · Phase 14_

## Context

The spec asks for shopping with Swiggy, Swiggy Instamart and Blinkit ("subject to supported authorised access"):
live catalogue search, product, price, quantity and unit-price comparisons, ratings, review counts,
availability, discounts, purchase history, shopping lists, personalised recommendations, cart preparation and
order tracking, "using official APIs or authorised MCP integrations where available", without fabricated live
data, without credential scraping or unauthorised APIs, and with explicit confirmation before purchases.

## Investigation (2026-12-27)

| Provider | Finding | Source |
|---|---|---|
| Swiggy Food, Instamart | **Official MCP servers** (Swiggy Builders Club): `https://mcp.swiggy.com/food` (20 tools) and `https://mcp.swiggy.com/im` (16 tools), Streamable HTTP, JSON-RPC. OAuth 2.1 with PKCE; authorisation-server metadata at `/.well-known/oauth-authorization-server`; dynamic client registration at `/auth/register`; scope `mcp:tools`; redirect URIs must be HTTPS except `http://localhost` for local development. Docs say developers can prototype on localhost without approval; production needs Swiggy's approval. Instamart tools include `search_products` (variants with pack sizes), `your_go_to_items`, `get_cart`, `update_cart` (the complete desired list), `clear_cart`, `checkout`, `get_orders`, `track_order`, `get_delivery_status`, `get_addresses`. | mcp.swiggy.com/builders/docs/reference/, …/start/authenticate/, …/developers/ |
| Swiggy (conflicts) | The public manifest README says Food and Instamart "currently support COD only", that "orders placed cannot be cancelled", and that "third-party app development is not permitted at this time". The reference pages describe UPI flows (`PENDING_PAYMENT`, `check_payment_status`, `confirm_order`) and the developer page says no approval is needed to start. Per-tool input schemas and output fields are not on the pages read. | github.com/Swiggy/swiggy-mcp-server-manifest |
| Blinkit | No official API or Blinkit-run MCP server found. Community MCP servers call Blinkit's consumer web API (unofficial). A third-party review mentions a first-party in-page tool recipe for browser agents (`blinkit.com/llms.txt`), not an API; not verified. | glama.ai, trucommerce.ai (third-party) |

## Decision

1. **Swiggy through its official MCP servers only.** JARVIS includes a small MCP client (Streamable HTTP:
   `initialize`, `tools/list`, `tools/call`, `Mcp-Session-Id`, JSON or SSE responses) on the existing `httpx`;
   no MCP SDK dependency. The owner connects their own Swiggy account; the sign-in (phone, OTP) happens on
   Swiggy's page and JARVIS never sees it.
2. **OAuth:** metadata discovery, dynamic client registration (no client secret to manage), authorisation
   code + PKCE S256 with a single-use state, tokens sealed with AES-GCM like Gmail's, refresh when expired or after
   one 401, disconnect calls Swiggy's logout and deletes everything kept. One connection is used for both servers
   (same authorisation server and scope); this is an assumption to verify live. The redirect URI is configurable
   (`JARVIS_SWIGGY_REDIRECT_URI`, default `http://localhost:3040/api/v1/commerce/oauth/callback`) because the
   docs do not say whether ports are accepted.
3. **Schemas are read, not guessed.** Tool argument names come from each server's `tools/list` at run time.
   JARVIS maps its intent ("search for milk") onto the schema's properties by common names; if a required
   property cannot be filled it stops with the property names instead of guessing. The tool names JARVIS uses
   are the documented ones; if a server does not list one, that feature says it is unavailable.
4. **No fabricated data.** Every product field (price, MRP, pack size, rating, review count, availability,
   discount) is shown only when Swiggy returned it, with the time it was fetched; missing fields say "not given".
   Comparisons (unit price, discount, best value) are computed by JARVIS from those fields and say how. Nothing is
   cached as if live; before checkout the cart is fetched again and its bill is the one shown.
5. **Local data, minimum kept:** shopping lists, the selected delivery address id and its label (not the
   address), and orders placed through JARVIS (provider, order id, items, total, time). Swiggy's order history is
   read live, not copied.
6. **Recommendations are explainable:** from the owner's own purchases and lists ("bought 4 times, usually every
   7 days, last 9 days ago") and Swiggy's own `your_go_to_items`, labelled as such. No model guesses.
7. **Purchases:** the owner's checkout needs the live total shown and "PLACE ORDER" typed, with Swiggy's warning
   that orders cannot be cancelled. Agents: reading is L1, adding to a shopping list L2, changing the Swiggy cart
   L3 (approval), checkout **L4** (approval plus a typed code); the approval binds the cart's items and total,
   and checkout is refused if the cart changed since. JARVIS never handles payment details: if Swiggy asks for
   payment, the owner completes it in their own app and JARVIS only checks the status.
8. **Blinkit is blocked**: no authorised access found. It is listed on Integrations with the reason. Browser
   automation of blinkit.com is not used (it would be scraping a consumer site).
9. **Tests** use `tests/fake_swiggy.py`, a local stand-in implementing the documented OAuth endpoints and an MCP
   server whose tool names match the documented ones but whose **schemas and data are invented** (Swiggy's are
   not published). The server URL can change only when `JARVIS_ENV=test`.

## Consequences

- Live activation needs the owner to click Connect and sign in with Swiggy; until then the Commerce Agent is
  "limited" and lists still work.
- Real tool schemas and result shapes may differ from the stand-in; the first live session is the real test.
  Normalisation is defensive and shows "not given" rather than guessing.
- If Swiggy refuses the redirect URI or third-party clients, activation stays blocked until Swiggy approves
  (builders@swiggy.in); JARVIS shows Swiggy's error.

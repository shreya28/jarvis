# Phase 14 — Commerce

_Status: ✅ Complete · built on Swiggy's official MCP servers; **live use waits for your Swiggy sign-in**; Blinkit blocked (no official API)._
_Date: 2026-12-27 · Version 0.14.0 · ADR [0015](../adr/0015-commerce.md)_

Everything below was built and tested against `apps/api/tests/fake_swiggy.py`, a local stand-in that uses Swiggy's
**documented tool names** with **invented** input schemas, products, prices, addresses and orders. Swiggy does not
publish each tool's inputs or outputs, so JARVIS reads the schemas from Swiggy at run time and refuses calls it
cannot map. **No real Swiggy session has happened yet**: your first sign-in is the first real test.

## Investigation: what authorised access exists?

| Provider | Finding | Result |
|---|---|---|
| Swiggy Instamart, Swiggy Food | Swiggy Builders Club publishes official MCP servers (`https://mcp.swiggy.com/im`, `/food`) with OAuth 2.1, dynamic client registration and PKCE; localhost redirect URIs allowed for development. Swiggy's documents conflict: the manifest README says third-party app development is not permitted yet and orders are cash on delivery and cannot be cancelled; the developer docs describe prototyping on localhost without approval and online payment (`PENDING_PAYMENT`). | **Built** on the official servers. Both cases are handled (COD and pending payment). If Swiggy refuses the sign-in, Shopping says so and stays unavailable. |
| Blinkit | No official API or MCP server; only unofficial community scrapers. | **Blocked**, listed on Integrations and on the Shopping page. No scraping path exists. |

Sources are listed in ADR 0015.

## Implemented

| Requirement (spec) | What was built |
|---|---|
| Authorised providers only; no credential scraping | Official MCP servers through a small client on httpx (Streamable HTTP, JSON and SSE answers, sessions). Sign-in on Swiggy's page with OAuth 2.1 + PKCE; JARVIS never sees your phone number or OTP; tokens sealed with AES-GCM; refresh before expiry and on 401; "reconnect" after revocation; disconnect signs out at Swiggy. The server URL can only change in automated tests. |
| Never fabricate API capabilities | Tool inputs are read from Swiggy's `tools/list`; arguments are filled only into properties the schema lists, and a required property JARVIS cannot fill refuses the call with its name. A tool Swiggy does not list is reported as missing. |
| Live catalogue search | Search per store (Instamart, Food) at your chosen address; "From Swiggy at …" time on every result; seller text marked untrusted. |
| Product, price, quantity, unit-price, rating, review, availability, discount comparisons | Normalised rows (price, MRP, discount %, pack size, unit price per 100 g / 100 ml / piece, rating, review count with k/lakh, availability) and picks for lowest price, best value, best rated (≥ 20 reviews) and biggest discount, each with its reason; out-of-stock products are never picked. |
| Do not fabricate prices, ratings or availability | A field Swiggy does not give stays empty and is shown as "not given"; the comparison lists which fields were missing. |
| Purchase history, order tracking | Swiggy order history read live (not copied); orders placed through JARVIS stored with status and who placed them; live tracking with ETA. |
| Shopping lists | Lists per store with items, quantities, notes, done; an item can keep a product snapshot (name, pack, ids, price when added, never rating or availability); list to cart, with items lacking a product listed as skipped. |
| Personalised recommendations | Repeat purchases from your orders and finished list items (median gap; due at 80% of it) with their reason, plus Swiggy's "your go-to items". No guesses. |
| Cart preparation | The cart is replaced with the complete wanted list (≤ 40 items, quantity 1–20) and read back with Swiggy's total; empty cart. |
| Explicit confirmation before purchases | Owner checkout needs the typed phrase PLACE ORDER and the fingerprint of the cart you saw; it re-reads the cart and refuses if it changed, is empty or has no address. Agent checkout is L4 (approval + typed code), bound to the cart's fingerprint, total, items and address. Payment, when Swiggy asks for it, happens in your own app; JARVIS never handles payment details. |
| Commerce Agent | Limited until you connect Swiggy; 9 tools: L1 search, cart, lists, recommendations, orders, track (also in chat); L2 add to list; L3 prepare cart (products by search ref `p1…` resolved server-side from the agent's own latest search, so Swiggy's ids never pass through the model); L4 checkout. |
| Web | **Shopping** page: connect and address, search with comparison, lists, cart and checkout, orders and tracking, suggestions, Blinkit blocked note, erase. Nav entry; capability "ready"; Integrations: Swiggy built, Blinkit blocked. |

## Checkpoint 14

Scripted agent runs (`tests/test_commerce.py`) against the stand-in:

1. "Which milk is the best value on Instamart?" → `commerce_search` (L1, allowed) → "Best value: Meadowlane Toned
   Milk 1 L (₹5.40 per 100 ml)"; results carry refs, no Swiggy ids; the product without a rating shows none.
2. "Put 2 litres of the best value milk in my cart" → `commerce_prepare_cart` waits for approval (L3) with the
   summary "Replace your Swiggy Instamart cart with: 2 x Meadowlane Toned Milk 1 L (₹54 each)"; the cart changes only
   after approval. "Place the order" → `commerce_checkout` (L4) with "Place a Swiggy Instamart order for ₹133 to
   Home: 2 x Meadowlane Toned Milk 1 L. Swiggy says orders cannot be cancelled."; refused without the typed code,
   placed with it.
3. An approved checkout is refused when the cart changed after the approval was requested; a request carrying "UPI
   PIN" is denied by the gateway.

Browser (`e2e/shopping.spec.ts`): sign in through the stand-in and return, choose an address, search and compare
("not given", out of stock), add to list, list to cart with the bill total (₹79), PLACE ORDER required, order
placed, orders and Swiggy history, tracking; axe on each view.

## Tests

| Suite | Total | Passed | Failed | Notes |
|---|---|---|---|---|
| API `tests/test_commerce.py` | 23 | 23 | 0 | normalisation, comparison, schema mapping, SSE, URL guard, connection, search, cart, checkout, payment, history, Food, refresh/reconnect, rate limit, lists, recommendations, disconnect/erase, tool levels, 3 Checkpoint runs. One earlier run had a Redis setup timeout under load; rerun passed |
| API full suite (384 collected) | 384 | 382 | 0 | 1 skipped (symlink, Developer Mode), 1 setup error in `test_mail.py` (Redis connection timeout during a 35-minute run on a loaded machine); `test_mail.py` rerun alone 26/26 |
| Web vitest | 102 | 102 | 0 | +5 commerce helpers, +1 capability check (Swiggy built, Blinkit blocked) |
| Playwright full suite (desktop + mobile) | 95 | 86 | 4 | 5 skipped. Failures: agents registry ×2 (the test expected the old "Not connected" Commerce agent: updated to check Limited, and "Not connected" on the Career agent), shopping ×1 (expected wording did not match the warning text: fixed), mobile workspace ×1 (agent run not done within 60 s under load). The first full run stopped in setup ("API not reachable" under load) and was rerun |
| Playwright agents + shopping + workspace, after the fixes | 13 | 12 | 0 | 1 skipped (shopping is desktop-only) |
| `next build` | 1 | 1 | 0 | `/shopping` added |
| ruff · ruff format · mypy strict · tsc · eslint | clean | | | 125 Python source files |
| Migration up → down → up | 1 | 1 | 0 | dev database |
| CI run 52114976650 | 5 jobs | 5 | 0 | API (lint, types, full test suite, audit), web, desktop shell, secret scan, E2E |

## Errors found and fixed

- Tool results for approved actions are stored as JSON: an order's `placed_at` datetime broke the approval; it is now text.
- Approval summaries did not show the pack size (500 ml and 1 L looked the same); they now show it, and cart lines show the count.
- A search row sent to "Add to list" was refused for its extra fields; live-only fields are now dropped and not stored.
- A missing address showed a schema message; it now says to choose a delivery address first.

## Known issues and limits

- **Not tried with real Swiggy.** Tool schemas and result layouts are unknown until your first session; fields JARVIS
  cannot read are shown as "not given" and calls it cannot map are refused with the reason.
- Swiggy's documents disagree on whether third-party apps may connect yet. If dynamic registration or sign-in is
  refused, Shopping cannot go live until Swiggy opens access.
- One sign-in is assumed to cover both Instamart and Food; unverified.
- Swiggy accepts `http://localhost` redirects for development; whether a port is accepted is not stated. Change
  `JARVIS_SWIGGY_REDIRECT_URI` if needed.
- Orders cannot be cancelled through JARVIS (Swiggy's rule).
- Coupons, restaurant menus beyond search, and address creation are not built (Swiggy offers tools for them).
- Blinkit is blocked.
- Test environment: Redis connection timeouts and one setup failure under heavy load (other projects' jobs on this PC); each passed on rerun.

# Phase 13 — Finance

_Status: ✅ Complete · works locally with statements you import; no bank, Google Pay or Account Aggregator connection (none is available to a personal app)._
_Date: 2026-12-27 · Version 0.13.0 · ADR [0014](../adr/0014-finance.md)_

Everything below was built and tested with **synthetic** statements (`apps/api/tests/statements.py`: invented names,
numbers and UPI IDs in common Indian bank layouts). **No real statement has been imported yet**: bank layouts vary,
and the first real file you import is the real test of the parsers (see Known issues).

## Investigation: how can JARVIS get transactions?

| Source | Finding | Result |
|---|---|---|
| Google Pay (India) | No public API for a consumer's transaction history. The app offers an in-app statement download and Google Takeout; both cover only Google Pay transactions, and their file layout has not been verified with JARVIS. | Not used directly. UPI payments made through Google Pay appear in the bank statement, which is the source. Listed on Integrations as **blocked**, with the reason. |
| Account Aggregator (RBI) | Consent-based data sharing, but only regulated entities (banks, NBFCs, registered FIUs) may receive data. | **Blocked** for a personal app. Listed on Integrations. |
| Bank statements | Every bank offers CSV/Excel and PDF downloads in net banking and its app. | **Built**: CSV and text-PDF import, plus manual entries. |

Sources are listed in ADR 0014.

## Implemented

| Requirement (spec) | What was built |
|---|---|
| Expense and income tracking | Ledger of transactions in paise with direction, masked narration, merchant, category (source and reason), note, account nickname, source (manual, csv, pdf, payment). Cash and other entries typed by you or added by the Finance Agent (L2). |
| Statement imports, CSV, PDF | Two steps: preview (`dry_run`, nothing stored) then import. CSV: column headings found in the first 30 lines by Indian names, day-first dates, `1,23,456.78`, Dr/Cr, signed amounts. PDF (pypdf, text layer): date-led lines, continuation lines, direction from the running balance. Password-protected PDFs refused (JARVIS never asks for the password), scanned PDFs and spreadsheets refused with what to do. 5 MB, 5,000 rows; the file is not kept. Undo per import. |
| Manual transaction entry | Web form and `finance_add_transaction`; future dates and unknown categories refused. |
| Duplicate detection | Fingerprint per row (account, date, direction, amount, normalised narration, occurrence in the file): overlapping statements skip rows already imported while two identical payments on one day stay two. Statement rows matching a manual entry within ±2 days are flagged "possible duplicate", never merged silently. |
| Automatic categorisation | Your merchant rules → ordered keyword rules for Indian merchants and narrations → default, with a reason shown on every transaction. Changing a category with "also from now on" creates a rule and applies it to that merchant's other rows and to future imports. Transfers to your own accounts and card bills are neutral; refunds reduce spending. |
| Category-based spending, spending analytics | Month summary: money in, spending, refunds, savings and rate, categories against last month and budgets, top merchants, daily spend, largest payments, unusual payments (above 3× the category's 90-day median and ≥ ₹2,000), plain-words insights. Six-month trend. |
| Monthly budgets, budget alerts | Budget per category for every month or one month. One notification at 80% and one when exceeded, per category and month (a single alert when passed in one step), checked right after each change; no background task. |
| Recurring expenses, subscription tracking | Detected from 400 days of debits: same merchant, regular gaps (weekly, monthly, quarterly, yearly), amounts within 15%, three payments (two for yearly). Monthly cost, next due, overdue hint; "Not recurring" dismisses; add your own. Subscriptions shown separately. |
| Savings goals | Target, saved, date; monthly amount needed; compared with your average savings of the last three months with income. |
| Financial reports | Summary and trend on the page and through the agent; CSV export (UTF-8 with BOM for Excel, formula cells escaped, narrations stay masked). |
| Never collect UPI PIN, banking password, OTP, payment secrets | No field asks for them. Free text mentioning a PIN, OTP, password, CVV or net-banking login is refused by the service, and the permission gateway refuses agent requests containing them. Account nicknames with long numbers refused. Long numbers in narrations masked to the last four digits, UPI IDs shortened. Erase-all deletes every finance row. |
| Prepare payment workflows; the user authenticates in the authorised app | `finance_prepare_payment` (L3, your approval) and the Payments tab create a `upi://pay` link (NPCI format) for your own UPI app, where you check the payee and approve with your PIN. You then mark it paid (recorded as spending) or cancel. No code path moves money. |
| Finance Agent | Live, max L3, 9 tools: L1 summary, transactions, budgets, recurring, goals (also in chat); L2 add entry, set budget, recategorise; L3 prepare payment. No delete, import or transfer tool. Prompt: ₹ with Indian grouping, lakh/crore, data range stated, no investment advice. |
| Web | **Finance** page: Overview, Transactions (search, filters, edit, check flags), Import (preview, history, undo, where to get statements, erase), Budgets, Recurring, Goals, Payments. Nav entry; capability "live"; Integrations: statements built, Google Pay and Account Aggregator blocked. |

## Checkpoint 13

Scripted agent runs (`tests/test_finance.py`) on the synthetic statements:

1. "How much did I spend on food last month?" → `finance_summary` (L1, allowed) → "₹1,530 on food" (620 + 910 in
   the statement).
2. "Set a ₹5,000 food budget and list my subscriptions" → `finance_set_budget` (L2, allowed) and
   `finance_recurring` (L1): the budget is stored; Netflix is the only subscription (Swiggy, Uber, Zomato and
   BigBasket vary too much to count as recurring).
3. "Prepare my ₹18,000 rent payment to Ravi" → `finance_prepare_payment` waits for your approval (L3); nothing exists
   before it; after approval a prepared payment with a UPI link exists and no money is recorded as spent. A second
   request with "UPI PIN" in it is denied by the gateway.

Browser (`e2e/finance.spec.ts`): empty state, preview then import, re-check shows all rows already imported,
overview, category change with a rule, budget with progress bar, payment prepared with a UPI link and marked paid;
small screens without sideways scrolling; axe on each view.

## Tests

| Suite | Total | Passed | Failed | Notes |
|---|---|---|---|---|
| API `tests/test_finance.py` | 21 | 21 | 0 | parsing, masking, categorisation, CSV/PDF import with preview, duplicates, undo, refusals (encrypted, scanned, XLSX), manual entries and secrets, rules, summary/trend/unusual, budgets and alerts, recurring, goals, prepared payments, export escaping, ownership and erase, tool levels, 3 Checkpoint runs (+ parametrised bad months) |
| API full suite (361 collected) | 361 | 360 | 0 | 1 skipped (symlink, Developer Mode). **Not one clean run**: the local Postgres container crashed once (a backend exited, then a 9-minute recovery) and the run stalled after test 255 with none failed. Then, in parts: platform + reliability 22/22; security, voice, workspace 91 with 7 errors from the database still recovering; workspace again after recovery 54 + 1 skipped. CI runs the whole suite in one go |
| Web vitest | 96 | 96 | 0 | +5 finance helpers, finance "statement import only" honesty check |
| Playwright full suite (desktop + mobile) | 93 | 88 | 1 | 4 skipped (2 by design; mobile copies of the one-time GitHub merge and finance import flows). The failure was the desktop computer-use test under load (2.2 min; finance took 1.5 min against 13 s alone); it passed alone in 18.7 s |
| Playwright `finance.spec.ts` alone | 4 | 4 | 0 | desktop flow, small screens on desktop and mobile |
| `next build` | 1 | 1 | 0 | `/finance` added |
| ruff · ruff format · mypy strict · tsc · eslint | clean | | | 118 Python source files |
| Migration up → down → up | 1 | 1 | 0 | dev database |
| CI run 52099459988 | 5 jobs | 5 | 0 | API (lint, types, full test suite in one run, audit), web, desktop shell, secret scan, E2E |

## Errors found and fixed

- `ACH D- NETFLIX…` gave the merchant "D- Netflix": one-letter words and trailing hyphens are now dropped.
- Signed-amount exports: unsigned rows were marked "direction unknown"; when other rows carry a minus, unsigned ones
  are now money in.
- A paid prepared payment was recorded with the note in the merchant name ("Ravi Kumar Dec Rent"); the payee is now
  the merchant.
- A UPI ID mask swallowed the name before it (`RAVI KUMAR-ravik99@…` → "Ravi Ku"): hyphens are no longer part of a
  UPI handle.
- Browser test: the budget figure matched both the budget row and the overview line; the check now uses the row's full text.
- An E2E-style check in the export test removed decimal points and then found ₹85,000.00 as a "long number"; the
  test now checks only the narration column.

## Known issues and limits

- **Not tried on a real statement.** The parsers follow common Indian layouts but were tested only on synthetic
  files. Some banks' PDFs put withdrawals and deposits in separate columns without a running balance or spread a
  row over several lines in ways not handled; such rows are skipped (listed in the preview) or flagged for review.
  CSV is the reliable path.
- Google Pay's own statement download is untested; if it does not import, use the bank statement.
- No OCR for scanned PDFs; XLS/XLSX must be saved as CSV first.
- Recurring detection needs three payments (two for yearly) and steady amounts; variable bills (electricity) are not
  detected but can be added by hand.
- Categories are rule-based and in English; unusual merchants land in "Other" until you correct one.
- Finance data is protected by the database and the machine's account, not separately encrypted (as with memory).
- Test environment: the local Postgres container crashed once during the full API run (not reproduced, no failing test); see Tests.
- Budget alerts are checked when data changes, not on a timer: a month with no activity sends none.

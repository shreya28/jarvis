# ADR 0014 — Finance: local ledger from imported statements and manual entries; JARVIS never moves money

- **Status:** Accepted (2026-12-27, Phase 13)

## Context

Phase 13 asks for a personal finance and budgeting system: expense and income tracking, monthly budgets,
category spending, recurring expenses, subscriptions, analytics, savings goals, budget alerts and reports. For
Google Pay it says: "Investigate authorised methods for obtaining transaction information", support statement
imports, PDF parsing, CSV imports, manual entry, duplicate detection and automatic categorisation, and "Do not
assume Google Pay provides unrestricted third-party consumer transaction APIs." It must never collect or store
a UPI PIN, banking password, OTP or payment authentication secret, and "the user must authenticate and approve
payments through the authorised payment application."

What the investigation found (2026-12-27):

- **Google Pay (India)** has no consumer transaction API. The app can produce a statement for a chosen period,
  and Google Takeout can export Google Pay data. Google's help page says that history covers only payments made
  through Google Pay, not all UPI or bank activity. The exact layout of these exports was not verified (no
  sample available here).
- **Account Aggregator** (RBI's consent-based data sharing) is open only to regulated entities: an information
  user must be registered with a financial regulator, and an aggregator must be a company with ₹2 crore net
  owned funds. Not available to an individual's personal project, so it is marked **blocked**.
- **Bank statements** (CSV or PDF, downloaded by the owner from net banking) are the authorised, complete
  source. The owner downloads them; JARVIS never signs in to a bank.

## Decision

1. **A local ledger** (`fin_*` tables) filled by (a) CSV and text-PDF statement imports the owner uploads and
   (b) manual entries. Accounts are only a name and a kind (bank, card, UPI app, wallet, cash): no account
   numbers, no IFSC, no credentials of any kind. Amounts are stored in paise (integers) with a direction.
2. **Minimum data (DPDP).** The uploaded file is parsed in memory and never kept. Narrations are kept so the
   owner can recognise a transaction, but runs of 6+ digits (account, reference and phone numbers) are masked to
   their last 4, and the local part of UPI IDs and emails is masked. Free-text notes refuse PINs, OTPs and
   passwords. Erase-all removes every finance row.
3. **Parsing.** CSV: header row found in the first 30 rows, column names matched against Indian bank formats
   (Date/Txn Date, Narration/Particulars/Remarks, Withdrawal/Debit, Deposit/Credit, Amount + Dr/Cr), day-first
   dates. PDF: `pypdf` text extraction; lines starting with a date are transactions, continuation lines join the
   narration, the last amount is the balance and the change in balance decides debit or credit. Password-
   protected PDFs are refused with instructions: JARVIS does not ask for statement passwords (they are often
   derived from date of birth or customer ID). Scanned PDFs (no text) are refused; there is no OCR.
4. **Import is two-step.** A dry run shows what will be added, duplicates and skipped lines with reasons; the
   owner then imports. Each import can be undone (its transactions are deleted).
5. **Duplicates.** A fingerprint of account, date, direction, amount, normalised narration and its occurrence
   number within the file: re-importing a statement or an overlapping period adds nothing twice, while two
   identical ₹20 tea payments on the same day in one statement are both kept. An imported transaction that
   matches a manual entry (same amount and direction within 2 days) is kept but flagged as a possible duplicate.
6. **Categorisation is explainable.** Order: the owner's rules (learned when they recategorise "and similar"),
   then keyword rules for common Indian merchants and narrations, then defaults. Every transaction stores the
   reason. Transfers between own accounts and card bill payments are excluded from income and spending.
7. **Recurring and subscriptions are detected** from history (same merchant, amounts within 15%, weekly,
   monthly, quarterly or yearly intervals, at least 3 payments, or 2 for yearly), and can be dismissed or added
   by hand. Monthly cost is normalised.
8. **Budgets and alerts.** A monthly amount per category (a default for every month, overridable per month).
   After any change to the current month, crossing 80% and 100% creates one notification per category,
   threshold and month. No background task.
9. **Reports and analytics are computed by rules**, not by a model: month summary, category breakdown against
   budgets, top merchants, six-month trend, unusual transactions, month-on-month changes, savings rate, and a CSV
   export (cells starting with `=`, `+`, `-` or `@` are escaped against spreadsheet formula injection). A model
   may narrate these numbers through the Finance Agent, never invent them.
10. **Payments are prepared, never made.** JARVIS can prepare a payment (payee, amount, note, optional UPI ID)
    and produce a standard `upi://pay` link that opens the owner's UPI app, where the owner checks the payee
    and enters their PIN. JARVIS cannot see or complete the payment; the owner marks it paid, optionally
    recording a transaction. For agents, preparing a payment is L3 (owner approval) with payee and amount in the
    approval, because a prepared link could be the end of a scam that started in an email.
11. **Finance Agent tools:** summary, transactions, budgets, recurring, goals (L1, also in chat); add a
    transaction, set a budget, recategorise (L2); prepare a payment (L3). No tool deletes finance data; deletion
    is on the owner's page with a confirmation.

## Consequences

- Works fully offline with no third-party account: the Finance Agent becomes **live**, not "needs setup".
- Bank formats vary; unknown layouts fail with a clear message rather than guessing. New formats need a
  column synonym or a parser fix plus a test. Google Pay's own statement layout is untested.
- No automatic sync: the owner imports statements periodically.
- Financial data in the database is protected like the rest of JARVIS's data (local Postgres on 127.0.0.1,
  encrypted backups), not separately encrypted. If the owner chooses a cloud model, finance answers in chat are
  sent to it like any other chat content.

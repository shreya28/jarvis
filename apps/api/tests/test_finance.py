"""Phase 13: Finance — statement import (CSV and text PDF), masking, duplicate detection, categorisation and
rules, budgets and alerts, analytics, recurring payments, savings goals, prepared UPI payments, export, and
the Finance Agent answering the spec's requests (Checkpoint 13).

Every statement is synthetic (tests/statements.py). Nothing here talks to a bank or to Google Pay: JARVIS has
no such connection, by design (ADR 0014).
"""

from __future__ import annotations

import base64
import csv
import io
import re
from datetime import date, timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from jarvis.modules.agents.registry import REGISTRY
from jarvis.modules.finance import categorise as cat
from jarvis.modules.finance import parse
from jarvis.modules.finance.models import FinImport, FinTransaction
from jarvis.modules.llm.tools import FINANCE_TOOLS, TOOLS, tool_schemas
from jarvis.modules.notifications.models import Notification
from tests import statements as st
from tests.fake_llm import tool_call_reply
from tests.test_agents import AP, Script, detail, local_models, out, second_user, start, use  # noqa: F401
from tests.test_computer import last_tool_result, tools_done
from tests.test_memory_api import drain, owner

F = "/api/v1/finance"


# ------------------------------------------------------------------------------------------ helpers


async def today_of(client: httpx.AsyncClient, h: dict[str, str]) -> date:
    r = await client.get(f"{F}/overview", headers=h)
    assert r.status_code == 200, r.text
    return date.fromisoformat(r.json()["today"])


async def upload(
    client: httpx.AsyncClient,
    h: dict[str, str],
    filename: str,
    data: bytes,
    *,
    account: str = "HDFC savings",
    dry_run: bool = False,
    status: int = 200,
) -> dict[str, Any]:
    body = {
        "filename": filename,
        "content_base64": base64.b64encode(data).decode(),
        "account": account,
        "dry_run": dry_run,
    }
    r = await client.post(f"{F}/imports", headers=h, json=body)
    assert r.status_code == status, r.text
    return r.json()  # type: ignore[no-any-return]


async def txs(client: httpx.AsyncClient, h: dict[str, str], **params: Any) -> dict[str, Any]:
    r = await client.get(f"{F}/transactions", headers=h, params={"limit": 500, **params})
    assert r.status_code == 200, r.text
    return r.json()  # type: ignore[no-any-return]


def last_month(today: date) -> str:
    y, m = st.month_back(today, 1)
    return f"{y:04d}-{m:02d}"


async def imported(client: httpx.AsyncClient) -> tuple[dict[str, str], date]:
    h = await owner(client)
    today = await today_of(client, h)
    await upload(client, h, "hdfc.csv", st.hdfc_csv(today))
    return h, today


# ------------------------------------------------------------------------------------------ parsing


def test_amounts_dates_masking_and_merchants() -> None:
    assert parse.parse_amount("1,23,456.50 Dr") == (12345650, "debit")
    assert parse.parse_amount("₹ 499.00") == (49900, None)
    assert parse.parse_amount("(1,000.00)") == (100000, "debit")
    assert parse.parse_amount("2,500.00 Cr") == (250000, "credit")
    assert parse.parse_amount("0.00") is None and parse.parse_amount("abc") is None
    for text in ("05/11/2026", "05-11-26", "05 Nov 2026", "2026-11-05", "05-Nov-26", "Nov 5, 2026"):
        assert parse.parse_date(text) == date(2026, 11, 5), text
    assert parse.parse_date("31/02/2026") is None
    masked = parse.mask("UPI-RAVI KUMAR-ravik99@okaxis-SBIN0001234-612345678912-rent")
    assert "612345678912" not in masked and "XX8912" in masked
    assert "ravik99" not in masked and "ra***@okaxis" in masked and "RAVI KUMAR" in masked
    assert parse.merchant_of(masked) == "Ravi Kumar"
    assert parse.merchant_of("UPI/DR/XX8901/SWIGGY/YESB/sw***@ybl/Order") == "Swiggy"
    assert parse.merchant_of("POS 4321XXXXXXXX9876 AMAZON PAY IN") == "Amazon"
    assert parse.merchant_of("ACH D- NETFLIX ENTERTAINMENT-XX4567") == "Netflix Entertainment"
    assert parse.merchant_of("ATM WDL XX5678 MG ROAD") == "ATM withdrawal"


def test_categorisation_is_explained() -> None:
    c = cat.categorise("Swiggy", "UPI/DR/SWIGGY", "debit")
    assert (c.name, c.source) == ("Food & dining", "keyword") and "swiggy" in c.reason
    assert cat.categorise("Acme", "NEFT CR ACME SALARY", "credit").name == "Income"
    assert cat.categorise("Amazon", "REFUND FROM AMAZON", "credit").name == "Refunds"
    assert cat.categorise("Self", "IMPS Self own account", "debit").name == "Transfers"
    assert cat.categorise("Asha", "Paid to Asha", "debit").name == "Other"
    rule = cat.categorise("Asha Stores", "x", "debit", {"asha stores": "Groceries"})
    assert (rule.name, rule.source) == ("Groceries", "rule")
    assert not cat.counts_as_spending("Transfers", "debit") and cat.counts_as_spending(
        "Rent & housing", "debit"
    )


# ------------------------------------------------------------------------------------------ import


async def test_csv_import_preview_commit_dedupe_and_undo(app: FastAPI, client: httpx.AsyncClient) -> None:
    h = await owner(client)
    today = await today_of(client, h)
    data = st.hdfc_csv(today)

    preview = await upload(client, h, "HDFC Nov.csv", data, dry_run=True)
    assert preview["dry_run"] and preview["format"] == "CSV (HDFC-style columns)"
    assert preview["rows"] == 29 and preview["new"] == 29 and preview["duplicates"] == 0
    assert {s["reason"][:22] for s in preview["skipped"]} == {"No transaction date (h"}
    assert (await txs(client, h))["total"] == 0  # a preview stores nothing, not even the account
    assert (await client.get(f"{F}/overview", headers=h)).json()["accounts"] == []

    done = await upload(client, h, "HDFC Nov.csv", data)
    assert done["added"] == 29 and done["import_id"]
    items = (await txs(client, h))["items"]
    assert len(items) == 29
    blob = " ".join(t["description"] for t in items)
    assert not re.search(r"\d{6,}", blob), "long numbers must be masked"
    assert "ravik99" not in blob and "swiggy.order" not in blob
    rent = next(t for t in items if t["merchant"] == "Ravi Kumar")
    assert rent["category"] == "Rent & housing" and rent["category_reason"]
    assert rent["amount"] == 1800000 and rent["direction"] == "debit"

    again = await upload(client, h, "HDFC Nov (1).csv", data)
    assert again["added"] == 0 and again["duplicates"] == 29
    assert (await txs(client, h))["total"] == 29

    # Overlapping statements: the next download repeats one month and adds a new row.
    extra = data + b'28/12/26,"UPI-CHAAYOS-chaayos@ybl-YESB0000001-412345678111-tea","150.00","","1.00"\r\n'
    if today.month == 12 and today.day >= 28:  # the row must not be in the future
        extra = data
    more = await upload(client, h, "next.csv", extra)
    assert more["duplicates"] == 29

    async with app.state.db.sessionmaker() as s:
        imp = (await s.execute(select(FinImport).limit(1))).scalar_one()
        assert not hasattr(imp, "content") and imp.filename == "HDFC Nov.csv"  # the file itself is not kept

    imports = (await client.get(f"{F}/imports", headers=h)).json()
    first = next(i for i in imports if i["file"] == "HDFC Nov.csv")
    assert (await client.post(f"{F}/imports/{first['id']}/undo", headers=h, json={})).status_code == 422
    r = await client.post(f"{F}/imports/{first['id']}/undo", headers=h, json={"confirm": True})
    assert r.status_code == 200 and r.json()["deleted"] == 29


async def test_other_csv_layouts(client: httpx.AsyncClient) -> None:
    h = await owner(client)
    today = await today_of(client, h)
    sbi = await upload(client, h, "sbi.csv", st.sbi_csv(today), account="SBI savings")
    assert sbi["format"] == "CSV (SBI-style columns)" and sbi["added"] == 5
    cats = {t["merchant"]: t["category"] for t in (await txs(client, h))["items"]}
    assert cats["Self"] == "Transfers" and cats["ATM withdrawal"] == "Cash withdrawal"
    assert cats["Airtel"] == "Bills & utilities" and cats["Refund Amazon"] == "Refunds"

    signed = await upload(client, h, "export.csv", st.signed_csv(today), account="Google Pay")
    assert signed["added"] == 3 and signed["needs_review"] == 0
    friend = (await txs(client, h, q="Sample Friend"))["items"][0]
    assert friend["direction"] == "credit"  # unsigned amounts are money in when others carry a minus

    y, m = st.month_back(today, 1)
    unsigned = f"Date,Description,Amount\n{y}-{m:02d}-08,Paid to Corner Shop,120.00\n".encode()
    review = await upload(client, h, "unsigned.csv", unsigned, account="Google Pay")
    assert review["needs_review"] == 1
    flagged = (await txs(client, h, review=True))["items"]
    assert [t["merchant"] for t in flagged] == ["Corner Shop"] and flagged[0]["review_reason"]


async def test_pdf_statements(client: httpx.AsyncClient) -> None:
    h = await owner(client)
    today = await today_of(client, h)
    res = await upload(client, h, "statement.pdf", st.statement_pdf(today), account="Co-op bank")
    assert res["kind"] == "pdf" and res["added"] == 5 and res["needs_review"] == 0
    rows = {t["merchant"]: t for t in (await txs(client, h))["items"]}
    assert rows["Acme Technologies Salary"]["direction"] == "credit"  # from the balance going up
    assert rows["Interest"]["direction"] == "credit" and rows["Irctc"]["amount"] == 124550
    assert "team lunch" in rows["Dominos Pizza"]["description"]  # the continuation line is kept

    for name, data, words in [
        ("locked.pdf", st.encrypted_pdf(), "password-protected"),
        ("scan.pdf", st.scanned_pdf(), "no text layer"),
        ("book.xlsx", b"PK\x03\x04rest", "save the statement as CSV"),
        ("notes.csv", b"hello,world\n1,2\n", "column headings"),
        ("empty.csv", b"", ""),
    ]:
        r = await upload(client, h, name, data or b" ", status=422)
        assert words in r["detail"], (name, r["detail"])
    bad = {"filename": "x.csv", "content_base64": "%%%not-base64", "account": "A"}
    assert (await client.post(f"{F}/imports", headers=h, json=bad)).status_code == 422
    nick = await upload(client, h, "s.csv", st.sbi_csv(today), account="SBI 123456789", status=422)
    assert "nickname" in nick["detail"]


# ------------------------------------------------------------------------------------------ ledger


async def test_manual_entries_duplicates_and_secrets(client: httpx.AsyncClient) -> None:
    h, today = await imported(client)
    y, m = st.month_back(today, 1)
    body = {"date": f"{y}-{m:02d}-04", "amount": 620, "direction": "debit", "description": "Swiggy dinner"}
    r = await client.post(f"{F}/transactions", headers=h, json=body)
    assert r.status_code == 201, r.text
    t = r.json()
    assert t["possible_duplicate"] and t["category"] == "Food & dining" and t["source"] == "manual"

    for field, value in [("note", "OTP 482913 for the bank"), ("description", "UPI PIN reset")]:
        r = await client.post(f"{F}/transactions", headers=h, json={**body, field: value})
        assert r.status_code == 422 and "never stores" in r.json()["detail"]
    future = {**body, "date": (today + timedelta(days=5)).isoformat()}
    assert (await client.post(f"{F}/transactions", headers=h, json=future)).status_code == 422
    unknown = {**body, "category": "Yachts"}
    assert (await client.post(f"{F}/transactions", headers=h, json=unknown)).status_code == 422

    r = await client.patch(
        f"{F}/transactions/{t['id']}", headers=h, json={"reviewed": True, "note": "dup ok"}
    )
    assert r.status_code == 200 and not r.json()["possible_duplicate"] and r.json()["note"] == "dup ok"
    assert (await client.delete(f"{F}/transactions/{t['id']}", headers=h)).status_code == 204


async def test_recategorise_learns_a_rule(client: httpx.AsyncClient) -> None:
    h, today = await imported(client)
    amazon = (await txs(client, h, q="Amazon"))["items"]
    assert len(amazon) == 6 and {t["category"] for t in amazon} == {"Shopping"}
    r = await client.patch(
        f"{F}/transactions/{amazon[0]['id']}", headers=h, json={"category": "Groceries", "similar": True}
    )
    assert r.status_code == 200 and r.json()["also_changed"] == 5
    after = (await txs(client, h, q="Amazon"))["items"]
    assert {t["category"] for t in after} == {"Groceries"}
    assert any(t["category_source"] == "rule" and "Your rule" in t["category_reason"] for t in after)

    # The rule applies to the next statement too.
    y, m = st.month_back(today, 1)
    nxt = f"Date,Description,Amount\n{y}-{m:02d}-27,POS AMAZON PAY IN,-300.00\n".encode()
    await upload(client, h, "more.csv", nxt, account="Card")
    newest = next(t for t in (await txs(client, h, q="Amazon"))["items"] if t["amount"] == 30000)
    assert newest["category"] == "Groceries" and newest["category_source"] == "rule"


# ------------------------------------------------------------------------------------------ analytics


async def test_summary_trend_and_unusual_spending(client: httpx.AsyncClient) -> None:
    h, today = await imported(client)
    r = await client.get(f"{F}/summary", headers=h, params={"month": last_month(today)})
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["income"] == 8500000
    # 620 + 649 + 18000 + 1800 + 1200 + 410 + 45000 + 910 + 1100; the ₹10,000 self-transfer is not spending
    assert s["spent"] == (620 + 649 + 18000 + 1800 + 1200 + 410 + 45000 + 910 + 1100) * 100
    assert s["net"] == s["income"] - s["net_spent"] and s["savings_rate"] == round(
        s["net"] * 100 / s["income"]
    )
    by = {c["category"]: c for c in s["categories"]}
    assert (
        "Transfers" not in by and by["Shopping"]["spent"] == 4730000 and by["Shopping"]["previous"] == 230000
    )
    assert [u["merchant"] for u in s["unusual"]] == ["Croma Retail"]
    assert any("Shopping" in i and "more than last month" in i for i in s["insights"])
    assert "not a licensed financial adviser" in s["note"]
    assert s["top_merchants"][0]["merchant"] == "Croma Retail"

    trend = (await client.get(f"{F}/trend", headers=h, params={"months": 4})).json()
    assert [t["month"] for t in trend][-2] == last_month(today) and trend[-1]["spent"] == 0
    assert (await client.get(f"{F}/summary", headers=h, params={"month": "2026-13"})).status_code == 422


async def test_budgets_and_alerts(app: FastAPI, client: httpx.AsyncClient) -> None:
    h = await owner(client)
    today = await today_of(client, h)
    r = await client.put(f"{F}/budgets", headers=h, json={"category": "Food & dining", "amount": 1000})
    assert r.status_code == 200, r.text
    assert (
        await client.put(f"{F}/budgets", headers=h, json={"category": "Income", "amount": 5})
    ).status_code == 422

    async def spend(amount: float, what: str) -> None:
        body = {"date": today.isoformat(), "amount": amount, "direction": "debit", "description": what}
        assert (await client.post(f"{F}/transactions", headers=h, json=body)).status_code == 201

    async def alerts() -> list[str]:
        async with app.state.db.sessionmaker() as s:
            rows = (await s.execute(select(Notification).where(Notification.source == "finance"))).scalars()
            return sorted(n.title for n in rows)

    await spend(850, "Zomato lunch")
    b = (await client.get(f"{F}/budgets", headers=h)).json()
    assert b["items"][0]["percent"] == 85
    assert b["items"][0]["state"] == "warning" and b["items"][0]["every_month"]
    assert await alerts() == ["Food & dining: 85% of the budget used"]
    await spend(300, "Swiggy dinner")
    assert await alerts() == ["Food & dining budget exceeded", "Food & dining: 85% of the budget used"]
    await spend(50, "Cafe coffee")
    assert len(await alerts()) == 2  # one alert per threshold per month

    # Straight past 100%: a single alert, not two.
    await client.put(f"{F}/budgets", headers=h, json={"category": "Transport", "amount": 100})
    await spend(400, "Uber ride")
    assert "Transport budget exceeded" in await alerts() and len(await alerts()) == 3

    # A month's own budget overrides the default; 0 removes it.
    month = f"{today.year:04d}-{today.month:02d}"
    await client.put(
        f"{F}/budgets", headers=h, json={"category": "Food & dining", "amount": 5000, "month": month}
    )
    food = next(
        i
        for i in (await client.get(f"{F}/budgets", headers=h)).json()["items"]
        if i["category"] == "Food & dining"
    )
    assert food["budget"] == 500000 and not food["every_month"] and food["state"] == "ok"
    await client.put(f"{F}/budgets", headers=h, json={"category": "Transport", "amount": 0})
    left = [i["category"] for i in (await client.get(f"{F}/budgets", headers=h)).json()["items"]]
    assert left == ["Food & dining"]


async def test_recurring_and_subscriptions(client: httpx.AsyncClient) -> None:
    h, _ = await imported(client)
    rec = (await client.get(f"{F}/recurring", headers=h)).json()
    names = {i["name"]: i for i in rec["items"]}
    assert set(names) == {"Netflix Entertainment", "Ravi Kumar"}  # varying amounts are not "recurring"
    netflix = names["Netflix Entertainment"]
    assert netflix["kind"] == "subscription" and netflix["cadence"] == "monthly" and netflix["payments"] == 3
    assert netflix["monthly_cost"] == 64900 and rec["subscriptions_monthly"] == 64900
    assert names["Ravi Kumar"]["kind"] == "recurring" and "15%" in names["Ravi Kumar"]["why"]

    r = await client.post(
        f"{F}/recurring/ignore", headers=h, json={"key": netflix["key"], "name": netflix["name"]}
    )
    assert r.status_code == 204
    r = await client.post(
        f"{F}/recurring",
        headers=h,
        json={"name": "Cloud storage", "amount": 1200, "cadence": "yearly", "next_due": "2027-03-01"},
    )
    assert r.status_code == 201
    rec = (await client.get(f"{F}/recurring", headers=h)).json()
    names = {i["name"]: i for i in rec["items"]}
    assert "Netflix Entertainment" not in names and rec["ignored"] == ["Netflix Entertainment"]
    assert names["Cloud storage"]["monthly_cost"] == 10000 and names["Cloud storage"]["source"] == "manual"
    r = await client.delete(f"{F}/recurring/{names['Cloud storage']['id']}", headers=h)
    assert r.status_code == 204


async def test_savings_goals(client: httpx.AsyncClient) -> None:
    h, today = await imported(client)
    target = date(today.year + 1, today.month, 1)
    r = await client.post(
        f"{F}/goals",
        headers=h,
        json={"name": "Laptop", "target": 60000, "saved": 5000, "target_date": target.isoformat()},
    )
    assert r.status_code == 201, r.text
    gid = r.json()["id"]
    r = await client.post(f"{F}/goals/{gid}/contributions", headers=h, json={"amount": 7000})
    assert r.json()["saved"] == 1200000
    g = (await client.get(f"{F}/goals", headers=h)).json()
    goal = g["items"][0]
    assert goal["percent"] == 20 and goal["remaining"] == 4800000 and goal["months_left"] == 12
    assert goal["per_month"] == 400000 and goal["state"] in {"on track", "behind"}
    assert g["average_monthly_savings"] is not None
    past = {"name": "Old", "target": 10, "target_date": "2020-01-01"}
    assert (await client.post(f"{F}/goals", headers=h, json=past)).status_code == 422
    assert (await client.delete(f"{F}/goals/{gid}", headers=h)).status_code == 204


# ------------------------------------------------------------------------------------------ payments


async def test_prepared_payments_never_move_money(client: httpx.AsyncClient) -> None:
    h = await owner(client)
    r = await client.post(
        f"{F}/payments",
        headers=h,
        json={"payee": "Ravi Kumar", "amount": 18000, "upi_id": "ravi.landlord@okaxis", "note": "Dec rent"},
    )
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["status"] == "prepared" and p["created_by"] == "owner"
    assert (
        p["upi_link"] == "upi://pay?pa=ravi.landlord@okaxis&pn=Ravi%20Kumar&am=18000.00&cu=INR&tn=Dec%20rent"
    )
    assert "never sees your PIN" in p["how"]
    assert (await txs(client, h))["total"] == 0  # preparing records nothing as spent

    for bad in ({"upi_id": "not a vpa"}, {"note": "my upi pin is 1234"}):
        body = {"payee": "Ravi Kumar", "amount": 100, **bad}
        assert (await client.post(f"{F}/payments", headers=h, json=body)).status_code == 422

    r = await client.post(
        f"{F}/payments/{p['id']}/settle", headers=h, json={"paid": True, "account": "HDFC savings"}
    )
    assert r.status_code == 200 and r.json()["status"] == "paid" and r.json()["upi_link"] is None
    paid = (await txs(client, h))["items"]
    assert [(t["source"], t["amount"], t["merchant"]) for t in paid] == [("payment", 1800000, "Ravi Kumar")]
    again = await client.post(f"{F}/payments/{p['id']}/settle", headers=h, json={"paid": True})
    assert again.status_code == 422

    q = (await client.post(f"{F}/payments", headers=h, json={"payee": "Asha", "amount": 50})).json()
    assert q["upi_link"] is None  # no UPI ID: the owner pays in their app by name or number
    r = await client.post(f"{F}/payments/{q['id']}/settle", headers=h, json={"paid": False})
    assert r.json()["status"] == "cancelled"


# ------------------------------------------------------------------------------------------ export, privacy


async def test_export_escapes_spreadsheet_formulas(client: httpx.AsyncClient) -> None:
    h, today = await imported(client)
    body = {"date": today.isoformat(), "amount": 10, "direction": "debit", "description": "=HYPERLINK(evil)"}
    assert (await client.post(f"{F}/transactions", headers=h, json=body)).status_code == 201
    r = await client.get(f"{F}/export.csv", headers=h)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert r.headers["cache-control"] == "no-store"
    text = r.content.decode("utf-8-sig")
    table = list(csv.reader(io.StringIO(text)))
    assert table[0][:3] == ["Date", "Account", "Description"] and len(table) == 31
    evil = next(row for row in table if "HYPERLINK" in row[2])
    assert evil[2].startswith("'=")
    assert not any(re.search(r"\d{6,}", row[2]) for row in table[1:])  # narrations stay masked


async def test_ownership_and_erase(app: FastAPI, client: httpx.AsyncClient) -> None:
    h, _ = await imported(client)
    mine = (await txs(client, h))["items"][0]
    imp = (await client.get(f"{F}/imports", headers=h)).json()[0]
    other = await second_user(app, client)
    assert (await txs(client, other))["total"] == 0
    assert (
        await client.patch(f"{F}/transactions/{mine['id']}", headers=other, json={"note": "x"})
    ).status_code == 404
    assert (await client.delete(f"{F}/transactions/{mine['id']}", headers=other)).status_code == 404
    r = await client.post(f"{F}/imports/{imp['id']}/undo", headers=other, json={"confirm": True})
    assert r.status_code == 404
    assert (await client.get(f"{F}/summary")).status_code == 401

    assert (await client.post(f"{F}/erase", headers=h, json={"confirm": "yes"})).status_code == 422
    r = await client.post(f"{F}/erase", headers=h, json={"confirm": "DELETE"})
    assert r.status_code == 200 and r.json()["fin_transactions"] == 29 and r.json()["fin_accounts"] == 1
    async with app.state.db.sessionmaker() as s:
        assert (await s.execute(select(FinTransaction))).first() is None


# ------------------------------------------------------------------------------------------ tools, agent


def test_tool_levels_and_chat_offer() -> None:
    levels = {n: TOOLS[n].level for n in FINANCE_TOOLS}
    assert levels == {
        "finance_summary": 1,
        "finance_transactions": 1,
        "finance_budgets": 1,
        "finance_recurring": 1,
        "finance_goals": 1,
        "finance_add_transaction": 2,
        "finance_set_budget": 2,
        "finance_recategorise": 2,
        "finance_prepare_payment": 3,
    }
    assert all(TOOLS[n].blocked is None for n in FINANCE_TOOLS)
    chat = {s["function"]["name"] for s in tool_schemas()}
    assert {n for n in FINANCE_TOOLS if levels[n] == 1} <= chat
    assert not {n for n in FINANCE_TOOLS if levels[n] > 1} & chat
    spec = REGISTRY["finance"]
    assert spec.status == "live" and spec.max_level == 3 and set(spec.tools) == FINANCE_TOOLS
    assert "not a licensed financial adviser" in spec.instructions and "paise" in spec.instructions
    assert not any(re.search(r"delete|import|transfer|pay_now|send", n) for n in FINANCE_TOOLS)


def _finance_run(handler: Any) -> Script:
    return Script(
        {"steps": [{"id": "s1", "agent": "finance", "task": "Handle the owner's money question."}]},
        {"finance": handler},
    )


async def test_checkpoint_13_food_spend_last_month(
    app: FastAPI,
    client: httpx.AsyncClient,
    local_models: None,  # noqa: F811
) -> None:
    h, today = await imported(client)
    month = last_month(today)
    seen: list[dict[str, Any]] = []

    def agent(p: dict[str, Any]) -> bytes:
        if tools_done(p) == 0:
            return tool_call_reply("finance_summary", {"month": month})
        res = last_tool_result(p)
        seen.append(res)
        food = next(c for c in res["categories"] if c["category"] == "Food & dining")
        return out(f"You spent ₹{food['spent'] // 100:,} on food in {res['month']}.")

    use(app, _finance_run(agent))
    run_id = await start(client, h, "How much did I spend on food last month?")
    await drain(app)
    run = await detail(client, h, run_id)
    assert [(c["tool"], c["decision"]) for c in run["steps"][0]["tool_calls"]] == [
        ("finance_summary", "allow")
    ]
    assert run["status"] == "completed"
    assert seen[0]["amounts_are"].startswith("paise") and seen[0]["data_available"]["total"] == 29
    assert "₹1,530 on food" in run["steps"][0]["output"]["summary"]  # 620 + 910


async def test_checkpoint_13_set_budget_and_list_subscriptions(
    app: FastAPI,
    client: httpx.AsyncClient,
    local_models: None,  # noqa: F811
) -> None:
    h, _ = await imported(client)
    results: list[dict[str, Any]] = []

    def agent(p: dict[str, Any]) -> bytes:
        n = tools_done(p)
        if n == 0:
            return tool_call_reply("finance_set_budget", {"category": "Food & dining", "amount": 5000})
        if n == 1:
            results.append(last_tool_result(p))
            return tool_call_reply("finance_recurring", {})
        results.append(last_tool_result(p))
        return out("Budget set; your subscriptions are listed.")

    use(app, _finance_run(agent))
    run_id = await start(client, h, "Set a ₹5,000 food budget and list my subscriptions")
    await drain(app)
    run = await detail(client, h, run_id)
    assert [(c["tool"], c["decision"], c["level"]) for c in run["steps"][0]["tool_calls"]] == [
        ("finance_set_budget", "allow", 2),
        ("finance_recurring", "allow", 1),
    ]
    assert results[0] == {"category": "Food & dining", "month": None, "amount": 500000}
    assert [i["name"] for i in results[1]["items"] if i["kind"] == "subscription"] == [
        "Netflix Entertainment"
    ]
    budgets = (await client.get(f"{F}/budgets", headers=h)).json()["items"]
    assert budgets[0]["category"] == "Food & dining" and budgets[0]["budget"] == 500000


async def test_checkpoint_13_payment_is_prepared_only_after_approval(
    app: FastAPI,
    client: httpx.AsyncClient,
    local_models: None,  # noqa: F811
) -> None:
    h = await owner(client)
    prepared: list[dict[str, Any]] = []

    def agent(p: dict[str, Any]) -> bytes:
        n = tools_done(p)
        if n == 0:
            return tool_call_reply(
                "finance_prepare_payment",
                {"payee": "Ravi Kumar", "amount": 18000, "upi_id": "ravi.landlord@okaxis", "note": "rent"},
            )
        if n == 1:
            prepared.append(last_tool_result(p))
            # A request that carries a PIN is refused before it reaches the tool.
            return tool_call_reply(
                "finance_prepare_payment", {"payee": "Asha", "amount": 10, "note": "UPI PIN 4321"}
            )
        return out("Prepared the rent payment for you to approve in your UPI app.")

    use(app, _finance_run(agent))
    run_id = await start(client, h, "Prepare my ₹18,000 rent payment to Ravi")
    await drain(app)
    ap = (await client.get(AP, headers=h)).json()["items"][0]
    assert ap["tool"] == "finance_prepare_payment" and ap["level"] == 3 and not ap["needs_code"]
    assert ap["summary"] == (
        "Prepare a UPI payment of ₹18,000 to Ravi Kumar (ravi.landlord@okaxis) "
        "for you to pay in your own UPI app"
    )
    assert (await client.get(f"{F}/payments", headers=h)).json() == []  # nothing before approval
    r = await client.post(f"{AP}/{ap['id']}/approve", headers=h, json={})
    assert r.status_code == 200, r.text
    await drain(app)
    pays = (await client.get(f"{F}/payments", headers=h)).json()
    assert len(pays) == 1 and pays[0]["status"] == "prepared" and pays[0]["created_by"] == "finance"
    assert pays[0]["upi_link"].startswith("upi://pay?pa=ravi.landlord@okaxis")
    run = await detail(client, h, run_id)
    calls = run["steps"][0]["tool_calls"]
    assert [(c["tool"], c["decision"]) for c in calls] == [
        ("finance_prepare_payment", "approval"),
        ("finance_prepare_payment", "deny"),
    ]
    assert "security policy" in calls[1]["reason"]
    assert prepared  # the model was told the payment waits for approval
    assert (await txs(client, h))["total"] == 0
    assert run["status"] == "completed"


@pytest.mark.parametrize("month", ["2026-1", "26-11", "2026-00"])
async def test_bad_months_are_refused(client: httpx.AsyncClient, month: str) -> None:
    h = await owner(client)
    assert (await client.get(f"{F}/budgets", headers=h, params={"month": month})).status_code == 422

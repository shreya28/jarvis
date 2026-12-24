"""Long-term memory: storage, versioning, safety filter, hybrid search, procedures, export/import,
recall during chat and learning from conversation. Embeddings come from the offline hash embedder."""

from __future__ import annotations

import asyncio
import base64
import json
import uuid
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from jarvis.modules.conversations import router as conv_router
from jarvis.modules.llm.tools import ToolContext, run_tool
from jarvis.modules.memory import archive
from jarvis.modules.memory.embeddings import EmbeddingUnavailable, HashEmbedder, OllamaEmbedder
from jarvis.modules.memory.extract import parse_candidates, worth_extracting
from jarvis.modules.memory.service import normalize_subject, sensitive_reason
from tests.conftest import register_owner
from tests.fake_llm import FakeProviders, text_reply

M = "/api/v1/memory"


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def owner(client: httpx.AsyncClient, email: str = "owner@example.com") -> dict[str, str]:
    return bearer((await register_owner(client, email))["access_token"])


def problem(r: httpx.Response) -> str:
    return str(r.json()["type"]).rsplit("/", 1)[-1]


async def add(client: httpx.AsyncClient, h: dict[str, str], **body: Any) -> dict[str, Any]:
    r = await client.post(f"{M}/items", headers=h, json=body)
    assert r.status_code == 201, r.text
    return r.json()  # type: ignore[no-any-return]


async def drain(app: FastAPI) -> None:
    tasks = list(app.state.background_tasks)
    if tasks:
        await asyncio.gather(*tasks)


@pytest.fixture
def local_models(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake(_settings: object) -> list[str]:
        return ["granite-test"]

    monkeypatch.setattr(conv_router, "ollama_chat_models", fake)


# ------------------------------------------------------------------------------------------- units


@pytest.mark.parametrize(
    ("text", "blocked"),
    [
        ("My pin code is 600001", False),
        ("Lives in Chennai and likes filter coffee", False),
        ("My UPI PIN is 4321", True),
        ("password is hunter2", True),
        ("OTP 445566", True),
        ("card 4111 1111 1111 1111", True),
        ("call me on 98765 43210", True),
        ("Aadhaar ends with 1234", True),
        ("my api key is abc", True),
    ],
)
def test_sensitive_filter(text: str, blocked: bool) -> None:
    assert (sensitive_reason(text) is not None) is blocked


def test_normalize_subject() -> None:
    assert normalize_subject("  Home   City. ") == "home city"


def test_parse_candidates_is_lenient_about_wrapping_and_strict_about_content() -> None:
    raw = 'Sure!\n```json\n{"memories": [{"kind": "fact", "subject": "home city",'
    raw += ' "content": "Lives in Chennai."},'
    raw += ' {"kind": "weird", "subject": "x", "content": "y"}, {"kind": "preference", "subject": "coffee",'
    raw += ' "content": "Prefers filter coffee.", "importance": 4}]}\n```'
    got = parse_candidates(raw)
    assert [(c.kind, c.subject) for c in got] == [("fact", "home city"), ("preference", "coffee")]
    assert parse_candidates("no json here") == [] and parse_candidates("{broken") == []


def test_worth_extracting_gate() -> None:
    assert worth_extracting("I moved to Bengaluru last month")
    assert not worth_extracting("What time is it?")
    assert not worth_extracting("my UPI PIN is 1234, remember it")


async def test_hash_embedder_is_deterministic_and_normalised() -> None:
    e = HashEmbedder()
    [a, b] = await e.embed(["filter coffee in Chennai", "filter coffee in Chennai"])
    assert a == b and abs(sum(x * x for x in a) - 1.0) < 1e-9 and len(a) == 768


async def test_ollama_embedder_reports_unavailable(settings: Any) -> None:
    with pytest.raises(EmbeddingUnavailable):
        await OllamaEmbedder(settings.model_copy(update={"embed_timeout_seconds": 2})).embed(["x"])


def test_archive_encryption_round_trip_and_tamper() -> None:
    blob = archive.encrypt(b'{"hello": 1}', "correct horse battery")
    assert blob.startswith(b"JMEM1") and b"hello" not in blob
    assert archive.decrypt(blob, "correct horse battery") == b'{"hello": 1}'
    with pytest.raises(archive.BundleError):
        archive.decrypt(blob, "wrong passphrase!!")
    with pytest.raises(archive.BundleError):
        archive.decrypt(blob[:-1] + bytes([blob[-1] ^ 1]), "correct horse battery")
    with pytest.raises(archive.BundleError):
        archive.encrypt(b"x", "short")


# -------------------------------------------------------------------------------------------- items


async def test_requires_auth(client: httpx.AsyncClient) -> None:
    for path in ("/items", "/stats", "/procedures"):
        assert (await client.get(M + path)).status_code == 401


async def test_create_version_and_history(client: httpx.AsyncClient) -> None:
    h = await owner(client)
    item = await add(client, h, kind="fact", subject="Home city", content="Lives in Chennai.")
    assert item["subject"] == "home city" and item["version"] == 1 and item["source"] == "manual"
    assert item["embedded"] is True

    # Same kind + subject: a new version of the same item, never a duplicate.
    again = await add(client, h, kind="fact", subject="home city", content="Lives in Bengaluru.")
    assert again["id"] == item["id"] and again["version"] == 2
    same = await add(client, h, kind="fact", subject="home city", content="lives in bengaluru")
    assert same["version"] == 2

    r = await client.patch(f"{M}/items/{item['id']}", headers=h, json={"pinned": True, "importance": 5})
    assert r.json()["pinned"] is True and r.json()["version"] == 2  # no content change, no new version
    r = await client.patch(f"{M}/items/{item['id']}", headers=h, json={"content": "Lives in Pune."})
    assert r.json()["version"] == 3

    detail = (await client.get(f"{M}/items/{item['id']}", headers=h)).json()
    assert [v["content"] for v in detail["versions"]] == [
        "Lives in Pune.",
        "Lives in Bengaluru.",
        "Lives in Chennai.",
    ]
    assert [v["reason"] for v in detail["versions"]] == ["Edited by you", "Added by you", "Added by you"]

    listed = (await client.get(f"{M}/items", headers=h)).json()
    assert listed["total"] == 1


async def test_sensitive_data_is_refused(client: httpx.AsyncClient) -> None:
    h = await owner(client)
    r = await client.post(f"{M}/items", headers=h, json={"subject": "bank", "content": "UPI PIN is 1234"})
    assert r.status_code == 422 and problem(r) == "sensitive-data"
    item = await add(client, h, subject="phone", content="Uses an Android phone")
    r = await client.patch(f"{M}/items/{item['id']}", headers=h, json={"content": "Number 98765 43210"})
    assert r.status_code == 422 and problem(r) == "sensitive-data"
    assert (
        await client.post(f"{M}/items", headers=h, json={"kind": "secret", "subject": "a", "content": "b"})
    ).status_code == 422


async def test_ownership_and_delete(client: httpx.AsyncClient, app: FastAPI) -> None:
    h = await owner(client)
    item = await add(client, h, subject="sister", kind="person", content="Sister is called Priya.")
    other_id = uuid.uuid4()
    assert (await client.get(f"{M}/items/{other_id}", headers=h)).status_code == 404
    assert (await client.delete(f"{M}/items/{item['id']}", headers=h)).status_code == 204
    assert (await client.get(f"{M}/items/{item['id']}", headers=h)).status_code == 404
    stats = (await client.get(f"{M}/stats", headers=h)).json()
    assert stats["total"] == 0 and stats["embedded"] == 0


async def test_hybrid_search_and_stats(client: httpx.AsyncClient) -> None:
    h = await owner(client)
    await add(
        client,
        h,
        kind="preference",
        subject="coffee",
        content="Prefers strong filter coffee with little sugar.",
    )
    await add(client, h, kind="person", subject="manager", content="Manager is Arjun, based in Mumbai.")
    await add(
        client, h, kind="project", subject="current project", content="Building JARVIS, a personal assistant."
    )

    hits = (await client.get(f"{M}/items", headers=h, params={"q": "filter coffee"})).json()["items"]
    assert hits[0]["subject"] == "coffee" and "words match" in hits[0]["reasons"] and hits[0]["score"] > 0
    assert all(x["subject"] != "manager" for x in hits)

    hits = (await client.get(f"{M}/items", headers=h, params={"q": "arjun", "kind": "person"})).json()[
        "items"
    ]
    assert [x["subject"] for x in hits] == ["manager"]
    assert (await client.get(f"{M}/items", headers=h, params={"q": "arjun", "kind": "project"})).json()[
        "items"
    ] == []

    stats = (await client.get(f"{M}/stats", headers=h)).json()
    assert stats["total"] == 3 and stats["embedded"] == 3 and stats["pending_embeddings"] == 0
    assert stats["by_kind"]["person"] == 1 and stats["embed_model"] == "test-hash-embedder"


async def test_items_saved_without_embedding_are_reindexed(client: httpx.AsyncClient, app: FastAPI) -> None:
    h = await owner(client)
    app.state.embedder = OllamaEmbedder(app.state.settings.model_copy(update={"embed_timeout_seconds": 1}))
    item = await add(client, h, subject="gym", content="Goes to the gym on weekdays.")
    assert item["embedded"] is False
    # Full-text search still finds it while embeddings are unavailable.
    hits = (await client.get(f"{M}/items", headers=h, params={"q": "gym"})).json()["items"]
    assert [x["id"] for x in hits] == [item["id"]]

    app.state.embedder = HashEmbedder()
    assert (await client.get(f"{M}/stats", headers=h)).json()["pending_embeddings"] == 1
    assert (await client.post(f"{M}/reindex", headers=h)).json() == {"embedded": 1}
    assert (await client.get(f"{M}/stats", headers=h)).json()["pending_embeddings"] == 0


async def test_forget_all_needs_the_phrase(client: httpx.AsyncClient) -> None:
    h = await owner(client)
    await add(client, h, subject="a thing", content="Something harmless.")
    assert (await client.post(f"{M}/forget-all", headers=h, json={"confirm": "yes"})).status_code == 422
    r = await client.post(f"{M}/forget-all", headers=h, json={"confirm": "DELETE ALL MEMORIES"})
    assert r.json() == {"memories": 1, "procedures": 0}


# --------------------------------------------------------------------------------------- procedures


async def test_procedures_are_versioned(client: httpx.AsyncClient) -> None:
    h = await owner(client)
    body = {
        "name": "Weekly review",
        "description": "Friday wrap-up",
        "steps": ["Check calendar", "List wins"],
    }
    r = await client.post(f"{M}/procedures", headers=h, json=body)
    assert r.status_code == 201 and r.json()["version"] == 1
    pid = r.json()["id"]
    assert (await client.post(f"{M}/procedures", headers=h, json=body)).status_code == 409
    r = await client.put(
        f"{M}/procedures/{pid}",
        headers=h,
        json={**body, "steps": ["Check calendar", "List wins", "Plan next week"]},
    )
    assert r.json()["version"] == 2
    r = await client.put(
        f"{M}/procedures/{pid}",
        headers=h,
        json={**body, "steps": ["Check calendar", "List wins", "Plan next week"]},
    )
    assert r.json()["version"] == 2  # unchanged: no new version
    detail = (await client.get(f"{M}/procedures/{pid}", headers=h)).json()
    assert [len(v["steps"]) for v in detail["versions"]] == [3, 2]
    bad = {**body, "name": "Pay", "steps": ["Enter the UPI PIN"]}
    assert problem(await client.post(f"{M}/procedures", headers=h, json=bad)) == "sensitive-data"
    assert (await client.delete(f"{M}/procedures/{pid}", headers=h)).status_code == 204
    assert (await client.get(f"{M}/procedures", headers=h)).json() == []


# ----------------------------------------------------------------------------------- export/import


async def test_export_import_round_trip(client: httpx.AsyncClient) -> None:
    h = await owner(client)
    await add(client, h, subject="home city", content="Lives in Chennai.", pinned=True)
    await add(client, h, subject="home city", content="Lives in Bengaluru.")
    await client.post(f"{M}/procedures", headers=h, json={"name": "Morning", "steps": ["Read the brief"]})

    assert (await client.post(f"{M}/export", headers=h, json={"passphrase": "short"})).status_code == 422
    r = await client.post(f"{M}/export", headers=h, json={"passphrase": "a long test passphrase"})
    assert r.status_code == 200 and r.headers["content-type"] == "application/octet-stream"
    assert "attachment" in r.headers["content-disposition"] and r.headers["cache-control"] == "no-store"
    blob = r.content
    assert b"Bengaluru" not in blob
    bundle = json.loads(archive.decrypt(blob, "a long test passphrase"))
    assert bundle["counts"] == {"memories": 1, "procedures": 1}
    assert [v["content"] for v in bundle["payload"]["memories"][0]["history"]] == [
        "Lives in Chennai.",
        "Lives in Bengaluru.",
    ]

    data = base64.b64encode(blob).decode()
    r = await client.post(f"{M}/import", headers=h, json={"passphrase": "nope nope nope", "data": data})
    assert r.status_code == 422 and problem(r) == "bundle-invalid"

    # Import into a fresh account (second owner is refused, so wipe first and import back).
    await client.post(f"{M}/forget-all", headers=h, json={"confirm": "DELETE ALL MEMORIES"})
    r = await client.post(
        f"{M}/import", headers=h, json={"passphrase": "a long test passphrase", "data": data}
    )
    assert r.json() == {"created": 1, "updated": 0, "unchanged": 0, "skipped": 0, "procedures": 1}
    items = (await client.get(f"{M}/items", headers=h)).json()["items"]
    assert (
        items[0]["content"] == "Lives in Bengaluru." and items[0]["source"] == "import" and items[0]["pinned"]
    )
    r = await client.post(
        f"{M}/import", headers=h, json={"passphrase": "a long test passphrase", "data": data}
    )
    assert r.json()["unchanged"] == 1

    # A bundle whose payload was altered fails the checksum even with the right passphrase.
    bundle["payload"]["memories"][0]["content"] = "Lives in Delhi."
    forged = archive.encrypt(json.dumps(bundle).encode(), "a long test passphrase")
    r = await client.post(
        f"{M}/import",
        headers=h,
        json={"passphrase": "a long test passphrase", "data": base64.b64encode(forged).decode()},
    )
    assert r.status_code == 422 and "Checksum" in r.json()["detail"]
    r = await client.post(f"{M}/import", headers=h, json={"passphrase": "x", "data": "not base64!"})
    assert r.status_code == 422


# ------------------------------------------------------------------------------------ chat recall


async def test_chat_uses_memories_and_records_them(
    client: httpx.AsyncClient, app: FastAPI, local_models: None
) -> None:
    h = await owner(client)
    await client.patch("/api/v1/settings", headers=h, json={"learn_from_conversations": False})
    mem = await add(client, h, kind="preference", subject="coffee", content="Prefers filter coffee.")
    pinned = await add(
        client, h, kind="fact", subject="name to use", content="Likes to be called Boss.", pinned=True
    )
    await add(client, h, kind="person", subject="dentist", content="Dentist is Dr. Rao.")
    fake = FakeProviders({"ollama": [text_reply("Filter coffee it is.")]})
    app.state.llm_client_factory = fake.factory
    cid = (await client.post("/api/v1/conversations", headers=h, json={})).json()["id"]

    r = await client.post(
        f"/api/v1/conversations/{cid}/messages", headers=h, json={"content": "Suggest a coffee for me"}
    )
    events = [(b.split("\n")[0][7:], json.loads(b.split("\n")[1][6:])) for b in r.text.strip().split("\n\n")]
    memory_event = next(d for k, d in events if k == "memory")
    ids = {x["id"] for x in memory_event["items"]}
    assert {mem["id"], pinned["id"]} <= ids and all(x["subject"] != "dentist" for x in memory_event["items"])

    system = fake.requests[0][1]["messages"][0]["content"]
    assert (
        "Prefers filter coffee." in system
        and "Likes to be called Boss." in system
        and "Dr. Rao" not in system
    )
    done = events[-1][1]["message"]
    assert {x["id"] for x in done["memory_refs"]} == ids

    working = (await client.get(f"{M}/working/{cid}", headers=h)).json()
    assert {x["id"] for x in working["recalled"]} == ids and working["turns"] == 1
    used = (await client.get(f"{M}/items/{mem['id']}", headers=h)).json()
    assert used["use_count"] == 1 and used["last_used_at"]
    assert (await client.get(f"{M}/working/{uuid.uuid4()}", headers=h)).status_code == 404

    # Turning memory off sends nothing.
    await client.patch("/api/v1/settings", headers=h, json={"use_memory": False})
    await client.post(
        f"/api/v1/conversations/{cid}/messages", headers=h, json={"content": "Suggest a coffee for me"}
    )
    assert "Prefers filter coffee." not in fake.requests[-1][1]["messages"][0]["content"]

    # Episodic search finds the exchange.
    eps = (await client.get(f"{M}/episodes", headers=h, params={"q": "coffee"})).json()
    assert eps and eps[0]["conversation_id"] == cid and "«" in eps[0]["snippet"]


async def test_learning_from_conversation(
    client: httpx.AsyncClient, app: FastAPI, local_models: None
) -> None:
    h = await owner(client)
    learned = json.dumps(
        {
            "memories": [
                {"kind": "fact", "subject": "home city", "content": "Lives in Chennai.", "importance": 4},
                {"kind": "fact", "subject": "bank", "content": "UPI PIN is 1234."},
            ]
        }
    )
    fake = FakeProviders({"ollama": [text_reply("Noted, Chennai!"), text_reply(learned, split=1)]})
    app.state.llm_client_factory = fake.factory
    cid = (await client.post("/api/v1/conversations", headers=h, json={})).json()["id"]
    r = await client.post(
        f"/api/v1/conversations/{cid}/messages", headers=h, json={"content": "I live in Chennai now"}
    )
    user_msg_id = json.loads(r.text.split("\n\n")[0].split("\n")[1][6:])["user_message_id"]
    await drain(app)

    extract_request = fake.requests[1][1]["messages"]
    assert extract_request[1] == {
        "role": "user",
        "content": "I live in Chennai now",
    }  # only the owner's words
    items = (await client.get(f"{M}/items", headers=h)).json()["items"]
    assert [(i["subject"], i["source"]) for i in items] == [
        ("home city", "conversation")
    ]  # PIN candidate dropped
    assert items[0]["source_message_id"] == user_msg_id and items[0]["source_conversation_id"] == cid
    assert items[0]["embedded"] is True

    # Questions don't trigger extraction; the setting turns it off entirely.
    before = len(fake.requests)
    await client.post(
        f"/api/v1/conversations/{cid}/messages", headers=h, json={"content": "What is the time?"}
    )
    await drain(app)
    assert len(fake.requests) == before + 1
    await client.patch("/api/v1/settings", headers=h, json={"learn_from_conversations": False})
    await client.post(f"/api/v1/conversations/{cid}/messages", headers=h, json={"content": "I moved to Pune"})
    await drain(app)
    assert len(fake.requests) == before + 2


async def test_search_memory_tool(client: httpx.AsyncClient, app: FastAPI) -> None:
    h = await owner(client)
    await add(client, h, kind="person", subject="sister", content="Sister Priya lives in Delhi.")
    me = (await client.get("/api/v1/auth/me", headers=h)).json()
    async with app.state.db.sessionmaker() as s:
        ctx = ToolContext(
            session=s, user_id=uuid.UUID(me["id"]), timezone="Asia/Kolkata", embedder=HashEmbedder()
        )
        ok, result = await run_tool(
            ctx, "search_memory", json.dumps({"query": "Priya", "include_conversations": True})
        )
        assert ok and result["memories"][0]["subject"] == "sister" and result["conversation_excerpts"] == []
        ok, result = await run_tool(ctx, "search_memory", "{}")
        assert ok and "error" in result


async def test_benchmark_runs_offline(client: httpx.AsyncClient, app: FastAPI) -> None:
    """The synthetic benchmark (real numbers come from `python -m jarvis.modules.memory.benchmark`)."""
    from jarvis.modules.memory.benchmark import run_benchmark

    h = await owner(client)
    me = (await client.get("/api/v1/auth/me", headers=h)).json()
    async with app.state.db.sessionmaker() as s:
        report = await run_benchmark(s, HashEmbedder(), uuid.UUID(me["id"]))
        await s.rollback()
    modes = {m["mode"]: m for m in report["modes"]}
    assert modes["text"]["recall@1"]["keyword"] == 1.0
    assert modes["hybrid"]["recall@3"]["keyword"] >= modes["text"]["recall@3"]["keyword"]
    assert report["updates"]["stale_returned"] == 0
    assert (await client.get(f"{M}/stats", headers=h)).json()["total"] == 0  # rolled back, nothing left

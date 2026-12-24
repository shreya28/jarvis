"""Memory quality: contradictions, exact history, duplicates, time-based and entity-based retrieval,
the knowledge graph, the timeline and source attribution. Offline (hash embedder, scripted model)."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import update

from jarvis.modules.conversations import router as conv_router
from jarvis.modules.llm.tools import ToolContext, run_tool
from jarvis.modules.memory.embeddings import HashEmbedder
from jarvis.modules.memory.extract import parse_candidates
from jarvis.modules.memory.models import MemoryItem, MemoryVersion
from tests.fake_llm import FakeProviders, text_reply
from tests.test_memory_api import M, add, drain, owner


@pytest.fixture
def local_models(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake(_settings: object) -> list[str]:
        return ["granite-test"]

    monkeypatch.setattr(conv_router, "ollama_chat_models", fake)


async def _backdate(app: FastAPI, item_id: str, days: int) -> None:
    when = datetime.now(UTC) - timedelta(days=days)
    async with app.state.db.sessionmaker() as s:
        await s.execute(update(MemoryItem).where(MemoryItem.id == uuid.UUID(item_id)).values(created_at=when))
        await s.execute(
            update(MemoryVersion).where(MemoryVersion.item_id == uuid.UUID(item_id)).values(created_at=when)
        )
        await s.commit()


async def _items(client: httpx.AsyncClient, h: dict[str, str], **params: Any) -> list[dict[str, Any]]:
    r = await client.get(f"{M}/items", headers=h, params=params)
    assert r.status_code == 200, r.text
    return r.json()["items"]  # type: ignore[no-any-return]


def test_extraction_reads_new_kinds_dates_and_entities() -> None:
    raw = json.dumps(
        {
            "memories": [
                {
                    "kind": "date",
                    "subject": "mother's birthday",
                    "content": "Mother's birthday is on 14 March.",
                    "date": "2027-03-14",
                    "entities": [{"name": "Amma", "type": "person", "relation": "mother"}, {"name": ""}],
                },
                {
                    "kind": "decision",
                    "subject": "laptop",
                    "content": "Decided to buy a ThinkPad.",
                    "date": "null",
                },
                {"kind": "goal", "subject": "running", "content": "Wants to run a 10k.", "entities": "none"},
            ]
        }
    )
    c = parse_candidates(raw)
    assert [x.kind for x in c] == ["date", "decision", "goal"]
    assert c[0].date is not None and c[0].date.isoformat() == "2027-03-14"
    assert [(e.name, e.type, e.relation) for e in c[0].entities] == [("Amma", "person", "mother")]
    assert c[1].date is None and c[2].entities == []


async def test_contradiction_keeps_history_and_recalls_only_the_new_value(
    client: httpx.AsyncClient, app: FastAPI, local_models: None
) -> None:
    h = await owner(client)
    first = await add(client, h, kind="fact", subject="Home city", content="Lives in Chennai.")
    second = await add(client, h, kind="fact", subject="home city", content="Lives in Bengaluru.")
    assert second["id"] == first["id"] and second["version"] == 2 and second["outcome"] == "updated"

    detail = (await client.get(f"{M}/items/{first['id']}", headers=h)).json()
    # Exact historical recall: the original wording, its time and why it changed are all kept.
    assert [(v["version"], v["content"]) for v in detail["versions"]] == [
        (2, "Lives in Bengaluru."),
        (1, "Lives in Chennai."),
    ]
    assert all(v["created_at"] and v["reason"] and v["source"] == "manual" for v in detail["versions"])
    assert len(await _items(client, h)) == 1  # one item, not two

    # The current value is what gets recalled; the old one is not presented as current.
    fake = FakeProviders({"ollama": [text_reply("Bengaluru.")]})
    app.state.llm_client_factory = fake.factory
    await client.patch("/api/v1/settings", headers=h, json={"learn_from_conversations": False})
    cid = (await client.post("/api/v1/conversations", headers=h, json={})).json()["id"]
    await client.post(
        f"/api/v1/conversations/{cid}/messages", headers=h, json={"content": "Which city do I live in?"}
    )
    system = fake.requests[0][1]["messages"][0]["content"]
    assert "Lives in Bengaluru." in system and "Chennai" not in system


async def test_duplicates_under_another_label_are_not_stored_twice(client: httpx.AsyncClient) -> None:
    h = await owner(client)
    a = await add(client, h, kind="preference", subject="coffee", content="Prefers filter coffee.")
    b = await add(client, h, kind="preference", subject="morning drink", content="prefers  filter coffee")
    assert b["id"] == a["id"] and b["outcome"] == "duplicate" and b["subject"] == "coffee"
    # A different kind is a different memory.
    c = await add(client, h, kind="fact", subject="drink", content="Prefers filter coffee.")
    assert c["id"] != a["id"] and c["outcome"] == "created"
    assert len(await _items(client, h)) == 2


async def test_temporal_retrieval(client: httpx.AsyncClient, app: FastAPI) -> None:
    h = await owner(client)
    old = await add(client, h, kind="decision", subject="editor", content="Decided to use VS Code.")
    new = await add(client, h, kind="decision", subject="framework", content="Decided to use FastAPI.")
    dated = await add(
        client,
        h,
        kind="date",
        subject="mother's birthday",
        content="Mother's birthday.",
        happened_on="2027-03-14",
    )
    await _backdate(app, old["id"], 40)
    today = datetime.now(UTC).date()

    recent = await _items(client, h, learned_from=(today - timedelta(days=7)).isoformat())
    assert {i["id"] for i in recent} == {new["id"], dated["id"]}
    earlier = await _items(client, h, learned_to=(today - timedelta(days=30)).isoformat())
    assert [i["id"] for i in earlier] == [old["id"]]
    # Search respects the window too.
    hits = await _items(client, h, q="decided", learned_to=(today - timedelta(days=30)).isoformat())
    assert [i["id"] for i in hits] == [old["id"]]
    march = await _items(client, h, happened_from="2027-03-01", happened_to="2027-03-31")
    assert [i["id"] for i in march] == [dated["id"]] and march[0]["happened_on"] == "2027-03-14"

    # The model's tool can ask for a time window as well.
    me = (await client.get("/api/v1/auth/me", headers=h)).json()
    async with app.state.db.sessionmaker() as s:
        ctx = ToolContext(session=s, user_id=uuid.UUID(me["id"]), timezone="UTC", embedder=HashEmbedder())
        ok, result = await run_tool(
            ctx,
            "search_memory",
            json.dumps({"query": "decided", "learned_before": (today - timedelta(days=30)).isoformat()}),
        )
    assert ok and [m["subject"] for m in result["memories"]] == ["editor"]

    # Timeline: newest first, with the dated event placed at its own date.
    tl = (await client.get(f"{M}/timeline", headers=h)).json()["entries"]
    assert tl[0]["event"] == "happened" and tl[0]["subject"] == "mother's birthday"
    assert [e["subject"] for e in tl if e["event"] == "added"] == ["mother's birthday", "framework", "editor"]
    await client.patch(f"{M}/items/{new['id']}", headers=h, json={"content": "Decided to use Django."})
    tl = (await client.get(f"{M}/timeline", headers=h)).json()["entries"]
    changed = [e for e in tl if e["event"] == "changed"]
    assert (
        len(changed) == 1 and changed[0]["content"] == "Decided to use Django." and changed[0]["version"] == 2
    )
    page = (await client.get(f"{M}/timeline", headers=h, params={"limit": 2})).json()
    assert len(page["entries"]) == 2 and page["next_before"]
    rest = (await client.get(f"{M}/timeline", headers=h, params={"before": page["next_before"]})).json()
    assert rest["entries"] and all(e["at"] < page["next_before"] for e in rest["entries"])


async def test_entities_graph_and_entity_recall(
    client: httpx.AsyncClient, app: FastAPI, local_models: None
) -> None:
    h = await owner(client)
    sister = await add(
        client,
        h,
        kind="person",
        subject="sister",
        content="Sister lives in Delhi and is a doctor.",
        entities=[
            {"name": "Priya", "type": "person", "relation": "sister"},
            {"name": "Delhi", "type": "place", "relation": ""},
        ],
    )
    proj = await add(
        client,
        h,
        kind="project",
        subject="current project",
        content="Building JARVIS with Priya's help.",
        entities=[{"name": "JARVIS", "type": "project", "relation": "works on"}, {"name": "priya"}],
    )
    assert {e["name"] for e in sister["entities"]} == {"Priya", "Delhi"}
    entities = (await client.get(f"{M}/entities", headers=h)).json()
    priya = next(e for e in entities if e["name"] == "Priya")
    assert priya["type"] == "person" and priya["memories"] == 2  # "priya" matched the same entity

    # Entity-based and project-based retrieval.
    linked = await _items(client, h, entity=priya["id"])
    assert {i["id"] for i in linked} == {sister["id"], proj["id"]}
    jarvis = next(e for e in entities if e["name"] == "JARVIS")
    assert [i["id"] for i in await _items(client, h, entity=jarvis["id"])] == [proj["id"]]

    graph = (await client.get(f"{M}/graph", headers=h)).json()
    labels = {(e["source"], e["target"]): e["label"] for e in graph["edges"]}
    assert labels[("you", priya["id"])] == "sister" and labels[("you", jarvis["id"])] == "works on"
    assert any({e["source"], e["target"]} == {priya["id"], jarvis["id"]} for e in graph["edges"])

    # Naming a person in chat brings their memories, even with no other matching words.
    fake = FakeProviders({"ollama": [text_reply("Say hi to her.")]})
    app.state.llm_client_factory = fake.factory
    await client.patch("/api/v1/settings", headers=h, json={"learn_from_conversations": False})
    cid = (await client.post("/api/v1/conversations", headers=h, json={})).json()["id"]
    await client.post(f"/api/v1/conversations/{cid}/messages", headers=h, json={"content": "Priya called"})
    assert "Sister lives in Delhi" in fake.requests[0][1]["messages"][0]["content"]

    # Replacing links and deleting memories removes entities nobody refers to.
    await client.patch(f"{M}/items/{sister['id']}", headers=h, json={"entities": []})
    names = {e["name"] for e in (await client.get(f"{M}/entities", headers=h)).json()}
    assert "Delhi" not in names and "Priya" in names
    await client.delete(f"{M}/items/{proj['id']}", headers=h)
    assert (await client.get(f"{M}/entities", headers=h)).json() == []

    # Sensitive names are never stored as entities.
    odd = await add(
        client, h, kind="fact", subject="gym", content="Goes to the gym.", entities=[{"name": "PIN 4321"}]
    )
    assert odd["entities"] == []


async def test_learning_attributes_source_and_links_entities(
    client: httpx.AsyncClient, app: FastAPI, local_models: None
) -> None:
    h = await owner(client)
    learned = json.dumps(
        {
            "memories": [
                {
                    "kind": "person",
                    "subject": "sister",
                    "content": "Has a sister named Priya who lives in Delhi.",
                    "entities": [
                        {"name": "Priya", "type": "person", "relation": "sister"},
                        {"name": "Delhi", "type": "place", "relation": ""},
                    ],
                },
                {
                    "kind": "goal",
                    "subject": "marathon",
                    "content": "Wants to run a marathon.",
                    "date": "2027-02-01",
                },
            ]
        }
    )
    fake = FakeProviders({"ollama": [text_reply("Lovely."), text_reply(learned, split=1)]})
    app.state.llm_client_factory = fake.factory
    cid = (await client.post("/api/v1/conversations", headers=h, json={})).json()["id"]
    r = await client.post(
        f"/api/v1/conversations/{cid}/messages",
        headers=h,
        json={"content": "My sister Priya lives in Delhi, and I want to run a marathon on 1 Feb"},
    )
    user_msg_id = json.loads(r.text.split("\n\n")[0].split("\n")[1][6:])["user_message_id"]
    await drain(app)

    items = {i["subject"]: i for i in await _items(client, h)}
    assert set(items) == {"sister", "marathon"}
    for item in items.values():  # source attribution: back to the exact message and conversation
        assert item["source"] == "conversation"
        assert item["source_message_id"] == user_msg_id and item["source_conversation_id"] == cid
    assert {e["name"] for e in items["sister"]["entities"]} == {"Priya", "Delhi"}
    assert items["marathon"]["kind"] == "goal" and items["marathon"]["happened_on"] == "2027-02-01"
    history = (await client.get(f"{M}/items/{items['sister']['id']}", headers=h)).json()["versions"]
    assert history[0]["source_message_id"] == user_msg_id


async def test_export_import_keeps_dates_and_entities(client: httpx.AsyncClient) -> None:
    import base64

    h = await owner(client)
    await add(
        client,
        h,
        kind="date",
        subject="anniversary",
        content="Wedding anniversary.",
        happened_on="2027-11-02",
        entities=[{"name": "Meera", "type": "person", "relation": "spouse"}],
    )
    blob = (await client.post(f"{M}/export", headers=h, json={"passphrase": "correct horse battery"})).content
    await client.post(f"{M}/forget-all", headers=h, json={"confirm": "DELETE ALL MEMORIES"})
    assert (await client.get(f"{M}/entities", headers=h)).json() == []
    r = await client.post(
        f"{M}/import",
        headers=h,
        json={"passphrase": "correct horse battery", "data": base64.b64encode(blob).decode()},
    )
    assert r.status_code == 200 and r.json()["created"] == 1
    [item] = await _items(client, h)
    assert item["happened_on"] == "2027-11-02"
    assert [(e["name"], e["relation"]) for e in item["entities"]] == [("Meera", "spouse")]

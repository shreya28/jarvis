"""Pairing phones (Phase 17, ADR 0018) against real Postgres + Redis."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
from fastapi import FastAPI
from sqlalchemy import select, update

from jarvis.modules.audit.models import AuditEvent
from jarvis.modules.devices.models import Device, DevicePairing
from jarvis.modules.devices.service import CODE_ALPHABET, PAIR_MAX_FAILS_PER_IP
from jarvis.modules.notifications.models import Notification
from tests.conftest import register_owner

DEV = "/api/v1/devices"


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _owner(client: httpx.AsyncClient) -> dict[str, str]:
    body = await register_owner(client)
    return bearer(body["access_token"])


async def _code(client: httpx.AsyncClient, h: dict[str, str]) -> str:
    r = await client.post(f"{DEV}/pairings", headers=h)
    assert r.status_code == 201, r.text
    assert r.headers["cache-control"] == "no-store"
    return str(r.json()["code"])


async def _pair(client: httpx.AsyncClient, code: str, name: str = "Pixel 8") -> httpx.Response:
    # No cookies: the phone never has the browser's session.
    client.cookies.clear()
    return await client.post(f"{DEV}/pair", json={"code": code, "name": name, "platform": "android"})


async def test_pairing_code_shape_and_only_the_hash_is_stored(
    client: httpx.AsyncClient, app: FastAPI
) -> None:
    h = await _owner(client)
    code = await _code(client, h)
    assert len(code) == 11 and code[5] == "-"
    assert all(c in CODE_ALPHABET for c in code.replace("-", ""))
    async with app.state.db.sessionmaker() as s:
        rows = list((await s.execute(select(DevicePairing))).scalars())
    assert len(rows) == 1 and code.replace("-", "").encode() not in rows[0].code_hash
    assert rows[0].expires_at - datetime.now(UTC) <= timedelta(minutes=10)


async def test_pairing_needs_the_signed_in_owner(client: httpx.AsyncClient) -> None:
    await register_owner(client)
    client.cookies.clear()
    assert (await client.post(f"{DEV}/pairings")).status_code == 401
    assert (await client.get(DEV)).status_code == 401


async def test_pair_gives_tokens_that_work_and_records_it(client: httpx.AsyncClient, app: FastAPI) -> None:
    h = await _owner(client)
    code = await _code(client, h)
    r = await _pair(client, code.lower().replace("-", " "))  # typed loosely on a phone keyboard
    assert r.status_code == 201, r.text
    assert r.headers["cache-control"] == "no-store"
    assert "set-cookie" not in r.headers
    body = r.json()
    assert body["refresh_token"] and body["user"]["email"] == "owner@example.com"
    me = await client.get("/api/v1/auth/me", headers=bearer(body["access_token"]))
    assert me.status_code == 200

    devices = (await client.get(DEV, headers=h)).json()
    assert [(d["name"], d["platform"], d["active"]) for d in devices] == [("Pixel 8", "android", True)]
    sessions = (await client.get("/api/v1/auth/sessions", headers=h)).json()
    assert any("JARVIS android app · Pixel 8" in (s.get("user_agent") or "") for s in sessions)
    async with app.state.db.sessionmaker() as s:
        actions = [a.action for a in (await s.execute(select(AuditEvent))).scalars()]
        notes = [n.title for n in (await s.execute(select(Notification))).scalars()]
    assert "device.paired" in actions and "device.pairing_code_created" in actions
    assert "A phone was paired: Pixel 8" in notes


async def test_a_code_works_once_and_a_new_code_cancels_the_old(client: httpx.AsyncClient) -> None:
    h = await _owner(client)
    first = await _code(client, h)
    second = await _code(client, h)
    assert (await _pair(client, first)).status_code == 401
    assert (await _pair(client, second)).status_code == 201
    again = await _pair(client, second, "Second phone")
    assert again.status_code == 401
    assert "wrong or has expired" in again.json()["detail"]


async def test_expired_code_is_refused(client: httpx.AsyncClient, app: FastAPI) -> None:
    h = await _owner(client)
    code = await _code(client, h)
    async with app.state.db.sessionmaker() as s:
        await s.execute(update(DevicePairing).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
        await s.commit()
    assert (await _pair(client, code)).status_code == 401


async def test_wrong_codes_are_throttled_even_before_a_right_one(client: httpx.AsyncClient) -> None:
    h = await _owner(client)
    code = await _code(client, h)
    for _ in range(PAIR_MAX_FAILS_PER_IP):
        assert (await _pair(client, "AAAAA-AAAAA")).status_code == 401
    blocked = await _pair(client, code)
    assert blocked.status_code == 429


async def test_pair_rejects_bad_input(client: httpx.AsyncClient) -> None:
    h = await _owner(client)
    code = await _code(client, h)
    client.cookies.clear()
    bad_platform = await client.post(f"{DEV}/pair", json={"code": code, "name": "x", "platform": "symbian"})
    assert bad_platform.status_code == 422
    blank = await client.post(f"{DEV}/pair", json={"code": code, "name": "\u200b\n\t", "platform": "ios"})
    assert blank.status_code == 422
    # The code was not spent by the refused requests.
    assert (await _pair(client, code)).status_code == 201


async def test_refresh_rotates_and_reuse_ends_the_device(client: httpx.AsyncClient) -> None:
    h = await _owner(client)
    paired = (await _pair(client, await _code(client, h))).json()
    r1 = await client.post(f"{DEV}/refresh", json={"refresh_token": paired["refresh_token"]})
    assert r1.status_code == 200, r1.text
    new = r1.json()
    assert new["refresh_token"] != paired["refresh_token"] and new["device_id"] == paired["device_id"]
    # The old token presented again looks like theft: the whole lineage ends.
    stolen = await client.post(f"{DEV}/refresh", json={"refresh_token": paired["refresh_token"]})
    assert stolen.status_code == 401
    after = await client.post(f"{DEV}/refresh", json={"refresh_token": new["refresh_token"]})
    assert after.status_code == 401
    devices = (await client.get(DEV, headers=h)).json()
    assert devices[0]["active"] is False


async def test_browser_refresh_tokens_cannot_use_the_device_endpoint(client: httpx.AsyncClient) -> None:
    await register_owner(client)
    browser_token = client.cookies.get("jarvis_refresh")
    assert browser_token
    client.cookies.clear()
    r = await client.post(f"{DEV}/refresh", json={"refresh_token": browser_token})
    assert r.status_code == 401
    assert "not paired" in r.json()["detail"]


async def test_owner_can_remove_a_device_and_its_tokens_stop(client: httpx.AsyncClient, app: FastAPI) -> None:
    h = await _owner(client)
    paired = (await _pair(client, await _code(client, h))).json()
    assert (await client.delete(f"{DEV}/{paired['device_id']}", headers=h)).status_code == 204
    assert (await client.get(DEV, headers=h)).json() == []
    r = await client.post(f"{DEV}/refresh", json={"refresh_token": paired["refresh_token"]})
    assert r.status_code == 401
    # The access token dies with the session (sessions are checked on every request).
    assert (await client.get("/api/v1/auth/me", headers=bearer(paired["access_token"]))).status_code == 401
    assert (await client.delete(f"{DEV}/{paired['device_id']}", headers=h)).status_code == 404
    async with app.state.db.sessionmaker() as s:
        device = (await s.execute(select(Device))).scalar_one()
    assert device.revoked_at is not None


async def test_phone_can_unpair_itself(client: httpx.AsyncClient) -> None:
    h = await _owner(client)
    paired = (await _pair(client, await _code(client, h))).json()
    token = {"refresh_token": paired["refresh_token"]}
    assert (await client.post(f"{DEV}/unpair", json=token)).status_code == 204
    assert (await client.post(f"{DEV}/refresh", json=token)).status_code == 401
    # Unknown tokens get the same answer (no oracle).
    unknown = await client.post(f"{DEV}/unpair", json={"refresh_token": "x" * 43})
    assert unknown.status_code == 204


async def test_sign_out_everywhere_ends_paired_devices_too(client: httpx.AsyncClient) -> None:
    h = await _owner(client)
    paired = (await _pair(client, await _code(client, h))).json()
    assert (await client.post("/api/v1/auth/logout-all", headers=h)).status_code == 204
    r = await client.post(f"{DEV}/refresh", json={"refresh_token": paired["refresh_token"]})
    assert r.status_code == 401


async def test_unknown_device_id_is_not_found(client: httpx.AsyncClient) -> None:
    h = await _owner(client)
    paired = (await _pair(client, await _code(client, h))).json()
    # A random id is not found rather than leaking whether it exists.
    r = await client.delete(f"{DEV}/00000000-0000-0000-0000-000000000000", headers=h)
    assert r.status_code == 404
    assert (await client.get(DEV, headers=bearer(paired["access_token"]))).status_code == 200


async def test_cancel_pairing_code(client: httpx.AsyncClient) -> None:
    h = await _owner(client)
    code = await _code(client, h)
    assert (await client.delete(f"{DEV}/pairings", headers=h)).status_code == 204
    assert (await _pair(client, code)).status_code == 401

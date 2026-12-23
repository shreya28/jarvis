"""Phase 2 endpoints: notifications, activity, settings, session management."""

from __future__ import annotations

import uuid

import httpx

from tests.conftest import STRONG_PASSWORD, register_owner


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def owner(client: httpx.AsyncClient) -> dict[str, str]:
    return bearer((await register_owner(client))["access_token"])


async def test_endpoints_require_auth(client: httpx.AsyncClient) -> None:
    for path in ("/api/v1/notifications", "/api/v1/activity", "/api/v1/settings", "/api/v1/auth/sessions"):
        assert (await client.get(path)).status_code == 401, path


async def test_welcome_notification_and_mark_read(client: httpx.AsyncClient) -> None:
    h = await owner(client)
    r = await client.get("/api/v1/notifications", headers=h)
    body = r.json()
    assert body["unread"] == 1
    item = body["items"][0]
    assert item["source"] == "auth" and item["level"] == "success" and item["read_at"] is None
    assert (await client.post(f"/api/v1/notifications/{item['id']}/read", headers=h)).status_code == 204
    after = (await client.get("/api/v1/notifications?unread_only=true", headers=h)).json()
    assert after == {"items": [], "unread": 0}
    missing = await client.post(f"/api/v1/notifications/{uuid.uuid4()}/read", headers=h)
    assert missing.status_code == 404


async def test_mark_all_read(client: httpx.AsyncClient) -> None:
    h = await owner(client)
    assert (await client.post("/api/v1/notifications/read-all", headers=h)).status_code == 204
    assert (await client.get("/api/v1/notifications", headers=h)).json()["unread"] == 0


async def test_reuse_detection_raises_security_notification(client: httpx.AsyncClient) -> None:
    h = await owner(client)
    first = client.cookies.get("jarvis_refresh")
    await client.post("/api/v1/auth/refresh")
    client.cookies.clear()
    client.cookies.set("jarvis_refresh", first)  # type: ignore[arg-type]
    assert (await client.post("/api/v1/auth/refresh")).status_code == 401
    # Session family is dead; sign in again to read notifications.
    client.cookies.clear()
    login = await client.post(
        "/api/v1/auth/login", json={"email": "owner@example.com", "password": STRONG_PASSWORD}
    )
    h = bearer(login.json()["access_token"])
    levels = [n["level"] for n in (await client.get("/api/v1/notifications", headers=h)).json()["items"]]
    assert "warning" in levels


async def test_activity_lists_real_events_newest_first_with_paging(client: httpx.AsyncClient) -> None:
    h = await owner(client)
    for _ in range(3):
        await client.post(
            "/api/v1/auth/login", json={"email": "owner@example.com", "password": STRONG_PASSWORD}
        )
    page = (await client.get("/api/v1/activity?limit=2", headers=h)).json()
    assert [i["label"] for i in page["items"]] == ["Signed in", "Signed in"]
    assert page["next_before"] is not None
    rest = (await client.get(f"/api/v1/activity?limit=50&before={page['next_before']}", headers=h)).json()
    labels = [i["label"] for i in rest["items"]]
    assert labels[-1] == "Owner account created" and rest["next_before"] is None
    sec = (await client.get("/api/v1/activity?category=security", headers=h)).json()
    assert all(i["category"] == "security" for i in sec["items"])


async def test_settings_defaults_patch_and_validation(client: httpx.AsyncClient) -> None:
    h = await owner(client)
    s = (await client.get("/api/v1/settings", headers=h)).json()
    assert s["theme"] == "dark" and s["assistant_name"] == "JARVIS" and s["quiet_hours"]["enabled"] is False
    r = await client.patch(
        "/api/v1/settings",
        headers=h,
        json={"theme": "light", "quiet_hours": {"enabled": True, "start": "23:00", "end": "06:30"}},
    )
    assert r.status_code == 200 and r.json()["theme"] == "light"
    again = (await client.get("/api/v1/settings", headers=h)).json()
    assert again["quiet_hours"] == {"enabled": True, "start": "23:00", "end": "06:30"}
    assert again["density"] == "comfortable"  # untouched keys kept
    bad = await client.patch("/api/v1/settings", headers=h, json={"theme": "neon"})
    assert bad.status_code == 422
    unknown = await client.patch("/api/v1/settings", headers=h, json={"admin": True})
    assert unknown.status_code == 422
    bad_time = await client.patch("/api/v1/settings", headers=h, json={"quiet_hours": {"start": "25:00"}})
    assert bad_time.status_code == 422
    labels = [i["label"] for i in (await client.get("/api/v1/activity", headers=h)).json()["items"]]
    assert "Settings updated" in labels


async def test_sessions_list_and_revoke_other(client: httpx.AsyncClient) -> None:
    h = await owner(client)
    other = await client.post(
        "/api/v1/auth/login", json={"email": "owner@example.com", "password": STRONG_PASSWORD}
    )
    other_h = bearer(other.json()["access_token"])
    sessions = (await client.get("/api/v1/auth/sessions", headers=h)).json()
    assert len(sessions) == 2
    assert sum(s["current"] for s in sessions) == 1
    target = next(s for s in sessions if not s["current"])
    assert (await client.delete(f"/api/v1/auth/sessions/{target['id']}", headers=h)).status_code == 204
    assert (await client.get("/api/v1/auth/me", headers=other_h)).status_code == 401
    assert (await client.get("/api/v1/auth/me", headers=h)).status_code == 200
    assert (await client.delete(f"/api/v1/auth/sessions/{uuid.uuid4()}", headers=h)).status_code == 404

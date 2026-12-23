"""Integration tests for the auth module against real Postgres + Redis."""

from __future__ import annotations

import httpx
from sqlalchemy import select

from jarvis.modules.audit.models import AuditEvent
from jarvis.modules.auth.models import AuthSession, User
from tests.conftest import STRONG_PASSWORD, register_owner

AUTH = "/api/v1/auth"


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def test_status_reports_setup_required_then_closed(client: httpx.AsyncClient) -> None:
    r = await client.get(f"{AUTH}/status")
    assert r.json() == {"setup_required": True, "registration_open": True}
    await register_owner(client)
    r = await client.get(f"{AUTH}/status")
    assert r.json() == {"setup_required": False, "registration_open": False}


async def test_register_first_owner_sets_cookie_and_persists(client: httpx.AsyncClient, app) -> None:  # type: ignore[no-untyped-def]
    body = await register_owner(client, "Owner@Example.Com")
    assert body["user"]["email"] == "owner@example.com"  # normalised
    assert body["user"]["role"] == "owner"
    assert body["token_type"] == "bearer" and body["expires_in"] == 15 * 60
    cookie = client.cookies.get("jarvis_refresh")
    assert cookie
    async with app.state.db.sessionmaker() as s:
        user = (await s.execute(select(User))).scalar_one()
        assert user.password_hash.startswith("$argon2id$")
        assert STRONG_PASSWORD not in user.password_hash
        sess = (await s.execute(select(AuthSession))).scalar_one()
        assert sess.refresh_token_hash != cookie.encode()  # only the hash is stored
        actions = (await s.execute(select(AuditEvent.action))).scalars().all()
        assert "auth.register" in actions


async def test_second_registration_is_closed(client: httpx.AsyncClient) -> None:
    await register_owner(client)
    r = await client.post(
        f"{AUTH}/register",
        json={"email": "intruder@example.com", "display_name": "X", "password": STRONG_PASSWORD},
    )
    assert r.status_code == 403
    assert r.headers["content-type"].startswith("application/problem+json")
    assert r.json()["type"].endswith("registration-closed")


async def test_weak_password_rejected(client: httpx.AsyncClient) -> None:
    r = await client.post(
        f"{AUTH}/register", json={"email": "a@example.com", "display_name": "A", "password": "short"}
    )
    assert r.status_code == 422
    assert "12" in r.json()["detail"]


async def test_invalid_email_is_validation_error(client: httpx.AsyncClient) -> None:
    r = await client.post(
        f"{AUTH}/register", json={"email": "nope", "display_name": "A", "password": STRONG_PASSWORD}
    )
    assert r.status_code == 422
    body = r.json()
    assert body["errors"][0]["field"] == "email"
    assert body["request_id"]


async def test_login_me_and_wrong_password(client: httpx.AsyncClient) -> None:
    await register_owner(client)
    client.cookies.clear()
    bad = await client.post(
        f"{AUTH}/login", json={"email": "owner@example.com", "password": "wrong-password-x"}
    )
    assert bad.status_code == 401
    assert bad.json()["type"].endswith("invalid-credentials")
    unknown = await client.post(
        f"{AUTH}/login", json={"email": "ghost@example.com", "password": "whatever-123456"}
    )
    assert (
        unknown.status_code == 401 and unknown.json()["detail"] == bad.json()["detail"]
    )  # no user enumeration

    ok = await client.post(f"{AUTH}/login", json={"email": "OWNER@example.com", "password": STRONG_PASSWORD})
    assert ok.status_code == 200
    me = await client.get(f"{AUTH}/me", headers=bearer(ok.json()["access_token"]))
    assert me.status_code == 200 and me.json()["email"] == "owner@example.com"


async def test_me_requires_token(client: httpx.AsyncClient) -> None:
    r = await client.get(f"{AUTH}/me")
    assert r.status_code == 401 and r.headers.get("www-authenticate") == "Bearer"
    r = await client.get(f"{AUTH}/me", headers=bearer("garbage"))
    assert r.status_code == 401


async def test_refresh_rotates_and_detects_reuse(client: httpx.AsyncClient) -> None:
    await register_owner(client)
    first = client.cookies.get("jarvis_refresh")
    r1 = await client.post(f"{AUTH}/refresh")
    assert r1.status_code == 200
    second = client.cookies.get("jarvis_refresh")
    assert second and second != first

    # Replay the old (rotated) token: the whole family must be revoked.
    client.cookies.clear()
    client.cookies.set("jarvis_refresh", first)  # type: ignore[arg-type]
    replay = await client.post(f"{AUTH}/refresh")
    assert replay.status_code == 401
    assert "set-cookie" in replay.headers  # cookie cleared
    client.cookies.clear()
    client.cookies.set("jarvis_refresh", second)  # type: ignore[arg-type]
    after = await client.post(f"{AUTH}/refresh")
    assert after.status_code == 401
    # The access token minted from the revoked family stops working too.
    me = await client.get(f"{AUTH}/me", headers=bearer(r1.json()["access_token"]))
    assert me.status_code == 401


async def test_refresh_without_cookie(client: httpx.AsyncClient) -> None:
    r = await client.post(f"{AUTH}/refresh")
    assert r.status_code == 204  # "not signed in" is a normal answer, not an error


async def test_logout_revokes_session_immediately(client: httpx.AsyncClient) -> None:
    body = await register_owner(client)
    token = body["access_token"]
    assert (await client.get(f"{AUTH}/me", headers=bearer(token))).status_code == 200
    r = await client.post(f"{AUTH}/logout")
    assert r.status_code == 204
    assert (await client.get(f"{AUTH}/me", headers=bearer(token))).status_code == 401
    assert (await client.post(f"{AUTH}/refresh")).status_code == 204  # cookie was cleared on logout


async def test_logout_all(client: httpx.AsyncClient) -> None:
    await register_owner(client)
    a = (
        await client.post(f"{AUTH}/login", json={"email": "owner@example.com", "password": STRONG_PASSWORD})
    ).json()
    b = (
        await client.post(f"{AUTH}/login", json={"email": "owner@example.com", "password": STRONG_PASSWORD})
    ).json()
    r = await client.post(f"{AUTH}/logout-all", headers=bearer(a["access_token"]))
    assert r.status_code == 204
    assert (await client.get(f"{AUTH}/me", headers=bearer(b["access_token"]))).status_code == 401


async def test_login_rate_limited_after_five_failures(client: httpx.AsyncClient) -> None:
    await register_owner(client)
    for _ in range(5):
        r = await client.post(
            f"{AUTH}/login", json={"email": "owner@example.com", "password": "wrong-password-x"}
        )
        assert r.status_code == 401
    r = await client.post(f"{AUTH}/login", json={"email": "owner@example.com", "password": STRONG_PASSWORD})
    assert r.status_code == 429  # even the right password is refused while throttled


async def test_registration_can_be_opened_by_config(app_factory) -> None:  # type: ignore[no-untyped-def]
    application = app_factory(allow_registration=True)
    async with application.router.lifespan_context(application):
        transport = httpx.ASGITransport(app=application, client=("127.0.0.1", 50001))
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
            await register_owner(c, "first@example.com")
            second = await register_owner(c, "second@example.com")
            assert second["user"]["role"] == "member"
            dup = await c.post(
                f"{AUTH}/register",
                json={"email": "second@example.com", "display_name": "Dup", "password": STRONG_PASSWORD},
            )
            assert dup.status_code == 409

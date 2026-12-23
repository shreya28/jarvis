"""Unit tests: no database or network."""

from __future__ import annotations

import time
import uuid

import jwt
import pytest

from jarvis.core import security

SECRET = "x" * 40


def test_password_hash_roundtrip() -> None:
    h = security.hash_password("a-very-long-passphrase")
    assert h.startswith("$argon2id$")
    assert security.verify_password("a-very-long-passphrase", h)
    assert not security.verify_password("wrong-passphrase-here", h)


def test_verify_password_with_missing_hash_is_false() -> None:
    assert security.verify_password("anything-at-all", None) is False


def test_verify_password_with_garbage_hash_is_false() -> None:
    assert security.verify_password("anything-at-all", "not-a-hash") is False


@pytest.mark.parametrize(
    ("password", "expected"),
    [
        ("short", "at least 12"),
        ("x" * 129, "at most 128"),
        ("password1234", "too common"),
        ("shreyatest-long-pass", "email name"),
        ("a-perfectly-fine-passphrase", None),
    ],
)
def test_password_policy(password: str, expected: str | None) -> None:
    problem = security.password_problem(password, "shreyatest@example.com")
    if expected is None:
        assert problem is None
    else:
        assert problem is not None and expected in problem


def test_access_token_roundtrip() -> None:
    uid, sid = uuid.uuid4(), uuid.uuid4()
    token = security.create_access_token(uid, sid, SECRET, 15)
    claims = security.decode_access_token(token, SECRET)
    assert claims is not None
    assert claims.user_id == uid and claims.session_id == sid


def test_access_token_wrong_secret_rejected() -> None:
    token = security.create_access_token(uuid.uuid4(), uuid.uuid4(), SECRET, 15)
    assert security.decode_access_token(token, "y" * 40) is None


def test_access_token_expired_rejected() -> None:
    now = int(time.time())
    token = jwt.encode(
        {
            "iss": "jarvis",
            "sub": str(uuid.uuid4()),
            "sid": str(uuid.uuid4()),
            "typ": "access",
            "iat": now - 120,
            "exp": now - 60,
        },
        SECRET,
        algorithm="HS256",
    )
    assert security.decode_access_token(token, SECRET) is None


def test_access_token_wrong_type_rejected() -> None:
    now = int(time.time())
    token = jwt.encode(
        {
            "iss": "jarvis",
            "sub": str(uuid.uuid4()),
            "sid": str(uuid.uuid4()),
            "typ": "refresh",
            "iat": now,
            "exp": now + 60,
        },
        SECRET,
        algorithm="HS256",
    )
    assert security.decode_access_token(token, SECRET) is None


def test_alg_none_rejected() -> None:
    now = int(time.time())
    token = jwt.encode(
        {
            "iss": "jarvis",
            "sub": str(uuid.uuid4()),
            "sid": str(uuid.uuid4()),
            "typ": "access",
            "iat": now,
            "exp": now + 60,
        },
        key=None,
        algorithm="none",
    )
    assert security.decode_access_token(token, SECRET) is None


def test_refresh_token_is_random_and_hashed() -> None:
    a, b = security.new_refresh_token(), security.new_refresh_token()
    assert a != b and len(a) >= 43
    assert len(security.hash_refresh_token(a)) == 32
    assert security.hash_refresh_token(a) == security.hash_refresh_token(a)

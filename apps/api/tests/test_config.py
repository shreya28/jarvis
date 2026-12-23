from __future__ import annotations

import pytest
from pydantic import ValidationError

from jarvis.core.config import Environment, Settings

BASE = {
    "JARVIS_SECRET_KEY": "k" * 40,
    "JARVIS_DATABASE_URL": "postgresql+psycopg://u:p@127.0.0.1:5462/jarvis",
    "JARVIS_TEST_DATABASE_URL": "postgresql+psycopg://u:p@127.0.0.1:5462/jarvis_test",
    "JARVIS_REDIS_URL": "redis://:p@127.0.0.1:6389/0",
}


def make(**env: str) -> Settings:
    return Settings(_env_file=None, **{**BASE, **env})  # type: ignore[arg-type]


def test_short_secret_rejected() -> None:
    with pytest.raises(ValidationError, match="at least 32"):
        make(JARVIS_SECRET_KEY="short")


def test_cors_origins_split() -> None:
    s = make(JARVIS_CORS_ORIGINS="http://a.test, http://b.test")
    assert s.cors_origins == ["http://a.test", "http://b.test"]


def test_production_rejects_wildcard_cors() -> None:
    with pytest.raises(ValidationError, match="Wildcard"):
        make(JARVIS_ENV="production", JARVIS_CORS_ORIGINS="*")


def test_production_rejects_docs() -> None:
    with pytest.raises(ValidationError, match="docs"):
        make(JARVIS_ENV="production", JARVIS_ENABLE_DOCS="true")


def test_production_disables_docs_by_default() -> None:
    s = make(JARVIS_ENV="production")
    assert s.env is Environment.PRODUCTION and s.docs_enabled is False and s.is_production


def test_test_env_uses_test_database() -> None:
    s = make(JARVIS_ENV="test")
    assert s.effective_database_url.endswith("/jarvis_test")


def test_secrets_not_in_repr() -> None:
    s = make()
    assert "k" * 40 not in repr(s)


def test_devtools_reset_refuses_outside_test_env(monkeypatch: pytest.MonkeyPatch) -> None:
    from jarvis import devtools
    from jarvis.core.config import Environment

    class Fake:
        env = Environment.DEVELOPMENT

    monkeypatch.setattr(devtools, "get_settings", lambda: Fake())
    assert devtools.main(["x", "reset-test-db"]) == 2
    assert devtools.main(["x"]) == 2


def test_provider_settings_blank_values_and_prices(monkeypatch: pytest.MonkeyPatch) -> None:
    from jarvis.core.config import Settings

    monkeypatch.setenv("GEMINI_API_KEY", "   ")
    monkeypatch.setenv("JARVIS_MODEL_PRICES", "")
    s = Settings()  # type: ignore[call-arg]
    assert s.gemini_api_key is None
    assert s.model_prices == {}
    monkeypatch.setenv("JARVIS_MODEL_PRICES", '{"gemini:m": [0.5, 1.5]}')
    assert Settings().model_prices == {"gemini:m": (0.5, 1.5)}  # type: ignore[call-arg]


def test_fake_voice_engines_need_test_env() -> None:
    with pytest.raises(ValidationError, match="automated tests only"):
        make(JARVIS_VOICE_FAKE="true", JARVIS_ENV="development")
    assert make(JARVIS_VOICE_FAKE="true", JARVIS_ENV="test").voice_fake is True


def test_tts_voice_name_is_validated() -> None:
    with pytest.raises(ValidationError):
        make(JARVIS_TTS_VOICE="../../etc/passwd")
    assert make(JARVIS_TTS_VOICE="en_US-lessac-medium").tts_voice == "en_US-lessac-medium"

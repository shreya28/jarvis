"""Central configuration. Every setting comes from the environment (or the repo-root .env)."""

from __future__ import annotations

import json
import os
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


def _find_env_file() -> Path | None:
    """The repo-root .env when running from a checkout; None inside a container (env vars only)."""
    override = os.environ.get("JARVIS_ENV_FILE")
    if override:
        return Path(override)
    for parent in Path(__file__).resolve().parents:
        if (parent / ".env.example").is_file() and (parent / "apps").is_dir():
            return parent / ".env"
    return None


ENV_FILE = _find_env_file()

__version__ = "0.19.0"


PIPER_VOICE = r"^[a-z]{2}_[A-Z]{2}-[a-z0-9_]+-(x_low|low|medium|high)$"


class Environment(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    env: Environment = Field(default=Environment.DEVELOPMENT, alias="JARVIS_ENV")
    log_level: str = Field(default="INFO", alias="JARVIS_LOG_LEVEL")
    log_json: bool = Field(default=True, alias="JARVIS_LOG_JSON")
    cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=list, alias="JARVIS_CORS_ORIGINS")
    enable_docs: bool | None = Field(default=None, alias="JARVIS_ENABLE_DOCS")

    secret_key: SecretStr = Field(alias="JARVIS_SECRET_KEY")
    allow_registration: bool = Field(default=False, alias="JARVIS_ALLOW_REGISTRATION")
    access_token_ttl_minutes: int = Field(default=15, ge=1, le=60, alias="JARVIS_ACCESS_TOKEN_TTL_MINUTES")
    refresh_token_ttl_days: int = Field(default=30, ge=1, le=90, alias="JARVIS_REFRESH_TOKEN_TTL_DAYS")

    database_url: SecretStr = Field(alias="JARVIS_DATABASE_URL")
    test_database_url: SecretStr | None = Field(default=None, alias="JARVIS_TEST_DATABASE_URL")
    redis_url: SecretStr = Field(alias="JARVIS_REDIS_URL")

    # ---- AI providers (Phase 3). Keys come only from the local environment / .env. ----
    ollama_base_url: str = Field(default="http://127.0.0.1:11434", alias="OLLAMA_BASE_URL")
    gemini_api_key: SecretStr | None = Field(default=None, alias="GEMINI_API_KEY")
    openrouter_api_key: SecretStr | None = Field(default=None, alias="OPENROUTER_API_KEY")
    xai_api_key: SecretStr | None = Field(default=None, alias="XAI_API_KEY")
    # "provider:model", e.g. "ollama:granite4.1:3b". Empty = first local chat model found.
    default_model: str | None = Field(default=None, alias="JARVIS_DEFAULT_MODEL")
    # Optional JSON: {"provider:model": [usd_per_million_input, usd_per_million_output]}.
    # Costs are only shown for models priced here (or reported by the provider). Never guessed.
    model_prices: Annotated[dict[str, tuple[float, float]], NoDecode] = Field(
        default_factory=dict, alias="JARVIS_MODEL_PRICES"
    )
    llm_timeout_seconds: float = Field(default=120, ge=5, le=600, alias="JARVIS_LLM_TIMEOUT_SECONDS")

    # ---- Voice (Phase 4). Engines run locally; models are fetched only by
    #      `python -m jarvis.modules.voice download`. ----
    voice_model_dir: Path | None = Field(default=None, alias="JARVIS_VOICE_MODEL_DIR")
    stt_model: str = Field(default="base.en", alias="JARVIS_STT_MODEL")
    stt_language: str = Field(default="en", alias="JARVIS_STT_LANGUAGE")
    tts_voice: str = Field(
        default="en_GB-alan-medium",
        pattern=r"^[a-z]{2}_[A-Z]{2}-[a-z0-9_]+-(x_low|low|medium|high)$",
        alias="JARVIS_TTS_VOICE",
    )
    wake_word: str = Field(default="hey_jarvis", alias="JARVIS_WAKE_WORD")
    wake_threshold: float = Field(default=0.5, gt=0, lt=1, alias="JARVIS_WAKE_THRESHOLD")
    voice_idle_unload_seconds: int = Field(
        default=300, ge=30, le=86_400, alias="JARVIS_VOICE_IDLE_UNLOAD_SECONDS"
    )
    # ---- Memory (Phase 5). Embeddings come from the local Ollama server. ----
    embed_model: str = Field(default="nomic-embed-text:v1.5", alias="JARVIS_EMBED_MODEL")
    embed_timeout_seconds: float = Field(default=20, ge=1, le=120, alias="JARVIS_EMBED_TIMEOUT_SECONDS")
    # TEST ONLY: deterministic hash "embeddings" for automated tests. Refused outside JARVIS_ENV=test.
    embed_fake: bool = Field(default=False, alias="JARVIS_EMBED_FAKE")
    # TEST ONLY: scripted voice engines for automated tests. Refused outside JARVIS_ENV=test.
    voice_fake: bool = Field(default=False, alias="JARVIS_VOICE_FAKE")

    # ---- Workspace (Phase 8). Projects are folders under this root; history is in the database. ----
    workspace_root: Path | None = Field(default=None, alias="JARVIS_WORKSPACE_ROOT")
    # Interpreter for `python` in the command runner; empty = the one running JARVIS.
    workspace_python: str | None = Field(default=None, alias="JARVIS_WORKSPACE_PYTHON")
    workspace_command_timeout: int = Field(default=60, ge=5, le=300, alias="JARVIS_WORKSPACE_COMMAND_TIMEOUT")

    # ---- Computer use (Phase 10, ADR 0011). Off until the owner turns it on in Settings. ----
    # Apps JARVIS may open (keys of computer.policy.APPS), comma-separated.
    computer_apps: Annotated[list[str], NoDecode] = Field(
        default=["notepad", "calculator", "paint"], alias="JARVIS_COMPUTER_APPS"
    )
    # Screenshots and other computer-use evidence; empty = data/computer next to .env.
    computer_data_dir: Path | None = Field(default=None, alias="JARVIS_COMPUTER_DATA_DIR")
    computer_browser_headed: bool = Field(default=False, alias="JARVIS_COMPUTER_BROWSER_HEADED")
    computer_idle_minutes: int = Field(default=10, ge=1, le=240, alias="JARVIS_COMPUTER_IDLE_MINUTES")
    # TEST ONLY: adds the "testpad" window (tests/fixtures/testpad.ps1) to the apps. Refused outside tests.
    computer_test_app: bool = Field(default=False, alias="JARVIS_COMPUTER_TEST_APP")
    # TEST ONLY: let the Browser Agent open pages on this computer (tests serve their pages on 127.0.0.1).
    computer_browser_allow_local: bool = Field(default=False, alias="JARVIS_COMPUTER_BROWSER_ALLOW_LOCAL")

    # ---- Gmail (Phase 11, ADR 0012). Needs the owner's own Google OAuth client; empty = not configured. ----
    google_client_id: str = Field(default="", alias="JARVIS_GOOGLE_CLIENT_ID")
    google_client_secret: SecretStr = Field(default=SecretStr(""), alias="JARVIS_GOOGLE_CLIENT_SECRET")
    # Must match the OAuth client's redirect (a "Desktop app" client accepts this loopback address).
    google_redirect_uri: str = Field(
        default="http://127.0.0.1:3040/api/v1/mail/oauth/callback", alias="JARVIS_GOOGLE_REDIRECT_URI"
    )
    # Where the browser returns after connecting (the web app).
    web_url: str = Field(default="http://127.0.0.1:3040", alias="JARVIS_WEB_URL")
    mail_sync_days: int = Field(default=14, ge=1, le=90, alias="JARVIS_MAIL_SYNC_DAYS")
    mail_sweep_seconds: float = Field(default=60, ge=1, le=3600, alias="JARVIS_MAIL_SWEEP_SECONDS")
    mail_sync_max: int = Field(default=300, ge=10, le=1000, alias="JARVIS_MAIL_SYNC_MAX")
    # Google's endpoints. TEST ONLY to change (tests point them at a local server); refused otherwise.
    google_auth_url: str = Field(
        default="https://accounts.google.com/o/oauth2/v2/auth", alias="JARVIS_GOOGLE_AUTH_URL"
    )
    google_token_url: str = Field(
        default="https://oauth2.googleapis.com/token", alias="JARVIS_GOOGLE_TOKEN_URL"
    )
    google_revoke_url: str = Field(
        default="https://oauth2.googleapis.com/revoke", alias="JARVIS_GOOGLE_REVOKE_URL"
    )
    gmail_api_url: str = Field(default="https://gmail.googleapis.com/gmail/v1", alias="JARVIS_GMAIL_API_URL")

    # GitHub (Phase 12, ADR 0013): the owner's own GitHub App, installed on the repositories they choose.
    github_app_id: str = Field(default="", alias="JARVIS_GITHUB_APP_ID")
    github_private_key_path: Path | None = Field(default=None, alias="JARVIS_GITHUB_PRIVATE_KEY_PATH")
    github_installation_id: str = Field(default="", alias="JARVIS_GITHUB_INSTALLATION_ID")
    # Changeable only in automated tests (a local stand-in for GitHub).
    github_api_url: str = Field(default="https://api.github.com", alias="JARVIS_GITHUB_API_URL")

    # ---- Commerce (Phase 14, ADR 0015): Swiggy's official MCP servers; the owner signs in with Swiggy. ----
    # No key is needed (dynamic client registration). Swiggy accepts HTTPS redirects, or localhost.
    swiggy_redirect_uri: str = Field(
        default="http://localhost:3040/api/v1/commerce/oauth/callback", alias="JARVIS_SWIGGY_REDIRECT_URI"
    )
    # Test only: point at tests/fake_swiggy.py.
    swiggy_mcp_url: str = Field(default="https://mcp.swiggy.com", alias="JARVIS_SWIGGY_MCP_URL")

    # ---- Career (Phase 15, ADR 0016): public job-board APIs and Wikipedia; no keys. ----
    # Test only: point at tests/fake_boards.py.
    greenhouse_api_url: str = Field(
        default="https://boards-api.greenhouse.io/v1", alias="JARVIS_GREENHOUSE_API_URL"
    )
    lever_api_url: str = Field(default="https://api.lever.co/v0", alias="JARVIS_LEVER_API_URL")
    ashby_api_url: str = Field(default="https://api.ashbyhq.com/posting-api", alias="JARVIS_ASHBY_API_URL")
    # Wikimedia asks automated clients to say who they are (a contact in the User-Agent). Optional: your email
    # or a URL. Without it, company research skips Wikipedia summaries. Never sent anywhere else.
    contact: str | None = Field(default=None, max_length=200, alias="JARVIS_CONTACT")
    wikipedia_api_url: str = Field(
        default="https://en.wikipedia.org/api/rest_v1", alias="JARVIS_WIKIPEDIA_API_URL"
    )

    # ---- Research (Phase 16, ADR 0017): OpenAlex, Crossref, arXiv and Wikipedia need no key. ----
    # Optional keys the owner gets themselves: Brave Search for general web search, OpenAlex for its own
    # budget.
    brave_api_key: SecretStr = Field(default=SecretStr(""), alias="JARVIS_BRAVE_API_KEY")
    openalex_api_key: SecretStr = Field(default=SecretStr(""), alias="JARVIS_OPENALEX_API_KEY")
    # Test only: point at tests/fake_research.py. Loopback page fetching is also test only.
    openalex_api_url: str = Field(default="https://api.openalex.org", alias="JARVIS_OPENALEX_API_URL")
    crossref_api_url: str = Field(default="https://api.crossref.org", alias="JARVIS_CROSSREF_API_URL")
    arxiv_api_url: str = Field(default="https://export.arxiv.org/api", alias="JARVIS_ARXIV_API_URL")
    brave_api_url: str = Field(default="https://api.search.brave.com/res/v1", alias="JARVIS_BRAVE_API_URL")
    wikipedia_search_url: str = Field(
        default="https://en.wikipedia.org/w/api.php", alias="JARVIS_WIKIPEDIA_SEARCH_URL"
    )
    research_fetch_loopback: bool = Field(default=False, alias="JARVIS_RESEARCH_FETCH_LOOPBACK")

    # ---- Productivity (Phase 16, ADR 0017): Google Calendar with the same Google OAuth client as Gmail. ----
    google_calendar_redirect_uri: str = Field(
        default="http://127.0.0.1:3040/api/v1/productivity/calendar/oauth/callback",
        alias="JARVIS_GOOGLE_CALENDAR_REDIRECT_URI",
    )
    google_calendar_api_url: str = Field(
        default="https://www.googleapis.com/calendar/v3", alias="JARVIS_GOOGLE_CALENDAR_API_URL"
    )
    productivity_sweep_seconds: float = Field(
        default=30, ge=1, le=3600, alias="JARVIS_PRODUCTIVITY_SWEEP_SECONDS"
    )
    # ---- Background intelligence (Phase 18, ADR 0019): how often the scheduler looks for due monitors.
    proactive_sweep_seconds: float = Field(default=30, ge=1, le=3600, alias="JARVIS_PROACTIVE_SWEEP_SECONDS")

    # ---- Reliability (Phase 7). ----
    # A worker holds a lease on each agent run it drives and renews it; a run whose lease lapses (worker
    # crashed or was killed) is picked up again by the sweeper.
    agent_lease_seconds: int = Field(default=30, ge=2, le=600, alias="JARVIS_AGENT_LEASE_SECONDS")
    agent_sweep_seconds: float = Field(default=10, ge=0.2, le=300, alias="JARVIS_AGENT_SWEEP_SECONDS")
    agent_max_resumes: int = Field(default=3, ge=0, le=20, alias="JARVIS_AGENT_MAX_RESUMES")
    # Circuit breaker per model provider: open after N failures within the window, retry after cooldown.
    breaker_failure_threshold: int = Field(default=3, ge=1, le=50, alias="JARVIS_BREAKER_FAILURES")
    breaker_window_seconds: float = Field(default=60, ge=1, le=3600, alias="JARVIS_BREAKER_WINDOW_SECONDS")
    breaker_cooldown_seconds: float = Field(
        default=30, ge=0.1, le=3600, alias="JARVIS_BREAKER_COOLDOWN_SECONDS"
    )
    # OpenTelemetry: traces go to an OTLP collector only when its endpoint is set (nothing leaves the
    # machine otherwise). JARVIS_OTEL_CONSOLE prints spans to the log for local debugging.
    otel_exporter_otlp_endpoint: str | None = Field(default=None, alias="OTEL_EXPORTER_OTLP_ENDPOINT")
    otel_console: bool = Field(default=False, alias="JARVIS_OTEL_CONSOLE")

    @field_validator(
        "gemini_api_key",
        "openrouter_api_key",
        "xai_api_key",
        "default_model",
        "voice_model_dir",
        "otel_exporter_otlp_endpoint",
        mode="before",
    )
    @classmethod
    def _blank_is_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("model_prices", mode="before")
    @classmethod
    def _parse_prices(cls, value: object) -> object:
        if isinstance(value, str):
            return json.loads(value) if value.strip() else {}
        return value

    @field_validator("computer_apps", mode="before")
    @classmethod
    def _split_apps(cls, value: object) -> object:
        if isinstance(value, str):
            return [a.strip().lower() for a in value.split(",") if a.strip()]
        return value

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [o.strip() for o in value.split(",") if o.strip()]
        return value

    @model_validator(mode="after")
    def _guard(self) -> Settings:
        key = self.secret_key.get_secret_value()
        if len(key) < 32:
            raise ValueError("JARVIS_SECRET_KEY must be at least 32 characters")
        if self.voice_fake and self.env is not Environment.TEST:
            raise ValueError("JARVIS_VOICE_FAKE is for automated tests only (needs JARVIS_ENV=test)")
        if self.computer_test_app and self.env is not Environment.TEST:
            raise ValueError("JARVIS_COMPUTER_TEST_APP is for automated tests only (needs JARVIS_ENV=test)")
        if self.computer_browser_allow_local and self.env is not Environment.TEST:
            raise ValueError(
                "JARVIS_COMPUTER_BROWSER_ALLOW_LOCAL is for automated tests only (needs JARVIS_ENV=test)"
            )
        google_defaults = {
            "google_auth_url": "https://accounts.google.com/o/oauth2/v2/auth",
            "google_token_url": "https://oauth2.googleapis.com/token",
            "google_revoke_url": "https://oauth2.googleapis.com/revoke",
            "gmail_api_url": "https://gmail.googleapis.com/gmail/v1",
            "google_calendar_api_url": "https://www.googleapis.com/calendar/v3",
        }
        if self.env is not Environment.TEST and any(
            getattr(self, k) != v for k, v in google_defaults.items()
        ):
            raise ValueError("Google endpoint URLs can only be changed in automated tests (JARVIS_ENV=test)")
        if self.env is not Environment.TEST and self.github_api_url != "https://api.github.com":
            raise ValueError("The GitHub API URL can only be changed in automated tests (JARVIS_ENV=test)")
        if self.env is not Environment.TEST and self.swiggy_mcp_url != "https://mcp.swiggy.com":
            raise ValueError("The Swiggy MCP URL can only be changed in automated tests (JARVIS_ENV=test)")
        career_defaults = {
            "greenhouse_api_url": "https://boards-api.greenhouse.io/v1",
            "lever_api_url": "https://api.lever.co/v0",
            "ashby_api_url": "https://api.ashbyhq.com/posting-api",
            "wikipedia_api_url": "https://en.wikipedia.org/api/rest_v1",
            "openalex_api_url": "https://api.openalex.org",
            "crossref_api_url": "https://api.crossref.org",
            "arxiv_api_url": "https://export.arxiv.org/api",
            "brave_api_url": "https://api.search.brave.com/res/v1",
            "wikipedia_search_url": "https://en.wikipedia.org/w/api.php",
        }
        if self.env is not Environment.TEST and any(
            getattr(self, k) != v for k, v in career_defaults.items()
        ):
            raise ValueError(
                "Job-board, research and Wikipedia URLs can only be changed in automated tests "
                "(JARVIS_ENV=test)"
            )
        if self.research_fetch_loopback and self.env is not Environment.TEST:
            raise ValueError(
                "JARVIS_RESEARCH_FETCH_LOOPBACK is for automated tests only (needs JARVIS_ENV=test)"
            )
        if self.embed_fake and self.env is not Environment.TEST:
            raise ValueError("JARVIS_EMBED_FAKE is for automated tests only (needs JARVIS_ENV=test)")
        if self.env is Environment.PRODUCTION:
            if "*" in self.cors_origins:
                raise ValueError("Wildcard CORS origin is not allowed in production")
            if self.enable_docs:
                raise ValueError("API docs must be disabled in production")
        return self

    @property
    def effective_workspace_root(self) -> Path:
        if self.workspace_root is not None:
            return self.workspace_root
        base = ENV_FILE.parent if ENV_FILE is not None else Path.cwd()
        return base / "data" / "workspaces"

    @property
    def github_configured(self) -> bool:
        return bool(self.github_app_id.strip() and self.github_private_key_path is not None)

    @property
    def gmail_configured(self) -> bool:
        return bool(self.google_client_id.strip() and self.google_client_secret.get_secret_value().strip())

    @property
    def effective_computer_dir(self) -> Path:
        if self.computer_data_dir is not None:
            return self.computer_data_dir
        base = ENV_FILE.parent if ENV_FILE is not None else Path.cwd()
        return base / "data" / "computer"

    @property
    def effective_voice_model_dir(self) -> Path:
        if self.voice_model_dir is not None:
            return self.voice_model_dir
        base = ENV_FILE.parent if ENV_FILE is not None else Path.cwd()
        return base / "data" / "models"

    @property
    def docs_enabled(self) -> bool:
        if self.enable_docs is not None:
            return self.enable_docs
        return self.env is not Environment.PRODUCTION

    @property
    def is_production(self) -> bool:
        return self.env is Environment.PRODUCTION

    @property
    def effective_database_url(self) -> str:
        """The test environment always uses the separate test database."""
        if self.env is Environment.TEST:
            if self.test_database_url is None:
                raise ValueError("JARVIS_TEST_DATABASE_URL is required when JARVIS_ENV=test")
            return self.test_database_url.get_secret_value()
        return self.database_url.get_secret_value()


@lru_cache
def get_settings() -> Settings:
    return Settings()

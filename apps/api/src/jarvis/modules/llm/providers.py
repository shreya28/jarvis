"""Provider registry: which model services exist, how to reach them and whether they are configured."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from jarvis.core.config import Settings
from jarvis.modules.llm.client import OpenAICompatClient

ProviderId = Literal["ollama", "gemini", "openrouter", "xai"]
PROVIDER_IDS: tuple[ProviderId, ...] = ("ollama", "gemini", "openrouter", "xai")


@dataclass(frozen=True, slots=True)
class ProviderSpec:
    id: ProviderId
    name: str
    base_url: str
    local: bool
    api_key: str | None

    @property
    def configured(self) -> bool:
        return self.local or bool(self.api_key)


def provider_specs(settings: Settings) -> dict[ProviderId, ProviderSpec]:
    def key(v: object) -> str | None:
        return v.get_secret_value() if v is not None else None  # type: ignore[attr-defined]

    return {
        "ollama": ProviderSpec(
            "ollama", "Ollama (local)", settings.ollama_base_url.rstrip("/") + "/v1", True, None
        ),
        "gemini": ProviderSpec(
            "gemini",
            "Google Gemini",
            "https://generativelanguage.googleapis.com/v1beta/openai",
            False,
            key(settings.gemini_api_key),
        ),
        "openrouter": ProviderSpec(
            "openrouter",
            "OpenRouter",
            "https://openrouter.ai/api/v1",
            False,
            key(settings.openrouter_api_key),
        ),
        "xai": ProviderSpec("xai", "xAI Grok", "https://api.x.ai/v1", False, key(settings.xai_api_key)),
    }


def make_client(spec: ProviderSpec, settings: Settings) -> OpenAICompatClient:
    extra = {"X-Title": "JARVIS"} if spec.id == "openrouter" else None
    return OpenAICompatClient(
        spec.base_url, spec.api_key, timeout=settings.llm_timeout_seconds, extra_headers=extra
    )


def parse_model_ref(ref: str) -> tuple[ProviderId, str]:
    """'ollama:granite4.1:3b' → ('ollama', 'granite4.1:3b'). Raises ValueError on unknown providers."""
    provider, sep, model = ref.partition(":")
    if not sep or not model or provider not in PROVIDER_IDS:
        raise ValueError(f"Model must look like 'provider:model' with provider in {', '.join(PROVIDER_IDS)}")
    return provider, model


def estimate_cost(
    settings: Settings, ref: str, prompt_tokens: int | None, completion_tokens: int | None
) -> float | None:
    """Cost from the owner's price table. Local models are free. Unknown prices stay unknown (None)."""
    if ref.startswith("ollama:"):
        return 0.0
    price = settings.model_prices.get(ref)
    if price is None or prompt_tokens is None or completion_tokens is None:
        return None
    return round(prompt_tokens / 1e6 * price[0] + completion_tokens / 1e6 * price[1], 8)

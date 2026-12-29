"""Production provider selection. Tests inject FakeLLMProvider directly."""
import os
from functools import lru_cache
from urllib.parse import urlsplit

from app.config import get_settings
from app.llm.base import LLMProvider, UnavailableProvider
from app.llm.demo import DemoLLMProvider
from app.llm.fallback import FallbackLLMProvider
from app.llm.gemini import GeminiProvider

_provider_instances: list[LLMProvider] = []


@lru_cache(maxsize=8)
def _cached_provider(provider_name: str, api_key: str, model: str,
                     timeout: int, cooldown: int) -> LLMProvider:
    if provider_name == "gemini":
        try:
            provider = FallbackLLMProvider(
                primary=GeminiProvider(api_key=api_key, model=model, timeout_seconds=timeout),
                fallback=DemoLLMProvider(), cooldown_seconds=cooldown)
            _provider_instances.append(provider)
            return provider
        except Exception:
            return UnavailableProvider("Gemini is not configured. Set GEMINI_API_KEY and GEMINI_MODEL.")
    if not provider_name:
        return UnavailableProvider("Set LLM_PROVIDER=gemini, GEMINI_API_KEY, and GEMINI_MODEL to enable Genie.")
    return UnavailableProvider("The configured LLM_PROVIDER is not supported by this deployment.")


def get_provider() -> LLMProvider:
    settings = get_settings()
    provider_name = settings.llm_provider.strip().lower()
    if provider_name == "demo":
        parsed = urlsplit(settings.mcp_base_url.strip())
        local_endpoint = (parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
                          and parsed.path.rstrip("/") == "/mcp" and not parsed.query and not parsed.fragment
                          and not parsed.username and not parsed.password)
        if (settings.demo_mode_enabled and local_endpoint
                and not os.environ.get("RENDER_EXTERNAL_URL", "").strip()):
            return DemoLLMProvider()
        return UnavailableProvider(
            "Local demo mode requires DEMO_MODE_ENABLED=true, a loopback MCP_BASE_URL, and a non-Render process.")
    key = settings.gemini_api_key.get_secret_value() if settings.gemini_api_key else ""
    return _cached_provider(provider_name, key,
                            settings.gemini_model.strip(), settings.llm_timeout_seconds,
                            settings.gemini_fallback_cooldown_seconds)


async def close_providers() -> None:
    while _provider_instances:
        provider = _provider_instances.pop()
        close = getattr(provider, "aclose", None)
        if close is not None:
            await close()
    _cached_provider.cache_clear()

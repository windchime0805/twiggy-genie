"""Bounded deterministic fallback for transient Gemini provider failures."""
import logging
import threading
import time
from collections.abc import Callable

from app.llm.base import LLMMessage, LLMProvider, LLMProviderError, LLMResponse, LLMToolDefinition

logger = logging.getLogger(__name__)


class FallbackLLMProvider:
    """Use the deterministic provider while Gemini is failing, then probe again.

    The short lock only protects circuit state. Normal Gemini requests remain
    concurrent; after a cooldown expires, a single half-open probe is allowed.
    """

    def __init__(self, primary: LLMProvider, fallback: LLMProvider, *,
                 cooldown_seconds: int = 60, clock: Callable[[], float] = time.monotonic):
        self.primary = primary
        self.fallback = fallback
        self.cooldown_seconds = cooldown_seconds
        self._clock = clock
        self._state_lock = threading.Lock()
        self._fallback_until = 0.0
        self._probe_in_progress = False

    async def aclose(self) -> None:
        close = getattr(self.primary, "aclose", None)
        if close is not None:
            await close()

    async def _fallback_response(self, *, system: str, messages: list[LLMMessage],
                                 tools: list[LLMToolDefinition]) -> LLMResponse:
        response = await self.fallback.complete(system=system, messages=messages, tools=tools)
        return response.model_copy(update={"fallback_used": True})

    async def complete(self, *, system: str, messages: list[LLMMessage],
                       tools: list[LLMToolDefinition]) -> LLMResponse:
        probe = False
        with self._state_lock:
            now = self._clock()
            if now < self._fallback_until:
                use_fallback = True
            elif self._fallback_until > 0:
                if self._probe_in_progress:
                    use_fallback = True
                else:
                    self._probe_in_progress = True
                    probe = True
                    use_fallback = False
            else:
                use_fallback = False

        if use_fallback:
            return await self._fallback_response(system=system, messages=messages, tools=tools)

        try:
            response = await self.primary.complete(system=system, messages=messages, tools=tools)
        except LLMProviderError as exc:
            with self._state_lock:
                if probe:
                    self._probe_in_progress = False
                if exc.retryable:
                    self._fallback_until = self._clock() + self.cooldown_seconds
                elif probe:
                    self._fallback_until = 0.0
            if not exc.retryable:
                raise
            category = exc.code if exc.code in {
                "provider_quota", "provider_timeout", "provider_unavailable"
            } else "provider_failure"
            logger.warning("genie_deterministic_fallback activated category=%s cooldown_seconds=%s",
                           category, self.cooldown_seconds)
            return await self._fallback_response(system=system, messages=messages, tools=tools)
        except BaseException:
            if probe:
                with self._state_lock:
                    self._probe_in_progress = False
                    self._fallback_until = 0.0
            raise

        if probe:
            with self._state_lock:
                self._probe_in_progress = False
                self._fallback_until = 0.0
            logger.info("genie_gemini_provider_recovered")
        return response

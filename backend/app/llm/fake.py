"""Deterministic provider for tests. It never becomes a production default."""
from collections import deque
from copy import deepcopy
from typing import Iterable

from app.llm.base import LLMMessage, LLMProviderError, LLMResponse, LLMToolDefinition


class FakeLLMProvider:
    def __init__(self, responses: Iterable[LLMResponse | Exception] = (), *,
                 default: LLMResponse | None = None):
        self.responses = deque(responses)
        self.default = default or LLMResponse(content="I can help with that.")
        self.requests: list[dict] = []

    async def complete(self, *, system: str, messages: list[LLMMessage],
                       tools: list[LLMToolDefinition]) -> LLMResponse:
        self.requests.append({"system": system, "messages": deepcopy(messages), "tools": deepcopy(tools)})
        result = self.responses.popleft() if self.responses else self.default
        if isinstance(result, Exception):
            if isinstance(result, LLMProviderError):
                raise result
            raise LLMProviderError("provider_error", "The language model is temporarily unavailable.")
        return result.model_copy(deep=True)

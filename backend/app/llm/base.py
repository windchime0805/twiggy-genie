"""Provider-neutral message and tool-call contracts."""
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field


class LLMToolCall(BaseModel):
    id: str
    name: str
    arguments: dict = Field(default_factory=dict)
    # Opaque Gemini continuation state, base64 encoded for JSON persistence.
    thought_signature: str | None = None


class LLMToolDefinition(BaseModel):
    name: str
    description: str = ""
    input_schema: dict = Field(default_factory=lambda: {"type": "object", "properties": {}})


class LLMMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant", "tool"]
    content: str = ""
    tool_name: str | None = None
    tool_call_id: str | None = None
    tool_calls: list[LLMToolCall] = Field(default_factory=list)


class LLMUsage(BaseModel):
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None


class LLMResponse(BaseModel):
    content: str | None = None
    tool_calls: list[LLMToolCall] = Field(default_factory=list)
    usage: LLMUsage = Field(default_factory=LLMUsage)
    finish_reason: str | None = None
    fallback_used: bool = False


class LLMProvider(Protocol):
    async def complete(
        self, *, system: str, messages: list[LLMMessage], tools: list[LLMToolDefinition]
    ) -> LLMResponse: ...


class LLMProviderError(Exception):
    """Sanitized provider failure. Never carries request headers or key material."""

    def __init__(self, code: str, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable


class UnavailableProvider:
    def __init__(self, message: str):
        self.message = message

    async def complete(self, *, system: str, messages: list[LLMMessage],
                       tools: list[LLMToolDefinition]) -> LLMResponse:
        raise LLMProviderError("provider_not_configured", self.message)

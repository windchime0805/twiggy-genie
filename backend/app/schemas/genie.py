"""Public Genie API schemas; internal tool metadata and confirmation ids stay private."""
import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GenieChatRequest(StrictModel):
    conversation_id: uuid.UUID | None = None
    message: str = Field(min_length=1, max_length=4000)


class GenieAction(BaseModel):
    tool: str
    status: str


class GenieUsage(BaseModel):
    input_tokens: int | None = None
    output_tokens: int | None = None
    tool_calls: int = 0


class GenieChatResponse(BaseModel):
    conversation_id: uuid.UUID
    message: str
    status: Literal["completed", "awaiting_user_input", "awaiting_confirmation", "order_placed",
                    "order_cancelled", "blocked", "provider_unavailable", "error"]
    intent: str | None = None
    actions: list[GenieAction] = Field(default_factory=list)
    recommendations: list[dict[str, Any]] = Field(default_factory=list)
    cart: dict[str, Any] | None = None
    confirmation: dict[str, Any] | None = None
    warnings: list[str] = Field(default_factory=list)
    usage: GenieUsage = Field(default_factory=GenieUsage)


class GenieConversationSummary(BaseModel):
    id: uuid.UUID
    title: str
    created_at: datetime
    updated_at: datetime


class GeniePublicMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str
    created_at: datetime


class GenieConversationDetail(GenieConversationSummary):
    messages: list[GeniePublicMessage]

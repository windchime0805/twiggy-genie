"""Convert bounded persisted messages into the provider-neutral conversation format."""
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.llm.base import LLMMessage, LLMToolCall
from app.models import GenieConversation, GenieMessage


def load_history(db: Session, conversation: GenieConversation, limit: int) -> list[LLMMessage]:
    rows = db.scalars(
        select(GenieMessage).where(GenieMessage.conversation_id == conversation.id)
        .order_by(GenieMessage.sequence.desc()).limit(limit)
    ).all()
    selected = list(reversed(rows))
    # Keep the window aligned to a user turn so we don't start with an orphaned
    # assistant function call or tool result when provider history is truncated.
    first_user = next((index for index, row in enumerate(selected) if row.role == "user"), None)
    if first_user is not None:
        selected = selected[first_user:]
    messages: list[LLMMessage] = []
    for row in selected:
        metadata = row.metadata_json or {}
        if row.role == "assistant":
            calls = [LLMToolCall.model_validate(call) for call in metadata.get("tool_calls", [])]
            messages.append(LLMMessage(role="assistant", content=row.content, tool_calls=calls))
        elif row.role == "user":
            messages.append(LLMMessage(role="user", content=row.content))
        elif row.role == "tool":
            messages.append(LLMMessage(role="tool", content=row.content, tool_name=row.tool_name,
                                       tool_call_id=row.tool_call_id))
    return messages


def append_message(db: Session, conversation: GenieConversation, role: str, content: str = "", *,
                   tool_name: str | None = None, tool_call_id: str | None = None,
                   metadata: dict | None = None) -> GenieMessage:
    last = db.scalar(
        select(GenieMessage.sequence).where(GenieMessage.conversation_id == conversation.id)
        .order_by(GenieMessage.sequence.desc()).limit(1))
    row = GenieMessage(conversation_id=conversation.id, sequence=(last or 0) + 1, role=role,
                       content=content, tool_name=tool_name, tool_call_id=tool_call_id,
                       metadata_json=metadata)
    db.add(row)
    db.flush()
    return row


def json_text(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)

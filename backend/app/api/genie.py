"""Authenticated API for persistent Genie conversations."""
import asyncio
import os
import uuid

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.agent import GenieAgent, GenieNotFound
from app.api.deps import bearer, current_user
from app.config import Settings, get_settings
from app.database import get_db
from app.llm.base import UnavailableProvider
from app.llm.demo import DemoLLMProvider
from app.llm.fallback import FallbackLLMProvider
from app.llm.factory import get_provider
from app.llm.gemini import GeminiProvider
from app.mcp_client.client import MCPClient, MCPClientError, resolve_mcp_endpoint
from app.models import GenieConversation, GenieMessage, User
from app.schemas.genie import (GenieChatRequest, GenieChatResponse, GenieConversationDetail,
                               GenieConversationSummary, GeniePublicMessage)

router = APIRouter(prefix="/api/genie", tags=["genie"])


@router.get("/mode")
def provider_mode(_user: User = Depends(current_user)):
    """Expose a safe label for the active server-side provider, never its configuration."""
    provider = get_provider()
    if isinstance(provider, DemoLLMProvider):
        mode = "demo"
    elif isinstance(provider, (GeminiProvider, FallbackLLMProvider)):
        mode = "gemini"
    elif isinstance(provider, UnavailableProvider):
        mode = "unavailable"
    else:
        mode = "unavailable"
    return {"mode": mode}


def _summary(row: GenieConversation) -> GenieConversationSummary:
    return GenieConversationSummary(id=row.id, title=row.title, created_at=row.created_at,
                                    updated_at=row.updated_at)


def _agent(db: Session, user: User, credentials: HTTPAuthorizationCredentials,
           settings: Settings) -> GenieAgent:
    endpoint = resolve_mcp_endpoint(settings, os.environ.get("RENDER_EXTERNAL_URL"))
    return GenieAgent(db, user, credentials.credentials, provider=get_provider(),
                      mcp_client=MCPClient(settings, endpoint=endpoint), settings=settings)


@router.post("/conversations", response_model=GenieConversationSummary,
             status_code=status.HTTP_201_CREATED)
def create_conversation(user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = GenieConversation(user_id=user.id, title="New conversation", state={})
    db.add(row)
    db.commit()
    db.refresh(row)
    return _summary(row)


@router.get("/conversations", response_model=list[GenieConversationSummary])
def list_conversations(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(GenieConversation).where(GenieConversation.user_id == user.id)
                      .order_by(GenieConversation.updated_at.desc()).limit(100)).all()
    return [_summary(row) for row in rows]


@router.get("/conversations/{conversation_id}", response_model=GenieConversationDetail)
def get_conversation(conversation_id: uuid.UUID, user: User = Depends(current_user),
                     db: Session = Depends(get_db)):
    row = db.scalar(select(GenieConversation).where(
        GenieConversation.id == conversation_id, GenieConversation.user_id == user.id))
    if row is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    messages = db.scalars(select(GenieMessage).where(
        GenieMessage.conversation_id == row.id, GenieMessage.role.in_(("user", "assistant")))
        .order_by(GenieMessage.sequence.desc()).limit(100)).all()
    return GenieConversationDetail(**_summary(row).model_dump(), messages=[
        GeniePublicMessage(role=message.role, content=message.content, created_at=message.created_at)
        for message in reversed(messages)
        if message.role == "user" or message.content.strip()])


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(conversation_id: uuid.UUID, user: User = Depends(current_user),
                        db: Session = Depends(get_db)):
    row = db.scalar(select(GenieConversation).where(
        GenieConversation.id == conversation_id, GenieConversation.user_id == user.id))
    if row is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    db.delete(row)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/chat", response_model=GenieChatResponse)
def chat(body: GenieChatRequest,
         credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
         user: User = Depends(current_user), db: Session = Depends(get_db),
         settings: Settings = Depends(get_settings)):
    if credentials is None:
        raise HTTPException(status_code=401, detail="Invalid or missing token",
                            headers={"WWW-Authenticate": "Bearer"})
    try:
        return asyncio.run(_agent(db, user, credentials, settings).chat(body.conversation_id, body.message))
    except MCPClientError as exc:
        raise HTTPException(status_code=503, detail="Genie commerce tools are temporarily unavailable") from exc
    except GenieNotFound:
        raise HTTPException(status_code=404, detail="Conversation not found") from None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except RuntimeError:
        # A sync FastAPI worker should not have an active event loop. Keep any unexpected
        # embedding or provider runtime details out of the public error response.
        raise HTTPException(status_code=503, detail="Genie is temporarily unavailable") from None

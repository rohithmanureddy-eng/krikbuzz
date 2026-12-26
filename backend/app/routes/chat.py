"""Authenticated, rate-limited, AI-moderated fan chat API routes."""

from __future__ import annotations

import html
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.chat import ChatMessage
from app.models.match import Match
from app.models.user import User
from app.schemas.chat import ChatHistoryResponse, ChatMessageCreate, ChatMessageRead
from app.security.dependencies import get_current_user
from app.services.moderation import moderate_chat_message
from app.services.rate_limiter import chat_rate_limiter
from app.services.websocket_manager import ws_manager

router = APIRouter(prefix="/api/matches", tags=["Fan Chat"])

DEFAULT_CHAT_LIMIT = 50
MAX_CHAT_LIMIT = 100


def _sanitize_text(raw: str) -> str:
    """Trim whitespace and neutralize angle-bracket HTML injection safely."""
    collapsed = " ".join(raw.replace("\r", " ").replace("\n", " ").split())
    return html.escape(collapsed, quote=False)


def _to_chat_read(msg: ChatMessage, sender_name: str) -> ChatMessageRead:
    return ChatMessageRead(
        id=msg.id,
        match_id=msg.match_id,
        user_id=msg.user_id,
        sender_name=sender_name,
        text=msg.text,
        created_at=msg.created_at,
    )


@router.get("/{match_id}/chat", response_model=ChatHistoryResponse)
def get_chat_history(
    match_id: str,
    db: Annotated[Session, Depends(get_db)],
    limit: int = Query(default=DEFAULT_CHAT_LIMIT, ge=1, le=MAX_CHAT_LIMIT),
    before: int | None = Query(
        default=None, ge=1, description="Return messages with id < before"
    ),
) -> ChatHistoryResponse:
    """Return persisted match-scoped chat messages in chronological order."""
    if db.get(Match, match_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Match '{match_id}' not found.",
        )

    stmt = (
        select(ChatMessage, User.name)
        .join(User, User.id == ChatMessage.user_id)
        .where(ChatMessage.match_id == match_id)
    )
    if before is not None:
        stmt = stmt.where(ChatMessage.id < before)

    # Fetch newest-first +1 to detect has_more efficiently, then reverse for chronological display.
    rows = db.execute(
        stmt.order_by(ChatMessage.id.desc()).limit(limit + 1)
    ).all()

    has_more = len(rows) > limit
    page = list(reversed(rows[:limit]))
    messages = [_to_chat_read(msg, sender_name) for msg, sender_name in page]
    next_before = messages[0].id if (has_more and messages) else None

    return ChatHistoryResponse(
        match_id=match_id,
        messages=messages,
        has_more=has_more,
        next_before=next_before,
    )


@router.post(
    "/{match_id}/chat",
    response_model=ChatMessageRead,
    status_code=status.HTTP_201_CREATED,
)
async def post_chat_message(
    match_id: str,
    payload: ChatMessageCreate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> ChatMessageRead:
    """Validate, rate-limit, AI-moderate, persist, and broadcast a fan chat message."""
    if db.get(Match, match_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Match '{match_id}' not found.",
        )

    cleaned = payload.text.strip()
    if not cleaned:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Message cannot be empty or whitespace only.",
        )

    # Enforce 5 messages per 10 seconds per authenticated user.
    rl = await chat_rate_limiter.check_and_consume(f"chat:user:{current_user.id}")
    if not rl.allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                f"Rate limit exceeded: maximum {rl.limit} messages per 10 seconds. "
                f"Please wait {rl.retry_after_seconds}s."
            ),
            headers={"Retry-After": str(rl.retry_after_seconds)},
        )

    # Moderate BEFORE saving or broadcasting.
    decision = await moderate_chat_message(cleaned)
    if not decision.allowed:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Message blocked by moderation ({decision.category}): {decision.reason}",
        )

    safe_text = _sanitize_text(cleaned)
    msg = ChatMessage(
        user_id=current_user.id,
        match_id=match_id,
        text=safe_text,
    )
    db.add(msg)
    db.commit()
    db.refresh(msg)

    chat_read = _to_chat_read(msg, current_user.name)

    await ws_manager.publish_event(
        match_id,
        {
            "type": "chat",
            "id": chat_read.id,
            "match_id": chat_read.match_id,
            "user_id": chat_read.user_id,
            "sender_name": chat_read.sender_name,
            "text": chat_read.text,
            "created_at": chat_read.created_at.isoformat(),
        },
    )

    return chat_read

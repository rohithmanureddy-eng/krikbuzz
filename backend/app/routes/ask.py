"""Ask-the-Match grounded AI Q&A and incremental commentary routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.commentary import BallCommentary
from app.models.match import Match
from app.models.user import User
from app.schemas.ai import (
    AskMatchRequest,
    AskMatchResponse,
    CommentaryListResponse,
    CommentaryRead,
)
from app.security.dependencies import get_optional_user
from app.services.ai_service import answer_match_question
from app.services.rate_limiter import SlidingWindowRateLimiter

router = APIRouter(prefix="/api/matches", tags=["AI Commentary & Ask the Match"])

ask_rate_limiter = SlidingWindowRateLimiter(max_requests=10, window_seconds=30.0)


@router.get("/{match_id}/commentary", response_model=CommentaryListResponse)
def get_match_commentary(
    match_id: str,
    db: Annotated[Session, Depends(get_db)],
    since: int = Query(default=0, ge=0, description="Return commentary with seq > since"),
) -> CommentaryListResponse:
    """Return persisted match-scoped commentary in ascending ball sequence order."""
    if db.get(Match, match_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Match '{match_id}' not found.",
        )

    rows = db.scalars(
        select(BallCommentary)
        .where(BallCommentary.match_id == match_id, BallCommentary.seq > since)
        .order_by(BallCommentary.seq.asc())
    ).all()

    return CommentaryListResponse(
        match_id=match_id,
        commentary=[
            CommentaryRead(
                id=r.id,
                match_id=r.match_id,
                innings=r.innings,
                seq=r.seq,
                over=r.over_number,
                over_number=r.over_number,
                text=r.text,
                provider=r.provider,
                created_at=r.created_at,
            )
            for r in rows
        ],
    )


@router.post("/{match_id}/ask", response_model=AskMatchResponse)
async def ask_the_match(
    match_id: str,
    payload: AskMatchRequest,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    optional_user: Annotated[User | None, Depends(get_optional_user)],
) -> AskMatchResponse:
    """Answer natural-language match questions strictly from persisted DB facts."""
    question = payload.question.strip()
    if not question:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Question cannot be empty or whitespace only.",
        )

    if db.get(Match, match_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Match '{match_id}' not found.",
        )

    # Rate limit per authenticated user when logged in, else per client IP.
    client_host = request.client.host if request.client else "unknown"
    rl_key = (
        f"ask:user:{optional_user.id}"
        if optional_user is not None
        else f"ask:ip:{client_host}"
    )
    rl = await ask_rate_limiter.check_and_consume(rl_key)
    if not rl.allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                f"Too many questions. Please wait {rl.retry_after_seconds}s "
                "before asking again."
            ),
            headers={"Retry-After": str(rl.retry_after_seconds)},
        )

    try:
        answer = await answer_match_question(db, match_id, question)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc

    return AskMatchResponse(answer=answer)

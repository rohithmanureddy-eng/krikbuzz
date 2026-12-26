"""Matches, authoritative scoreboard, ball history, and admin simulator routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.database import get_db
from app.models.ball import Ball
from app.models.match import Match
from app.models.user import User
from app.schemas.ball import BallRead
from app.schemas.match import (
    BallsResponse,
    MatchListResponse,
    MatchScoreboardResponse,
    SimulateRequest,
    SimulateResponse,
)
from app.security.dependencies import require_admin
from app.services.ai_service import schedule_commentary_generation
from app.services.innings_summary import schedule_innings_summary_generation
from app.services.predictions import build_prediction_events_after_ball
from app.services.scoring import build_match_scoreboard, build_match_summary
from app.services.simulator import simulate_one_delivery, simulator_manager

router = APIRouter(prefix="/api/matches", tags=["Matches"])


@router.get("", response_model=MatchListResponse)
def list_matches(db: Annotated[Session, Depends(get_db)]) -> MatchListResponse:
    """Return all matches with their authoritative live summary."""
    matches = db.scalars(select(Match).order_by(Match.created_at.asc())).all()
    return MatchListResponse(
        matches=[build_match_summary(db, m) for m in matches]
    )


@router.get("/{match_id}", response_model=MatchScoreboardResponse)
def get_match_scoreboard(
    match_id: str,
    db: Annotated[Session, Depends(get_db)],
) -> MatchScoreboardResponse:
    """Return full authoritative scoreboard, player stats, and recent overs."""
    scoreboard = build_match_scoreboard(db, match_id)
    if scoreboard is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Match '{match_id}' not found.",
        )
    return scoreboard


@router.get("/{match_id}/balls", response_model=BallsResponse)
def get_match_balls(
    match_id: str,
    db: Annotated[Session, Depends(get_db)],
    since: int = Query(default=0, ge=0, description="Return balls with seq > since"),
) -> BallsResponse:
    """Return ordered deliveries for replay and initial hydration."""
    match = db.get(Match, match_id)
    if match is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Match '{match_id}' not found.",
        )

    balls = db.scalars(
        select(Ball)
        .where(Ball.match_id == match_id, Ball.seq > since)
        .order_by(Ball.seq.asc())
    ).all()
    return BallsResponse(balls=[BallRead.model_validate(b) for b in balls])


@router.post("/{match_id}/simulate", response_model=SimulateResponse)
async def simulate_match(
    match_id: str,
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[User, Depends(require_admin)],
    payload: SimulateRequest | None = None,
) -> SimulateResponse:
    """Admin-only simulation control: step one delivery, start, or stop."""
    req = payload or SimulateRequest()
    settings = get_settings()

    if req.action == "stop":
        await simulator_manager.stop(match_id)
        scoreboard = build_match_scoreboard(db, match_id)
        return SimulateResponse(
            match_id=match_id,
            action="stop",
            running=simulator_manager.is_running(match_id),
            latest_seq=scoreboard.latest_seq if scoreboard else 0,
            scoreboard=scoreboard,
        )

    if req.action == "start":
        if db.get(Match, match_id) is None and match_id != "demo":
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Match '{match_id}' not found.",
            )
        interval = req.interval_seconds or settings.simulator_interval_seconds
        bind = db.get_bind()
        session_factory = sessionmaker(bind=bind, class_=Session, expire_on_commit=False)
        await simulator_manager.start(match_id, session_factory, interval_seconds=interval)
        scoreboard = build_match_scoreboard(db, match_id)
        return SimulateResponse(
            match_id=match_id,
            action="start",
            running=simulator_manager.is_running(match_id),
            latest_seq=scoreboard.latest_seq if scoreboard else 0,
            scoreboard=scoreboard,
        )

    # Default: "step" — persist a single simulated delivery immediately.
    try:
        ball = simulate_one_delivery(db, match_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc

    events = build_prediction_events_after_ball(
        db,
        match_id,
        ball.innings,
        ball.over_number,
        ball.ball_number,
        ball.is_legal,
    )
    # Broadcast ball FIRST so scoring is never blocked by AI commentary.
    await simulator_manager.notify_ball(ball)
    bind = db.get_bind()
    bg_session_factory = sessionmaker(bind=bind, class_=Session, expire_on_commit=False)
    schedule_commentary_generation(match_id, ball.seq, bg_session_factory)
    from app.models.match import Innings
    inn_status = (
        db.query(Innings.status)
        .filter(
            Innings.match_id == match_id,
            Innings.innings_number == ball.innings,
        )
        .scalar()
    )
    if inn_status == "completed":
        schedule_innings_summary_generation(match_id, ball.innings, bg_session_factory)
    for ev in events:
        await simulator_manager.notify_event(match_id, ev)
    scoreboard = build_match_scoreboard(db, match_id)
    return SimulateResponse(
        match_id=match_id,
        action="step",
        running=simulator_manager.is_running(match_id),
        latest_seq=ball.seq,
        ball=BallRead.model_validate(ball),
        scoreboard=scoreboard,
    )

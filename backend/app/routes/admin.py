"""Admin simulator control endpoints and public innings summary API."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.database import get_db
from app.models.match import Innings, Match
from app.models.summary import InningsSummary
from app.models.user import User
from app.schemas.admin import AdminMatchStatusResponse, InningsSummaryResponse
from app.security.dependencies import require_admin
from app.services.innings_summary import (
    generate_and_persist_innings_summary,
    to_summary_response,
)
from app.services.scoring import build_match_scoreboard
from app.services.simulator import simulator_manager

router = APIRouter(tags=["Admin & Summaries"])


def _build_admin_status(db: Session, match_id: str) -> AdminMatchStatusResponse:
    board = build_match_scoreboard(db, match_id)
    if board is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Match '{match_id}' not found.",
        )
    score = board.current_score
    return AdminMatchStatusResponse(
        match_id=match_id,
        match_status=board.status,
        simulator_state=simulator_manager.get_state(match_id),  # type: ignore[arg-type]
        running=simulator_manager.is_running(match_id),
        paused=simulator_manager.is_paused(match_id),
        current_innings=board.current_innings,
        latest_seq=board.latest_seq,
        total_runs=score.total_runs if score else 0,
        wickets=score.wickets if score else 0,
        overs=score.overs if score else "0.0",
        run_rate=score.run_rate if score else 0.0,
        interval_seconds=simulator_manager.get_interval(match_id),
    )


@router.get(
    "/api/admin/matches/{match_id}/status",
    response_model=AdminMatchStatusResponse,
)
def admin_match_status(
    match_id: str,
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[User, Depends(require_admin)],
) -> AdminMatchStatusResponse:
    return _build_admin_status(db, match_id)


@router.post(
    "/api/admin/matches/{match_id}/start",
    response_model=AdminMatchStatusResponse,
)
async def admin_start_match(
    match_id: str,
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[User, Depends(require_admin)],
) -> AdminMatchStatusResponse:
    match = db.get(Match, match_id)
    if match is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Match '{match_id}' not found.",
        )
    settings = get_settings()
    session_factory = sessionmaker(
        bind=db.get_bind(), class_=Session, expire_on_commit=False
    )
    match.status = "live"
    db.commit()
    await simulator_manager.start(
        match_id,
        session_factory,
        interval_seconds=settings.simulator_interval_seconds,
    )
    return _build_admin_status(db, match_id)


@router.post(
    "/api/admin/matches/{match_id}/pause",
    response_model=AdminMatchStatusResponse,
)
def admin_pause_match(
    match_id: str,
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[User, Depends(require_admin)],
) -> AdminMatchStatusResponse:
    match = db.get(Match, match_id)
    if match is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Match '{match_id}' not found.",
        )
    simulator_manager.pause(match_id)
    match.status = "paused"
    db.commit()
    return _build_admin_status(db, match_id)


@router.post(
    "/api/admin/matches/{match_id}/resume",
    response_model=AdminMatchStatusResponse,
)
async def admin_resume_match(
    match_id: str,
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[User, Depends(require_admin)],
) -> AdminMatchStatusResponse:
    match = db.get(Match, match_id)
    if match is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Match '{match_id}' not found.",
        )
    if simulator_manager.is_running(match_id):
        simulator_manager.resume(match_id)
    else:
        settings = get_settings()
        session_factory = sessionmaker(
            bind=db.get_bind(), class_=Session, expire_on_commit=False
        )
        await simulator_manager.start(
            match_id,
            session_factory,
            interval_seconds=settings.simulator_interval_seconds,
        )
    match.status = "live"
    db.commit()
    return _build_admin_status(db, match_id)


@router.post(
    "/api/admin/matches/{match_id}/stop",
    response_model=AdminMatchStatusResponse,
)
async def admin_stop_match(
    match_id: str,
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[User, Depends(require_admin)],
) -> AdminMatchStatusResponse:
    match = db.get(Match, match_id)
    if match is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Match '{match_id}' not found.",
        )
    await simulator_manager.stop(match_id)
    match.status = "paused"
    db.commit()
    return _build_admin_status(db, match_id)


@router.get(
    "/api/matches/{match_id}/innings/{innings_number}/summary",
    response_model=InningsSummaryResponse,
)
async def get_innings_summary(
    match_id: str,
    innings_number: int,
    db: Annotated[Session, Depends(get_db)],
) -> InningsSummaryResponse:
    """Return the persisted summary for a completed innings (generates once if missing)."""
    existing = db.execute(
        select(InningsSummary).where(
            InningsSummary.match_id == match_id,
            InningsSummary.innings_number == innings_number,
        )
    ).scalar_one_or_none()
    if existing is not None:
        return to_summary_response(existing)

    innings = db.execute(
        select(Innings).where(
            Innings.match_id == match_id,
            Innings.innings_number == innings_number,
        )
    ).scalar_one_or_none()
    if innings is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Innings {innings_number} not found for match '{match_id}'.",
        )
    if innings.status != "completed":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Innings {innings_number} is not completed yet.",
        )

    session_factory = sessionmaker(
        bind=db.get_bind(), class_=Session, expire_on_commit=False
    )
    generated = await generate_and_persist_innings_summary(
        match_id, innings_number, session_factory
    )
    if generated is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to generate innings summary.",
        )
    return to_summary_response(generated)

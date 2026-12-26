"""Over prediction submission, user prediction history, and leaderboard routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.match import Match
from app.models.prediction import Prediction
from app.models.user import User
from app.schemas.prediction import (
    LeaderboardResponse,
    MyPredictionsResponse,
    PredictionCreate,
    PredictionRead,
)
from app.security.dependencies import get_current_user
from app.services.predictions import (
    get_match_leaderboard,
    get_user_match_predictions,
    is_over_started,
    to_prediction_read,
)

router = APIRouter(prefix="/api/matches", tags=["Predictions & Leaderboard"])


@router.post(
    "/{match_id}/predictions",
    response_model=PredictionRead,
    status_code=status.HTTP_201_CREATED,
)
def submit_prediction(
    match_id: str,
    payload: PredictionCreate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> PredictionRead:
    """Submit a run-bucket prediction for a future over before it starts."""
    match = db.get(Match, match_id)
    if match is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Match '{match_id}' not found.",
        )

    if is_over_started(db, match, payload.innings, payload.over):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Predictions are locked for innings {payload.innings}, "
                f"over {payload.over + 1} because the over has already started."
            ),
        )

    existing = db.execute(
        select(Prediction).where(
            Prediction.user_id == current_user.id,
            Prediction.match_id == match_id,
            Prediction.innings == payload.innings,
            Prediction.over_number == payload.over,
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"You have already submitted a prediction for innings {payload.innings}, "
                f"over {payload.over + 1}."
            ),
        )

    prediction = Prediction(
        user_id=current_user.id,
        match_id=match_id,
        innings=payload.innings,
        over_number=payload.over,
        bucket=payload.bucket,
        points=0,
        is_scored=False,
    )
    db.add(prediction)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Duplicate prediction rejected for this innings and over.",
        ) from exc

    db.refresh(prediction)
    return to_prediction_read(prediction)


@router.get("/{match_id}/predictions/me", response_model=MyPredictionsResponse)
def get_my_predictions(
    match_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> MyPredictionsResponse:
    """Return the authenticated user's predictions for a match."""
    if db.get(Match, match_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Match '{match_id}' not found.",
        )
    return MyPredictionsResponse(
        match_id=match_id,
        predictions=get_user_match_predictions(db, match_id, current_user.id),
    )


@router.get("/{match_id}/leaderboard", response_model=LeaderboardResponse)
def get_leaderboard(
    match_id: str,
    db: Annotated[Session, Depends(get_db)],
) -> LeaderboardResponse:
    """Return persisted match-specific leaderboard ranked by total points."""
    if db.get(Match, match_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Match '{match_id}' not found.",
        )
    return get_match_leaderboard(db, match_id)

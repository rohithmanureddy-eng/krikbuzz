"""Prediction locking, idempotent over scoring, and leaderboard service."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import case, func, select, update
from sqlalchemy.orm import Session

from app.models.ball import Ball
from app.models.match import Innings, Match
from app.models.prediction import Prediction
from app.models.user import User
from app.schemas.prediction import LeaderboardEntry, LeaderboardResponse, PredictionRead

BUCKET_ORDER: tuple[str, ...] = ("0-5", "6-10", "11+")
EXACT_POINTS = 10
ADJACENT_POINTS = 3
OTHER_POINTS = 0


def bucket_for_runs(runs: int) -> str:
    """Map actual over runs (including extras) to a prediction bucket."""
    if runs <= 5:
        return "0-5"
    if runs <= 10:
        return "6-10"
    return "11+"


def calculate_prediction_points(predicted_bucket: str, actual_bucket: str) -> int:
    """Award 10 for exact match, 3 for adjacent bucket, 0 otherwise."""
    pred_idx = BUCKET_ORDER.index(predicted_bucket)
    actual_idx = BUCKET_ORDER.index(actual_bucket)
    distance = abs(pred_idx - actual_idx)
    if distance == 0:
        return EXACT_POINTS
    if distance == 1:
        return ADJACENT_POINTS
    return OTHER_POINTS


def to_prediction_read(pred: Prediction) -> PredictionRead:
    return PredictionRead(
        id=pred.id,
        user_id=pred.user_id,
        match_id=pred.match_id,
        innings=pred.innings,
        over=pred.over_number,
        over_number=pred.over_number,
        bucket=pred.bucket,  # type: ignore[arg-type]
        status="scored" if pred.is_scored else "submitted",
        points=pred.points,
        is_scored=pred.is_scored,
        actual_runs=pred.actual_runs,
        scored_at=pred.scored_at,
        created_at=pred.created_at,
    )


def is_over_started(
    db: Session, match: Match, innings_number: int, over_number: int
) -> bool:
    """Server-authoritative lock check: True once the first ball of the over begins."""
    if match.status == "completed":
        return True
    if innings_number < match.current_innings:
        return True

    innings = db.execute(
        select(Innings).where(
            Innings.match_id == match.id,
            Innings.innings_number == innings_number,
        )
    ).scalar_one_or_none()
    if innings is not None:
        if innings.status == "completed":
            return True
        if innings.legal_balls > over_number * 6:
            return True

    first_ball_id = db.execute(
        select(Ball.id)
        .where(
            Ball.match_id == match.id,
            Ball.innings == innings_number,
            Ball.over_number == over_number,
        )
        .limit(1)
    ).scalar_one_or_none()
    return first_ball_id is not None


def is_over_completed(
    db: Session, match_id: str, innings_number: int, over_number: int
) -> bool:
    """Return True when an over has 6 legal balls OR its innings is completed."""
    legal_count = (
        db.execute(
            select(func.count(Ball.id)).where(
                Ball.match_id == match_id,
                Ball.innings == innings_number,
                Ball.over_number == over_number,
                Ball.is_legal.is_(True),
            )
        ).scalar_one()
        or 0
    )
    if legal_count >= 6:
        return True

    innings = db.execute(
        select(Innings).where(
            Innings.match_id == match_id,
            Innings.innings_number == innings_number,
        )
    ).scalar_one_or_none()
    if innings is not None and innings.status == "completed":
        # Only score partial overs that actually had at least one delivery bowled.
        total_balls = (
            db.execute(
                select(func.count(Ball.id)).where(
                    Ball.match_id == match_id,
                    Ball.innings == innings_number,
                    Ball.over_number == over_number,
                )
            ).scalar_one()
            or 0
        )
        return total_balls > 0

    return False


def score_completed_over(
    db: Session, match_id: str, innings_number: int, over_number: int
) -> dict[str, int | str | bool]:
    """Score all unscored predictions for a completed over atomically and idempotently.

    Uses a conditional UPDATE (`WHERE is_scored = FALSE`) so concurrent scoring
    attempts can never award points twice.
    """
    if not is_over_completed(db, match_id, innings_number, over_number):
        return {
            "completed": False,
            "scored_count": 0,
            "actual_runs": 0,
            "actual_bucket": "",
        }

    # Total runs for the over include batter runs + all extras (wide, no-ball, bye, leg-bye).
    actual_runs = int(
        db.execute(
            select(func.coalesce(func.sum(Ball.total_runs), 0)).where(
                Ball.match_id == match_id,
                Ball.innings == innings_number,
                Ball.over_number == over_number,
            )
        ).scalar_one()
    )
    actual_bucket = bucket_for_runs(actual_runs)
    now_utc = datetime.now(timezone.utc)

    unscored = db.scalars(
        select(Prediction).where(
            Prediction.match_id == match_id,
            Prediction.innings == innings_number,
            Prediction.over_number == over_number,
            Prediction.is_scored.is_(False),
        )
    ).all()

    scored_count = 0
    for pred in unscored:
        awarded = calculate_prediction_points(pred.bucket, actual_bucket)
        result = db.execute(
            update(Prediction)
            .where(Prediction.id == pred.id, Prediction.is_scored.is_(False))
            .values(
                points=awarded,
                is_scored=True,
                actual_runs=actual_runs,
                scored_at=now_utc,
            )
        )
        if result.rowcount and result.rowcount > 0:
            scored_count += result.rowcount

    db.commit()
    return {
        "completed": True,
        "scored_count": scored_count,
        "actual_runs": actual_runs,
        "actual_bucket": actual_bucket,
    }


def get_match_leaderboard(db: Session, match_id: str) -> LeaderboardResponse:
    """Return match-scoped persisted leaderboard computed in a single SQL query."""
    correct_expr = func.sum(
        case((Prediction.is_scored.is_(True) & (Prediction.points == EXACT_POINTS), 1), else_=0)
    )
    scored_expr = func.sum(
        case((Prediction.is_scored.is_(True), 1), else_=0)
    )
    total_points_expr = func.coalesce(func.sum(Prediction.points), 0)
    total_preds_expr = func.count(Prediction.id)

    stmt = (
        select(
            User.id.label("user_id"),
            User.name.label("username"),
            total_points_expr.label("total_points"),
            correct_expr.label("correct_predictions"),
            scored_expr.label("predictions_scored"),
            total_preds_expr.label("total_predictions"),
        )
        .join(User, User.id == Prediction.user_id)
        .where(Prediction.match_id == match_id)
        .group_by(User.id, User.name)
        .order_by(
            total_points_expr.desc(),
            correct_expr.desc(),
            scored_expr.desc(),
            User.id.asc(),
        )
    )

    rows = db.execute(stmt).all()
    entries = [
        LeaderboardEntry(
            rank=idx + 1,
            user_id=row.user_id,
            username=row.username,
            total_points=int(row.total_points or 0),
            correct_predictions=int(row.correct_predictions or 0),
            predictions_scored=int(row.predictions_scored or 0),
            total_predictions=int(row.total_predictions or 0),
        )
        for idx, row in enumerate(rows)
    ]

    return LeaderboardResponse(match_id=match_id, leaderboard=entries)


def get_user_match_predictions(
    db: Session, match_id: str, user_id: int
) -> list[PredictionRead]:
    rows = db.scalars(
        select(Prediction)
        .where(Prediction.match_id == match_id, Prediction.user_id == user_id)
        .order_by(Prediction.innings.asc(), Prediction.over_number.asc())
    ).all()
    return [to_prediction_read(r) for r in rows]


def build_prediction_events_after_ball(
    db: Session, match_id: str, innings_number: int, over_number: int, ball_number: int, is_legal: bool
) -> list[dict]:
    """Check if the just-recorded ball locked or completed an over and return WS events."""
    events: list[dict] = []

    if is_legal and ball_number == 1:
        events.append(
            {
                "type": "prediction_locked",
                "match_id": match_id,
                "innings": innings_number,
                "over": over_number,
            }
        )

    score_result = score_completed_over(db, match_id, innings_number, over_number)
    if score_result["completed"]:
        events.append(
            {
                "type": "over_completed",
                "match_id": match_id,
                "innings": innings_number,
                "over": over_number,
                "actual_runs": score_result["actual_runs"],
                "actual_bucket": score_result["actual_bucket"],
                "scored_count": score_result["scored_count"],
            }
        )
        if score_result["scored_count"] > 0:
            events.append(
                {
                    "type": "prediction_scored",
                    "match_id": match_id,
                    "innings": innings_number,
                    "over": over_number,
                    "scored_count": score_result["scored_count"],
                }
            )
            events.append(
                {
                    "type": "leaderboard_updated",
                    "match_id": match_id,
                    "innings": innings_number,
                    "over": over_number,
                }
            )

    return events

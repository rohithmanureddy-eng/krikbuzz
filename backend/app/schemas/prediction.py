"""Prediction and leaderboard Pydantic schemas."""

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

PredictionBucket = Literal["0-5", "6-10", "11+"]
PredictionStatus = Literal["submitted", "scored"]


class PredictionCreate(BaseModel):
    innings: int = Field(..., ge=1)
    over: int = Field(..., ge=0)
    bucket: PredictionBucket


class PredictionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    match_id: str
    innings: int
    over: int
    over_number: int
    bucket: PredictionBucket
    status: PredictionStatus
    points: int
    is_scored: bool
    actual_runs: Optional[int] = None
    scored_at: Optional[datetime] = None
    created_at: datetime


class MyPredictionsResponse(BaseModel):
    match_id: str
    predictions: list[PredictionRead]


class LeaderboardEntry(BaseModel):
    rank: int
    user_id: int
    username: str
    total_points: int
    correct_predictions: int
    predictions_scored: int
    total_predictions: int


class LeaderboardResponse(BaseModel):
    match_id: str
    leaderboard: list[LeaderboardEntry]
    tie_breaker: str = (
        "total_points DESC, correct_predictions DESC, predictions_scored DESC, user_id ASC"
    )

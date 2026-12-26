"""Match, Innings, and Scoreboard Pydantic schemas."""

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.ball import BallRead

MatchStatus = Literal["scheduled", "live", "innings_break", "completed", "paused"]
InningsStatus = Literal["scheduled", "live", "completed"]


class InningsRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    match_id: str
    innings_number: int = Field(..., ge=1)
    batting_team: str
    bowling_team: str
    total_runs: int = Field(..., ge=0)
    wickets: int = Field(..., ge=0, le=10)
    legal_balls: int = Field(..., ge=0)
    overs: str = "0.0"
    run_rate: float = 0.0
    status: InningsStatus


class BatterStat(BaseModel):
    name: str
    runs: int
    balls: int
    fours: int
    sixes: int
    strike_rate: float
    is_out: bool


class BowlerStat(BaseModel):
    name: str
    overs: str
    legal_balls: int
    runs_conceded: int
    wickets: int
    economy: float


class OverSummary(BaseModel):
    innings: int
    over_number: int
    runs: int
    wickets: int
    balls: list[str]


class MatchRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    team_a: str
    team_b: str
    status: MatchStatus
    current_innings: int = Field(..., ge=1)
    created_at: datetime


class MatchSummaryResponse(MatchRead):
    latest_seq: int = 0
    current_score: Optional[InningsRead] = None


class MatchListResponse(BaseModel):
    matches: list[MatchSummaryResponse]


class MatchScoreboardResponse(MatchRead):
    latest_seq: int = 0
    current_score: Optional[InningsRead] = None
    innings: list[InningsRead] = []
    batting_stats: list[BatterStat] = []
    bowling_stats: list[BowlerStat] = []
    recent_overs: list[OverSummary] = []


class BallsResponse(BaseModel):
    balls: list[BallRead]


class SimulateRequest(BaseModel):
    action: Literal["step", "start", "stop"] = "step"
    interval_seconds: Optional[float] = Field(default=None, ge=0.2, le=60.0)


class SimulateResponse(BaseModel):
    match_id: str
    action: str
    running: bool
    latest_seq: int
    ball: Optional[BallRead] = None
    scoreboard: Optional[MatchScoreboardResponse] = None

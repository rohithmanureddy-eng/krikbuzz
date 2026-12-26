"""Admin simulator status and innings summary Pydantic schemas."""

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel

SimulatorState = Literal["running", "paused", "stopped"]


class AdminMatchStatusResponse(BaseModel):
    match_id: str
    match_status: str
    simulator_state: SimulatorState
    running: bool
    paused: bool
    current_innings: int
    latest_seq: int
    total_runs: int
    wickets: int
    overs: str
    run_rate: float
    interval_seconds: Optional[float] = None


class InningsSummaryResponse(BaseModel):
    match_id: str
    innings_number: int
    batting_team: str
    bowling_team: str
    total_runs: int
    wickets: int
    legal_balls: int
    overs: str
    run_rate: float
    top_scorer: Optional[str] = None
    best_bowler: Optional[str] = None
    highlights: list[str]
    summary_text: str
    provider: str
    created_at: datetime

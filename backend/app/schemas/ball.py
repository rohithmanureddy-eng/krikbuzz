"""Ball Pydantic schemas."""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class BallRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    match_id: str
    innings: int = Field(..., ge=1)
    seq: int = Field(..., ge=1)
    over_number: int = Field(..., ge=0)
    ball_number: int = Field(..., ge=0)
    batter: str
    bowler: str
    runs_batter: int = Field(..., ge=0)
    extras: int = Field(..., ge=0)
    total_runs: int = Field(..., ge=0)
    extra_type: Optional[str] = None
    is_wicket: bool
    wicket_type: Optional[str] = None
    is_legal: bool
    commentary: Optional[str] = None
    created_at: datetime

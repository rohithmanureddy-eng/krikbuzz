"""AI Commentary and Ask-the-Match Pydantic schemas."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class CommentaryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    match_id: str
    innings: int
    seq: int
    over: int
    over_number: int
    text: str
    provider: str
    created_at: datetime


class CommentaryListResponse(BaseModel):
    match_id: str
    commentary: list[CommentaryRead]


class AskMatchRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=300)


class AskMatchResponse(BaseModel):
    answer: str

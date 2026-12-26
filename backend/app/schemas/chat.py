"""Chat message Pydantic schemas."""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class ChatMessageCreate(BaseModel):
    text: str = Field(..., min_length=1, max_length=500)


class ChatMessageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    match_id: str
    user_id: int
    sender_name: str
    text: str
    created_at: datetime


class ChatHistoryResponse(BaseModel):
    match_id: str
    messages: list[ChatMessageRead]
    has_more: bool = False
    next_before: Optional[int] = None

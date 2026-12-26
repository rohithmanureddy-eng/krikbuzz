"""Match and Innings ORM models."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

if TYPE_CHECKING:
    from app.models.ball import Ball
    from app.models.chat import ChatMessage
    from app.models.prediction import Prediction


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Match(Base):
    """Cricket match entity (ID is a slug such as 'demo')."""

    __tablename__ = "matches"
    __table_args__ = (
        CheckConstraint("current_innings >= 1", name="valid_current_innings"),
        CheckConstraint(
            "status IN ('scheduled', 'live', 'innings_break', 'completed', 'paused')",
            name="valid_match_status",
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    team_a: Mapped[str] = mapped_column(String(80), nullable=False)
    team_b: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="live", server_default="live"
    )
    current_innings: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utc_now,
        server_default=func.now(),
    )

    innings_list: Mapped[list[Innings]] = relationship(
        back_populates="match", cascade="all, delete-orphan"
    )
    balls: Mapped[list[Ball]] = relationship(
        back_populates="match", cascade="all, delete-orphan"
    )
    predictions: Mapped[list[Prediction]] = relationship(
        back_populates="match", cascade="all, delete-orphan"
    )
    chat_messages: Mapped[list[ChatMessage]] = relationship(
        back_populates="match", cascade="all, delete-orphan"
    )


class Innings(Base):
    """Authoritative score state for one innings within a match."""

    __tablename__ = "innings"
    __table_args__ = (
        UniqueConstraint("match_id", "innings_number", name="uq_innings_match_number"),
        CheckConstraint("innings_number >= 1", name="valid_innings_number"),
        CheckConstraint("total_runs >= 0", name="non_negative_total_runs"),
        CheckConstraint("wickets >= 0 AND wickets <= 10", name="valid_wickets_range"),
        CheckConstraint("legal_balls >= 0", name="non_negative_legal_balls"),
        CheckConstraint(
            "status IN ('scheduled', 'live', 'completed')",
            name="valid_innings_status",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    match_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("matches.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    innings_number: Mapped[int] = mapped_column(Integer, nullable=False)
    batting_team: Mapped[str] = mapped_column(String(80), nullable=False)
    bowling_team: Mapped[str] = mapped_column(String(80), nullable=False)
    total_runs: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    wickets: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    legal_balls: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="live", server_default="live"
    )

    match: Mapped[Match] = relationship(back_populates="innings_list")

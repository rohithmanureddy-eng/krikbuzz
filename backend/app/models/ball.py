"""Ball-by-ball delivery ORM model."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING, Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

if TYPE_CHECKING:
    from app.models.match import Match


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Ball(Base):
    """Single cricket delivery stored as authoritative event history."""

    __tablename__ = "balls"
    __table_args__ = (
        UniqueConstraint("match_id", "seq", name="uq_balls_match_seq"),
        CheckConstraint("seq >= 1", name="positive_seq"),
        CheckConstraint("innings >= 1", name="valid_ball_innings"),
        CheckConstraint("over_number >= 0", name="non_negative_over_number"),
        CheckConstraint("ball_number >= 0", name="non_negative_ball_number"),
        CheckConstraint("runs_batter >= 0", name="non_negative_runs_batter"),
        CheckConstraint("extras >= 0", name="non_negative_extras"),
        CheckConstraint("total_runs >= 0", name="non_negative_total_runs"),
        Index("ix_balls_match_seq", "match_id", "seq"),
        Index("ix_balls_match_innings_over", "match_id", "innings", "over_number"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    match_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("matches.id", ondelete="CASCADE"),
        nullable=False,
    )
    innings: Mapped[int] = mapped_column(Integer, nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    over_number: Mapped[int] = mapped_column(Integer, nullable=False)
    ball_number: Mapped[int] = mapped_column(Integer, nullable=False)
    batter: Mapped[str] = mapped_column(String(120), nullable=False)
    bowler: Mapped[str] = mapped_column(String(120), nullable=False)
    runs_batter: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    extras: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    total_runs: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    extra_type: Mapped[Optional[str]] = mapped_column(String(24), nullable=True)
    is_wicket: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    wicket_type: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    is_legal: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    commentary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utc_now,
        server_default=func.now(),
    )

    match: Mapped[Match] = relationship(back_populates="balls")

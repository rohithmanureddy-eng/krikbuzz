"""Innings summary persistence ORM model."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING, Optional

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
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


class InningsSummary(Base):
    """Persisted AI/grounded summary generated once per completed innings."""

    __tablename__ = "innings_summaries"
    __table_args__ = (
        UniqueConstraint(
            "match_id", "innings_number", name="uq_innings_summaries_match_innings"
        ),
        CheckConstraint(
            "innings_number >= 1", name="valid_summary_innings_number"
        ),
        CheckConstraint("total_runs >= 0", name="non_negative_summary_runs"),
        CheckConstraint("wickets >= 0 AND wickets <= 10", name="valid_summary_wickets"),
        CheckConstraint("legal_balls >= 0", name="non_negative_summary_legal_balls"),
        Index("ix_innings_summaries_match", "match_id", "innings_number"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    match_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("matches.id", ondelete="CASCADE"),
        nullable=False,
    )
    innings_number: Mapped[int] = mapped_column(Integer, nullable=False)
    batting_team: Mapped[str] = mapped_column(String(80), nullable=False)
    bowling_team: Mapped[str] = mapped_column(String(80), nullable=False)
    total_runs: Mapped[int] = mapped_column(Integer, nullable=False)
    wickets: Mapped[int] = mapped_column(Integer, nullable=False)
    legal_balls: Mapped[int] = mapped_column(Integer, nullable=False)
    overs: Mapped[str] = mapped_column(String(16), nullable=False)
    run_rate: Mapped[float] = mapped_column(Float, nullable=False)
    top_scorer: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    best_bowler: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    highlights_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    summary_text: Mapped[str] = mapped_column(Text, nullable=False)
    provider: Mapped[str] = mapped_column(
        String(32), nullable=False, default="fallback", server_default="fallback"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utc_now,
        server_default=func.now(),
    )

    match: Mapped[Match] = relationship()

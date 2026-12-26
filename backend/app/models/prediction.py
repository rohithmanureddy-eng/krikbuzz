"""Prediction ORM model."""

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
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

if TYPE_CHECKING:
    from app.models.match import Match
    from app.models.user import User


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Prediction(Base):
    """Per-user, per-innings, per-over run bucket prediction."""

    __tablename__ = "predictions"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "match_id",
            "innings",
            "over_number",
            name="uq_predictions_user_match_innings_over",
        ),
        CheckConstraint("innings >= 1", name="valid_prediction_innings"),
        CheckConstraint("over_number >= 0", name="non_negative_prediction_over"),
        CheckConstraint(
            "bucket IN ('0-5', '6-10', '11+')", name="valid_prediction_bucket"
        ),
        CheckConstraint("points >= 0", name="non_negative_prediction_points"),
        CheckConstraint(
            "actual_runs IS NULL OR actual_runs >= 0",
            name="non_negative_prediction_actual_runs",
        ),
        Index(
            "ix_predictions_match_innings_over",
            "match_id",
            "innings",
            "over_number",
        ),
        Index("ix_predictions_match_user", "match_id", "user_id"),
        Index(
            "ix_predictions_unscored",
            "match_id",
            "innings",
            "over_number",
            "is_scored",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    match_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("matches.id", ondelete="CASCADE"),
        nullable=False,
    )
    innings: Mapped[int] = mapped_column(Integer, nullable=False)
    over_number: Mapped[int] = mapped_column(Integer, nullable=False)
    bucket: Mapped[str] = mapped_column(String(8), nullable=False)
    points: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    is_scored: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    actual_runs: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    scored_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utc_now,
        server_default=func.now(),
    )

    user: Mapped[User] = relationship(back_populates="predictions")
    match: Mapped[Match] = relationship(back_populates="predictions")

"""Ball commentary persistence ORM model."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING

from sqlalchemy import (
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
    from app.models.ball import Ball
    from app.models.match import Match


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class BallCommentary(Base):
    """Asynchronous AI-generated commentary persisted once per delivery."""

    __tablename__ = "ball_commentaries"
    __table_args__ = (
        UniqueConstraint("match_id", "seq", name="uq_ball_commentaries_match_seq"),
        UniqueConstraint("ball_id", name="uq_ball_commentaries_ball_id"),
        CheckConstraint("seq >= 1", name="positive_commentary_seq"),
        CheckConstraint("innings >= 1", name="valid_commentary_innings"),
        CheckConstraint("over_number >= 0", name="non_negative_commentary_over"),
        Index("ix_ball_commentaries_match_seq", "match_id", "seq"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    match_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("matches.id", ondelete="CASCADE"),
        nullable=False,
    )
    ball_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("balls.id", ondelete="CASCADE"),
        nullable=False,
    )
    innings: Mapped[int] = mapped_column(Integer, nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    over_number: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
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
    ball: Mapped[Ball] = relationship()

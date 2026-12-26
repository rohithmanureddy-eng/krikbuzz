"""SQLAlchemy ORM models package.

All models are imported here so Alembic's metadata inspection discovers every table.
"""

from app.models.ball import Ball
from app.models.chat import ChatMessage
from app.models.commentary import BallCommentary
from app.models.match import Innings, Match
from app.models.prediction import Prediction
from app.models.summary import InningsSummary
from app.models.user import User

REQUIRED_TABLES: tuple[str, ...] = (
    User.__tablename__,
    Match.__tablename__,
    Innings.__tablename__,
    Ball.__tablename__,
    Prediction.__tablename__,
    ChatMessage.__tablename__,
    BallCommentary.__tablename__,
    InningsSummary.__tablename__,
)

__all__ = [
    "User",
    "Match",
    "Innings",
    "Ball",
    "BallCommentary",
    "InningsSummary",
    "Prediction",
    "ChatMessage",
    "REQUIRED_TABLES",
]

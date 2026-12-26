"""Idempotent database initialization for the demo match and optional admin user.

Usage:
    python -m app.db_init
"""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import SessionLocal
from app.models import Innings, Match, User
from app.security.passwords import hash_password

logger = logging.getLogger("krikbuzz.db_init")

DEMO_MATCH_ID = "demo"
DEMO_TEAM_A = "India XI"
DEMO_TEAM_B = "Australia XI"


def ensure_demo_match(db: Session) -> Match:
    """Create the default 'demo' match and its first innings if missing."""
    match = db.get(Match, DEMO_MATCH_ID)
    if match is None:
        match = Match(
            id=DEMO_MATCH_ID,
            name=f"{DEMO_TEAM_A} vs {DEMO_TEAM_B} (Live Demo)",
            team_a=DEMO_TEAM_A,
            team_b=DEMO_TEAM_B,
            status="live",
            current_innings=1,
        )
        db.add(match)
        db.flush()
        logger.info("Seeded demo match '%s'.", DEMO_MATCH_ID)

    innings_one = db.execute(
        select(Innings).where(
            Innings.match_id == DEMO_MATCH_ID,
            Innings.innings_number == 1,
        )
    ).scalar_one_or_none()
    if innings_one is None:
        db.add(
            Innings(
                match_id=DEMO_MATCH_ID,
                innings_number=1,
                batting_team=DEMO_TEAM_A,
                bowling_team=DEMO_TEAM_B,
                total_runs=0,
                wickets=0,
                legal_balls=0,
                status="live",
            )
        )
        logger.info("Seeded innings 1 for match '%s'.", DEMO_MATCH_ID)

    return match


def ensure_initial_admin(
    db: Session,
    email: str,
    password: str,
    name: str,
) -> User | None:
    """Create the initial admin account when env credentials are provided."""
    normalized_email = email.strip().lower()
    if not normalized_email or not password:
        logger.info("Skipping initial admin seed (credentials not configured).")
        return None

    existing = db.execute(
        select(User).where(User.email == normalized_email)
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    admin = User(
        name=name.strip() or "Krikbuzz Admin",
        email=normalized_email,
        hashed_password=hash_password(password),
        role="admin",
        is_active=True,
    )
    db.add(admin)
    db.flush()
    logger.info("Seeded initial admin user '%s'.", normalized_email)
    return admin


def initialize_database(
    db: Session,
    admin_email: str = "",
    admin_password: str = "",
    admin_name: str = "Krikbuzz Admin",
) -> None:
    """Run all idempotent seed steps inside a single transaction."""
    try:
        ensure_demo_match(db)
        ensure_initial_admin(
            db,
            email=admin_email,
            password=admin_password,
            name=admin_name,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    settings = get_settings()
    with SessionLocal() as db:
        initialize_database(
            db,
            admin_email=settings.initial_admin_email,
            admin_password=settings.initial_admin_password,
            admin_name=settings.initial_admin_name,
        )
    logger.info("Database initialization complete.")


if __name__ == "__main__":
    main()

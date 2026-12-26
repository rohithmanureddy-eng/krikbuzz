"""Phase 2 tests: models, DB constraints, Alembic migrations, init seed, and /api/ready."""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

import app.main as main_module
from app.database import build_engine
from app.db_init import DEMO_MATCH_ID, initialize_database
from app.models import REQUIRED_TABLES, Ball, ChatMessage, Innings, Match, Prediction, User

BACKEND_DIR = Path(__file__).resolve().parents[1]
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"


def _make_alembic_config(db_url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


@pytest.fixture()
def migrated_db(tmp_path: Path):
    """Create an isolated temporary SQLite database upgraded via Alembic."""
    db_file = tmp_path / "krikbuzz_phase2_test.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    cfg = _make_alembic_config(db_url)
    command.upgrade(cfg, "head")

    engine = build_engine(db_url)
    SessionFactory = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)

    yield {"engine": engine, "Session": SessionFactory, "url": db_url, "cfg": cfg}

    engine.dispose()


def _create_user(db: Session, email: str = "fan@example.com", role: str = "fan") -> User:
    user = User(
        name="Cricket Fan",
        email=email,
        hashed_password="hashed-password-placeholder",
        role=role,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _create_match(db: Session, match_id: str = "match-1") -> Match:
    match = Match(
        id=match_id,
        name="India vs Australia",
        team_a="India",
        team_b="Australia",
        status="live",
        current_innings=1,
    )
    db.add(match)
    db.commit()
    db.refresh(match)
    return match


# 1. Database connection
def test_database_connection(migrated_db) -> None:
    with migrated_db["engine"].connect() as conn:
        result = conn.execute(text("SELECT 1")).scalar_one()
    assert result == 1


# 2. User creation
def test_user_creation(migrated_db) -> None:
    with migrated_db["Session"]() as db:
        user = _create_user(db, email="alice@example.com", role="fan")
        assert user.id is not None
        assert user.email == "alice@example.com"
        assert user.role == "fan"
        assert user.is_active is True
        assert user.created_at is not None


# 3. Duplicate email rejection
def test_duplicate_email_rejected(migrated_db) -> None:
    with migrated_db["Session"]() as db:
        _create_user(db, email="dup@example.com")
        db.add(
            User(
                name="Another Fan",
                email="dup@example.com",
                hashed_password="other-password",
                role="fan",
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()


# 4. Match creation (and invalid role / negative runs check constraints)
def test_match_and_innings_creation(migrated_db) -> None:
    with migrated_db["Session"]() as db:
        match = _create_match(db, match_id="ind-aus-1")
        innings = Innings(
            match_id=match.id,
            innings_number=1,
            batting_team="India",
            bowling_team="Australia",
            total_runs=42,
            wickets=1,
            legal_balls=30,
            status="live",
        )
        db.add(innings)
        db.commit()
        db.refresh(innings)
        assert match.id == "ind-aus-1"
        assert innings.total_runs == 42

        # Negative runs must fail CHECK constraint
        bad_innings = Innings(
            match_id=match.id,
            innings_number=2,
            batting_team="Australia",
            bowling_team="India",
            total_runs=-5,
            wickets=0,
            legal_balls=0,
            status="scheduled",
        )
        db.add(bad_innings)
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        # Invalid user role must fail CHECK constraint
        db.add(
            User(
                name="Bad Role",
                email="badrole@example.com",
                hashed_password="hash",
                role="superadmin",
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()


# 5. Ball creation
def test_ball_creation(migrated_db) -> None:
    with migrated_db["Session"]() as db:
        match = _create_match(db, match_id="ball-match")
        ball = Ball(
            match_id=match.id,
            innings=1,
            seq=1,
            over_number=0,
            ball_number=1,
            batter="R. Sharma",
            bowler="M. Starc",
            runs_batter=4,
            extras=0,
            total_runs=4,
            is_wicket=False,
            is_legal=True,
            commentary="Crisp cover drive for four.",
        )
        db.add(ball)
        db.commit()
        db.refresh(ball)
        assert ball.id is not None
        assert ball.seq == 1
        assert ball.total_runs == 4


# 6. Duplicate sequence rejection
def test_duplicate_ball_sequence_rejected(migrated_db) -> None:
    with migrated_db["Session"]() as db:
        match = _create_match(db, match_id="seq-match")
        db.add(
            Ball(
                match_id=match.id,
                innings=1,
                seq=10,
                over_number=1,
                ball_number=4,
                batter="Batter A",
                bowler="Bowler B",
                runs_batter=1,
                extras=0,
                total_runs=1,
                is_wicket=False,
                is_legal=True,
            )
        )
        db.commit()

        db.add(
            Ball(
                match_id=match.id,
                innings=1,
                seq=10,
                over_number=1,
                ball_number=5,
                batter="Batter A",
                bowler="Bowler B",
                runs_batter=0,
                extras=0,
                total_runs=0,
                is_wicket=False,
                is_legal=True,
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()


# 7. Prediction creation & valid bucket check
def test_prediction_creation_and_bucket_constraint(migrated_db) -> None:
    with migrated_db["Session"]() as db:
        user = _create_user(db, email="pred@example.com")
        match = _create_match(db, match_id="pred-match")
        prediction = Prediction(
            user_id=user.id,
            match_id=match.id,
            innings=1,
            over_number=5,
            bucket="6-10",
            points=0,
            is_scored=False,
        )
        db.add(prediction)
        db.commit()
        db.refresh(prediction)
        assert prediction.bucket == "6-10"

        db.add(
            Prediction(
                user_id=user.id,
                match_id=match.id,
                innings=1,
                over_number=6,
                bucket="99+",
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()


# 8. Duplicate prediction rejection
def test_duplicate_prediction_rejected(migrated_db) -> None:
    with migrated_db["Session"]() as db:
        user = _create_user(db, email="preddup@example.com")
        match = _create_match(db, match_id="preddup-match")
        db.add(
            Prediction(
                user_id=user.id,
                match_id=match.id,
                innings=1,
                over_number=3,
                bucket="0-5",
            )
        )
        db.commit()

        db.add(
            Prediction(
                user_id=user.id,
                match_id=match.id,
                innings=1,
                over_number=3,
                bucket="11+",
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()


# 9. Foreign key constraints
def test_foreign_key_constraints_enforced(migrated_db) -> None:
    with migrated_db["Session"]() as db:
        db.add(
            Ball(
                match_id="non-existent-match",
                innings=1,
                seq=1,
                over_number=0,
                ball_number=1,
                batter="A",
                bowler="B",
                runs_batter=0,
                extras=0,
                total_runs=0,
                is_wicket=False,
                is_legal=True,
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        match = _create_match(db, match_id="fk-match")
        db.add(
            ChatMessage(
                user_id=999999,
                match_id=match.id,
                text="Orphan message should fail FK check",
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()


# 10. Database readiness (/api/ready)
def test_readiness_endpoint_ready_and_not_ready(migrated_db, tmp_path: Path, monkeypatch) -> None:
    client = TestClient(main_module.app)

    # Ready when pointing at migrated database
    monkeypatch.setattr(main_module, "engine", migrated_db["engine"])
    ok_resp = client.get("/api/ready")
    assert ok_resp.status_code == 200
    body = ok_resp.json()
    assert body["status"] == "ready"
    assert body["database"] == "connected"
    assert body["schema_ready"] is True
    assert body["migration_ready"] is True
    assert body["missing_tables"] == []

    # Not ready when pointing at an empty unmigrated database
    empty_db = tmp_path / "empty.db"
    empty_engine = build_engine(f"sqlite:///{empty_db.as_posix()}")
    try:
        monkeypatch.setattr(main_module, "engine", empty_engine)
        unmigrated_resp = client.get("/api/ready")
        assert unmigrated_resp.status_code == 503
        unmigrated_body = unmigrated_resp.json()
        assert unmigrated_body["status"] == "not_ready"
        assert unmigrated_body["schema_ready"] is False
        assert unmigrated_body["migration_ready"] is False
        assert set(unmigrated_body["missing_tables"]) == set(REQUIRED_TABLES)
    finally:
        empty_engine.dispose()

    # Not ready when pointing at an unreachable database
    broken_engine = build_engine(f"sqlite:///{(tmp_path / 'missing_dir' / 'nope.db').as_posix()}")
    try:
        monkeypatch.setattr(main_module, "engine", broken_engine)
        broken_resp = client.get("/api/ready")
        assert broken_resp.status_code == 503
        assert broken_resp.json()["database"] == "unavailable"
    finally:
        broken_engine.dispose()


# 11. Health endpoint
def test_health_endpoint_unchanged() -> None:
    client = TestClient(main_module.app)
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


# 12. Migration upgrade, downgrade, schema verification, and idempotent initialization
def test_migration_upgrade_downgrade_and_idempotent_init(migrated_db) -> None:
    inspector = inspect(migrated_db["engine"])
    tables = set(inspector.get_table_names())
    assert set(REQUIRED_TABLES).issubset(tables)
    assert "alembic_version" in tables

    ball_indexes = {idx["name"] for idx in inspector.get_indexes("balls")}
    assert "ix_balls_match_seq" in ball_indexes
    assert "ix_balls_match_innings_over" in ball_indexes

    # Safe initialization is repeatable and does not create duplicates
    with migrated_db["Session"]() as db:
        initialize_database(
            db,
            admin_email="admin@krikbuzz.local",
            admin_password="StrongTestPassword!123",
            admin_name="Test Admin",
        )
        initialize_database(
            db,
            admin_email="admin@krikbuzz.local",
            admin_password="StrongTestPassword!123",
            admin_name="Test Admin",
        )
        matches = db.scalars(select(Match).where(Match.id == DEMO_MATCH_ID)).all()
        innings = db.scalars(select(Innings).where(Innings.match_id == DEMO_MATCH_ID)).all()
        admins = db.scalars(select(User).where(User.email == "admin@krikbuzz.local")).all()
        assert len(matches) == 1
        assert len(innings) == 1
        assert len(admins) == 1
        assert admins[0].role == "admin"

    # Verify downgrade and re-upgrade succeed cleanly
    command.downgrade(migrated_db["cfg"], "base")
    post_down_tables = set(inspect(migrated_db["engine"]).get_table_names())
    assert not (set(REQUIRED_TABLES) & post_down_tables)

    command.upgrade(migrated_db["cfg"], "head")
    post_up_tables = set(inspect(migrated_db["engine"]).get_table_names())
    assert set(REQUIRED_TABLES).issubset(post_up_tables)

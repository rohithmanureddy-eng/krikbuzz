"""Phase 7 tests: predictions, locking, atomic idempotent scoring, and leaderboard."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

import app.main as main_module
from app.database import build_engine, get_db
from app.db_init import initialize_database
from app.models import Match, Prediction
from app.services.predictions import (
    bucket_for_runs,
    calculate_prediction_points,
    score_completed_over,
)
from app.services.scoring import DeliveryInput, record_delivery

BACKEND_DIR = Path(__file__).resolve().parents[1]
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"


@pytest.fixture()
def pred_env(tmp_path: Path):
    db_file = tmp_path / "krikbuzz_phase7.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")

    engine = build_engine(db_url)
    SessionFactory = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)

    with SessionFactory() as db:
        initialize_database(
            db,
            admin_email="admin@krikbuzz.com",
            admin_password="AdminStrongPassword!1",
            admin_name="Match Admin",
        )
        # Second match to verify leaderboard match isolation
        db.add(
            Match(
                id="match-b",
                name="Match B",
                team_a="England XI",
                team_b="New Zealand XI",
                status="live",
                current_innings=1,
            )
        )
        db.commit()

    def _override_get_db():
        db = SessionFactory()
        try:
            yield db
        finally:
            db.close()

    main_module.app.dependency_overrides[get_db] = _override_get_db
    client = TestClient(main_module.app)

    yield {"client": client, "Session": SessionFactory, "engine": engine, "cfg": cfg}

    main_module.app.dependency_overrides.clear()
    engine.dispose()


def _signup(client: TestClient, email: str, name: str) -> tuple[str, int]:
    resp = client.post(
        "/api/auth/signup",
        json={"email": email, "password": "securepassword123", "name": name},
    )
    assert resp.status_code == 201
    data = resp.json()
    return data["token"], data["user"]["id"]


def _bowl_over(db: Session, match_id: str, runs_per_ball: list[int]) -> None:
    """Bowl 6 legal balls (or fewer for incomplete over tests)."""
    for r in runs_per_ball:
        record_delivery(
            db,
            match_id,
            DeliveryInput(batter="R. Sharma", bowler="M. Starc", runs_batter=r),
        )
    db.commit()


def test_scoring_matrix_exact_adjacent_other() -> None:
    assert bucket_for_runs(0) == "0-5"
    assert bucket_for_runs(5) == "0-5"
    assert bucket_for_runs(6) == "6-10"
    assert bucket_for_runs(10) == "6-10"
    assert bucket_for_runs(11) == "11+"
    assert bucket_for_runs(24) == "11+"

    assert calculate_prediction_points("0-5", "0-5") == 10
    assert calculate_prediction_points("0-5", "6-10") == 3
    assert calculate_prediction_points("0-5", "11+") == 0
    assert calculate_prediction_points("6-10", "0-5") == 3
    assert calculate_prediction_points("6-10", "11+") == 3
    assert calculate_prediction_points("11+", "0-5") == 0


def test_prediction_submission_auth_validation_and_duplicate(pred_env) -> None:
    client = pred_env["client"]

    # Unauthenticated -> 401
    unauth = client.post(
        "/api/matches/demo/predictions",
        json={"innings": 1, "over": 0, "bucket": "6-10"},
    )
    assert unauth.status_code == 401

    token, user_id = _signup(client, "alice@krikbuzz.com", "Alice")
    headers = {"Authorization": f"Bearer {token}"}

    # Invalid bucket -> 422
    bad_bucket = client.post(
        "/api/matches/demo/predictions",
        json={"innings": 1, "over": 0, "bucket": "99+"},
        headers=headers,
    )
    assert bad_bucket.status_code == 422

    # Valid submission -> 201
    ok = client.post(
        "/api/matches/demo/predictions",
        json={"innings": 1, "over": 0, "bucket": "6-10"},
        headers=headers,
    )
    assert ok.status_code == 201
    body = ok.json()
    assert body["user_id"] == user_id
    assert body["match_id"] == "demo"
    assert body["innings"] == 1
    assert body["over"] == 0
    assert body["bucket"] == "6-10"
    assert body["status"] == "submitted"
    assert body["is_scored"] is False

    # Duplicate submission -> 409
    dup = client.post(
        "/api/matches/demo/predictions",
        json={"innings": 1, "over": 0, "bucket": "11+"},
        headers=headers,
    )
    assert dup.status_code == 409

    # GET /me returns the submitted prediction
    mine = client.get("/api/matches/demo/predictions/me", headers=headers)
    assert mine.status_code == 200
    assert len(mine.json()["predictions"]) == 1


def test_prediction_locked_after_over_starts(pred_env) -> None:
    client = pred_env["client"]
    token, _ = _signup(client, "late@krikbuzz.com", "Late Fan")
    headers = {"Authorization": f"Bearer {token}"}

    with pred_env["Session"]() as db:
        _bowl_over(db, "demo", [1])  # First ball of over 0 has started

    locked = client.post(
        "/api/matches/demo/predictions",
        json={"innings": 1, "over": 0, "bucket": "0-5"},
        headers=headers,
    )
    assert locked.status_code == 409

    # Over 1 has NOT started yet -> still allowed!
    future = client.post(
        "/api/matches/demo/predictions",
        json={"innings": 1, "over": 1, "bucket": "6-10"},
        headers=headers,
    )
    assert future.status_code == 201


def test_incomplete_over_not_scored_and_completed_over_idempotent(pred_env) -> None:
    client = pred_env["client"]
    t1, u1 = _signup(client, "exact@krikbuzz.com", "Exact")
    t2, u2 = _signup(client, "adj@krikbuzz.com", "Adjacent")
    t3, u3 = _signup(client, "miss@krikbuzz.com", "Miss")

    assert client.post(
        "/api/matches/demo/predictions",
        json={"innings": 1, "over": 0, "bucket": "11+"},
        headers={"Authorization": f"Bearer {t1}"},
    ).status_code == 201
    assert client.post(
        "/api/matches/demo/predictions",
        json={"innings": 1, "over": 0, "bucket": "6-10"},
        headers={"Authorization": f"Bearer {t2}"},
    ).status_code == 201
    assert client.post(
        "/api/matches/demo/predictions",
        json={"innings": 1, "over": 0, "bucket": "0-5"},
        headers={"Authorization": f"Bearer {t3}"},
    ).status_code == 201

    # Bowl only 5 balls (incomplete over) -> must NOT score!
    with pred_env["Session"]() as db:
        _bowl_over(db, "demo", [2, 2, 2, 2, 2])
        incomplete = score_completed_over(db, "demo", 1, 0)
        assert incomplete["completed"] is False
        assert incomplete["scored_count"] == 0

    # Bowl 6th ball (total = 12 runs -> bucket '11+') -> score!
    with pred_env["Session"]() as db:
        _bowl_over(db, "demo", [2])
        res1 = score_completed_over(db, "demo", 1, 0)
        assert res1["completed"] is True
        assert res1["actual_runs"] == 12
        assert res1["actual_bucket"] == "11+"
        assert res1["scored_count"] == 3

        # Repeated scoring must be a no-op (idempotent)
        res2 = score_completed_over(db, "demo", 1, 0)
        assert res2["completed"] is True
        assert res2["scored_count"] == 0

        preds = {p.user_id: p for p in db.scalars(select(Prediction)).all()}
        assert preds[u1].points == 10
        assert preds[u2].points == 3
        assert preds[u3].points == 0
        assert all(p.is_scored and p.scored_at is not None for p in preds.values())

    # Leaderboard order and exact fields
    lb = client.get("/api/matches/demo/leaderboard")
    assert lb.status_code == 200
    rows = lb.json()["leaderboard"]
    assert [(r["rank"], r["username"], r["total_points"]) for r in rows] == [
        (1, "Exact", 10),
        (2, "Adjacent", 3),
        (3, "Miss", 0),
    ]
    assert all(r["predictions_scored"] == 1 for r in rows)


def test_simultaneous_scoring_attempts_do_not_duplicate_points(pred_env) -> None:
    client = pred_env["client"]
    token, user_id = _signup(client, "race@krikbuzz.com", "Race Fan")
    client.post(
        "/api/matches/demo/predictions",
        json={"innings": 1, "over": 0, "bucket": "0-5"},
        headers={"Authorization": f"Bearer {token}"},
    )
    with pred_env["Session"]() as db:
        _bowl_over(db, "demo", [0, 1, 0, 1, 0, 1])  # 3 runs -> 0-5

    def _run_score() -> int:
        with pred_env["Session"]() as s:
            return int(score_completed_over(s, "demo", 1, 0)["scored_count"])

    with ThreadPoolExecutor(max_workers=4) as pool:
        counts = list(pool.map(lambda _: _run_score(), range(4)))

    assert sum(counts) == 1
    lb = client.get("/api/matches/demo/leaderboard").json()["leaderboard"]
    assert len(lb) == 1
    assert lb[0]["user_id"] == user_id
    assert lb[0]["total_points"] == 10


def test_leaderboard_empty_tiebreak_and_match_isolation(pred_env) -> None:
    client = pred_env["client"]

    # Empty leaderboard initially
    empty = client.get("/api/matches/demo/leaderboard")
    assert empty.status_code == 200
    assert empty.json()["leaderboard"] == []

    # Two users tie on 10 pts in 'demo'; a third predicts only in 'match-b'
    t1, _ = _signup(client, "tie1@krikbuzz.com", "Tie One")
    t2, _ = _signup(client, "tie2@krikbuzz.com", "Tie Two")
    t3, _ = _signup(client, "other@krikbuzz.com", "Other Match")

    client.post(
        "/api/matches/demo/predictions",
        json={"innings": 1, "over": 0, "bucket": "6-10"},
        headers={"Authorization": f"Bearer {t1}"},
    )
    client.post(
        "/api/matches/demo/predictions",
        json={"innings": 1, "over": 0, "bucket": "6-10"},
        headers={"Authorization": f"Bearer {t2}"},
    )
    client.post(
        "/api/matches/match-b/predictions",
        json={"innings": 1, "over": 0, "bucket": "0-5"},
        headers={"Authorization": f"Bearer {t3}"},
    )

    with pred_env["Session"]() as db:
        _bowl_over(db, "demo", [1, 1, 2, 1, 2, 1])  # 8 runs -> 6-10
        score_completed_over(db, "demo", 1, 0)

    demo_lb = client.get("/api/matches/demo/leaderboard").json()["leaderboard"]
    assert len(demo_lb) == 2
    assert [r["username"] for r in demo_lb] == ["Tie One", "Tie Two"]
    assert [r["total_points"] for r in demo_lb] == [10, 10]

    # Verify match-b only contains Other Match user
    b_lb = client.get("/api/matches/match-b/leaderboard").json()["leaderboard"]
    assert [r["username"] for r in b_lb] == ["Other Match"]


def test_migration_0002_downgrade_and_upgrade(pred_env) -> None:
    cfg = pred_env["cfg"]
    command.downgrade(cfg, "20261221_0001")
    command.upgrade(cfg, "head")

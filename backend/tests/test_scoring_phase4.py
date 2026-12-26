"""Phase 4 tests: scoring engine, matches/balls API, simulator, and admin control."""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

import app.main as main_module
from app.database import build_engine, get_db
from app.db_init import initialize_database
from app.services.scoring import (
    DeliveryInput,
    build_match_scoreboard,
    calculate_run_rate,
    format_overs,
    record_delivery,
)
from app.services.simulator import simulate_one_delivery, simulator_manager

BACKEND_DIR = Path(__file__).resolve().parents[1]
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"


@pytest.fixture()
def match_env(tmp_path: Path):
    db_file = tmp_path / "krikbuzz_phase4.db"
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

    def _override_get_db():
        db = SessionFactory()
        try:
            yield db
        finally:
            db.close()

    main_module.app.dependency_overrides[get_db] = _override_get_db
    client = TestClient(main_module.app)

    yield {"client": client, "Session": SessionFactory, "engine": engine}

    main_module.app.dependency_overrides.clear()
    engine.dispose()


def _login(client: TestClient, email: str, password: str) -> str:
    resp = client.post("/api/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200
    return resp.json()["token"]


def _signup_fan(client: TestClient, email: str = "fan@krikbuzz.com") -> str:
    resp = client.post(
        "/api/auth/signup",
        json={"email": email, "password": "securepassword123", "name": "Fan User"},
    )
    assert resp.status_code == 201
    return resp.json()["token"]


def test_overs_and_run_rate_helpers() -> None:
    assert format_overs(0) == "0.0"
    assert format_overs(1) == "0.1"
    assert format_overs(6) == "1.0"
    assert format_overs(14) == "2.2"
    assert calculate_run_rate(0, 0) == 0.0
    assert calculate_run_rate(12, 6) == 12.0
    assert calculate_run_rate(15, 12) == 7.5


def test_legal_and_illegal_deliveries_scoring_rules(match_env) -> None:
    with match_env["Session"]() as db:
        # 1. Legal 4
        b1 = record_delivery(
            db, "demo", DeliveryInput(batter="R. Sharma", bowler="M. Starc", runs_batter=4)
        )
        # 2. Wide (illegal, +1 extra, does NOT increment legal_balls)
        b2 = record_delivery(
            db,
            "demo",
            DeliveryInput(batter="R. Sharma", bowler="M. Starc", extras=1, extra_type="wide"),
        )
        # 3. No ball with 2 off the bat (+1 extra +2 bat = 3, illegal)
        b3 = record_delivery(
            db,
            "demo",
            DeliveryInput(
                batter="R. Sharma",
                bowler="M. Starc",
                runs_batter=2,
                extras=1,
                extra_type="no_ball",
            ),
        )
        # 4. Bye (legal, runs_batter=0, extras=2)
        b4 = record_delivery(
            db,
            "demo",
            DeliveryInput(batter="R. Sharma", bowler="M. Starc", extras=2, extra_type="bye"),
        )
        # 5. Leg bye (legal, runs_batter=0, extras=1)
        b5 = record_delivery(
            db,
            "demo",
            DeliveryInput(batter="R. Sharma", bowler="M. Starc", extras=1, extra_type="leg_bye"),
        )
        # 6. Wicket (legal)
        b6 = record_delivery(
            db,
            "demo",
            DeliveryInput(
                batter="R. Sharma",
                bowler="M. Starc",
                is_wicket=True,
                wicket_type="caught",
            ),
        )
        db.commit()

        assert [b1.seq, b2.seq, b3.seq, b4.seq, b5.seq, b6.seq] == [1, 2, 3, 4, 5, 6]
        assert b1.is_legal is True
        assert b2.is_legal is False
        assert b3.is_legal is False
        assert b4.is_legal is True
        assert b5.is_legal is True
        assert b6.is_legal is True

        board = build_match_scoreboard(db, "demo")
        assert board is not None
        assert board.current_score is not None
        # Total runs: 4 + 1 + 3 + 2 + 1 + 0 = 11
        assert board.current_score.total_runs == 11
        # Legal balls: 4 (b1, b4, b5, b6) -> 0.4 overs
        assert board.current_score.legal_balls == 4
        assert board.current_score.overs == "0.4"
        assert board.current_score.wickets == 1
        assert board.current_score.run_rate == calculate_run_rate(11, 4)

        # Batter stats: 4 + 2 = 6 runs, 5 balls (wide excluded from balls faced)
        sharma = next(p for p in board.batting_stats if p.name == "R. Sharma")
        assert sharma.runs == 6
        assert sharma.balls == 5
        assert sharma.fours == 1
        assert sharma.is_out is True

        # Bowler stats: bye & leg-bye excluded from runs conceded -> 4 + 1 + 3 = 8
        starc = next(p for p in board.bowling_stats if p.name == "M. Starc")
        assert starc.legal_balls == 4
        assert starc.overs == "0.4"
        assert starc.runs_conceded == 8
        assert starc.wickets == 1


def test_matches_and_balls_replay_api_contract(match_env) -> None:
    client = match_env["client"]
    with match_env["Session"]() as db:
        for _ in range(5):
            simulate_one_delivery(db, "demo")

    list_resp = client.get("/api/matches")
    assert list_resp.status_code == 200
    matches = list_resp.json()["matches"]
    assert len(matches) >= 1
    demo = next(m for m in matches if m["id"] == "demo")
    assert demo["latest_seq"] == 5

    all_balls = client.get("/api/matches/demo/balls?since=0")
    assert all_balls.status_code == 200
    seqs = [b["seq"] for b in all_balls.json()["balls"]]
    assert seqs == [1, 2, 3, 4, 5]

    replay = client.get("/api/matches/demo/balls?since=3")
    assert replay.status_code == 200
    replay_seqs = [b["seq"] for b in replay.json()["balls"]]
    assert replay_seqs == [4, 5]

    missing = client.get("/api/matches/does-not-exist/balls?since=0")
    assert missing.status_code == 404


def test_simulate_endpoint_rbac_and_persistence(match_env) -> None:
    client = match_env["client"]

    # Unauthenticated -> 401
    assert client.post("/api/matches/demo/simulate", json={"action": "step"}).status_code == 401

    # Fan -> 403
    fan_token = _signup_fan(client)
    assert (
        client.post(
            "/api/matches/demo/simulate",
            json={"action": "step"},
            headers={"Authorization": f"Bearer {fan_token}"},
        ).status_code
        == 403
    )

    # Admin -> 200 and persists ball
    admin_token = _login(client, "admin@krikbuzz.com", "AdminStrongPassword!1")
    step_resp = client.post(
        "/api/matches/demo/simulate",
        json={"action": "step"},
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert step_resp.status_code == 200
    data = step_resp.json()
    assert data["match_id"] == "demo"
    assert data["action"] == "step"
    assert data["latest_seq"] == 1
    assert data["ball"]["seq"] == 1
    assert data["scoreboard"]["latest_seq"] == 1


@pytest.mark.asyncio
async def test_simulator_manager_prevents_duplicate_tasks(match_env) -> None:
    match_id = "demo"
    started_first = await simulator_manager.start(
        match_id, match_env["Session"], interval_seconds=10.0
    )
    started_second = await simulator_manager.start(
        match_id, match_env["Session"], interval_seconds=10.0
    )
    try:
        assert started_first is True
        assert started_second is False
        assert simulator_manager.is_running(match_id) is True
    finally:
        await simulator_manager.stop(match_id)

    assert simulator_manager.is_running(match_id) is False


def test_all_out_advances_to_next_innings_in_demo(match_env) -> None:
    with match_env["Session"]() as db:
        for _ in range(10):
            record_delivery(
                db,
                "demo",
                DeliveryInput(
                    batter="Batter",
                    bowler="Bowler",
                    is_wicket=True,
                    wicket_type="bowled",
                ),
                auto_advance_innings=True,
                continuous_demo=True,
            )
        db.commit()

        board = build_match_scoreboard(db, "demo")
        assert board is not None
        assert board.current_innings == 2
        assert len(board.innings) == 2
        assert board.innings[0].status == "completed"
        assert board.innings[0].wickets == 10
        assert board.innings[1].status == "live"
        assert board.innings[1].batting_team == "Australia XI"

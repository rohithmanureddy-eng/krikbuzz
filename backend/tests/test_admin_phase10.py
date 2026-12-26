"""Phase 10 tests: admin RBAC controls, simulator lifecycle, innings summaries, migration 0004."""

from __future__ import annotations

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
from app.models import InningsSummary
from app.services.scoring import DeliveryInput, record_delivery
from app.services.simulator import simulator_manager

BACKEND_DIR = Path(__file__).resolve().parents[1]
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"


@pytest.fixture()
def admin_env(tmp_path: Path):
    db_file = tmp_path / "krikbuzz_phase10.db"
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

    yield {"client": client, "Session": SessionFactory, "cfg": cfg}

    main_module.app.dependency_overrides.clear()
    engine.dispose()


def _login_admin(client: TestClient) -> dict[str, str]:
    r = client.post(
        "/api/auth/login",
        json={"email": "admin@krikbuzz.com", "password": "AdminStrongPassword!1"},
    )
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _signup_fan(client: TestClient) -> dict[str, str]:
    r = client.post(
        "/api/auth/signup",
        json={"email": "fan10@krikbuzz.com", "password": "securepassword123", "name": "Fan Ten"},
    )
    assert r.status_code == 201
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_admin_endpoints_enforce_401_and_403(admin_env) -> None:
    client = admin_env["client"]
    fan_hdr = _signup_fan(client)

    for method, path in [
        ("GET", "/api/admin/matches/demo/status"),
        ("POST", "/api/admin/matches/demo/start"),
        ("POST", "/api/admin/matches/demo/pause"),
        ("POST", "/api/admin/matches/demo/resume"),
        ("POST", "/api/admin/matches/demo/stop"),
    ]:
        assert client.request(method, path).status_code == 401
        assert client.request(method, path, headers=fan_hdr).status_code == 403


def test_admin_start_pause_resume_stop_lifecycle(admin_env) -> None:
    with TestClient(main_module.app) as client:
        adm = _login_admin(client)
        try:
            s1 = client.post("/api/admin/matches/demo/start", headers=adm)
            assert s1.status_code == 200
            assert s1.json()["simulator_state"] == "running"

            # Repeated start is safe and does not fail
            s2 = client.post("/api/admin/matches/demo/start", headers=adm)
            assert s2.status_code == 200
            assert s2.json()["simulator_state"] == "running"

            paused = client.post("/api/admin/matches/demo/pause", headers=adm)
            assert paused.status_code == 200
            assert paused.json()["simulator_state"] == "paused"
            assert paused.json()["paused"] is True

            resumed = client.post("/api/admin/matches/demo/resume", headers=adm)
            assert resumed.status_code == 200
            assert resumed.json()["simulator_state"] == "running"
            assert resumed.json()["paused"] is False

            stopped = client.post("/api/admin/matches/demo/stop", headers=adm)
            assert stopped.status_code == 200
            assert stopped.json()["simulator_state"] == "stopped"
            assert stopped.json()["running"] is False
        finally:
            client.post("/api/admin/matches/demo/stop", headers=adm)

    assert simulator_manager.is_running("demo") is False


def test_innings_summary_incomplete_rejected_and_completed_idempotent(admin_env) -> None:
    client = admin_env["client"]

    # Incomplete innings 1 -> 409 Conflict
    early = client.get("/api/matches/demo/innings/1/summary")
    assert early.status_code == 409

    # Record a few scoring balls + 10 wickets to complete innings 1
    with admin_env["Session"]() as db:
        record_delivery(
            db, "demo", DeliveryInput(batter="R. Sharma", bowler="M. Starc", runs_batter=4),
            continuous_demo=True,
        )
        record_delivery(
            db, "demo", DeliveryInput(batter="R. Sharma", bowler="M. Starc", runs_batter=6),
            continuous_demo=True,
        )
        for _ in range(10):
            record_delivery(
                db,
                "demo",
                DeliveryInput(
                    batter="R. Sharma",
                    bowler="M. Starc",
                    is_wicket=True,
                    wicket_type="bowled",
                ),
                continuous_demo=True,
            )
        db.commit()

    sum1 = client.get("/api/matches/demo/innings/1/summary")
    assert sum1.status_code == 200
    body1 = sum1.json()
    assert body1["match_id"] == "demo"
    assert body1["innings_number"] == 1
    assert body1["total_runs"] == 10
    assert body1["wickets"] == 10
    assert "R. Sharma" in body1["top_scorer"]
    assert "M. Starc" in body1["best_bowler"]
    assert len(body1["highlights"]) == 3

    # Calling again returns the exact same persisted summary (no duplicate)
    sum2 = client.get("/api/matches/demo/innings/1/summary")
    assert sum2.status_code == 200
    assert sum2.json()["summary_text"] == body1["summary_text"]

    with admin_env["Session"]() as db:
        rows = db.scalars(
            select(InningsSummary).where(InningsSummary.match_id == "demo")
        ).all()
        assert len(rows) == 1

    # Verify migration 0004 downgrade & re-upgrade
    command.downgrade(admin_env["cfg"], "20261221_0003")
    command.upgrade(admin_env["cfg"], "head")

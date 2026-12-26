"""Phase 9 tests: async AI commentary, persistence, grounding, Ask-the-Match, and migration."""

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
from app.models import BallCommentary, Match
from app.routes.ask import ask_rate_limiter
from app.services.ai_service import (
    build_deterministic_commentary,
    generate_and_persist_commentary,
)
from app.services.scoring import DeliveryInput, record_delivery

BACKEND_DIR = Path(__file__).resolve().parents[1]
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"


@pytest.fixture()
def ai_env(tmp_path: Path):
    ask_rate_limiter.reset()
    db_file = tmp_path / "krikbuzz_phase9.db"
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
        db.add(
            Match(
                id="match-2",
                name="Other Match",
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

    yield {"client": client, "Session": SessionFactory, "cfg": cfg}

    ask_rate_limiter.reset()
    main_module.app.dependency_overrides.clear()
    engine.dispose()


def test_deterministic_commentary_covers_all_delivery_types(ai_env) -> None:
    with ai_env["Session"]() as db:
        four = record_delivery(
            db, "demo", DeliveryInput(batter="R. Sharma", bowler="M. Starc", runs_batter=4)
        )
        six = record_delivery(
            db, "demo", DeliveryInput(batter="V. Kohli", bowler="M. Starc", runs_batter=6)
        )
        wkt = record_delivery(
            db,
            "demo",
            DeliveryInput(batter="V. Kohli", bowler="P. Cummins", is_wicket=True, wicket_type="caught"),
        )
        wide = record_delivery(
            db, "demo", DeliveryInput(batter="R. Pant", bowler="P. Cummins", extras=1, extra_type="wide")
        )
        nb = record_delivery(
            db,
            "demo",
            DeliveryInput(batter="R. Pant", bowler="P. Cummins", runs_batter=2, extras=1, extra_type="no_ball"),
        )
        db.commit()

        assert "FOUR" in build_deterministic_commentary(four)
        assert "R. Sharma" in build_deterministic_commentary(four)
        assert "SIX" in build_deterministic_commentary(six)
        assert "WICKET" in build_deterministic_commentary(wkt)
        assert "Wide" in build_deterministic_commentary(wide)
        assert "No ball" in build_deterministic_commentary(nb)


@pytest.mark.asyncio
async def test_commentary_persists_idempotently_and_api_incremental(ai_env) -> None:
    client = ai_env["client"]
    with ai_env["Session"]() as db:
        for r in (0, 4, 6):
            record_delivery(
                db, "demo", DeliveryInput(batter="R. Sharma", bowler="M. Starc", runs_batter=r)
            )
        record_delivery(
            db, "match-2", DeliveryInput(batter="J. Root", bowler="T. Boult", runs_batter=2)
        )
        db.commit()

    # Generate twice for seq=2 -> must persist only ONE row
    c1 = await generate_and_persist_commentary("demo", 2, ai_env["Session"])
    c2 = await generate_and_persist_commentary("demo", 2, ai_env["Session"])
    assert c1 is not None and c2 is not None
    assert c1.id == c2.id

    await generate_and_persist_commentary("demo", 1, ai_env["Session"])
    await generate_and_persist_commentary("demo", 3, ai_env["Session"])
    await generate_and_persist_commentary("match-2", 1, ai_env["Session"])

    with ai_env["Session"]() as db:
        demo_rows = db.scalars(
            select(BallCommentary).where(BallCommentary.match_id == "demo")
        ).all()
        assert len(demo_rows) == 3

    # Full commentary in ascending seq order (isolated to demo)
    all_resp = client.get("/api/matches/demo/commentary?since=0")
    assert all_resp.status_code == 200
    assert [c["seq"] for c in all_resp.json()["commentary"]] == [1, 2, 3]

    # Incremental retrieval
    inc = client.get("/api/matches/demo/commentary?since=2")
    assert inc.status_code == 200
    assert [c["seq"] for c in inc.json()["commentary"]] == [3]

    # Unknown match -> 404
    assert client.get("/api/matches/nope/commentary").status_code == 404


def test_ask_the_match_grounded_and_refuses_unknown(ai_env) -> None:
    client = ai_env["client"]
    with ai_env["Session"]() as db:
        for r in (4, 1, 0, 6, 1, 0):  # 12 runs, 1.0 ov, RR 12.0
            record_delivery(
                db, "demo", DeliveryInput(batter="R. Sharma", bowler="M. Starc", runs_batter=r)
            )
        record_delivery(
            db, "demo", DeliveryInput(batter="R. Sharma", bowler="M. Starc", is_wicket=True, wicket_type="bowled")
        )
        # Separate match score must NOT leak into demo answers
        record_delivery(
            db, "match-2", DeliveryInput(batter="J. Root", bowler="T. Boult", runs_batter=6)
        )
        db.commit()

    score_ans = client.post("/api/matches/demo/ask", json={"question": "What is the current score?"})
    assert score_ans.status_code == 200
    assert "12/1" in score_ans.json()["answer"]
    assert "India XI" in score_ans.json()["answer"]

    wkt_ans = client.post("/api/matches/demo/ask", json={"question": "How many wickets have fallen?"})
    assert wkt_ans.status_code == 200
    assert "1 wicket" in wkt_ans.json()["answer"]

    rr_ans = client.post("/api/matches/demo/ask", json={"question": "What is the current run rate?"})
    assert rr_ans.status_code == 200
    assert "run rate" in rr_ans.json()["answer"].lower()

    top_ans = client.post("/api/matches/demo/ask", json={"question": "Who is the top scorer?"})
    assert top_ans.status_code == 200
    assert "R. Sharma" in top_ans.json()["answer"]
    assert "J. Root" not in top_ans.json()["answer"]

    over_ans = client.post("/api/matches/demo/ask", json={"question": "What happened in the last over?"})
    assert over_ans.status_code == 200
    assert "over" in over_ans.json()["answer"].lower()

    # Unknown / out-of-scope info MUST be refused safely
    weather = client.post("/api/matches/demo/ask", json={"question": "What is the stadium weather?"})
    assert weather.status_code == 200
    assert "cannot answer" in weather.json()["answer"].lower()

    # Validation errors
    assert client.post("/api/matches/demo/ask", json={"question": "   "}).status_code == 422
    assert client.post("/api/matches/demo/ask", json={"question": "x" * 301}).status_code == 422
    assert client.post("/api/matches/unknown/ask", json={"question": "Score?"}).status_code == 404


def test_ask_rate_limit_and_migration_0003(ai_env) -> None:
    client = ai_env["client"]
    for i in range(10):
        r = client.post("/api/matches/demo/ask", json={"question": f"Score check {i}?"})
        assert r.status_code == 200
    limited = client.post("/api/matches/demo/ask", json={"question": "One more?"})
    assert limited.status_code == 429

    # Verify migration 0003 downgrade & re-upgrade
    command.downgrade(ai_env["cfg"], "20261221_0002")
    command.upgrade(ai_env["cfg"], "head")

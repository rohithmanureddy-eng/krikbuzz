"""Phase 5 tests: WebSocket streaming, replay, buffering, deduplication, and ping/pong."""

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
from app.services.simulator import simulate_one_delivery, simulator_manager
from app.services.websocket_manager import WebSocketManager, ws_manager

BACKEND_DIR = Path(__file__).resolve().parents[1]
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"


@pytest.fixture()
def ws_env(tmp_path: Path):
    db_file = tmp_path / "krikbuzz_phase5.db"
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
    main_module.app.state.ws_session_factory = SessionFactory
    simulator_manager.register_on_ball(ws_manager.broadcast_ball)

    # Ensure TestClient doesn't try to connect to an external Redis or start background sim.
    original_sim_enabled = main_module.settings.simulator_enabled
    original_redis_enabled = main_module.settings.redis_enabled
    main_module.settings.simulator_enabled = False
    main_module.settings.redis_enabled = False

    client = TestClient(main_module.app)

    yield {"client": client, "Session": SessionFactory}

    main_module.app.dependency_overrides.clear()
    if hasattr(main_module.app.state, "ws_session_factory"):
        delattr(main_module.app.state, "ws_session_factory")
    main_module.settings.simulator_enabled = original_sim_enabled
    main_module.settings.redis_enabled = original_redis_enabled
    engine.dispose()


def _admin_token(client: TestClient) -> str:
    resp = client.post(
        "/api/auth/login",
        json={"email": "admin@krikbuzz.com", "password": "AdminStrongPassword!1"},
    )
    assert resp.status_code == 200
    return resp.json()["token"]


def test_websocket_reconnect_replays_exact_missing_sequence(ws_env) -> None:
    client = ws_env["client"]
    with ws_env["Session"]() as db:
        for _ in range(30):
            simulate_one_delivery(db, "demo")

    # Fan last saw seq=25, reconnects when latest is seq=30 -> must receive [26, 27, 28, 29, 30]
    with client.websocket_connect("/ws?matchId=demo&since=25") as ws:
        received = [ws.receive_json() for _ in range(5)]
        assert [m["seq"] for m in received] == [26, 27, 28, 29, 30]
        assert all(m["type"] == "ball" for m in received)
        assert all(m["match_id"] == "demo" for m in received)

        # Ping / pong keepalive check
        ws.send_text("ping")
        assert ws.receive_json() == {"type": "pong"}


def test_websocket_receives_live_ball_after_simulate(ws_env) -> None:
    client = ws_env["client"]
    token = _admin_token(client)

    with client.websocket_connect("/ws?matchId=demo&since=0") as ws:
        step = client.post(
            "/api/matches/demo/simulate",
            json={"action": "step"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert step.status_code == 200

        event = ws.receive_json()
        assert event["type"] == "ball"
        assert event["seq"] == 1
        assert event["match_id"] == "demo"
        for field in (
            "innings",
            "over_number",
            "ball_number",
            "runs_batter",
            "total_runs",
            "is_wicket",
            "is_legal",
        ):
            assert field in event


def test_websocket_unknown_match_sends_error(ws_env) -> None:
    client = ws_env["client"]
    with client.websocket_connect("/ws?matchId=unknown-match&since=0") as ws:
        msg = ws.receive_json()
        assert msg["type"] == "error"


def test_websocket_multiple_clients_receive_same_delivery(ws_env) -> None:
    client = ws_env["client"]
    token = _admin_token(client)

    with (
        client.websocket_connect("/ws?matchId=demo&since=0") as ws1,
        client.websocket_connect("/ws?matchId=demo&since=0") as ws2,
        client.websocket_connect("/ws?matchId=demo&since=0") as ws3,
    ):
        resp = client.post(
            "/api/matches/demo/simulate",
            json={"action": "step"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200

        e1 = ws1.receive_json()
        e2 = ws2.receive_json()
        e3 = ws3.receive_json()
        assert e1["seq"] == e2["seq"] == e3["seq"] == 1


@pytest.mark.asyncio
async def test_manager_buffering_orders_and_deduplicates_events() -> None:
    class FakeWebSocket:
        def __init__(self) -> None:
            self.sent: list[dict] = []

        async def send_json(self, payload: dict) -> None:
            self.sent.append(payload)

    mgr = WebSocketManager()
    fake = FakeWebSocket()

    sub = await mgr.register_buffering(fake, "demo", since=25)  # type: ignore[arg-type]

    # Simulate live events arriving DURING DB replay (including overlapping seq=27!)
    await mgr.publish_event("demo", {"type": "ball", "seq": 27, "match_id": "demo"})
    await mgr.publish_event("demo", {"type": "ball", "seq": 28, "match_id": "demo"})

    # Replay contains [26, 27]
    replay = [
        {"type": "ball", "seq": 26, "match_id": "demo"},
        {"type": "ball", "seq": 27, "match_id": "demo"},
    ]
    ok = await mgr.finish_replay(sub, replay)
    assert ok is True

    # Live event 28 delivered once; duplicate 27 dropped!
    assert [m["seq"] for m in fake.sent] == [26, 27, 28]

    # Duplicate live event 28 must be dropped; 29 must be delivered.
    await mgr.publish_event("demo", {"type": "ball", "seq": 28, "match_id": "demo"})
    await mgr.publish_event("demo", {"type": "ball", "seq": 29, "match_id": "demo"})
    assert [m["seq"] for m in fake.sent] == [26, 27, 28, 29]

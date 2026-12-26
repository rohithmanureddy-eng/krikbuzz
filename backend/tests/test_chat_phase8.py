"""Phase 8 tests: fan chat, pagination, rate limiting, AI moderation, and WS broadcast."""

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
from app.models import ChatMessage, Match
from app.services.moderation import moderate_chat_message
from app.services.rate_limiter import chat_rate_limiter

BACKEND_DIR = Path(__file__).resolve().parents[1]
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"


@pytest.fixture()
def chat_env(tmp_path: Path):
    chat_rate_limiter.reset()
    db_file = tmp_path / "krikbuzz_phase8.db"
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
                name="Second Match",
                team_a="England XI",
                team_b="South Africa XI",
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
    main_module.app.state.ws_session_factory = SessionFactory
    client = TestClient(main_module.app)

    yield {"client": client, "Session": SessionFactory}

    chat_rate_limiter.reset()
    main_module.app.dependency_overrides.clear()
    if hasattr(main_module.app.state, "ws_session_factory"):
        delattr(main_module.app.state, "ws_session_factory")
    engine.dispose()


def _signup(client: TestClient, email: str, name: str) -> tuple[str, int]:
    resp = client.post(
        "/api/auth/signup",
        json={"email": email, "password": "securepassword123", "name": name},
    )
    assert resp.status_code == 201
    return resp.json()["token"], resp.json()["user"]["id"]


def test_chat_requires_auth_and_validates_payload(chat_env) -> None:
    client = chat_env["client"]
    assert client.post("/api/matches/demo/chat", json={"text": "Hello!"}).status_code == 401

    token, _ = _signup(client, "val@krikbuzz.com", "Validator")
    headers = {"Authorization": f"Bearer {token}"}

    # Whitespace only -> 422
    assert (
        client.post("/api/matches/demo/chat", json={"text": "   "}, headers=headers).status_code
        == 422
    )
    # Over max length (500) -> 422
    assert (
        client.post(
            "/api/matches/demo/chat",
            json={"text": "a" * 501},
            headers=headers,
        ).status_code
        == 422
    )
    # Unknown match -> 404
    assert (
        client.post(
            "/api/matches/no-such-match/chat",
            json={"text": "Great shot!"},
            headers=headers,
        ).status_code
        == 404
    )


def test_chat_persists_sanitizes_and_prevents_impersonation(chat_env) -> None:
    client = chat_env["client"]
    token, user_id = _signup(client, "fan@krikbuzz.com", "Real Fan")
    headers = {"Authorization": f"Bearer {token}"}

    resp = client.post(
        "/api/matches/demo/chat",
        json={
            "text": "What a shot! <script>alert(1)</script>",
            "user_id": 9999,
            "sender_name": "Impostor",
        },
        headers=headers,
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["user_id"] == user_id
    assert body["sender_name"] == "Real Fan"
    assert "<script>" not in body["text"]
    assert "&lt;script&gt;" in body["text"]


def test_chat_moderation_blocks_abuse_without_saving_or_broadcasting(chat_env) -> None:
    client = chat_env["client"]
    token, _ = _signup(client, "mod@krikbuzz.com", "Mod Fan")
    headers = {"Authorization": f"Bearer {token}"}

    with client.websocket_connect("/ws?matchId=demo&since=0") as ws:
        blocked = client.post(
            "/api/matches/demo/chat",
            json={"text": "I will kill you after this match"},
            headers=headers,
        )
        assert blocked.status_code == 422
        assert "moderation" in blocked.json()["detail"].lower()

        # Verify rejected message was NOT saved in DB
        with chat_env["Session"]() as db:
            rows = db.scalars(select(ChatMessage)).all()
            assert rows == []

        # Harmless cricket banter IS allowed and broadcast over WebSocket
        allowed = client.post(
            "/api/matches/demo/chat",
            json={"text": "What a classic cover drive!"},
            headers=headers,
        )
        assert allowed.status_code == 201

        ev = ws.receive_json()
        assert ev["type"] == "chat"
        assert ev["id"] == allowed.json()["id"]
        assert ev["sender_name"] == "Mod Fan"
        assert ev["text"] == "What a classic cover drive!"


def test_chat_rate_limit_five_per_ten_seconds_per_user(chat_env) -> None:
    client = chat_env["client"]
    t1, _ = _signup(client, "u1@krikbuzz.com", "User One")
    t2, _ = _signup(client, "u2@krikbuzz.com", "User Two")
    h1 = {"Authorization": f"Bearer {t1}"}
    h2 = {"Authorization": f"Bearer {t2}"}

    for i in range(5):
        r = client.post(
            "/api/matches/demo/chat",
            json={"text": f"Great ball #{i + 1}!"},
            headers=h1,
        )
        assert r.status_code == 201

    sixth = client.post(
        "/api/matches/demo/chat",
        json={"text": "One too many!"},
        headers=h1,
    )
    assert sixth.status_code == 429
    assert "Retry-After" in sixth.headers

    # A different user is unaffected by User One's limit
    other_user = client.post(
        "/api/matches/demo/chat",
        json={"text": "Nice boundary from another fan!"},
        headers=h2,
    )
    assert other_user.status_code == 201


def test_chat_history_pagination_and_match_isolation(chat_env) -> None:
    client = chat_env["client"]
    t1, _ = _signup(client, "hist@krikbuzz.com", "History Fan")
    headers = {"Authorization": f"Bearer {t1}"}

    # Initially empty
    empty = client.get("/api/matches/demo/chat")
    assert empty.status_code == 200
    assert empty.json()["messages"] == []
    assert empty.json()["has_more"] is False

    ids = []
    for i in range(4):
        r = client.post(
            "/api/matches/demo/chat",
            json={"text": f"Message {i + 1}"},
            headers=headers,
        )
        assert r.status_code == 201
        ids.append(r.json()["id"])

    # Separate match message must NOT appear in demo history
    r_other = client.post(
        "/api/matches/match-2/chat",
        json={"text": "Only in match 2"},
        headers=headers,
    )
    assert r_other.status_code == 201

    page1 = client.get("/api/matches/demo/chat?limit=2")
    assert page1.status_code == 200
    b1 = page1.json()
    assert [m["text"] for m in b1["messages"]] == ["Message 3", "Message 4"]
    assert b1["has_more"] is True
    assert b1["next_before"] == ids[2]

    page2 = client.get(f"/api/matches/demo/chat?limit=2&before={b1['next_before']}")
    assert page2.status_code == 200
    b2 = page2.json()
    assert [m["text"] for m in b2["messages"]] == ["Message 1", "Message 2"]
    assert b2["has_more"] is False


@pytest.mark.asyncio
async def test_moderation_fallback_on_provider_error(monkeypatch) -> None:
    from app import config

    settings = config.get_settings()
    monkeypatch.setattr(settings, "gemini_api_key", "fake-key-triggers-failure")

    # Even if provider fails, obvious abuse is blocked and harmless text passes
    bad = await moderate_chat_message("You are an idiot")
    assert bad.allowed is False

    good = await moderate_chat_message("Exciting final over coming up!")
    assert good.allowed is True

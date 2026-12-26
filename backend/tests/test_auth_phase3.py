"""Phase 3 tests: Argon2 hashing, JWT tokens, signup/login/me, and RBAC."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Annotated

import pytest
from alembic import command
from alembic.config import Config
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

import app.main as main_module
from app.database import build_engine, get_db
from app.db_init import initialize_database
from app.models import User
from app.security import (
    create_access_token,
    decode_access_token,
    require_admin,
    verify_password,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"


@pytest.fixture()
def auth_client(tmp_path: Path):
    """Provide a FastAPI TestClient wired to an isolated migrated SQLite DB."""
    db_file = tmp_path / "krikbuzz_phase3_auth.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")

    engine = build_engine(db_url)
    SessionFactory = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)

    def _override_get_db():
        db = SessionFactory()
        try:
            yield db
        finally:
            db.close()

    # Mount a temporary admin-only test route on a sub-app isn't needed — reuse main app
    main_module.app.dependency_overrides[get_db] = _override_get_db
    client = TestClient(main_module.app)

    yield {"client": client, "Session": SessionFactory, "override": _override_get_db}

    main_module.app.dependency_overrides.clear()
    engine.dispose()


def test_signup_creates_fan_with_argon2_hash_and_jwt(auth_client) -> None:
    client = auth_client["client"]
    resp = client.post(
        "/api/auth/signup",
        json={
            "email": "Fan@Example.COM",
            "password": "securepassword123",
            "name": "Cricket Fan",
        },
    )
    assert resp.status_code == 201
    body = resp.json()
    assert "token" in body
    assert body["user"]["email"] == "fan@example.com"
    assert body["user"]["name"] == "Cricket Fan"
    assert body["user"]["role"] == "fan"

    claims = decode_access_token(body["token"])
    assert claims["sub"] == str(body["user"]["id"])
    assert claims["role"] == "fan"

    with auth_client["Session"]() as db:
        stored = db.scalar(select(User).where(User.email == "fan@example.com"))
        assert stored is not None
        assert stored.hashed_password != "securepassword123"
        assert stored.hashed_password.startswith("$argon2")
        assert verify_password("securepassword123", stored.hashed_password)
        assert not verify_password("wrongpassword", stored.hashed_password)


def test_signup_ignores_client_supplied_admin_role(auth_client) -> None:
    client = auth_client["client"]
    resp = client.post(
        "/api/auth/signup",
        json={
            "email": "sneaky@example.com",
            "password": "securepassword123",
            "name": "Sneaky User",
            "role": "admin",
        },
    )
    assert resp.status_code == 201
    assert resp.json()["user"]["role"] == "fan"


def test_signup_rejects_duplicate_and_invalid_inputs(auth_client) -> None:
    client = auth_client["client"]
    payload = {
        "email": "dup@example.com",
        "password": "securepassword123",
        "name": "First User",
    }
    assert client.post("/api/auth/signup", json=payload).status_code == 201
    dup = client.post("/api/auth/signup", json=payload)
    assert dup.status_code == 409

    bad_email = client.post(
        "/api/auth/signup",
        json={"email": "not-an-email", "password": "securepassword123", "name": "Bad"},
    )
    assert bad_email.status_code == 422

    short_pw = client.post(
        "/api/auth/signup",
        json={"email": "short@example.com", "password": "123", "name": "Short"},
    )
    assert short_pw.status_code == 422


def test_login_success_and_failures(auth_client) -> None:
    client = auth_client["client"]
    client.post(
        "/api/auth/signup",
        json={
            "email": "player@example.com",
            "password": "strongpassword123",
            "name": "Virat Fan",
        },
    )

    ok = client.post(
        "/api/auth/login",
        json={"email": "player@example.com", "password": "strongpassword123"},
    )
    assert ok.status_code == 200
    assert ok.json()["user"]["email"] == "player@example.com"
    assert ok.json()["token"]

    bad_pw = client.post(
        "/api/auth/login",
        json={"email": "player@example.com", "password": "wrongpassword"},
    )
    assert bad_pw.status_code == 401

    unknown = client.post(
        "/api/auth/login",
        json={"email": "nobody@example.com", "password": "strongpassword123"},
    )
    assert unknown.status_code == 401


def test_me_endpoint_and_expired_token(auth_client) -> None:
    client = auth_client["client"]
    signup_resp = client.post(
        "/api/auth/signup",
        json={
            "email": "me@example.com",
            "password": "securepassword123",
            "name": "Me User",
        },
    )
    token = signup_resp.json()["token"]
    user_id = signup_resp.json()["user"]["id"]

    # Valid Bearer token
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["email"] == "me@example.com"

    # Missing token
    assert client.get("/api/auth/me").status_code == 401

    # Malformed token
    assert (
        client.get("/api/auth/me", headers={"Authorization": "Bearer not.a.jwt"}).status_code
        == 401
    )

    # Expired token
    expired = create_access_token(
        user_id=user_id,
        email="me@example.com",
        role="fan",
        expires_delta=timedelta(seconds=-10),
    )
    assert (
        client.get("/api/auth/me", headers={"Authorization": f"Bearer {expired}"}).status_code
        == 401
    )


def test_inactive_user_cannot_login_or_access_me(auth_client) -> None:
    client = auth_client["client"]
    signup = client.post(
        "/api/auth/signup",
        json={
            "email": "disabled@example.com",
            "password": "securepassword123",
            "name": "Disabled Fan",
        },
    )
    token = signup.json()["token"]

    with auth_client["Session"]() as db:
        user = db.scalar(select(User).where(User.email == "disabled@example.com"))
        assert user is not None
        user.is_active = False
        db.commit()

    assert (
        client.post(
            "/api/auth/login",
            json={"email": "disabled@example.com", "password": "securepassword123"},
        ).status_code
        == 403
    )
    assert (
        client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code
        == 403
    )


def test_admin_rbac_dependency_and_seeded_admin_login(auth_client) -> None:
    client = auth_client["client"]

    # Build a small probe app sharing the same DB override and require_admin dependency
    probe_app = FastAPI()
    probe_app.dependency_overrides[get_db] = auth_client["override"]

    @probe_app.get("/admin-only")
    def admin_only(_admin: Annotated[User, Depends(require_admin)]) -> dict[str, str]:
        return {"ok": "admin"}

    probe = TestClient(probe_app)

    # Regular fan gets 403
    fan_token = client.post(
        "/api/auth/signup",
        json={
            "email": "regular@example.com",
            "password": "securepassword123",
            "name": "Regular Fan",
        },
    ).json()["token"]
    assert (
        probe.get("/admin-only", headers={"Authorization": f"Bearer {fan_token}"}).status_code
        == 403
    )

    # Unauthenticated gets 401
    assert probe.get("/admin-only").status_code == 401

    # Seeded admin logs in and gets 200
    with auth_client["Session"]() as db:
        initialize_database(
            db,
            admin_email="admin@krikbuzz.com",
            admin_password="AdminStrongPassword!1",
            admin_name="Match Admin",
        )

    admin_login = client.post(
        "/api/auth/login",
        json={"email": "admin@krikbuzz.com", "password": "AdminStrongPassword!1"},
    )
    assert admin_login.status_code == 200
    assert admin_login.json()["user"]["role"] == "admin"
    admin_token = admin_login.json()["token"]

    ok = probe.get("/admin-only", headers={"Authorization": f"Bearer {admin_token}"})
    assert ok.status_code == 200
    assert ok.json() == {"ok": "admin"}

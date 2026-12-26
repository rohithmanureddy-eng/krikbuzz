"""Database and migration readiness checks for /api/ready."""

from __future__ import annotations

import logging
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from app.models import REQUIRED_TABLES
from app.schemas.health import ReadinessResponse

logger = logging.getLogger("krikbuzz.readiness")

_ALEMBIC_INI_PATH = Path(__file__).resolve().parents[2] / "alembic.ini"


def _get_head_revision() -> str | None:
    if not _ALEMBIC_INI_PATH.exists():
        return None
    alembic_cfg = Config(str(_ALEMBIC_INI_PATH))
    alembic_cfg.set_main_option(
        "script_location", str(_ALEMBIC_INI_PATH.parent / "alembic")
    )
    script = ScriptDirectory.from_config(alembic_cfg)
    heads = script.get_heads()
    return heads[0] if heads else None


def check_database_readiness(target_engine: Engine) -> tuple[bool, ReadinessResponse]:
    """Verify DB connectivity, query execution, required tables, and migration head."""
    checks: dict[str, bool] = {
        "connection": False,
        "query": False,
        "schema": False,
        "migrations": False,
    }
    missing_tables: list[str] = []
    current_revision: str | None = None
    head_revision: str | None = None

    try:
        head_revision = _get_head_revision()
    except Exception as exc:
        logger.warning("Failed to inspect Alembic head revision: %s", exc)

    try:
        with target_engine.connect() as conn:
            checks["connection"] = True
            conn.execute(text("SELECT 1"))
            checks["query"] = True

            inspector = inspect(conn)
            existing_tables = set(inspector.get_table_names())
            missing_tables = [t for t in REQUIRED_TABLES if t not in existing_tables]
            checks["schema"] = len(missing_tables) == 0

            if "alembic_version" in existing_tables:
                row = conn.execute(
                    text("SELECT version_num FROM alembic_version LIMIT 1")
                ).fetchone()
                current_revision = row[0] if row else None
                checks["migrations"] = (
                    head_revision is not None and current_revision == head_revision
                )
    except SQLAlchemyError as exc:
        logger.error("Database readiness check failed: %s", exc)
        return False, ReadinessResponse(
            status="not_ready",
            database="unavailable",
            schema_ready=False,
            migration_ready=False,
            current_revision=current_revision,
            head_revision=head_revision,
            missing_tables=list(REQUIRED_TABLES),
            checks=checks,
            detail="Database connection failed.",
        )

    is_ready = all(checks.values())
    detail = None
    if not is_ready:
        if missing_tables:
            detail = f"Missing required tables: {', '.join(missing_tables)}."
        elif not checks["migrations"]:
            detail = "Database migrations are not at head revision."

    return is_ready, ReadinessResponse(
        status="ready" if is_ready else "not_ready",
        database="connected",
        schema_ready=checks["schema"],
        migration_ready=checks["migrations"],
        current_revision=current_revision,
        head_revision=head_revision,
        missing_tables=missing_tables,
        checks=checks,
        detail=detail,
    )

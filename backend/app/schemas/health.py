"""Health and readiness response schemas."""

from typing import Dict, List

from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: str = "ok"


class ReadinessResponse(BaseModel):
    status: str
    database: str
    schema_ready: bool
    migration_ready: bool
    current_revision: str | None = None
    head_revision: str | None = None
    missing_tables: List[str] = []
    checks: Dict[str, bool] = {}
    detail: str | None = None

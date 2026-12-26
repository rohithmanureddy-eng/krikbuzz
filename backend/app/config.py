"""Application configuration loaded from environment variables."""

from functools import lru_cache
from typing import List

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Centralized settings with safe development defaults (no real secrets)."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application
    app_name: str = "Krikbuzz Live"
    app_env: str = "development"
    debug: bool = False
    log_level: str = "INFO"

    # Server & CORS
    backend_host: str = "0.0.0.0"
    backend_port: int = 8000
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000"

    # Security & JWT
    jwt_secret_key: str = Field(
        default="dev-only-insecure-secret-change-in-production",
        description="Signing key for JWT access tokens.",
    )
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 60

    # Initial Admin Bootstrap (no hardcoded real passwords)
    initial_admin_email: str = ""
    initial_admin_password: str = ""
    initial_admin_name: str = "Krikbuzz Admin"

    # Database
    database_url: str = "postgresql+psycopg://krikbuzz:krikbuzz_dev_password@localhost:5432/krikbuzz_live"

    # Redis
    redis_url: str = "redis://localhost:6379/0"
    redis_enabled: bool = True

    # Simulator
    simulator_enabled: bool = True
    simulator_match_id: str = "demo"
    simulator_interval_seconds: float = 3.0

    # AI Provider
    ai_provider: str = "gemini"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.0-flash"
    ai_timeout_seconds: float = 8.0

    # External Real Cricket Data Provider (Phase 13 — no fake data when unset)
    cricket_api_provider: str = "cricapi"
    cricket_api_key: str = ""
    cricket_api_base_url: str = "https://api.cricapi.com/v1"
    cricket_cache_ttl_seconds: int = 900           # 15 minutes default for currentMatches
    cricket_live_max_pages: int = 2                # max /currentMatches pages per refresh (quota-safe)

    # Background Fixture Synchronization & Quota Budgeting
    cricket_sync_enabled: bool = True
    cricket_sync_interval_seconds: int = 900       # 15-minute scheduler tick
    cricket_series_catalog_ttl_seconds: int = 21600  # 6 hours between catalog page sweeps
    cricket_series_info_ttl_seconds: int = 43200   # 12 hours per series fixture list
    cricket_sync_batch_size: int = 4               # max series_info calls per sync cycle
    cricket_daily_hit_reserve: int = 15            # hits reserved for user scorecards/profiles
    cricket_default_daily_limit: int = 100         # free-tier fallback limit
    cricket_sync_lock_ttl_seconds: int = 240       # distributed lock lease in Redis

    # Authorized Cricket News Provider (Phase 13)
    news_api_key: str = ""
    news_api_base_url: str = "https://newsapi.org/v2"
    news_cache_ttl_seconds: int = 300

    @property
    def cors_origin_list(self) -> List[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()

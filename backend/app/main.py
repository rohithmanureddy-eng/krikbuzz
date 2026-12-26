"""FastAPI application entrypoint for Krikbuzz Live."""

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse

from app.config import get_settings
from app.database import SessionLocal, engine
from app.db_init import initialize_database
from app.routes import admin, ask, auth, chat, external_cricket, matches, predictions, ws
from app.schemas.health import HealthResponse, ReadinessResponse
from app.services.fixture_sync import fixture_sync_manager
from app.services.readiness import check_database_readiness
from app.services.simulator import simulator_manager
from app.services.websocket_manager import ws_manager

settings = get_settings()

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
)
# Prevent third-party HTTP clients from logging full URLs containing query-param API keys.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
logger = logging.getLogger("krikbuzz.main")


@asynccontextmanager
async def lifespan(_: FastAPI):
    logger.info("Starting %s (env=%s)", settings.app_name, settings.app_env)
    await ws_manager.start_redis()
    simulator_manager.register_on_ball(ws_manager.broadcast_ball)
    simulator_manager.register_on_event(ws_manager.publish_event)
    is_ready, _ = check_database_readiness(engine)
    if is_ready:
        with SessionLocal() as db:
            initialize_database(
                db,
                admin_email=settings.initial_admin_email,
                admin_password=settings.initial_admin_password,
                admin_name=settings.initial_admin_name,
            )
        if settings.simulator_enabled:
            await simulator_manager.start(
                settings.simulator_match_id,
                SessionLocal,
                interval_seconds=settings.simulator_interval_seconds,
            )
    else:
        logger.warning(
            "Database not ready on startup; skipping auto-seed and demo simulator."
        )
    await fixture_sync_manager.start()
    yield
    await fixture_sync_manager.stop()
    await simulator_manager.stop_all()
    await ws_manager.stop_redis()
    logger.info("Shutting down %s", settings.app_name)


app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    description="Real-time full-stack cricket match centre API.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return response


@app.exception_handler(Exception)
async def unhandled_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled server exception: %s", type(exc).__name__)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": "An internal server error occurred."},
    )


app.include_router(auth.router)
app.include_router(matches.router)
app.include_router(predictions.router)
app.include_router(chat.router)
app.include_router(ask.router)
app.include_router(admin.router)
app.include_router(external_cricket.router)
app.include_router(ws.router)


@app.get("/api/health", response_model=HealthResponse, tags=["Health"])
async def health_check() -> HealthResponse:
    """Liveness endpoint required by the Krikbuzz Live API contract."""
    return HealthResponse(status="ok")


@app.get(
    "/api/ready",
    response_model=ReadinessResponse,
    responses={503: {"model": ReadinessResponse}},
    tags=["Health"],
)
def readiness_check() -> JSONResponse:
    """Readiness endpoint verifying DB connection, schema, and migration head."""
    is_ready, payload = check_database_readiness(engine)
    return JSONResponse(
        status_code=status.HTTP_200_OK if is_ready else status.HTTP_503_SERVICE_UNAVAILABLE,
        content=payload.model_dump(),
    )


# Serve the built React app when present (production image). API and WebSocket
# routes match first; this only handles requests no route claimed.
STATIC_DIR = Path(__file__).resolve().parents[1] / "static"

if STATIC_DIR.is_dir():
    api_not_found = app.router.default

    async def serve_frontend(scope, receive, send) -> None:
        path = scope["path"]
        if (
            scope["type"] != "http"
            or scope["method"] not in ("GET", "HEAD")
            or path == "/api"
            or path.startswith("/api/")
        ):
            await api_not_found(scope, receive, send)
            return
        file = (STATIC_DIR / path.lstrip("/")).resolve()
        if not (file.is_relative_to(STATIC_DIR) and file.is_file()):
            file = STATIC_DIR / "index.html"
        await FileResponse(file)(scope, receive, send)

    app.router.default = serve_frontend

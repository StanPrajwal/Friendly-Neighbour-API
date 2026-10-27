import time
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1.router import api_router
from app.core.config import settings
from app.core.database import Base, engine, AsyncSessionLocal
from app.core.exceptions import AppException
from app.core.monitoring import monitoring
from app.modules.users.repository import SportRepository
from app.modules.venues.repository import VenueRepository
import app.modules.users.models  # noqa
import app.modules.teams.models  # noqa
import app.modules.matches.models  # noqa
import app.modules.venues.models  # noqa
import app.modules.cricket.models  # noqa
import app.modules.football.models  # noqa
import app.modules.notifications.models  # noqa
import app.modules.feedback.models  # noqa
import app.modules.stats.models  # noqa
import app.modules.match_requests.models  # noqa
import app.modules.tournaments.models  # noqa
from app.core.logging import setup_logging, logger

# Initialize structured logging
setup_logging()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: ensure tables are created (useful for dev/test) and seed sports and venues
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSessionLocal() as session:
        sport_repo = SportRepository(session)
        await sport_repo.seed_default_sports()

        venue_repo = VenueRepository(session)
        await venue_repo.seed_default_venues()

        await session.commit()

    logger.info("Friendly Neighbour backend initialized and ready for beta traffic.")
    yield

    # Shutdown: dispose DB connection pool
    await engine.dispose()
    logger.info("Friendly Neighbour backend connection pool disposed gracefully.")


app = FastAPI(
    title="Friendly Neighbour API",
    description="Community Sports Platform API for Cricket & Football Match Organization, Player Profiles, and Live Scoring",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url=f"{settings.API_V1_STR}/openapi.json",
    lifespan=lifespan,
)

# CORS Middleware
if settings.BACKEND_CORS_ORIGINS:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.BACKEND_CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )


# Request metrics for the admin monitoring page
@app.middleware("http")
async def record_request_metrics(request: Request, call_next):
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        # Details are captured by unhandled_exception_handler
        monitoring.record_request(request.url.path, 500, (time.perf_counter() - started) * 1000)
        raise
    monitoring.record_request(request.url.path, response.status_code, (time.perf_counter() - started) * 1000)
    if response.status_code >= 500:
        monitoring.record_error(request.method, request.url.path, response.status_code, f"HTTP {response.status_code}")
    return response


# Exception handler for custom application exceptions
@app.exception_handler(AppException)
async def app_exception_handler(request: Request, exc: AppException):
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": exc.detail},
    )


# Exception handler for unhandled exceptions
@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    logger.error("Unhandled server exception on %s %s: %s", request.method, request.url.path, str(exc), exc_info=True)
    monitoring.record_error(request.method, request.url.path, 500, type(exc).__name__, str(exc))
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "error": {
                "code": "INTERNAL_SERVER_ERROR",
                "message": "An unexpected server error occurred.",
                "details": str(exc) if settings.ENVIRONMENT == "development" else None,
            }
        },
    )


# Mount API V1 routes
app.include_router(api_router, prefix=settings.API_V1_STR)


@app.get("/health", tags=["Health"], summary="Top-level health check")
async def health_check():
    """Simple, lightweight health check endpoint returning {'status': 'ok'} for beta hosting (Render/Railway)."""
    return {"status": "ok"}


@app.get("/", include_in_schema=False)
async def root():
    return {
        "name": settings.PROJECT_NAME,
        "version": "1.0.0",
        "docs": "/docs",
        "health": "/health",
    }

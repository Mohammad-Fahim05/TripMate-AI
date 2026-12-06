"""FastAPI application factory and ASGI entrypoint for TripMate AI."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import inspect

from app.agents.llm_provider import DailyTokenTracker
from app.agents.place_provider import PlaceProvider
from app.api.destinations import router as destinations_router
from app.api.health import router as health_router
from app.api.jobs import router as jobs_router
from app.api.plans import router as plans_router
from app.api.sessions import router as sessions_router
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import (
    REQUEST_ID_HEADER,
    CSRFMiddleware,
    MaxRequestSizeMiddleware,
    RateLimitMiddleware,
    RequestIDMiddleware,
)
from app.core.security import SlidingWindowRateLimiter
from app.db.checkpointer import CheckpointerManager
from app.db.session import create_session_factory, create_sqlite_engine
from app.services.catalog_service import load_and_validate_catalog
from app.services.context_providers import TripContextProvider
from app.services.session_service import recover_stale_jobs
from app.services.transport_provider import build_transport_provider


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the TripMate AI FastAPI application."""
    resolved_settings = settings or get_settings()
    configure_logging(resolved_settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = create_sqlite_engine(resolved_settings.db_path)
        session_factory = create_session_factory(engine)
        checkpointer_manager = CheckpointerManager(resolved_settings.db_path)
        data_path = Path(resolved_settings.data_dir) if resolved_settings.data_dir else None
        catalog = load_and_validate_catalog(data_path)
        transport_provider = build_transport_provider(
            resolved_settings,
            session_factory=session_factory,
        )

        live_data = resolved_settings.data_mode == "live"
        app.state.db_engine = engine
        app.state.session_factory = session_factory
        app.state.checkpointer_manager = checkpointer_manager
        app.state.checkpointer = checkpointer_manager.saver
        app.state.catalog = catalog
        app.state.place_provider = PlaceProvider(
            catalog=catalog,
            session_factory=session_factory,
            allow_live_network=live_data,
            strict_catalog_only=not live_data,
        )
        app.state.transport_provider = transport_provider
        app.state.context_provider = TripContextProvider(offline_mode=not live_data)
        app.state.daily_token_tracker = DailyTokenTracker(
            max_daily_tokens=resolved_settings.max_daily_tokens,
            session_factory=session_factory,
        )

        if inspect(engine).has_table("planning_jobs"):
            recover_stale_jobs(session_factory)

        try:
            yield
        finally:
            checkpointer_manager.close()
            engine.dispose()

    application = FastAPI(
        title=resolved_settings.app_name,
        version=resolved_settings.app_version,
        docs_url="/docs",
        redoc_url="/redoc",
        lifespan=lifespan,
    )
    application.state.settings = resolved_settings
    application.state.rate_limiter = SlidingWindowRateLimiter(
        max_requests=resolved_settings.rate_limit_requests,
        window_seconds=resolved_settings.rate_limit_window_seconds,
    )
    application.state.ip_rate_limiter = SlidingWindowRateLimiter(
        max_requests=resolved_settings.effective_ip_rate_limit,
        window_seconds=resolved_settings.rate_limit_window_seconds,
    )
    application.dependency_overrides[get_settings] = lambda: resolved_settings

    register_exception_handlers(application)

    # Added inner-to-outer (LIFO): CORSMiddleware -> RequestID -> MaxSize -> CSRF -> RateLimit
    application.add_middleware(RateLimitMiddleware, settings=resolved_settings)
    application.add_middleware(CSRFMiddleware, settings=resolved_settings)
    application.add_middleware(
        MaxRequestSizeMiddleware, max_bytes=resolved_settings.max_request_size_bytes
    )
    application.add_middleware(RequestIDMiddleware)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["*"],
        expose_headers=[REQUEST_ID_HEADER],
    )

    application.include_router(health_router)
    application.include_router(sessions_router)
    application.include_router(jobs_router)
    application.include_router(destinations_router)
    application.include_router(plans_router)
    return application


app = create_app()

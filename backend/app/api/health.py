"""Health check API router."""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request

from app.core.config import Settings, get_settings
from app.schemas.health import HealthResponse

router = APIRouter(prefix="/api/v1", tags=["health"])


@router.get("/health", response_model=HealthResponse, summary="Service health check")
def health_check(
    request: Request,
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> HealthResponse:
    """Return service status and runtime configuration summary."""
    request_id = getattr(request.state, "request_id", None)
    return HealthResponse(
        status="ok",
        app_name=settings.app_name,
        version=settings.app_version,
        environment=settings.environment,
        data_mode=settings.data_mode,
        default_currency=settings.default_currency,
        llm_provider=settings.llm_provider,
        request_id=request_id if isinstance(request_id, str) else None,
        timestamp_utc=datetime.now(UTC),
    )

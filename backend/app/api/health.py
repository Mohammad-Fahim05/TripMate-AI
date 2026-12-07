"""Health check API router."""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request

from app.core.config import Settings, get_settings
from app.core.provider_health import get_provider_health_registry
from app.providers._cache import get_monthly_quota_count
from app.providers.serpapi import SERPAPI_MONTHLY_HARD_LIMIT
from app.schemas.health import HealthResponse, ProviderHealthStatus

router = APIRouter(prefix="/api/v1", tags=["health"])


@router.get("/health", response_model=HealthResponse, summary="Service health check")
def health_check(
    request: Request,
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> HealthResponse:
    """Return service status, runtime modes, provider statuses, and SerpApi monthly quota."""
    request_id = getattr(request.state, "request_id", None)
    raw_providers = get_provider_health_registry().snapshot()
    providers = {
        key: ProviderHealthStatus.model_validate(payload)
        for key, payload in raw_providers.items()
    }
    session_factory = getattr(request.app.state, "session_factory", None)
    used_quota = 0
    try:
        used_quota = get_monthly_quota_count(session_factory, provider="serpapi")
    except Exception:
        used_quota = 0
    remaining_quota = max(0, SERPAPI_MONTHLY_HARD_LIMIT - used_quota)

    return HealthResponse(
        status="ok",
        app_name=settings.app_name,
        version=settings.app_version,
        environment=settings.environment,
        data_mode=settings.data_mode,
        default_currency=settings.default_currency,
        llm_provider=settings.llm_provider,
        providers=providers,
        remaining_serpapi_quota=remaining_quota,
        serpapi_monthly_used=used_quota,
        serpapi_monthly_limit=SERPAPI_MONTHLY_HARD_LIMIT,
        request_id=request_id if isinstance(request_id, str) else None,
        timestamp_utc=datetime.now(UTC),
    )

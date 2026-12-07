"""Health endpoint response schema."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class ProviderHealthStatus(BaseModel):
    """Runtime availability and last successful response timestamp for a provider."""

    status: Literal["ok", "degraded", "idle"] = "idle"
    last_success_at: str = "not_called_yet"
    last_error: str | None = None


class HealthResponse(BaseModel):
    """Structured health check response returned by GET /api/v1/health."""

    status: Literal["ok"] = "ok"
    app_name: str
    version: str
    environment: Literal["development", "staging", "production"]
    data_mode: Literal["live", "fixture"]
    default_currency: Literal["INR"]
    llm_provider: Literal["fake", "gemini"]
    providers: dict[str, ProviderHealthStatus] = Field(default_factory=dict)
    remaining_serpapi_quota: int = 240
    serpapi_monthly_used: int = 0
    serpapi_monthly_limit: int = 240
    request_id: str | None = Field(default=None)
    timestamp_utc: datetime

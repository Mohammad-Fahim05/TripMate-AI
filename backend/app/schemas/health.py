"""Health endpoint response schema."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    """Structured health check response returned by GET /api/v1/health."""

    status: Literal["ok"] = "ok"
    app_name: str
    version: str
    environment: Literal["development", "staging", "production"]
    data_mode: Literal["offline_json"]
    default_currency: Literal["INR"]
    llm_provider: Literal["fake", "gemini", "groq", "ollama"]
    request_id: str | None = Field(default=None)
    timestamp_utc: datetime

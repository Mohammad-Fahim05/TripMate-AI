"""Pydantic v2 schemas for anonymous sessions, CSRF bootstrap, and planning jobs."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.plans import AgentEventItem


class CsrfTokenResponse(BaseModel):
    """CSRF token returned by GET /api/v1/csrf."""

    csrf_token: str


class SessionInfoResponse(BaseModel):
    """Anonymous session metadata (session_id == LangGraph thread_id)."""

    session_id: str
    thread_id: str
    csrf_token: str
    expires_at: datetime
    created_at: datetime


class SessionSummaryItem(BaseModel):
    """Accessible session summary item returned by GET /api/v1/sessions."""

    session_id: str
    user_id: str | None = None
    is_current: bool = False
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime


class PlanningJobCreateRequest(BaseModel):
    """Payload to register a planning job under the current session."""

    model_config = ConfigDict(extra="forbid")

    request_payload: dict[str, Any] = Field(default_factory=dict)


class PlanningJobUpdateRequest(BaseModel):
    """Payload to update a planning job owned by the current session."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["pending", "running", "completed", "failed"] | None = None
    progress_percent: int | None = Field(default=None, ge=0, le=100)
    current_step: str | None = None
    error_message: str | None = None


class GuardrailAuditEntry(BaseModel):
    """Aggregated guardrail audit entry extracted from agent_events."""

    agent_name: str
    step_status: str
    attempt: int
    violations: list[str]
    created_at: datetime


class PlanningJobResponse(BaseModel):
    """Serialized planning job record with progress metadata, timings, and audit logs."""

    id: str
    session_id: str
    status: str
    progress_percent: int
    current_step: str | None
    plan_id: str | None = None
    progress_metadata: dict[str, Any] = Field(default_factory=dict)
    revision_count: int = 0
    total_duration_ms: int = 0
    guardrail_audit: list[GuardrailAuditEntry] = Field(default_factory=list)
    error_message: str | None
    events: list[AgentEventItem] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None
    completed_at: datetime | None

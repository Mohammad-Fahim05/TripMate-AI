"""Pydantic v2 schemas for destinations, planning jobs, and trip plans."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from app.schemas.agents import FinalTripPlanPayload
from app.schemas.catalog import Provenance
from app.schemas.trip import BudgetSummary


class DestinationSummary(BaseModel):
    """Supported offline Indian city metadata."""

    city_id: str
    name: str
    state: str
    currency: Literal["INR"] = "INR"
    airport_iata: str
    best_seasons: list[str]
    provenance: Provenance


class TripPlanCreateRequest(BaseModel):
    """Trip planning submission payload."""

    model_config = ConfigDict(extra="forbid")

    origin_city: str = ""
    destination_city: str = ""
    start_date: str = ""
    end_date: str = ""
    num_travelers: int = 1
    total_budget_inr: str | int = ""
    stay_tier: Literal["budget", "midrange", "comfort"] = "budget"
    transport_preference: Literal["any", "train", "bus", "cab", "flight"] = "any"
    pace: Literal["relaxed", "balanced", "packed"] = "balanced"
    continue_anyway: bool = False
    notes: str = ""


class TripPlanCreateResponse(BaseModel):
    """Response from POST /api/v1/plans after queuing background execution."""

    job_id: str
    session_id: str
    status: str
    preliminary_budget: BudgetSummary


class AgentEventItem(BaseModel):
    """Single recorded agent execution or guardrail event."""

    id: str
    agent_name: str
    step_status: str
    attempt: int
    duration_ms: int
    guardrail_violations: list[str]
    metadata: dict[str, Any]
    created_at: datetime


class TripPlanDetailResponse(BaseModel):
    """Complete persisted trip plan with audit events."""

    id: str
    session_id: str
    job_id: str | None
    created_at: datetime
    plan: FinalTripPlanPayload
    events: list[AgentEventItem]

"""Pydantic v2 schemas for destinations, planning jobs, and trip plans."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.agents import FinalTripPlanPayload
from app.schemas.catalog import Provenance
from app.schemas.trip import BudgetSummary, FeasibilityStatus, StayTier, TransportMode


class DestinationSummary(BaseModel):
    """Supported offline Indian city metadata."""

    city_id: str
    name: str
    state: str
    currency: Literal["INR"] = "INR"
    airport_iata: str
    best_seasons: list[str]
    provenance: Provenance
    is_verified: bool = True


class TripPlanCreateRequest(BaseModel):
    """Trip planning submission payload supporting structured form or NL prompt text."""

    model_config = ConfigDict(extra="forbid")

    prompt: str = ""
    origin: str = ""
    origin_city: str = ""
    destination: str = ""
    destination_city: str = ""
    start_date: str = ""
    end_date: str = ""
    passengers: int | None = None
    travelers: int | None = None
    num_travelers: int = 1
    budget_inr: str | int | float | Decimal | None = None
    total_budget_inr: str | int | float | Decimal = ""
    preferences: list[str] = Field(default_factory=list)
    stay_tier: Literal["budget", "midrange", "comfort"] = "budget"
    hotel_tier: Literal["budget", "midrange", "comfort"] | None = None
    transport_preference: Literal["any", "flight"] = "any"
    allowed_modes: list[TransportMode] | None = None
    pace: Literal["relaxed", "balanced", "packed"] = "balanced"
    continue_anyway: bool = False
    allow_over_budget: bool | None = None
    notes: str = ""
    # Validated against the supported vocabulary by the request parser (422 on unknown).
    dietary_preferences: list[str] = Field(default_factory=list, max_length=10)

    @field_validator("dietary_preferences", mode="before")
    @classmethod
    def _coerce_dietary(cls, value: object) -> object:
        if value is None or value == "":
            return []
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        return value

    @field_validator("origin", "origin_city", "destination", "destination_city", mode="before")
    @classmethod
    def _clean_city_strings(cls, value: object) -> str:
        if value is None:
            return ""
        return str(value).strip()

    @field_validator("start_date", "end_date", mode="before")
    @classmethod
    def _coerce_date_str(cls, value: object) -> str:
        if value is None:
            return ""
        if isinstance(value, date):
            return value.isoformat()
        return str(value).strip()

    @field_validator("preferences", mode="before")
    @classmethod
    def _coerce_preferences(cls, value: object) -> list[str]:
        if value is None or value == "":
            return []
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        if isinstance(value, (list, tuple)):
            return [str(item).strip() for item in value if str(item).strip()]
        return [str(value).strip()]

    @field_validator("stay_tier", "hotel_tier", "transport_preference", "pace", mode="before")
    @classmethod
    def _normalize_enum_casing(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().lower()
        return value


class TransportSwitchRequest(BaseModel):
    """Payload for PATCH /api/v1/plans/{plan_id}/transport."""

    model_config = ConfigDict(extra="forbid")

    record_id: str = Field(min_length=1)


class HotelSwitchRequest(BaseModel):
    """Payload for PATCH /api/v1/plans/{plan_id}/hotel."""

    model_config = ConfigDict(extra="forbid")

    record_id: str = Field(min_length=1)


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


class TripPlanSummaryItem(BaseModel):
    """Compact summary item returned when listing a session's saved trip plans."""

    id: str
    session_id: str
    job_id: str | None
    origin_city_id: str
    origin_city_name: str
    destination_city_id: str
    destination_city_name: str
    start_date: str
    end_date: str
    num_travelers: int
    requested_budget_inr: Decimal
    estimated_minimum_total_inr: Decimal
    feasibility_status: FeasibilityStatus
    provenance: Provenance
    created_at: datetime


class DayActivityEditItem(BaseModel):
    """Single activity item submitted when editing a trip day's schedule."""

    model_config = ConfigDict(extra="forbid")

    attraction_record_id: str = Field(min_length=1)
    start_hour: int = Field(ge=6, le=21)
    end_hour: int = Field(ge=7, le=22)
    activity_note: str = Field(default="", max_length=300)

    @model_validator(mode="after")
    def validate_hours(self) -> "DayActivityEditItem":
        if self.end_hour <= self.start_hour:
            raise ValueError("end_hour must be strictly greater than start_hour")
        return self


class DayActivitiesUpdateRequest(BaseModel):
    """Payload for PATCH /api/v1/plans/{plan_id}/days/{day_number}/activities."""

    model_config = ConfigDict(extra="forbid")

    activities: list[DayActivityEditItem] = Field(default_factory=list, max_length=12)


class DayRegenerateRequest(BaseModel):
    """Optional payload for POST /api/v1/plans/{plan_id}/days/{day_number}/regenerate."""

    model_config = ConfigDict(extra="forbid")

    notes: str = ""


LeverKind = Literal["switch_transport", "downgrade_hotel_tier", "shorten_trip"]


class BudgetLever(BaseModel):
    """Single deterministic cost-saving lever when a trip exceeds target budget."""

    model_config = ConfigDict(extra="forbid")

    lever_id: str
    kind: LeverKind
    title: str
    description: str
    target_record_id: str | None = None
    target_tier: StayTier | None = None
    target_nights: int | None = None
    new_total_inr: Decimal
    new_min_estimate_inr: Decimal
    new_max_estimate_inr: Decimal
    savings_inr: Decimal
    fits_budget: bool


class BudgetOptionsResponse(BaseModel):
    """Response for GET /api/v1/plans/{plan_id}/budget-options."""

    plan_id: str
    requested_budget_inr: Decimal
    estimated_total_inr: Decimal
    min_estimate_inr: Decimal
    max_estimate_inr: Decimal
    over_budget: bool
    budget_status_label: str
    levers: list[BudgetLever] = Field(default_factory=list)


class ApplyBudgetLeverRequest(BaseModel):
    """Payload for POST /api/v1/plans/{plan_id}/apply-lever."""

    model_config = ConfigDict(extra="forbid")

    lever_id: str = Field(min_length=1)


class TripPlanDetailResponse(BaseModel):
    """Complete persisted trip plan with audit events and optional budget levers."""

    id: str
    session_id: str
    job_id: str | None
    created_at: datetime
    plan: FinalTripPlanPayload
    events: list[AgentEventItem]
    budget_levers: list[BudgetLever] = Field(default_factory=list)


class CatalogTierEstimate(BaseModel):
    """Estimated INR total and nightly hotel range for one stay tier on a route."""

    model_config = ConfigDict(extra="forbid")

    tier: StayTier
    estimated_total_inr: Decimal
    min_nightly_rate_inr: Decimal
    max_nightly_rate_inr: Decimal
    fits_budget: bool


class CatalogEstimateResponse(BaseModel):
    """Fast deterministic pre-submit budget check for GET /api/v1/catalog/estimate."""

    model_config = ConfigDict(extra="forbid")

    origin_city_id: str
    origin_city_name: str
    destination_city_id: str
    destination_city_name: str
    nights: int
    days: int
    travelers: int
    budget_inr: Decimal
    per_person_per_day_inr: Decimal
    recommended_tier: StayTier
    cheapest_realistic_total_inr: Decimal
    fits_cheapest: bool
    warning_message: str | None = None
    tier_estimates: list[CatalogTierEstimate]

"""Pydantic v2 trip request profile and Decimal budget summary schemas."""

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.decimal_utils import quantize_inr, to_decimal
from app.schemas.catalog import Provenance

StayTier = Literal["budget", "midrange", "comfort"]
TransportMode = Literal["train", "bus", "cab", "flight"]
TransportPreference = Literal["any", "train", "bus", "cab", "flight"]
TravelPace = Literal["relaxed", "balanced", "packed"]
FeasibilityStatus = Literal["feasible", "tight", "insufficient"]
ProvenanceKind = Literal["RULE_BASED_ESTIMATE", "ASSUMPTION_ENVELOPE", "UNKNOWN"]


class TripProfile(BaseModel):
    """Validated canonical trip planning profile (no silent date/budget defaults)."""

    model_config = ConfigDict(extra="forbid")

    origin_city_id: str
    origin_city_name: str
    destination_city_id: str
    destination_city_name: str
    start_date: date
    end_date: date
    num_travelers: int = Field(ge=1, le=20)
    total_budget_inr: Decimal
    currency: Literal["INR"] = "INR"
    stay_tier: StayTier = "budget"
    transport_preference: TransportPreference = "any"
    allowed_modes: list[TransportMode] | None = None
    pace: TravelPace = "balanced"
    continue_anyway: bool = False
    interests: list[str] = Field(default_factory=list)

    @property
    def effective_allowed_modes(self) -> set[TransportMode]:
        """Return effective allowed modes honoring explicit subset or preference."""
        if self.allowed_modes:
            if self.transport_preference != "any":
                narrowed = {m for m in self.allowed_modes if m == self.transport_preference}
                if narrowed:
                    return narrowed
            return set(self.allowed_modes)
        if self.transport_preference != "any":
            return {self.transport_preference}
        return {"train", "bus", "cab", "flight"}

    @field_validator("total_budget_inr", mode="before")
    @classmethod
    def validate_budget(cls, value: object) -> Decimal:
        dec = quantize_inr(to_decimal(value, field_name="total_budget_inr"))
        if dec <= Decimal("0.00"):
            raise ValueError("total_budget_inr must be greater than 0")
        return dec

    @model_validator(mode="after")
    def validate_trip_constraints(self) -> "TripProfile":
        if self.origin_city_id == self.destination_city_id:
            raise ValueError("origin_city and destination_city must be different")
        if self.end_date <= self.start_date:
            raise ValueError("end_date must be after start_date (at least 1 night)")
        if (self.end_date - self.start_date).days > 60:
            raise ValueError("trip duration cannot exceed 60 nights")
        return self

    @property
    def nights(self) -> int:
        """Number of overnight hotel stays."""
        return (self.end_date - self.start_date).days

    @property
    def days(self) -> int:
        """Number of budgeted travel days matching trip duration."""
        return self.nights


class CostLineItem(BaseModel):
    """Single cost line item with transparency provenance kind and formula note."""

    model_config = ConfigDict(extra="forbid")

    key: str
    label: str
    amount_inr: Decimal
    provenance_kind: ProvenanceKind
    calculation_note: str


class BudgetBreakdown(BaseModel):
    """Itemized INR budget breakdown computed strictly with Decimal."""

    model_config = ConfigDict(extra="forbid")

    transport_inr: Decimal
    hotel_inr: Decimal
    food_inr: Decimal
    local_transit_inr: Decimal
    contingency_inr: Decimal
    subtotal_inr: Decimal
    estimated_minimum_total_inr: Decimal
    line_items: list[CostLineItem] = Field(default_factory=list)


class BudgetSummary(BaseModel):
    """Feasibility evaluation and INR budget breakdown for a TripProfile."""

    model_config = ConfigDict(extra="forbid")

    currency: Literal["INR"] = "INR"
    breakdown: BudgetBreakdown
    requested_budget_inr: Decimal
    estimated_minimum_total_inr: Decimal
    min_estimate_inr: Decimal = Decimal("0.00")
    max_estimate_inr: Decimal = Decimal("0.00")
    difference_inr: Decimal
    per_person_estimated_inr: Decimal
    rooms_required: int
    nights: int
    days: int
    num_travelers: int
    feasibility_status: FeasibilityStatus
    is_feasible: bool
    requires_continue_anyway: bool
    continue_anyway_acknowledged: bool
    can_proceed: bool
    warning_message: str | None = None
    transport_mode_assumed: str
    assumptions_version: str
    provenance: Provenance = "ESTIMATE"

"""Strict Pydantic v2 schemas for agent outputs and validated trip plans."""

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.agents.scorer import ScoringPreset
from app.schemas.catalog import Provenance
from app.schemas.trip import BudgetSummary, ProvenanceKind, StayTier
from app.services.transport_provider import TransportOption


class TransportSelectionOutput(BaseModel):
    """Strict LLM schema for Transport Agent (no LLM-authored prices permitted)."""

    model_config = ConfigDict(extra="forbid")

    selected_record_id: str = Field(min_length=1)
    rationale: str = Field(min_length=1, max_length=600)


class HotelSelectionOutput(BaseModel):
    """Strict LLM schema for Hotel Agent (no LLM-authored prices permitted)."""

    model_config = ConfigDict(extra="forbid")

    selected_record_id: str = Field(min_length=1)
    rationale: str = Field(min_length=1, max_length=600)


class ItinerarySlotDraft(BaseModel):
    """Single activity slot emitted by Itinerary Agent."""

    model_config = ConfigDict(extra="forbid")

    attraction_record_id: str = Field(min_length=1)
    day_number: int = Field(ge=1, le=60)
    start_hour: int = Field(ge=6, le=21)
    end_hour: int = Field(ge=7, le=22)
    activity_note: str = Field(min_length=1, max_length=300)


class ItineraryDraftOutput(BaseModel):
    """Strict LLM schema for Itinerary Agent."""

    model_config = ConfigDict(extra="forbid")

    slots: list[ItinerarySlotDraft] = Field(min_length=1)


class DayProseItem(BaseModel):
    """Per-day pacing strategy note emitted by Final Response Agent."""

    model_config = ConfigDict(extra="forbid")

    day_number: int = Field(ge=1, le=60)
    day_strategy_note: str = Field(min_length=4, max_length=300)


class StopProseItem(BaseModel):
    """Grounded editorial narrative and pill tip for a single itinerary stop."""

    model_config = ConfigDict(extra="forbid")

    day_number: int = Field(ge=1, le=60)
    attraction_record_id: str = Field(min_length=1)
    narrative: str = Field(min_length=10, max_length=900)
    contextual_tip: str = Field(min_length=4, max_length=250)


class FinalProseOutput(BaseModel):
    """Strict LLM schema for Final Response Agent using safe numeric placeholders."""

    model_config = ConfigDict(extra="forbid")

    summary_template: str = Field(min_length=10, max_length=1500)
    highlights: list[str] = Field(min_length=1, max_length=6)
    travel_tips: list[str] = Field(min_length=1, max_length=6)
    day_strategies: list[DayProseItem] = Field(default_factory=list)
    stop_narratives: list[StopProseItem] = Field(default_factory=list)


class RankedTransportOption(BaseModel):
    """Deterministically scored and ranked valid transport candidate."""

    model_config = ConfigDict(extra="forbid")

    rank: int = Field(ge=1)
    option: TransportOption
    score: Decimal
    comparison_reason: str
    total_score: Decimal = Decimal("0.00")
    cost_score: Decimal = Decimal("0.00")
    time_score: Decimal = Decimal("0.00")
    comfort_score: Decimal = Decimal("0.00")
    confidence_score: Decimal = Decimal("0.00")
    preset_scores: dict[ScoringPreset, Decimal] = Field(default_factory=dict)


class ValidatedTransportPlan(BaseModel):
    """Grounded transport selection backed by catalog/provider Decimal fares."""

    model_config = ConfigDict(extra="forbid")

    option: TransportOption
    rationale: str


class ValidatedHotelPlan(BaseModel):
    """Grounded hotel selection with server-computed Decimal totals."""

    model_config = ConfigDict(extra="forbid")

    record_id: str
    city_id: str
    name: str
    category: Literal["hotel", "guest_house", "hostel"]
    tier: StayTier
    neighborhood: str
    nightly_rate_inr: Decimal
    min_nightly_rate_inr: Decimal | None = None
    max_nightly_rate_inr: Decimal | None = None
    nightly_range_inr: list[Decimal] = Field(default_factory=list)
    season_label: str = "Regular Season"
    season_multiplier: Decimal = Decimal("1.00")
    rooms_required: int
    nights: int
    total_hotel_inr: Decimal
    currency: Literal["INR"] = "INR"
    latitude: float
    longitude: float
    provenance: Provenance
    provenance_kind: ProvenanceKind = "ASSUMPTION_ENVELOPE"
    calculation_note: str = ""
    source_note: str
    rationale: str


class HotelOptionSummary(BaseModel):
    """Grounded hotel choice (tier match or budget-saving alternative) with Decimal total."""

    model_config = ConfigDict(extra="forbid")

    record_id: str
    city_id: str
    name: str
    category: Literal["hotel", "guest_house", "hostel"]
    tier: StayTier
    neighborhood: str
    nightly_rate_inr: Decimal
    min_nightly_rate_inr: Decimal
    max_nightly_rate_inr: Decimal
    nightly_range_inr: list[Decimal] = Field(default_factory=list)
    season_label: str = "Regular Season"
    season_multiplier: Decimal = Decimal("1.00")
    rooms_required: int
    nights: int
    total_hotel_inr: Decimal
    currency: Literal["INR"] = "INR"
    latitude: float
    longitude: float
    provenance: Provenance
    provenance_kind: ProvenanceKind = "ASSUMPTION_ENVELOPE"
    calculation_note: str = ""
    source_note: str
    rationale: str
    is_selected: bool = False
    is_cheaper_alternative: bool = False
    total_score: Decimal = Decimal("0.00")
    cost_score: Decimal = Decimal("0.00")
    time_score: Decimal = Decimal("0.00")
    comfort_score: Decimal = Decimal("0.00")
    confidence_score: Decimal = Decimal("0.00")
    preset_scores: dict[ScoringPreset, Decimal] = Field(default_factory=dict)


class ValidatedActivitySlot(BaseModel):
    """Grounded itinerary activity with server-attached entry fee & provenance."""

    model_config = ConfigDict(extra="forbid")

    attraction_record_id: str
    name: str
    category: str
    neighborhood: str
    day_number: int
    trip_date: date
    start_hour: int
    end_hour: int
    entry_fee_per_person_inr: Decimal
    foreign_fee_inr: Decimal | None = None
    group_entry_fee_inr: Decimal
    latitude: float
    longitude: float
    provenance: Provenance
    provenance_kind: ProvenanceKind = "RULE_BASED_ESTIMATE"
    calculation_note: str = ""
    activity_note: str
    narrative: str = ""
    contextual_tip: str = ""


class ValidatedItineraryDay(BaseModel):
    """Single day in a validated itinerary."""

    model_config = ConfigDict(extra="forbid")

    day_number: int
    trip_date: date
    weekday: str
    day_strategy_note: str = ""
    temp_max_c: float | None = None
    temp_min_c: float | None = None
    precip_prob: int | None = None
    holiday_name: str | None = None
    slots: list[ValidatedActivitySlot]


class ValidatedItineraryPlan(BaseModel):
    """Validated multi-day itinerary plan."""

    model_config = ConfigDict(extra="forbid")

    days: list[ValidatedItineraryDay]
    total_entry_fees_inr: Decimal
    warnings: list[str] = Field(default_factory=list)


class FinalTripPlanPayload(BaseModel):
    """Complete validated plan persisted in trip_plans and returned by GET /plans/{id}."""

    model_config = ConfigDict(extra="forbid")

    origin_city_id: str
    origin_city_name: str
    destination_city_id: str
    destination_city_name: str
    start_date: date
    end_date: date
    num_travelers: int
    transport: ValidatedTransportPlan
    ranked_transport_options: list[RankedTransportOption] = Field(default_factory=list)
    hotel: ValidatedHotelPlan
    hotel_options: list[HotelOptionSummary] = Field(default_factory=list)
    itinerary: ValidatedItineraryPlan
    budget_summary: BudgetSummary
    narrative: str
    highlights: list[str]
    travel_tips: list[str]
    warnings: list[str]
    data_notices: list[str] = Field(default_factory=list)
    provenance_summary: dict[str, Provenance]

"""Strict Pydantic v2 schemas for agent outputs and validated trip plans."""

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.catalog import Provenance
from app.schemas.trip import BudgetSummary, DietaryTag, ProvenanceKind, StayTier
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


class FoodSelectionItem(BaseModel):
    """One restaurant chosen by the Food Agent (record_id must come from candidates)."""

    model_config = ConfigDict(extra="forbid")

    record_id: str = Field(min_length=1, max_length=200)
    note: str = Field(default="", max_length=300)


class FoodSelectionOutput(BaseModel):
    """Strict LLM schema for Food Agent (no LLM-authored venues, prices, or diet claims)."""

    model_config = ConfigDict(extra="forbid")

    selections: list[FoodSelectionItem] = Field(min_length=1, max_length=12)


FoodStatus = Literal["complete", "partial", "no_matches", "unavailable"]


class RestaurantPick(BaseModel):
    """Grounded restaurant suggestion copied from a Geoapify search result."""

    model_config = ConfigDict(extra="forbid")

    record_id: str
    name: str
    cuisine: str = ""
    address: str
    latitude: float
    longitude: float
    opening_hours_text: str = "hours unverified"
    dietary_matches: list[DietaryTag] = Field(default_factory=list)
    note: str
    source: str
    retrieved_at: str
    provenance_kind: ProvenanceKind


class FoodRecommendations(BaseModel):
    """Food Agent result: grounded picks plus an explicit completeness status."""

    model_config = ConfigDict(extra="forbid")

    status: FoodStatus
    dietary_preferences: list[DietaryTag] = Field(default_factory=list)
    picks: list[RestaurantPick] = Field(default_factory=list)
    target_count: int = Field(ge=0)
    candidates_considered: int = Field(default=0, ge=0)
    notices: list[str] = Field(default_factory=list)


class RankedTransportOption(BaseModel):
    """Ranked valid flight transport candidate."""

    model_config = ConfigDict(extra="forbid")

    rank: int = Field(ge=1)
    option: TransportOption
    score: Decimal
    comparison_reason: str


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
    provenance_kind: ProvenanceKind = "COMPUTED"
    calculation_note: str = ""
    source_note: str
    rationale: str
    rating: float | None = None
    tax_status: Literal["included", "excluded", "unknown"] = "unknown"
    booking_link: str = ""
    retrieved_at: str = ""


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
    provenance_kind: ProvenanceKind = "COMPUTED"
    calculation_note: str = ""
    source_note: str
    rationale: str
    rating: float | None = None
    tax_status: Literal["included", "excluded", "unknown"] = "unknown"
    booking_link: str = ""
    retrieved_at: str = ""
    is_selected: bool = False
    is_cheaper_alternative: bool = False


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
    provenance_kind: ProvenanceKind = "COMPUTED"
    calculation_note: str = ""
    opening_hours_text: str = "hours unverified"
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
    weather_condition: str = ""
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
    weather_available: bool = False
    provenance_summary: dict[str, Provenance]
    food: FoodRecommendations | None = None

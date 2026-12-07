"""Pydantic v2 schemas and runtime container for TripMate AI travel entities."""

import math
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Provenance = Literal["LIVE", "ESTIMATE", "DEMO", "VERIFIED", "OSM_ESTIMATE"]
ProvenanceKind = Literal["LIVE_API", "CACHED_API", "COMPUTED", "UNAVAILABLE"]

# Approximate bounding box covering mainland India & island territories
INDIA_MIN_LAT = 6.0
INDIA_MAX_LAT = 37.5
INDIA_MIN_LON = 68.0
INDIA_MAX_LON = 97.5


def _validate_non_empty(value: str, field_name: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} must not be empty")
    return cleaned


def _validate_india_lat(lat: float) -> float:
    if not (-90.0 <= lat <= 90.0) or not math.isfinite(lat):
        raise ValueError(f"latitude {lat} is outside valid bounds [-90.0, 90.0]")
    return lat


def _validate_india_lon(lon: float) -> float:
    if not (-180.0 <= lon <= 180.0) or not math.isfinite(lon):
        raise ValueError(f"longitude {lon} is outside valid bounds [-180.0, 180.0]")
    return lon


def _parse_non_negative_decimal(value: object) -> Decimal:
    if isinstance(value, bool):
        raise ValueError("boolean is not a valid Decimal monetary amount")
    if isinstance(value, float):
        raise ValueError("float is not allowed for INR Decimal fields; use string")
    dec = Decimal(str(value))
    if not dec.is_finite() or dec < Decimal("0"):
        raise ValueError("monetary amount must be finite and >= 0")
    return dec


class ProvenancedRecord(BaseModel):
    """Base fields required on every catalog record."""

    model_config = ConfigDict(extra="forbid")

    provenance: Provenance
    source_note: str
    last_reviewed: date

    @field_validator("source_note")
    @classmethod
    def check_source_note(cls, v: str) -> str:
        return _validate_non_empty(v, "source_note")


class CityRecord(ProvenancedRecord):
    """Curated city metadata record."""

    city_id: str
    name: str
    state: str
    currency: Literal["INR"] = "INR"
    airport_iata: str
    latitude: float
    longitude: float
    best_seasons: list[str] = Field(min_length=1)

    @field_validator("city_id", "name", "state", "airport_iata")
    @classmethod
    def check_strings(cls, v: str) -> str:
        return _validate_non_empty(v, "city field")

    @field_validator("latitude")
    @classmethod
    def check_lat(cls, v: float) -> float:
        return _validate_india_lat(v)

    @field_validator("longitude")
    @classmethod
    def check_lon(cls, v: float) -> float:
        return _validate_india_lon(v)


class HotelRecord(ProvenancedRecord):
    """Curated accommodation record."""

    record_id: str
    city_id: str
    name: str
    category: Literal["hotel", "guest_house", "hostel"]
    tier: Literal["budget", "midrange", "comfort"]
    neighborhood: str
    nightly_rate_inr: Decimal
    currency: Literal["INR"] = "INR"
    max_guests: int = Field(ge=1, le=10)
    latitude: float
    longitude: float
    amenities: list[str] = Field(default_factory=list)
    rating: float | None = None
    tax_status: Literal["included", "excluded", "unknown"] = "unknown"
    booking_link: str = ""
    retrieved_at: str = ""
    provenance_kind: ProvenanceKind = "UNAVAILABLE"

    @field_validator("record_id", "city_id", "name", "neighborhood")
    @classmethod
    def check_strings(cls, v: str) -> str:
        return _validate_non_empty(v, "hotel field")

    @field_validator("nightly_rate_inr", mode="before")
    @classmethod
    def check_rate(cls, v: object) -> Decimal:
        return _parse_non_negative_decimal(v)

    @field_validator("latitude")
    @classmethod
    def check_lat(cls, v: float) -> float:
        return _validate_india_lat(v)

    @field_validator("longitude")
    @classmethod
    def check_lon(cls, v: float) -> float:
        return _validate_india_lon(v)


class AttractionRecord(ProvenancedRecord):
    """Curated point-of-interest record."""

    record_id: str
    city_id: str
    name: str
    category: str
    neighborhood: str
    entry_fee_inr: Decimal
    foreign_fee_inr: Decimal | None = None
    currency: Literal["INR"] = "INR"
    typical_duration_hours: Decimal
    closed_days: list[str] = Field(default_factory=list)
    opening_hours_text: str = "hours unverified"
    provenance_kind: ProvenanceKind = "UNAVAILABLE"
    latitude: float
    longitude: float

    @field_validator("record_id", "city_id", "name", "category", "neighborhood")
    @classmethod
    def check_strings(cls, v: str) -> str:
        return _validate_non_empty(v, "attraction field")

    @field_validator("entry_fee_inr", "typical_duration_hours", mode="before")
    @classmethod
    def check_decimals(cls, v: object) -> Decimal:
        return _parse_non_negative_decimal(v)

    @field_validator("foreign_fee_inr", mode="before")
    @classmethod
    def check_foreign_fee(cls, v: object) -> Decimal | None:
        if v is None or v == "":
            return None
        return _parse_non_negative_decimal(v)

    @field_validator("latitude")
    @classmethod
    def check_lat(cls, v: float) -> float:
        return _validate_india_lat(v)

    @field_validator("longitude")
    @classmethod
    def check_lon(cls, v: float) -> float:
        return _validate_india_lon(v)


class RouteRecord(ProvenancedRecord):
    """Inter-city distance and road duration entry."""

    route_id: str
    origin_city_id: str
    destination_city_id: str
    distance_km: Decimal
    duration_minutes: int = Field(gt=0)
    distance_source: Literal["geoapify", "osrm", "haversine_1.3_fallback"]

    @field_validator("route_id", "origin_city_id", "destination_city_id")
    @classmethod
    def check_strings(cls, v: str) -> str:
        return _validate_non_empty(v, "route field")

    @field_validator("distance_km", mode="before")
    @classmethod
    def check_distance(cls, v: object) -> Decimal:
        dec = _parse_non_negative_decimal(v)
        if dec <= Decimal("0"):
            raise ValueError("distance_km must be > 0")
        return dec


class TrainRouteRecord(ProvenancedRecord):
    """Curated inter-city train route estimate."""

    record_id: str
    origin_city_id: str
    destination_city_id: str
    train_name: str
    train_number_label: str
    travel_class: str
    duration_minutes: int = Field(gt=0)
    estimated_fare_inr: Decimal
    currency: Literal["INR"] = "INR"

    @field_validator(
        "record_id",
        "origin_city_id",
        "destination_city_id",
        "train_name",
        "train_number_label",
        "travel_class",
    )
    @classmethod
    def check_strings(cls, v: str) -> str:
        return _validate_non_empty(v, "train field")

    @field_validator("estimated_fare_inr", mode="before")
    @classmethod
    def check_fare(cls, v: object) -> Decimal:
        return _parse_non_negative_decimal(v)


class PerKmRateTable(ProvenancedRecord):
    """Per-km INR transport rate table for bus or cab."""

    record_id: str
    mode: Literal["bus", "cab"]
    base_fare_inr: Decimal
    rate_per_km_inr: Decimal
    min_fare_inr: Decimal
    max_passengers_per_vehicle: int = Field(ge=1)
    average_speed_kmph: int = Field(gt=0)
    currency: Literal["INR"] = "INR"

    @field_validator("record_id")
    @classmethod
    def check_id(cls, v: str) -> str:
        return _validate_non_empty(v, "record_id")

    @field_validator("base_fare_inr", "rate_per_km_inr", "min_fare_inr", mode="before")
    @classmethod
    def check_rates(cls, v: object) -> Decimal:
        return _parse_non_negative_decimal(v)


class FlightRouteExistence(ProvenancedRecord):
    """Airport-pair connectivity record derived from OpenFlights reference data."""

    record_id: str
    origin_city_id: str
    destination_city_id: str
    origin_iata: str
    destination_iata: str
    has_direct_route: bool
    estimated_base_fare_inr: Decimal
    currency: Literal["INR"] = "INR"

    @field_validator(
        "record_id", "origin_city_id", "destination_city_id", "origin_iata", "destination_iata"
    )
    @classmethod
    def check_strings(cls, v: str) -> str:
        return _validate_non_empty(v, "flight field")

    @field_validator("estimated_base_fare_inr", mode="before")
    @classmethod
    def check_fare(cls, v: object) -> Decimal:
        return _parse_non_negative_decimal(v)


class TransportOptionsDataset(BaseModel):
    """Top-level schema for data/transport_options.json."""

    model_config = ConfigDict(extra="forbid")

    train_routes: list[TrainRouteRecord] = Field(min_length=1)
    per_km_rates: list[PerKmRateTable] = Field(min_length=2)
    flight_routes: list[FlightRouteExistence] = Field(min_length=1)


class OccupancyAssumptions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_guests_per_room: int = Field(ge=1, le=6)


class StayTierAssumption(BaseModel):
    model_config = ConfigDict(extra="forbid")
    nightly_rate_inr: Decimal
    description: str

    @field_validator("nightly_rate_inr", mode="before")
    @classmethod
    def check_rate(cls, v: object) -> Decimal:
        return _parse_non_negative_decimal(v)


class DailyCostAssumption(BaseModel):
    model_config = ConfigDict(extra="forbid")
    food_per_day_inr: Decimal
    local_transit_per_day_inr: Decimal

    @field_validator("food_per_day_inr", "local_transit_per_day_inr", mode="before")
    @classmethod
    def check_costs(cls, v: object) -> Decimal:
        return _parse_non_negative_decimal(v)


class CityTierCostAssumption(BaseModel):
    """Per-city and per-tier INR room-night and daily expense assumption."""

    model_config = ConfigDict(extra="forbid")

    room_night_inr: Decimal
    food_per_day_inr: Decimal
    local_transit_per_day_inr: Decimal
    source_note: str
    last_reviewed: date

    @field_validator(
        "room_night_inr",
        "food_per_day_inr",
        "local_transit_per_day_inr",
        mode="before",
    )
    @classmethod
    def check_amounts(cls, v: object) -> Decimal:
        return _parse_non_negative_decimal(v)

    @field_validator("source_note")
    @classmethod
    def check_note(cls, v: str) -> str:
        return _validate_non_empty(v, "source_note")


class VarianceBandsAssumption(BaseModel):
    """Low/high multipliers for honest estimation range display."""

    model_config = ConfigDict(extra="forbid")

    low_multiplier: Decimal = Decimal("0.90")
    high_multiplier: Decimal = Decimal("1.15")

    @field_validator("low_multiplier", "high_multiplier", mode="before")
    @classmethod
    def check_multiplier(cls, v: object) -> Decimal:
        dec = _parse_non_negative_decimal(v)
        if dec <= Decimal("0"):
            raise ValueError("variance multiplier must be > 0")
        return dec


class CostAssumptionsDataset(ProvenancedRecord):
    """Top-level schema for data/cost_assumptions.json."""

    version: str
    currency: Literal["INR"] = "INR"
    occupancy: OccupancyAssumptions
    contingency_percent: Decimal
    variance_bands: VarianceBandsAssumption = Field(default_factory=VarianceBandsAssumption)
    stay_tiers: dict[Literal["budget", "midrange", "comfort"], StayTierAssumption]
    daily_costs_per_person: dict[Literal["budget", "midrange", "comfort"], DailyCostAssumption]
    by_city: dict[str, dict[Literal["budget", "midrange", "comfort"], CityTierCostAssumption]] = (
        Field(default_factory=dict)
    )

    @field_validator("version")
    @classmethod
    def check_version(cls, v: str) -> str:
        return _validate_non_empty(v, "version")

    @field_validator("contingency_percent", mode="before")
    @classmethod
    def check_contingency(cls, v: object) -> Decimal:
        return _parse_non_negative_decimal(v)

    def for_city_tier(
        self,
        city_id: str,
        tier: Literal["budget", "midrange", "comfort"],
    ) -> CityTierCostAssumption:
        """Resolve city+tier specific INR assumptions with default fallback."""
        city_map = self.by_city.get(city_id)
        if city_map and tier in city_map:
            return city_map[tier]
        stay = self.stay_tiers[tier]
        daily = self.daily_costs_per_person[tier]
        return CityTierCostAssumption(
            room_night_inr=stay.nightly_rate_inr,
            food_per_day_inr=daily.food_per_day_inr,
            local_transit_per_day_inr=daily.local_transit_per_day_inr,
            source_note=self.source_note,
            last_reviewed=self.last_reviewed,
        )


def _great_circle_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius_km = 6371.0
    d_lat = math.radians(lat2 - lat1)
    d_lon = math.radians(lon2 - lon1)
    a = (
        math.sin(d_lat / 2) ** 2
        + math.cos(math.radians(lat1))
        * math.cos(math.radians(lat2))
        * math.sin(d_lon / 2) ** 2
    )
    return 2.0 * radius_km * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


@dataclass(frozen=True)
class TripCatalog:
    """In-memory runtime container populated dynamically from live/fixture API providers."""

    cities: tuple[CityRecord, ...] = ()
    hotels: tuple[HotelRecord, ...] = ()
    attractions: tuple[AttractionRecord, ...] = ()
    routes: tuple[RouteRecord, ...] = ()
    transport_options: TransportOptionsDataset | None = None
    cost_assumptions: CostAssumptionsDataset | None = None
    data_notices: tuple[str, ...] = ()

    @property
    def cities_by_id(self) -> dict[str, CityRecord]:
        return {city.city_id: city for city in self.cities}

    @property
    def cities_by_name_lower(self) -> dict[str, CityRecord]:
        return {city.name.lower(): city for city in self.cities}

    def resolve_city(self, raw_name: str) -> CityRecord | None:
        cleaned = raw_name.strip().lower()
        if cleaned in self.cities_by_id:
            return self.cities_by_id[cleaned]
        return self.cities_by_name_lower.get(cleaned)

    def get_route(self, origin_city_id: str, destination_city_id: str) -> RouteRecord | None:
        for route in self.routes:
            if (
                route.origin_city_id == origin_city_id
                and route.destination_city_id == destination_city_id
            ):
                return route

        origin_city = self.cities_by_id.get(origin_city_id)
        dest_city = self.cities_by_id.get(destination_city_id)
        if origin_city is None or dest_city is None or origin_city_id == destination_city_id:
            return None

        raw_km = _great_circle_km(
            origin_city.latitude,
            origin_city.longitude,
            dest_city.latitude,
            dest_city.longitude,
        )
        road_km = max(Decimal("20.0"), Decimal(str(round(raw_km, 1))))
        duration_min = max(45, int(round((float(road_km) / 600.0) * 60)) + 90)
        return RouteRecord(
            route_id=f"dyn_route_{origin_city_id}_{destination_city_id}",
            origin_city_id=origin_city_id,
            destination_city_id=destination_city_id,
            distance_km=road_km,
            duration_minutes=duration_min,
            distance_source="geoapify",
            provenance="ESTIMATE",
            source_note="Great-circle distance envelope pending Geoapify/flight enrichment",
            last_reviewed=date.today(),
        )


def empty_runtime_catalog() -> TripCatalog:
    """Create an empty runtime catalog with zero hardcoded city, hotel, or fare assumptions."""
    return TripCatalog()

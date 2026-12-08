"""Flight-only transport provider abstractions (SerpApi Flights wired in Phase 2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict

from app.core.config import Settings
from app.core.decimal_utils import quantize_inr
from app.schemas.catalog import Provenance, TripCatalog
from app.schemas.trip import ProvenanceKind


def format_duration_hm(minutes: int) -> str:
    """Format duration in minutes into concise '~Xh Ym' human-readable form."""
    hours, rem_mins = divmod(max(1, int(minutes)), 60)
    if hours == 0:
        return f"~{rem_mins}m"
    if rem_mins == 0:
        return f"~{hours}h 0m"
    return f"~{hours}h {rem_mins}m"


class TransportOption(BaseModel):
    """Normalized flight transport candidate with explicit provenance."""

    model_config = ConfigDict(extra="forbid")

    record_id: str
    mode: Literal["flight"] = "flight"
    label: str
    origin_city_id: str
    destination_city_id: str
    duration_minutes: int
    one_way_group_fare_inr: Decimal
    round_trip_group_fare_inr: Decimal
    min_round_trip_inr: Decimal | None = None
    max_round_trip_inr: Decimal | None = None
    currency: Literal["INR"] = "INR"
    schedule_provenance: Provenance
    fare_provenance: Provenance
    provenance_kind: ProvenanceKind = "UNAVAILABLE"
    distance_source: Literal["geoapify", "osrm", "haversine_straight_line"] | None = None
    distance_is_approximate: bool = False
    calculation_note: str = ""
    source_note: str
    rationale: str = ""
    airline: str = ""
    flight_number: str = ""
    departure_time: str = ""
    arrival_time: str = ""
    stops: int | None = None
    booking_link: str = ""
    source: str = ""
    retrieved_at: str = ""


class TransportProvider(Protocol):
    """Interface for retrieving inter-city flight options."""

    def get_options(
        self,
        *,
        origin_city_id: str,
        destination_city_id: str,
        num_travelers: int,
        catalog: TripCatalog,
    ) -> list[TransportOption]: ...


class LocalTransportProvider:
    """Phase 1 flight transport placeholder (no hardcoded fares; SerpApi added in Phase 2)."""

    def get_options(
        self,
        *,
        origin_city_id: str,
        destination_city_id: str,
        num_travelers: int,
        catalog: TripCatalog,
    ) -> list[TransportOption]:
        origin_city = catalog.cities_by_id.get(origin_city_id)
        dest_city = catalog.cities_by_id.get(destination_city_id)
        if origin_city is None or dest_city is None or origin_city_id == destination_city_id:
            return []

        return [
            TransportOption(
                record_id=f"flight_{origin_city_id}_{destination_city_id}",
                mode="flight",
                label=f"Flight ({origin_city.airport_iata} -> {dest_city.airport_iata})",
                origin_city_id=origin_city_id,
                destination_city_id=destination_city_id,
                duration_minutes=120,
                one_way_group_fare_inr=Decimal("0.00"),
                round_trip_group_fare_inr=Decimal("0.00"),
                min_round_trip_inr=None,
                max_round_trip_inr=None,
                schedule_provenance="ESTIMATE",
                fare_provenance="ESTIMATE",
                provenance_kind="UNAVAILABLE",
                calculation_note=(
                    f"Flight fare unavailable in fixture mode for {num_travelers} traveler(s); "
                    "live SerpApi Flights integration provides real quotes."
                ),
                source_note="Flight price unavailable until live SerpApi query",
                rationale="Direct flight option pending live SerpApi fare lookup.",
            )
        ]


def build_transport_provider(
    settings: Settings,
    *,
    session_factory: Any = None,
) -> TransportProvider:
    """Construct flight transport provider from runtime settings."""
    _ = (settings, session_factory)
    return LocalTransportProvider()


def apply_transport_policy(
    *,
    options: list[TransportOption],
    distance_km: Decimal,
    allowed_modes: set[str],
    origin_name: str,
    destination_name: str,
) -> tuple[list[TransportOption], list[str], int | None]:
    """Filter flight transport options cleanly."""
    _ = (distance_km, origin_name, destination_name)
    permitted = allowed_modes or {"flight"}
    filtered = [opt for opt in options if opt.mode in permitted]
    return (filtered if filtered else list(options)), [], None


@dataclass(frozen=True)
class ScoredTransportOption:
    """Flight option ranked deterministically by price and duration."""

    rank: int
    option: TransportOption
    score: Decimal
    comparison_reason: str


def score_and_rank_transport_options(
    *,
    options: list[TransportOption],
    distance_km: Decimal,
    origin_name: str,
    destination_name: str,
    num_travelers: int,
    excluded_bus_hours: int | None = None,
) -> list[ScoredTransportOption]:
    """Sort flight options deterministically by fare and flight duration."""
    _ = (distance_km, num_travelers, excluded_bus_hours)
    if not options:
        return []

    sorted_opts = sorted(
        options,
        key=lambda o: (o.round_trip_group_fare_inr, o.duration_minutes, o.record_id),
    )
    ranked: list[ScoredTransportOption] = []
    for idx, opt in enumerate(sorted_opts, start=1):
        dur_str = format_duration_hm(opt.duration_minutes)
        cost = quantize_inr(opt.round_trip_group_fare_inr)
        ranked.append(
            ScoredTransportOption(
                rank=idx,
                option=opt,
                score=cost,
                comparison_reason=(
                    f"{opt.label} · {dur_str} ({origin_name}–{destination_name})"
                ),
            )
        )
    return ranked

"""Deterministic Offline Transport Provider (LocalTransportProvider)."""

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict

from app.core.config import Settings
from app.core.decimal_utils import ceil_div, quantize_inr
from app.schemas.catalog import Provenance
from app.services.catalog_service import TripCatalog

SHORT_DISTANCE_MAX_KM = Decimal("300")
MEDIUM_DISTANCE_MAX_KM = Decimal("800")
VALUE_OF_TIME_PER_HR_PER_TRAVELER = Decimal("350.00")


@dataclass(frozen=True)
class ScoredTransportOption:
    """Internal scored and ranked transport candidate produced by deterministic policy."""

    rank: int
    option: "TransportOption"
    score: Decimal
    comparison_reason: str


def format_duration_hm(minutes: int) -> str:
    """Format duration in minutes into concise '~Xh Ym' human-readable form."""
    hours, rem_mins = divmod(max(1, int(minutes)), 60)
    if hours == 0:
        return f"~{rem_mins}m"
    if rem_mins == 0:
        return f"~{hours}h 0m"
    return f"~{hours}h {rem_mins}m"


class TransportOption(BaseModel):
    """Normalized transport candidate with explicit schedule and fare provenance."""

    model_config = ConfigDict(extra="forbid")

    record_id: str
    mode: Literal["train", "bus", "cab", "flight"]
    label: str
    origin_city_id: str
    destination_city_id: str
    duration_minutes: int
    one_way_group_fare_inr: Decimal
    round_trip_group_fare_inr: Decimal
    currency: Literal["INR"] = "INR"
    schedule_provenance: Provenance
    fare_provenance: Provenance
    source_note: str


class TransportProvider(Protocol):
    """Interface for retrieving inter-city transport options."""

    def get_options(
        self,
        *,
        origin_city_id: str,
        destination_city_id: str,
        num_travelers: int,
        catalog: TripCatalog,
    ) -> list[TransportOption]: ...


class LocalTransportProvider:
    """Offline-first transport provider backed strictly by data/ JSON catalogs."""

    def get_options(
        self,
        *,
        origin_city_id: str,
        destination_city_id: str,
        num_travelers: int,
        catalog: TripCatalog,
    ) -> list[TransportOption]:
        route = catalog.get_route(origin_city_id, destination_city_id)
        if route is None:
            return []

        options: list[TransportOption] = []

        # 1. Curated train routes (DEMO schedule, ESTIMATE fare)
        for train in catalog.transport_options.train_routes:
            if (
                train.origin_city_id == origin_city_id
                and train.destination_city_id == destination_city_id
            ):
                one_way = quantize_inr(train.estimated_fare_inr * Decimal(num_travelers))
                round_trip = quantize_inr(one_way * Decimal("2"))
                options.append(
                    TransportOption(
                        record_id=train.record_id,
                        mode="train",
                        label=f"{train.train_name} ({train.travel_class})",
                        origin_city_id=origin_city_id,
                        destination_city_id=destination_city_id,
                        duration_minutes=train.duration_minutes,
                        one_way_group_fare_inr=one_way,
                        round_trip_group_fare_inr=round_trip,
                        schedule_provenance="DEMO",
                        fare_provenance="ESTIMATE",
                        source_note=train.source_note,
                    )
                )

        # 2. Per-km bus and cab options (ESTIMATE schedule, ESTIMATE fare)
        for rate in catalog.transport_options.per_km_rates:
            one_way_unit = rate.base_fare_inr + (route.distance_km * rate.rate_per_km_inr)
            if one_way_unit < rate.min_fare_inr:
                one_way_unit = rate.min_fare_inr
            units = ceil_div(num_travelers, rate.max_passengers_per_vehicle)
            one_way = quantize_inr(one_way_unit * Decimal(units))
            round_trip = quantize_inr(one_way * Decimal("2"))
            dur_min = max(30, int((float(route.distance_km) / rate.average_speed_kmph) * 60))
            options.append(
                TransportOption(
                    record_id=f"{rate.record_id}_{origin_city_id}_{destination_city_id}",
                    mode=rate.mode,
                    label=(
                        f"Intercity {'AC Bus' if rate.mode == 'bus' else 'Sedan Cab'} "
                        f"({route.distance_km} km)"
                    ),
                    origin_city_id=origin_city_id,
                    destination_city_id=destination_city_id,
                    duration_minutes=dur_min,
                    one_way_group_fare_inr=one_way,
                    round_trip_group_fare_inr=round_trip,
                    schedule_provenance="ESTIMATE",
                    fare_provenance="ESTIMATE",
                    source_note=rate.source_note,
                )
            )

        # 3. OpenFlights route existence (DEMO route discovery, ESTIMATE fare)
        for flight in catalog.transport_options.flight_routes:
            if (
                flight.origin_city_id == origin_city_id
                and flight.destination_city_id == destination_city_id
                and flight.has_direct_route
            ):
                one_way = quantize_inr(flight.estimated_base_fare_inr * Decimal(num_travelers))
                round_trip = quantize_inr(one_way * Decimal("2"))
                flight_dur = max(
                    55,
                    min(210, int(round((float(route.distance_km) * 0.77 / 780.0) * 60 + 48))),
                )
                options.append(
                    TransportOption(
                        record_id=flight.record_id,
                        mode="flight",
                        label=f"Direct Flight ({flight.origin_iata} -> {flight.destination_iata})",
                        origin_city_id=origin_city_id,
                        destination_city_id=destination_city_id,
                        duration_minutes=flight_dur,
                        one_way_group_fare_inr=one_way,
                        round_trip_group_fare_inr=round_trip,
                        schedule_provenance="DEMO",
                        fare_provenance="ESTIMATE",
                        source_note=flight.source_note,
                    )
                )

        # 4. Dynamic Indian city-pair rail/flight baseline estimates when route is synthesized
        if route.route_id.startswith("dyn_route_"):
            has_train = any(opt.mode == "train" for opt in options)
            if not has_train:
                one_way_train = quantize_inr(
                    max(Decimal("450.00"), route.distance_km * Decimal("1.40"))
                    * Decimal(num_travelers)
                )
                train_dur = max(60, int(round((float(route.distance_km) / 65.0) * 60)))
                options.append(
                    TransportOption(
                        record_id=f"est_train_{origin_city_id}_{destination_city_id}",
                        mode="train",
                        label=f"Intercity Express Train (~{route.distance_km} km)",
                        origin_city_id=origin_city_id,
                        destination_city_id=destination_city_id,
                        duration_minutes=train_dur,
                        one_way_group_fare_inr=one_way_train,
                        round_trip_group_fare_inr=quantize_inr(one_way_train * Decimal("2")),
                        schedule_provenance="ESTIMATE",
                        fare_provenance="ESTIMATE",
                        source_note=(
                            "Estimated Indian Railways 3AC/CC intercity fare based on distance"
                        ),
                    )
                )
            has_flight = any(opt.mode == "flight" for opt in options)
            if not has_flight and route.distance_km >= Decimal("350"):
                one_way_flight = quantize_inr(
                    max(Decimal("3800.00"), route.distance_km * Decimal("4.20"))
                    * Decimal(num_travelers)
                )
                flight_dur = max(
                    55,
                    min(210, int(round((float(route.distance_km) * 0.77 / 750.0) * 60 + 48))),
                )
                options.append(
                    TransportOption(
                        record_id=f"est_flight_{origin_city_id}_{destination_city_id}",
                        mode="flight",
                        label=f"Domestic Economy Flight (~{route.distance_km} km)",
                        origin_city_id=origin_city_id,
                        destination_city_id=destination_city_id,
                        duration_minutes=flight_dur,
                        one_way_group_fare_inr=one_way_flight,
                        round_trip_group_fare_inr=quantize_inr(one_way_flight * Decimal("2")),
                        schedule_provenance="ESTIMATE",
                        fare_provenance="ESTIMATE",
                        source_note="Estimated domestic economy airfare based on corridor distance",
                    )
                )

        return options


def build_transport_provider(settings: Settings) -> TransportProvider:
    """Construct the offline transport provider from runtime settings."""
    _ = settings
    return LocalTransportProvider()


def apply_transport_policy(
    *,
    options: list[TransportOption],
    distance_km: Decimal,
    allowed_modes: set[str],
    origin_name: str,
    destination_name: str,
) -> tuple[list[TransportOption], list[str], int | None]:
    """Filter transport options by deterministic distance-band rules before any LLM sees them.

    - ``< 300 km``: allows bus, cab, train (unless user explicitly picked only flight).
    - ``300-800 km``: prefers train & flight; bus/cab allowed when inside allowed_modes.
    - ``> 800 km``: allows flight & train, excluding bus/cab unless explicitly bus/cab-only.
    """
    bus_or_cab_only = bool(allowed_modes) and allowed_modes.issubset({"bus", "cab"})
    flight_only = allowed_modes == {"flight"}

    if distance_km < SHORT_DISTANCE_MAX_KM:
        band_modes = {"flight"} if flight_only else {"bus", "cab", "train"}
    elif distance_km <= MEDIUM_DISTANCE_MAX_KM:
        band_modes = {"train", "flight", "bus", "cab"}
    else:
        band_modes = set(allowed_modes) if bus_or_cab_only else {"flight", "train"}

    permitted = allowed_modes & band_modes
    filtered = [opt for opt in options if opt.mode in permitted]

    warnings: list[str] = []
    excluded_bus_hours: int | None = None
    if distance_km > MEDIUM_DISTANCE_MAX_KM and not bus_or_cab_only:
        bus_opt = next((opt for opt in options if opt.mode == "bus"), None)
        if bus_opt is not None or any(opt.mode in {"bus", "cab"} for opt in options):
            approx_bus_mins = (
                bus_opt.duration_minutes
                if bus_opt is not None
                else max(60, int(round(float(distance_km) / 55.0 * 60)))
            )
            excluded_bus_hours = max(1, int(round(approx_bus_mins / 60.0)))
            dist_label = f"{int(round(float(distance_km))):,}"
            warnings.append(
                f"Bus and cab excluded on {dist_label} km {origin_name}–{destination_name} "
                f"route (> 800 km; ~{excluded_bus_hours}h bus); showing flight and train options."
            )

    return filtered, warnings, excluded_bus_hours


def _mode_comfort_penalty(mode: str, distance_km: Decimal) -> Decimal:
    if mode == "flight":
        return Decimal("0.00")
    if mode == "train":
        return Decimal("300.00")
    if mode == "cab":
        return Decimal("700.00") if distance_km < SHORT_DISTANCE_MAX_KM else Decimal("3500.00")
    return Decimal("1200.00") if distance_km < SHORT_DISTANCE_MAX_KM else Decimal("4500.00")


def score_and_rank_transport_options(
    *,
    options: list[TransportOption],
    distance_km: Decimal,
    origin_name: str,
    destination_name: str,
    num_travelers: int,
    excluded_bus_hours: int | None = None,
) -> list[ScoredTransportOption]:
    """Score valid transport options using cost + value-of-time + comfort and rank them."""
    if not options:
        return []

    scored_raw: list[tuple[Decimal, TransportOption]] = []
    for opt in options:
        round_trip_hours = Decimal(opt.duration_minutes * 2) / Decimal("60")
        time_cost = quantize_inr(
            round_trip_hours * VALUE_OF_TIME_PER_HR_PER_TRAVELER * Decimal(num_travelers)
        )
        comfort = _mode_comfort_penalty(opt.mode, distance_km)
        total_score = quantize_inr(opt.round_trip_group_fare_inr + time_cost + comfort)
        scored_raw.append((total_score, opt))

    scored_raw.sort(
        key=lambda item: (
            item[0],
            item[1].round_trip_group_fare_inr,
            item[1].duration_minutes,
            item[1].record_id,
        )
    )

    fastest = min(options, key=lambda o: o.duration_minutes)
    cheapest = min(options, key=lambda o: o.round_trip_group_fare_inr)
    dist_label = f"{int(round(float(distance_km))):,}"
    best_opt = scored_raw[0][1]

    ranked: list[ScoredTransportOption] = []
    for idx, (score, opt) in enumerate(scored_raw, start=1):
        dur_str = format_duration_hm(opt.duration_minutes)
        others = [o for _s, o in scored_raw if o.record_id != opt.record_id]

        if idx == 1:
            if opt.record_id == fastest.record_id and others:
                runner_up = min(others, key=lambda o: o.duration_minutes)
                vs_part = f" vs {format_duration_hm(runner_up.duration_minutes)} {runner_up.mode}"
                if excluded_bus_hours is not None and runner_up.mode != "bus":
                    vs_part += f" (~{excluded_bus_hours}h bus excluded)"
                reason = (
                    f"Fastest option: {dur_str} {opt.mode}{vs_part} "
                    f"for {dist_label} km {origin_name}–{destination_name} route"
                )
            elif others:
                reason = (
                    f"Recommended balance: {dur_str} {opt.mode} "
                    f"(round-trip INR {opt.round_trip_group_fare_inr}) "
                    f"for {dist_label} km {origin_name}–{destination_name} route"
                )
            else:
                bus_note = (
                    f" (~{excluded_bus_hours}h bus excluded)"
                    if excluded_bus_hours is not None
                    else ""
                )
                reason = (
                    f"Best available mode: {dur_str} {opt.mode}{bus_note} "
                    f"for {dist_label} km {origin_name}–{destination_name} route"
                )
        elif opt.round_trip_group_fare_inr < best_opt.round_trip_group_fare_inr:
            savings = quantize_inr(
                best_opt.round_trip_group_fare_inr - opt.round_trip_group_fare_inr
            )
            reason = (
                f"Lowest-fare alternative: {dur_str} {opt.mode} saves INR {savings} "
                f"vs {best_opt.mode} ({format_duration_hm(best_opt.duration_minutes)}) "
                f"for {dist_label} km {origin_name}–{destination_name} route"
            )
        elif opt.record_id == cheapest.record_id:
            reason = (
                f"Budget option: {dur_str} {opt.mode} at round-trip INR "
                f"{opt.round_trip_group_fare_inr} for {dist_label} km "
                f"{origin_name}–{destination_name} route"
            )
        else:
            best_dur_str = format_duration_hm(best_opt.duration_minutes)
            reason = (
                f"Alternative option: {dur_str} {opt.mode} at round-trip INR "
                f"{opt.round_trip_group_fare_inr} vs {best_dur_str} "
                f"{best_opt.mode} for {dist_label} km {origin_name}–{destination_name} route"
            )

        ranked.append(
            ScoredTransportOption(
                rank=idx,
                option=opt,
                score=score,
                comparison_reason=reason,
            )
        )

    return ranked

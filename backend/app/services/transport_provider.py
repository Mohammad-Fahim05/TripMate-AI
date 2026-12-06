"""Deterministic Formula Transport Provider powered by OSRM DistanceProvider and data/rates.json."""

import json
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.agents.distance_provider import DistanceProvider
from app.core.config import Settings
from app.core.decimal_utils import ceil_div, quantize_inr
from app.schemas.catalog import Provenance
from app.schemas.trip import ProvenanceKind
from app.services.catalog_service import TripCatalog
from app.services.railradar_provider import RailRadarProvider

FLIGHT_MIN_DISTANCE_KM = Decimal("250")
MEDIUM_DISTANCE_MAX_KM = Decimal("800")
VALUE_OF_TIME_PER_HR_PER_TRAVELER = Decimal("350.00")


class TrainRates(BaseModel):
    model_config = ConfigDict(extra="forbid")

    speed_kmph: int = Field(gt=0)
    min_base_fare_inr: Decimal
    sl_per_km_inr: Decimal
    three_ac_per_km_inr: Decimal
    two_ac_per_km_inr: Decimal


class BusRates(BaseModel):
    model_config = ConfigDict(extra="forbid")

    speed_kmph: int = Field(gt=0)
    min_base_fare_inr: Decimal
    non_ac_per_km_inr: Decimal
    ac_sleeper_volvo_per_km_inr: Decimal


class CabRates(BaseModel):
    model_config = ConfigDict(extra="forbid")

    speed_kmph: int = Field(gt=0)
    min_base_fare_inr: Decimal
    hatchback_sedan_per_km_inr: Decimal
    suv_per_km_inr: Decimal
    toll_per_km_inr: Decimal
    max_passengers_per_vehicle: int = Field(ge=1)


class FlightBandRate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    min_round_trip_per_pax_inr: Decimal
    max_round_trip_per_pax_inr: Decimal
    duration_minutes: int = Field(gt=0)


class FlightRates(BaseModel):
    model_config = ConfigDict(extra="forbid")

    short_max_km: int = Field(gt=0)
    medium_max_km: int = Field(gt=0)
    short_band: FlightBandRate
    medium_band: FlightBandRate
    long_band: FlightBandRate


class HotelCategoryTiers(BaseModel):
    model_config = ConfigDict(extra="forbid")

    budget: tuple[Decimal, Decimal]
    midrange: tuple[Decimal, Decimal]
    luxury: tuple[Decimal, Decimal]


class SeasonRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    multiplier: Decimal
    label: str
    months: list[int]
    hill_station_extra_months: list[int] = Field(default_factory=list)


class HotelSeasonsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    peak: SeasonRule
    normal: SeasonRule
    off: SeasonRule


class HotelRatesConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    city_categories: dict[Literal["metro", "tourist_town", "hill_station"], HotelCategoryTiers]
    city_category_map: dict[str, Literal["metro", "tourist_town", "hill_station"]]
    seasons: HotelSeasonsConfig


class RatesCard(BaseModel):
    """Schema-validated Indian transport & hotel rate card loaded from data/rates.json."""

    model_config = ConfigDict(extra="forbid")

    version: str
    reviewed_label: str
    last_reviewed: str
    provenance: Provenance
    currency: Literal["INR"] = "INR"
    train: TrainRates
    bus: BusRates
    cab: CabRates
    flight: FlightRates
    hotel: HotelRatesConfig


@lru_cache(maxsize=4)
def load_rates_card(rates_path: Path | None = None) -> RatesCard:
    """Load and validate transport rate formulas from data/rates.json."""
    resolved = rates_path or Path(__file__).resolve().parents[3] / "data" / "rates.json"
    raw = json.loads(resolved.read_text(encoding="utf-8"))
    return RatesCard.model_validate(raw)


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
    """Normalized transport candidate with formula ranges and explicit provenance."""

    model_config = ConfigDict(extra="forbid")

    record_id: str
    mode: Literal["train", "bus", "cab", "flight"]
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
    provenance_kind: ProvenanceKind = "ASSUMPTION_ENVELOPE"
    distance_source: Literal["osrm", "haversine_1.25_fallback"] = "osrm"
    distance_is_approximate: bool = False
    calculation_note: str = ""
    source_note: str
    rationale: str = ""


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
    """Deterministic distance-formula transport provider via DistanceProvider & rates.json."""

    def __init__(
        self,
        *,
        distance_provider: DistanceProvider | None = None,
        rates_card: RatesCard | None = None,
        railradar_provider: RailRadarProvider | None = None,
    ) -> None:
        self.distance_provider = distance_provider or DistanceProvider()
        self.rates_card = rates_card
        self.railradar_provider = railradar_provider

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

        rates = self.rates_card or load_rates_card()
        dist_res = self.distance_provider.get_distance(
            origin_city_id=origin_city_id,
            destination_city_id=destination_city_id,
            origin_lat=origin_city.latitude,
            origin_lng=origin_city.longitude,
            dest_lat=dest_city.latitude,
            dest_lng=dest_city.longitude,
        )
        distance_km = dist_res.distance_km
        distance_is_approximate = dist_res.is_approximate
        if dist_res.distance_source == "osrm":
            km_display = f"~{int(round(float(distance_km)))} km via OSRM"
        else:
            km_display = (
                f"~{int(round(float(distance_km)))} km (approx. road distance via Haversine x1.25)"
            )
        pax = Decimal(num_travelers)

        options: list[TransportOption] = []

        # 1. Train (3AC point estimate; SL to 2AC range; optional RailRadar live schedule)
        tr = rates.train
        train_one_sl = max(tr.min_base_fare_inr, quantize_inr(distance_km * tr.sl_per_km_inr))
        train_one_3ac = max(
            tr.min_base_fare_inr, quantize_inr(distance_km * tr.three_ac_per_km_inr)
        )
        train_one_2ac = max(
            tr.min_base_fare_inr, quantize_inr(distance_km * tr.two_ac_per_km_inr)
        )
        train_one_group = quantize_inr(train_one_3ac * pax)
        train_dur = max(45, int(round((float(distance_km) / tr.speed_kmph) * 60.0)))
        rail_live = (
            self.railradar_provider.get_fastest_train(
                origin_city_id=origin_city_id,
                destination_city_id=destination_city_id,
                origin_name=origin_city.name,
                destination_name=dest_city.name,
            )
            if self.railradar_provider is not None
            else None
        )
        if rail_live is not None:
            train_dur = rail_live.duration_minutes
            train_label = f"{rail_live.train_name} ({rail_live.train_number}) · 3AC ({km_display})"
            train_schedule_prov: Provenance = "LIVE"
            train_source_note = (
                f"RailRadar {rail_live.source} schedule ({rail_live.train_number}) + "
                f"{rates.reviewed_label} · {km_display} · 3AC class rate (SL–2AC range)"
            )
        else:
            train_label = f"Intercity Express Train · 3AC ({km_display})"
            train_schedule_prov = "ESTIMATE"
            train_source_note = (
                f"{rates.reviewed_label} · {km_display} · 3AC class rate (SL–2AC range)"
            )
        options.append(
            TransportOption(
                record_id=f"rate_train_3ac_{origin_city_id}_{destination_city_id}",
                mode="train",
                label=train_label,
                origin_city_id=origin_city_id,
                destination_city_id=destination_city_id,
                duration_minutes=train_dur,
                one_way_group_fare_inr=train_one_group,
                round_trip_group_fare_inr=quantize_inr(train_one_group * Decimal("2")),
                min_round_trip_inr=quantize_inr(train_one_sl * pax * Decimal("2")),
                max_round_trip_inr=quantize_inr(train_one_2ac * pax * Decimal("2")),
                schedule_provenance=train_schedule_prov,
                fare_provenance="ESTIMATE",
                provenance_kind="RULE_BASED_ESTIMATE",
                distance_source=dist_res.distance_source,
                distance_is_approximate=distance_is_approximate,
                calculation_note=(
                    f"Rail 3AC slab (~{int(round(float(distance_km)))} km × "
                    f"₹{tr.three_ac_per_km_inr}/km × {num_travelers} traveler(s) × 2 legs)"
                ),
                source_note=train_source_note,
                rationale=(
                    f"{km_display} · 3AC class rate (₹{tr.three_ac_per_km_inr}/km, "
                    f"SL ₹{tr.sl_per_km_inr}–2AC ₹{tr.two_ac_per_km_inr}/km)"
                ),
            )
        )

        # 2. Bus (AC Sleeper/Volvo point estimate; Non-AC to AC range; 50 km/h)
        bs = rates.bus
        bus_one_non_ac = max(
            bs.min_base_fare_inr, quantize_inr(distance_km * bs.non_ac_per_km_inr)
        )
        bus_one_ac = max(
            bs.min_base_fare_inr, quantize_inr(distance_km * bs.ac_sleeper_volvo_per_km_inr)
        )
        bus_one_group = quantize_inr(bus_one_ac * pax)
        bus_dur = max(45, int(round((float(distance_km) / bs.speed_kmph) * 60.0)))
        options.append(
            TransportOption(
                record_id=f"rate_bus_ac_{origin_city_id}_{destination_city_id}",
                mode="bus",
                label=f"AC Sleeper / Volvo Bus ({km_display})",
                origin_city_id=origin_city_id,
                destination_city_id=destination_city_id,
                duration_minutes=bus_dur,
                one_way_group_fare_inr=bus_one_group,
                round_trip_group_fare_inr=quantize_inr(bus_one_group * Decimal("2")),
                min_round_trip_inr=quantize_inr(bus_one_non_ac * pax * Decimal("2")),
                max_round_trip_inr=quantize_inr(bus_one_ac * pax * Decimal("2")),
                schedule_provenance="ESTIMATE",
                fare_provenance="ESTIMATE",
                provenance_kind="ASSUMPTION_ENVELOPE",
                distance_source=dist_res.distance_source,
                distance_is_approximate=distance_is_approximate,
                calculation_note=(
                    f"Road bus envelope (~{int(round(float(distance_km)))} km × "
                    f"₹{bs.ac_sleeper_volvo_per_km_inr}/km AC Volvo × "
                    f"{num_travelers} traveler(s) × 2 legs)"
                ),
                source_note=(
                    f"{rates.reviewed_label} · {km_display} · AC Sleeper/Volvo (Non-AC–AC range)"
                ),
                rationale=(
                    f"{km_display} · AC Volvo rate (₹{bs.ac_sleeper_volvo_per_km_inr}/km, "
                    f"Non-AC from ₹{bs.non_ac_per_km_inr}/km)"
                ),
            )
        )

        # 3. Private Cab (Hatchback/Sedan + tolls point estimate; Sedan to SUV range; 55 km/h)
        cb = rates.cab
        vehicles = ceil_div(num_travelers, cb.max_passengers_per_vehicle)
        cab_one_sedan = max(
            cb.min_base_fare_inr,
            quantize_inr(distance_km * (cb.hatchback_sedan_per_km_inr + cb.toll_per_km_inr)),
        )
        cab_one_suv = max(
            cb.min_base_fare_inr,
            quantize_inr(distance_km * (cb.suv_per_km_inr + cb.toll_per_km_inr)),
        )
        cab_one_group = quantize_inr(cab_one_sedan * Decimal(vehicles))
        cab_dur = max(30, int(round((float(distance_km) / cb.speed_kmph) * 60.0)))
        veh_label = f"{vehicles} vehicle" if vehicles == 1 else f"{vehicles} vehicles"
        options.append(
            TransportOption(
                record_id=f"rate_cab_sedan_{origin_city_id}_{destination_city_id}",
                mode="cab",
                label=f"Private Intercity Cab · Sedan ({km_display})",
                origin_city_id=origin_city_id,
                destination_city_id=destination_city_id,
                duration_minutes=cab_dur,
                one_way_group_fare_inr=cab_one_group,
                round_trip_group_fare_inr=quantize_inr(cab_one_group * Decimal("2")),
                min_round_trip_inr=quantize_inr(cab_one_sedan * Decimal(vehicles) * Decimal("2")),
                max_round_trip_inr=quantize_inr(cab_one_suv * Decimal(vehicles) * Decimal("2")),
                schedule_provenance="ESTIMATE",
                fare_provenance="ESTIMATE",
                provenance_kind="ASSUMPTION_ENVELOPE",
                distance_source=dist_res.distance_source,
                distance_is_approximate=distance_is_approximate,
                calculation_note=(
                    f"Road cab envelope (~{int(round(float(distance_km)))} km × "
                    f"(₹{cb.hatchback_sedan_per_km_inr}+₹{cb.toll_per_km_inr}/km toll) × "
                    f"{veh_label} × 2 legs)"
                ),
                source_note=(
                    f"{rates.reviewed_label} · {km_display} · Sedan/SUV rate incl. "
                    f"₹{cb.toll_per_km_inr}/km tolls ({veh_label})"
                ),
                rationale=(
                    f"{km_display} · Sedan ₹{cb.hatchback_sedan_per_km_inr}/km + "
                    f"₹{cb.toll_per_km_inr}/km tolls ({veh_label})"
                ),
            )
        )

        # 4. Flight (short 250-600, medium 600-1200, long >1200 band; excluded < 250 km)
        if distance_km >= FLIGHT_MIN_DISTANCE_KM:
            fl = rates.flight
            if distance_km < Decimal(fl.short_max_km):
                band = fl.short_band
                band_name = "short-haul <600 km"
            elif distance_km <= Decimal(fl.medium_max_km):
                band = fl.medium_band
                band_name = "medium-haul 600–1200 km"
            else:
                band = fl.long_band
                band_name = "long-haul >1200 km"

            fl_min_rt = quantize_inr(band.min_round_trip_per_pax_inr * pax)
            fl_max_rt = quantize_inr(band.max_round_trip_per_pax_inr * pax)
            fl_point_rt = quantize_inr((fl_min_rt + fl_max_rt) / Decimal("2"))
            options.append(
                TransportOption(
                    record_id=f"rate_flight_band_{origin_city_id}_{destination_city_id}",
                    mode="flight",
                    label=(
                        f"Domestic Economy Flight ({origin_city.airport_iata} -> "
                        f"{dest_city.airport_iata})"
                    ),
                    origin_city_id=origin_city_id,
                    destination_city_id=destination_city_id,
                    duration_minutes=band.duration_minutes,
                    one_way_group_fare_inr=quantize_inr(fl_point_rt / Decimal("2")),
                    round_trip_group_fare_inr=fl_point_rt,
                    min_round_trip_inr=fl_min_rt,
                    max_round_trip_inr=fl_max_rt,
                    schedule_provenance="ESTIMATE",
                    fare_provenance="ESTIMATE",
                    provenance_kind="ASSUMPTION_ENVELOPE",
                    distance_source=dist_res.distance_source,
                    distance_is_approximate=distance_is_approximate,
                    calculation_note=(
                        f"Domestic airfare envelope ({band_name}) × "
                        f"{num_travelers} traveler(s) round-trip"
                    ),
                    source_note=(
                        f"{rates.reviewed_label} · {km_display} · {band_name} fare band "
                        "incl. ~2h flight + airport buffer"
                    ),
                    rationale=(
                        f"{km_display} · {band_name} domestic airfare band "
                        f"(₹{fl_min_rt}–₹{fl_max_rt} round-trip)"
                    ),
                )
            )

        return options


def build_transport_provider(
    settings: Settings,
    *,
    session_factory: Any = None,
) -> TransportProvider:
    """Construct transport provider wired to DistanceProvider & optional RailRadar."""
    allow_live = settings.data_mode == "live"
    railradar = (
        RailRadarProvider(
            api_key=settings.railradar_api_key,
            session_factory=session_factory,
        )
        if allow_live and (settings.railradar_api_key or "").strip()
        else None
    )
    return LocalTransportProvider(
        distance_provider=DistanceProvider(
            session_factory=session_factory,
            allow_live_network=allow_live,
        ),
        rates_card=load_rates_card(),
        railradar_provider=railradar,
    )


def apply_transport_policy(
    *,
    options: list[TransportOption],
    distance_km: Decimal,
    allowed_modes: set[str],
    origin_name: str,
    destination_name: str,
) -> tuple[list[TransportOption], list[str], int | None]:
    """Filter transport options by deterministic distance-band rules before any LLM sees them.

    - ``< 250 km``: excludes flight (unless flight is the only allowed mode); allows bus/cab/train.
    - ``250-800 km``: allows train, flight, bus, and cab.
    - ``> 800 km``: allows flight & train, excluding bus/cab unless explicitly bus/cab-only.
    """
    bus_or_cab_only = bool(allowed_modes) and allowed_modes.issubset({"bus", "cab"})
    flight_only = allowed_modes == {"flight"}

    if distance_km < FLIGHT_MIN_DISTANCE_KM:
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
                else max(60, int(round(float(distance_km) / 50.0 * 60)))
            )
            excluded_bus_hours = max(1, int(round(approx_bus_mins / 60.0)))
            dist_label = f"{int(round(float(distance_km))):,}"
            warnings.append(
                f"Bus and cab excluded on {dist_label} km {origin_name}–{destination_name} "
                f"route (> 800 km; ~{excluded_bus_hours}h bus); showing flight and train options."
            )

    return filtered, warnings, excluded_bus_hours


def _mode_comfort_penalty(mode: str, distance_km: Decimal) -> Decimal:
    short_threshold = Decimal("300")
    if mode == "flight":
        return Decimal("0.00")
    if mode == "train":
        return Decimal("300.00")
    if mode == "cab":
        return Decimal("700.00") if distance_km < short_threshold else Decimal("3500.00")
    return Decimal("1200.00") if distance_km < short_threshold else Decimal("4500.00")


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
        formula_suffix = f" · {opt.rationale}" if opt.rationale else ""

        if idx == 1:
            if opt.record_id == fastest.record_id and others:
                runner_up = min(others, key=lambda o: o.duration_minutes)
                vs_part = f" vs {format_duration_hm(runner_up.duration_minutes)} {runner_up.mode}"
                if excluded_bus_hours is not None and runner_up.mode != "bus":
                    vs_part += f" (~{excluded_bus_hours}h bus excluded)"
                reason = (
                    f"Fastest option: {dur_str} {opt.mode}{vs_part} "
                    f"for {dist_label} km {origin_name}–{destination_name} route{formula_suffix}"
                )
            elif others:
                reason = (
                    f"Recommended balance: {dur_str} {opt.mode} "
                    f"(round-trip INR {opt.round_trip_group_fare_inr}) "
                    f"for {dist_label} km {origin_name}–{destination_name} route{formula_suffix}"
                )
            else:
                bus_note = (
                    f" (~{excluded_bus_hours}h bus excluded)"
                    if excluded_bus_hours is not None
                    else ""
                )
                reason = (
                    f"Best available mode: {dur_str} {opt.mode}{bus_note} "
                    f"for {dist_label} km {origin_name}–{destination_name} route{formula_suffix}"
                )
        elif opt.round_trip_group_fare_inr < best_opt.round_trip_group_fare_inr:
            savings = quantize_inr(
                best_opt.round_trip_group_fare_inr - opt.round_trip_group_fare_inr
            )
            reason = (
                f"Lowest-fare alternative: {dur_str} {opt.mode} saves INR {savings} "
                f"vs {best_opt.mode} ({format_duration_hm(best_opt.duration_minutes)}) "
                f"for {dist_label} km {origin_name}–{destination_name} route{formula_suffix}"
            )
        elif opt.record_id == cheapest.record_id:
            reason = (
                f"Budget option: {dur_str} {opt.mode} at round-trip INR "
                f"{opt.round_trip_group_fare_inr} for {dist_label} km "
                f"{origin_name}–{destination_name} route{formula_suffix}"
            )
        else:
            best_dur_str = format_duration_hm(best_opt.duration_minutes)
            reason = (
                f"Alternative option: {dur_str} {opt.mode} at round-trip INR "
                f"{opt.round_trip_group_fare_inr} vs {best_dur_str} "
                f"{best_opt.mode} for {dist_label} km "
                f"{origin_name}–{destination_name} route{formula_suffix}"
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

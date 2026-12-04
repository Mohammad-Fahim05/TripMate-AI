"""Deterministic multi-preset weighted scorer for transport and hotel options."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.agents.distance_provider import haversine_km
from app.core.decimal_utils import quantize_inr

if TYPE_CHECKING:
    from app.schemas.agents import HotelOptionSummary
    from app.services.transport_provider import TransportOption

ScoringPreset = Literal["balanced", "cheapest", "fastest"]


@dataclass(frozen=True)
class PresetWeights:
    """Normalized component weights summing to 1.00 for a scoring preset."""

    cost: Decimal
    time: Decimal
    comfort: Decimal
    confidence: Decimal


PRESET_WEIGHTS: dict[ScoringPreset, PresetWeights] = {
    "balanced": PresetWeights(
        cost=Decimal("0.35"),
        time=Decimal("0.30"),
        comfort=Decimal("0.20"),
        confidence=Decimal("0.15"),
    ),
    "cheapest": PresetWeights(
        cost=Decimal("0.60"),
        time=Decimal("0.10"),
        comfort=Decimal("0.10"),
        confidence=Decimal("0.20"),
    ),
    "fastest": PresetWeights(
        cost=Decimal("0.20"),
        time=Decimal("0.60"),
        comfort=Decimal("0.10"),
        confidence=Decimal("0.10"),
    ),
}

_ZERO = Decimal("0.00")
_HUNDRED = Decimal("100.00")

_PROVENANCE_CONFIDENCE: dict[str, Decimal] = {
    "LIVE": Decimal("95.00"),
    "VERIFIED": Decimal("95.00"),
    "ESTIMATE": Decimal("75.00"),
    "OSM_ESTIMATE": Decimal("60.00"),
    "DEMO": Decimal("50.00"),
}

_HOTEL_TIER_COMFORT: dict[str, Decimal] = {
    "comfort": Decimal("90.00"),
    "midrange": Decimal("72.00"),
    "budget": Decimal("52.00"),
}

_HOTEL_CATEGORY_ADJ: dict[str, Decimal] = {
    "hotel": Decimal("5.00"),
    "guest_house": Decimal("0.00"),
    "hostel": Decimal("-5.00"),
}


class OptionScoreBreakdown(BaseModel):
    """Normalized 0-100 component scores and preset totals for one candidate."""

    model_config = ConfigDict(extra="forbid")

    record_id: str
    preset: ScoringPreset = "balanced"
    total_score: Decimal = Field(ge=_ZERO, le=_HUNDRED)
    cost_score: Decimal = Field(ge=_ZERO, le=_HUNDRED)
    time_score: Decimal = Field(ge=_ZERO, le=_HUNDRED)
    comfort_score: Decimal = Field(ge=_ZERO, le=_HUNDRED)
    confidence_score: Decimal = Field(ge=_ZERO, le=_HUNDRED)
    preset_scores: dict[ScoringPreset, Decimal] = Field(default_factory=dict)


def _clamp_100(value: Decimal) -> Decimal:
    return min(_HUNDRED, max(_ZERO, quantize_inr(value)))


def _inverse_min_max_score(value: Decimal, min_val: Decimal, max_val: Decimal) -> Decimal:
    """Map lower values (cheaper cost / shorter duration / closer proximity) to 0-100."""
    if max_val <= min_val:
        return _HUNDRED
    ratio = (max_val - value) / (max_val - min_val)
    return _clamp_100(ratio * _HUNDRED)


def compute_weighted_score(
    *,
    cost_score: Decimal,
    time_score: Decimal,
    comfort_score: Decimal,
    confidence_score: Decimal,
    preset: ScoringPreset = "balanced",
) -> Decimal:
    """Combine component scores on 0-100 using exact Decimal weights for a preset."""
    weights = PRESET_WEIGHTS[preset]
    weighted = (
        cost_score * weights.cost
        + time_score * weights.time
        + comfort_score * weights.comfort
        + confidence_score * weights.confidence
    )
    return _clamp_100(weighted)


def compute_all_preset_scores(
    *,
    cost_score: Decimal,
    time_score: Decimal,
    comfort_score: Decimal,
    confidence_score: Decimal,
) -> dict[ScoringPreset, Decimal]:
    """Compute total_score across all three UI presets deterministically."""
    return {
        "balanced": compute_weighted_score(
            cost_score=cost_score,
            time_score=time_score,
            comfort_score=comfort_score,
            confidence_score=confidence_score,
            preset="balanced",
        ),
        "cheapest": compute_weighted_score(
            cost_score=cost_score,
            time_score=time_score,
            comfort_score=comfort_score,
            confidence_score=confidence_score,
            preset="cheapest",
        ),
        "fastest": compute_weighted_score(
            cost_score=cost_score,
            time_score=time_score,
            comfort_score=comfort_score,
            confidence_score=confidence_score,
            preset="fastest",
        ),
    }


def _transport_comfort_score(mode: str, duration_minutes: int) -> Decimal:
    if mode == "flight":
        return Decimal("90.00")
    if mode == "train":
        return Decimal("78.00")
    if mode == "cab":
        return Decimal("72.00") if duration_minutes <= 360 else Decimal("45.00")
    return Decimal("55.00") if duration_minutes <= 360 else Decimal("30.00")


def _transport_confidence_score(schedule_provenance: str, fare_provenance: str) -> Decimal:
    sched = _PROVENANCE_CONFIDENCE.get(schedule_provenance, Decimal("70.00"))
    fare = _PROVENANCE_CONFIDENCE.get(fare_provenance, Decimal("70.00"))
    return _clamp_100((sched + fare) / Decimal("2"))


def score_transport_options(
    options: Sequence[TransportOption],
    *,
    preset: ScoringPreset = "balanced",
) -> dict[str, OptionScoreBreakdown]:
    """Compute deterministic 0-100 component and preset scores for transport candidates."""
    if not options:
        return {}

    costs = [opt.round_trip_group_fare_inr for opt in options]
    durations = [Decimal(opt.duration_minutes) for opt in options]
    min_cost, max_cost = min(costs), max(costs)
    min_dur, max_dur = min(durations), max(durations)

    scores: dict[str, OptionScoreBreakdown] = {}
    for opt in options:
        cost_score = _inverse_min_max_score(opt.round_trip_group_fare_inr, min_cost, max_cost)
        time_score = _inverse_min_max_score(Decimal(opt.duration_minutes), min_dur, max_dur)
        comfort_score = _transport_comfort_score(opt.mode, opt.duration_minutes)
        confidence_score = _transport_confidence_score(
            opt.schedule_provenance, opt.fare_provenance
        )
        preset_map = compute_all_preset_scores(
            cost_score=cost_score,
            time_score=time_score,
            comfort_score=comfort_score,
            confidence_score=confidence_score,
        )
        scores[opt.record_id] = OptionScoreBreakdown(
            record_id=opt.record_id,
            preset=preset,
            total_score=preset_map[preset],
            cost_score=cost_score,
            time_score=time_score,
            comfort_score=comfort_score,
            confidence_score=confidence_score,
            preset_scores=preset_map,
        )
    return scores


def score_hotel_options(
    options: Sequence[HotelOptionSummary],
    *,
    preset: ScoringPreset = "balanced",
    center_lat: float | None = None,
    center_lng: float | None = None,
) -> dict[str, OptionScoreBreakdown]:
    """Compute deterministic 0-100 component and preset scores for hotel options."""
    if not options:
        return {}

    totals = [opt.total_hotel_inr for opt in options]
    min_cost, max_cost = min(totals), max(totals)

    # Derive commute/location proximity time score relative to attraction/city centroid.
    if center_lat is None or center_lng is None:
        valid_coords = [
            (opt.latitude, opt.longitude)
            for opt in options
            if not (opt.latitude == 0.0 and opt.longitude == 0.0)
        ]
        if valid_coords:
            ref_lat = sum(c[0] for c in valid_coords) / len(valid_coords)
            ref_lng = sum(c[1] for c in valid_coords) / len(valid_coords)
        else:
            ref_lat, ref_lng = None, None
    else:
        ref_lat, ref_lng = center_lat, center_lng

    distances_km: dict[str, Decimal] = {}
    if ref_lat is not None and ref_lng is not None:
        for opt in options:
            if opt.latitude == 0.0 and opt.longitude == 0.0:
                continue
            distances_km[opt.record_id] = quantize_inr(
                Decimal(str(haversine_km(opt.latitude, opt.longitude, ref_lat, ref_lng)))
            )

    min_dist = min(distances_km.values()) if distances_km else _ZERO
    max_dist = max(distances_km.values()) if distances_km else _ZERO

    scores: dict[str, OptionScoreBreakdown] = {}
    for opt in options:
        cost_score = _inverse_min_max_score(opt.total_hotel_inr, min_cost, max_cost)
        if opt.record_id in distances_km:
            # Keep distance-based location scores bounded in [20, 100] so slight spread isn't 0.
            raw_time = _inverse_min_max_score(distances_km[opt.record_id], min_dist, max_dist)
            time_score = _clamp_100(Decimal("20.00") + raw_time * Decimal("0.80"))
        else:
            time_score = Decimal("75.00")

        tier_base = _HOTEL_TIER_COMFORT.get(opt.tier, Decimal("70.00"))
        cat_adj = _HOTEL_CATEGORY_ADJ.get(opt.category, _ZERO)
        comfort_score = _clamp_100(tier_base + cat_adj)
        confidence_score = _PROVENANCE_CONFIDENCE.get(opt.provenance, Decimal("70.00"))

        preset_map = compute_all_preset_scores(
            cost_score=cost_score,
            time_score=time_score,
            comfort_score=comfort_score,
            confidence_score=confidence_score,
        )
        scores[opt.record_id] = OptionScoreBreakdown(
            record_id=opt.record_id,
            preset=preset,
            total_score=preset_map[preset],
            cost_score=cost_score,
            time_score=time_score,
            comfort_score=comfort_score,
            confidence_score=confidence_score,
            preset_scores=preset_map,
        )
    return scores

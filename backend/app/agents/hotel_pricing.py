"""Deterministic hotel city-category baselines and travel-date seasonal multipliers."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from app.core.decimal_utils import quantize_inr
from app.schemas.catalog import HotelRecord
from app.schemas.trip import StayTier
from app.services.transport_provider import RatesCard, load_rates_card

CityCategory = Literal["metro", "tourist_town", "hill_station"]
SeasonKind = Literal["peak", "normal", "off"]


@dataclass(frozen=True)
class SeasonPricing:
    """Resolved seasonal multiplier and UI label for a destination city and start_date."""

    season: SeasonKind
    multiplier: Decimal
    label: str
    city_category: CityCategory


def _map_rates_tier(tier: StayTier) -> Literal["budget", "midrange", "luxury"]:
    return "luxury" if tier == "comfort" else tier


def classify_city_category(city_id: str, rates: RatesCard | None = None) -> CityCategory:
    """Map an Indian city slug to metro, tourist_town, or hill_station."""
    card = rates or load_rates_card()
    key = city_id.strip().lower()
    return card.hotel.city_category_map.get(key, "tourist_town")


def resolve_travel_season(
    start_date: date,
    city_id: str,
    *,
    rates: RatesCard | None = None,
) -> SeasonPricing:
    """Determine peak / normal / off season multiplier from travel month and city category."""
    card = rates or load_rates_card()
    category = classify_city_category(city_id, rates=card)
    month = start_date.month
    seasons = card.hotel.seasons

    is_peak = month in seasons.peak.months or (
        category == "hill_station" and month in seasons.peak.hill_station_extra_months
    )
    if is_peak:
        return SeasonPricing(
            season="peak",
            multiplier=seasons.peak.multiplier,
            label=seasons.peak.label,
            city_category=category,
        )
    if month in seasons.off.months:
        return SeasonPricing(
            season="off",
            multiplier=seasons.off.multiplier,
            label=seasons.off.label,
            city_category=category,
        )
    return SeasonPricing(
        season="normal",
        multiplier=seasons.normal.multiplier,
        label=seasons.normal.label,
        city_category=category,
    )


def osm_baseline_nightly_rate(
    city_id: str,
    tier: StayTier,
    *,
    rates: RatesCard | None = None,
) -> Decimal:
    """Compute city-category midpoint nightly INR baseline for dynamic OSM accommodations."""
    card = rates or load_rates_card()
    category = classify_city_category(city_id, rates=card)
    tiers_cfg = card.hotel.city_categories[category]
    low, high = getattr(tiers_cfg, _map_rates_tier(tier))
    return quantize_inr((low + high) / Decimal("2"))


def compute_city_tier_nightly_band(
    city_id: str,
    tier: StayTier,
    multiplier: Decimal,
    *,
    rates: RatesCard | None = None,
) -> tuple[Decimal, Decimal]:
    """Compute seasonally-adjusted [min, max] INR nightly range for a city category & tier."""
    card = rates or load_rates_card()
    category = classify_city_category(city_id, rates=card)
    tiers_cfg = card.hotel.city_categories[category]
    low, high = getattr(tiers_cfg, _map_rates_tier(tier))
    return (
        quantize_inr(low * multiplier),
        quantize_inr(high * multiplier),
    )


def compute_seasonal_hotel_rates(
    *,
    record: HotelRecord,
    start_date: date,
    low_multiplier: Decimal = Decimal("0.90"),
    high_multiplier: Decimal = Decimal("1.15"),
    rates: RatesCard | None = None,
) -> tuple[Decimal, Decimal, Decimal, SeasonPricing]:
    """Apply seasonal multiplier cleanly to nightly rate and compute honest [min, max] band."""
    card = rates or load_rates_card()
    season = resolve_travel_season(start_date, record.city_id, rates=card)
    adjusted_nightly = quantize_inr(record.nightly_rate_inr * season.multiplier)

    if record.provenance == "OSM_ESTIMATE":
        band_low, band_high = compute_city_tier_nightly_band(
            record.city_id, record.tier, season.multiplier, rates=card
        )
        min_night = min(adjusted_nightly, band_low)
        max_night = max(adjusted_nightly, band_high)
    else:
        min_night = quantize_inr(adjusted_nightly * low_multiplier)
        max_night = quantize_inr(adjusted_nightly * high_multiplier)

    return adjusted_nightly, min_night, max_night, season

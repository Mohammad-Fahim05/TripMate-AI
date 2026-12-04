"""Offline JSON catalog loader and validator (zero network calls)."""

import json
import math
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

from pydantic import TypeAdapter

from app.schemas.catalog import (
    AttractionRecord,
    CityRecord,
    CostAssumptionsDataset,
    HotelRecord,
    RouteRecord,
    TransportOptionsDataset,
)


@dataclass(frozen=True)
class TripCatalog:
    """Validated in-memory snapshot of all offline JSON catalogs."""

    cities: tuple[CityRecord, ...]
    hotels: tuple[HotelRecord, ...]
    attractions: tuple[AttractionRecord, ...]
    routes: tuple[RouteRecord, ...]
    transport_options: TransportOptionsDataset
    cost_assumptions: CostAssumptionsDataset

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

        # Great-circle Haversine distance * 1.3 road detour fallback for dynamic city pairs
        lat1, lon1 = math.radians(origin_city.latitude), math.radians(origin_city.longitude)
        lat2, lon2 = math.radians(dest_city.latitude), math.radians(dest_city.longitude)
        dlat = lat2 - lat1
        dlon = lon2 - lon1
        a = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
        c = 2 * math.asin(min(1.0, math.sqrt(a)))
        road_km = max(Decimal("20.0"), Decimal(str(round(6371.0 * c * 1.3, 1))))
        duration_min = max(45, int(round((float(road_km) / 50.0) * 60)))
        return RouteRecord(
            route_id=f"dyn_route_{origin_city_id}_{destination_city_id}",
            origin_city_id=origin_city_id,
            destination_city_id=destination_city_id,
            distance_km=road_km,
            duration_minutes=duration_min,
            distance_source="haversine_1.3_fallback",
            provenance="OSM_ESTIMATE",
            source_note="Haversine x1.3 road distance estimate for dynamic Indian city pair",
            last_reviewed=date.today(),
        )


def _ensure_unique(values: list[str], label: str) -> None:
    seen: set[str] = set()
    duplicates: list[str] = []
    for val in values:
        if val in seen:
            duplicates.append(val)
        seen.add(val)
    if duplicates:
        raise ValueError(f"Duplicate {label} detected: {sorted(set(duplicates))}")


def load_and_validate_catalog(data_dir: Path | None = None) -> TripCatalog:
    """Load, schema-validate, and cross-check all JSON datasets under data/."""
    resolved_dir = data_dir or Path(__file__).resolve().parents[3] / "data"

    cities_raw = json.loads((resolved_dir / "cities" / "cities.json").read_text(encoding="utf-8"))
    hotels_raw = json.loads((resolved_dir / "hotels" / "hotels.json").read_text(encoding="utf-8"))
    attractions_raw = json.loads(
        (resolved_dir / "attractions" / "attractions.json").read_text(encoding="utf-8")
    )
    routes_raw = json.loads((resolved_dir / "route_data.json").read_text(encoding="utf-8"))
    transport_raw = json.loads(
        (resolved_dir / "transport_options.json").read_text(encoding="utf-8")
    )
    assumptions_raw = json.loads(
        (resolved_dir / "cost_assumptions.json").read_text(encoding="utf-8")
    )

    cities = TypeAdapter(list[CityRecord]).validate_python(cities_raw)
    hotels = TypeAdapter(list[HotelRecord]).validate_python(hotels_raw)
    attractions = TypeAdapter(list[AttractionRecord]).validate_python(attractions_raw)
    routes = TypeAdapter(list[RouteRecord]).validate_python(routes_raw)
    transport_options = TransportOptionsDataset.model_validate(transport_raw)
    cost_assumptions = CostAssumptionsDataset.model_validate(assumptions_raw)

    _ensure_unique([c.city_id for c in cities], "city_id")
    _ensure_unique([h.record_id for h in hotels], "hotel record_id")
    _ensure_unique([a.record_id for a in attractions], "attraction record_id")
    _ensure_unique([r.route_id for r in routes], "route_id")
    _ensure_unique([t.record_id for t in transport_options.train_routes], "train record_id")
    _ensure_unique([p.record_id for p in transport_options.per_km_rates], "rate record_id")
    _ensure_unique([f.record_id for f in transport_options.flight_routes], "flight record_id")

    valid_city_ids = {c.city_id for c in cities}
    for h in hotels:
        if h.city_id not in valid_city_ids:
            raise ValueError(f"Hotel {h.record_id} references unknown city_id '{h.city_id}'")
    for a in attractions:
        if a.city_id not in valid_city_ids:
            raise ValueError(f"Attraction {a.record_id} references unknown city_id '{a.city_id}'")
    for r in routes:
        if r.origin_city_id not in valid_city_ids or r.destination_city_id not in valid_city_ids:
            raise ValueError(f"Route {r.route_id} references unknown city_id")

    validate_cost_assumptions_plausibility(cost_assumptions, valid_city_ids)

    return TripCatalog(
        cities=tuple(cities),
        hotels=tuple(hotels),
        attractions=tuple(attractions),
        routes=tuple(routes),
        transport_options=transport_options,
        cost_assumptions=cost_assumptions,
    )


# Plausible Indian domestic INR bounds per tier (Phase B guardrail)
TIER_PLAUSIBILITY_BOUNDS_INR: dict[str, dict[str, tuple[Decimal, Decimal]]] = {
    "budget": {
        "room_night_inr": (Decimal("400.00"), Decimal("2500.00")),
        "food_per_day_inr": (Decimal("200.00"), Decimal("900.00")),
        "local_transit_per_day_inr": (Decimal("100.00"), Decimal("600.00")),
    },
    "midrange": {
        "room_night_inr": (Decimal("1200.00"), Decimal("5000.00")),
        "food_per_day_inr": (Decimal("350.00"), Decimal("1400.00")),
        "local_transit_per_day_inr": (Decimal("200.00"), Decimal("1000.00")),
    },
    "comfort": {
        "room_night_inr": (Decimal("3000.00"), Decimal("15000.00")),
        "food_per_day_inr": (Decimal("700.00"), Decimal("3000.00")),
        "local_transit_per_day_inr": (Decimal("400.00"), Decimal("2000.00")),
    },
}


def validate_cost_assumptions_plausibility(
    cost_assumptions: CostAssumptionsDataset,
    valid_city_ids: set[str],
) -> None:
    """Ensure every supported city and tier has plausible Indian INR cost assumptions."""
    if not cost_assumptions.by_city:
        raise ValueError("cost_assumptions.by_city must cover all supported cities")

    missing_cities = sorted(valid_city_ids - set(cost_assumptions.by_city.keys()))
    if missing_cities:
        raise ValueError(f"cost_assumptions.by_city missing cities: {missing_cities}")

    for city_id in sorted(valid_city_ids):
        tier_map = cost_assumptions.by_city[city_id]
        for tier in ("budget", "midrange", "comfort"):
            entry = tier_map.get(tier)
            if entry is None:
                raise ValueError(f"cost_assumptions.by_city['{city_id}'] missing tier '{tier}'")
            bounds = TIER_PLAUSIBILITY_BOUNDS_INR[tier]
            for field_name, (low, high) in bounds.items():
                val: Decimal = getattr(entry, field_name)
                if not (low <= val <= high):
                    raise ValueError(
                        f"Plausibility check failed: {city_id}.{tier}.{field_name}={val} INR "
                        f"is outside plausible Indian bounds [{low}, {high}]"
                    )
        # Monotonicity across tiers within each city
        if not (
            tier_map["budget"].room_night_inr
            < tier_map["midrange"].room_night_inr
            < tier_map["comfort"].room_night_inr
        ):
            raise ValueError(
                f"Plausibility check failed: {city_id} room_night_inr must increase with tier"
            )
        if not (
            tier_map["budget"].food_per_day_inr
            < tier_map["midrange"].food_per_day_inr
            < tier_map["comfort"].food_per_day_inr
        ):
            raise ValueError(
                f"Plausibility check failed: {city_id} food_per_day_inr must increase with tier"
            )

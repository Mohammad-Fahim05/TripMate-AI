"""Offline JSON catalog loader and validator (zero network calls)."""

import json
from dataclasses import dataclass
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
        return None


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

    return TripCatalog(
        cities=tuple(cities),
        hotels=tuple(hotels),
        attractions=tuple(attractions),
        routes=tuple(routes),
        transport_options=transport_options,
        cost_assumptions=cost_assumptions,
    )

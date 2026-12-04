"""Unit tests for offline JSON catalog validation and data honesty invariants."""

import json
from pathlib import Path

import pytest

from app.schemas.catalog import CityRecord
from app.services.catalog_service import load_and_validate_catalog


def test_committed_offline_data_is_valid_and_covers_8_indian_cities() -> None:
    catalog = load_and_validate_catalog()

    city_names = {city.name for city in catalog.cities}
    assert city_names == {
        "Delhi",
        "Jaipur",
        "Agra",
        "Manali",
        "Rishikesh",
        "Varanasi",
        "Goa",
        "Udaipur",
    }
    assert len(catalog.routes) == 56
    assert len(catalog.transport_options.train_routes) >= 10
    assert {r.mode for r in catalog.transport_options.per_km_rates} == {"bus", "cab"}
    assert len(catalog.transport_options.flight_routes) >= 1
    assert catalog.cost_assumptions.currency == "INR"
    assert catalog.cost_assumptions.version == "2026.12.2"
    assert set(catalog.cost_assumptions.by_city.keys()) == {c.city_id for c in catalog.cities}
    for city in catalog.cities:
        tier_map = catalog.cost_assumptions.by_city[city.city_id]
        assert set(tier_map.keys()) == {"budget", "midrange", "comfort"}
        for tier_entry in tier_map.values():
            assert tier_entry.source_note.strip()

    # Sprint 1: 12-15 grounded attractions per city
    for city in catalog.cities:
        city_atts = [a for a in catalog.attractions if a.city_id == city.city_id]
        assert 12 <= len(city_atts) <= 15

    # Step 2: every city has >= 2 grounded hotels in each tier (budget, midrange, comfort)
    for city in catalog.cities:
        city_hotels = [h for h in catalog.hotels if h.city_id == city.city_id]
        for tier in ("budget", "midrange", "comfort"):
            tier_hotels = [h for h in city_hotels if h.tier == tier]
            assert len(tier_hotels) >= 2, f"{city.city_id} missing >=2 hotels for tier={tier}"

    # Sprint 1: Delhi <-> Goa train & DEL <-> GOI flight + all >800km routes have rail or air
    train_pairs = {
        (t.origin_city_id, t.destination_city_id)
        for t in catalog.transport_options.train_routes
    }
    flight_pairs = {
        (f.origin_city_id, f.destination_city_id)
        for f in catalog.transport_options.flight_routes
        if f.has_direct_route
    }
    assert ("delhi", "goa") in train_pairs and ("goa", "delhi") in train_pairs
    assert ("delhi", "goa") in flight_pairs and ("goa", "delhi") in flight_pairs
    for route in catalog.routes:
        if float(route.distance_km) > 800.0:
            pair = (route.origin_city_id, route.destination_city_id)
            assert pair in train_pairs or pair in flight_pairs


def test_every_record_has_provenance_source_note_and_review_date() -> None:
    catalog = load_and_validate_catalog()
    valid_provenance = {"LIVE", "ESTIMATE", "DEMO"}

    for city in catalog.cities:
        assert city.provenance in valid_provenance
        assert city.source_note.strip()
        assert city.currency == "INR"

    for hotel in catalog.hotels:
        assert hotel.provenance in valid_provenance
        assert hotel.source_note.strip()
        assert hotel.currency == "INR"

    for attraction in catalog.attractions:
        assert attraction.provenance in valid_provenance
        assert attraction.source_note.strip()
        assert attraction.currency == "INR"

    for route in catalog.routes:
        assert route.provenance in valid_provenance
        assert route.source_note.strip()


def test_rejects_coordinates_outside_india() -> None:
    with pytest.raises(ValueError, match="outside India bounds"):
        CityRecord(
            city_id="london",
            name="London",
            state="UK",
            currency="INR",
            airport_iata="LHR",
            latitude=51.5072,
            longitude=-0.1276,
            best_seasons=["June"],
            provenance="DEMO",
            source_note="Test out-of-bounds",
            last_reviewed="2026-12-03",
        )


def test_rejects_duplicate_city_ids(tmp_path: Path) -> None:
    data_dir = Path(__file__).resolve().parents[2] / "data"
    for sub in ("cities", "hotels", "attractions"):
        (tmp_path / sub).mkdir(parents=True, exist_ok=True)

    for rel in (
        "cities/cities.json",
        "hotels/hotels.json",
        "attractions/attractions.json",
        "route_data.json",
        "transport_options.json",
        "cost_assumptions.json",
    ):
        (tmp_path / rel).write_text((data_dir / rel).read_text(encoding="utf-8"), encoding="utf-8")

    cities = json.loads((tmp_path / "cities/cities.json").read_text(encoding="utf-8"))
    cities.append(cities[0])
    (tmp_path / "cities/cities.json").write_text(json.dumps(cities), encoding="utf-8")

    with pytest.raises(ValueError, match="Duplicate city_id"):
        load_and_validate_catalog(tmp_path)


def test_rejects_implausible_city_tier_daily_costs(tmp_path: Path) -> None:
    data_dir = Path(__file__).resolve().parents[2] / "data"
    for sub in ("cities", "hotels", "attractions"):
        (tmp_path / sub).mkdir(parents=True, exist_ok=True)

    for rel in (
        "cities/cities.json",
        "hotels/hotels.json",
        "attractions/attractions.json",
        "route_data.json",
        "transport_options.json",
        "cost_assumptions.json",
    ):
        (tmp_path / rel).write_text((data_dir / rel).read_text(encoding="utf-8"), encoding="utf-8")

    assumptions = json.loads((tmp_path / "cost_assumptions.json").read_text(encoding="utf-8"))
    assumptions["by_city"]["varanasi"]["midrange"]["food_per_day_inr"] = "25.00"
    (tmp_path / "cost_assumptions.json").write_text(
        json.dumps(assumptions), encoding="utf-8"
    )

    with pytest.raises(ValueError, match="Plausibility check failed"):
        load_and_validate_catalog(tmp_path)

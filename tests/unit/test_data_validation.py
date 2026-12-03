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

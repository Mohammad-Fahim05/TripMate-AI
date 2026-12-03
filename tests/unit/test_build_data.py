"""Unit tests for scripts/build_data.py using mocked HTTP transports (offline)."""

import json
from decimal import Decimal
from pathlib import Path

import httpx
from scripts.build_data import (
    USER_AGENT,
    NominatimClient,
    build_datasets,
    fetch_osrm_route,
    haversine_road_estimate,
    parse_openflights_routes,
)

from app.services.catalog_service import load_and_validate_catalog


def test_haversine_road_estimate_applies_1_3_multiplier() -> None:
    dist_km, dur_min = haversine_road_estimate(28.6139, 77.2090, 26.9124, 75.7873)
    assert dist_km > Decimal("250.0")
    assert dur_min > 180


def test_nominatim_client_uses_user_agent_and_local_cache(tmp_path: Path) -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.headers.get("User-Agent", ""))
        return httpx.Response(200, json=[{"lat": "26.9124", "lon": "75.7873"}])

    cache_path = tmp_path / "nominatim_cache.json"
    nominatim = NominatimClient(cache_path=cache_path)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        first = nominatim.geocode("Jaipur, Rajasthan, India", client=client)
        second = nominatim.geocode("Jaipur, Rajasthan, India", client=client)

    assert first == (26.9124, 75.7873)
    assert second == (26.9124, 75.7873)
    assert len(calls) == 1
    assert calls[0] == USER_AGENT
    assert cache_path.exists()


def test_osrm_falls_back_to_haversine_on_error() -> None:
    def failing_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"code": "Error"})

    with httpx.Client(transport=httpx.MockTransport(failing_handler)) as client:
        dist_km, dur_min, source = fetch_osrm_route(
            28.6139, 77.2090, 27.1767, 78.0081, client=client
        )

    assert source == "haversine_1.3_fallback"
    assert dist_km > Decimal("150.0")
    assert dur_min > 60


def test_parse_openflights_routes_extracts_iata_pairs() -> None:
    sample_csv = "AI,214,DEL,3093,GOI,3043,,0,320\n6E,300,JAI,3050,UDR,3099,,0,320\n"
    pairs = parse_openflights_routes(sample_csv)
    assert ("DEL", "GOI") in pairs
    assert ("JAI", "UDR") in pairs


def test_build_datasets_seed_produces_valid_catalog(tmp_path: Path) -> None:
    root_data = Path(__file__).resolve().parents[2] / "data"
    (tmp_path / "cost_assumptions.json").write_text(
        (root_data / "cost_assumptions.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    counts = build_datasets(mode="seed", data_dir=tmp_path)
    assert counts["cities"] == 8
    assert counts["routes"] == 56

    catalog = load_and_validate_catalog(tmp_path)
    assert len(catalog.cities) == 8
    raw_routes = json.loads((tmp_path / "route_data.json").read_text(encoding="utf-8"))
    assert len(raw_routes) == 56

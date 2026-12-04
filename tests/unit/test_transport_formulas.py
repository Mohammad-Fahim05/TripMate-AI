"""Unit tests for DistanceProvider (OSRM + cached_routes + Haversine) & rates.json formulas."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import httpx
from alembic.config import Config

from alembic import command
from app.agents.distance_provider import DistanceProvider, haversine_km
from app.agents.transport_provider import (
    LocalTransportProvider,
    apply_transport_policy,
    load_rates_card,
)
from app.core.decimal_utils import quantize_inr
from app.services.catalog_service import load_and_validate_catalog


def _prepare_migrated_db(tmp_path: Path, name: str = "distance.db") -> Path:
    db_path = tmp_path / name
    alembic_ini = Path(__file__).resolve().parents[2] / "backend" / "alembic.ini"
    cfg = Config(str(alembic_ini))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(cfg, "head")
    return db_path


def test_distance_provider_osrm_cache_and_haversine_fallback(tmp_path: Path) -> None:
    from app.db.session import create_session_factory, create_sqlite_engine

    db_path = _prepare_migrated_db(tmp_path)
    session_factory = create_session_factory(create_sqlite_engine(str(db_path)))

    calls = 0

    def osrm_ok_handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert "overview=false" in str(request.url)
        return httpx.Response(
            200,
            json={"routes": [{"distance": 882400.0, "duration": 50400.0}]},
        )

    with httpx.Client(transport=httpx.MockTransport(osrm_ok_handler)) as client:
        dp = DistanceProvider(session_factory=session_factory, http_client=client)
        first = dp.get_distance(
            origin_city_id="delhi",
            destination_city_id="varanasi",
            origin_lat=28.6139,
            origin_lng=77.2090,
            dest_lat=25.3176,
            dest_lng=82.9739,
        )
        assert first.distance_source == "osrm"
        assert first.distance_km == Decimal("882.4")
        assert first.duration_minutes == 840
        assert first.from_cache is False
        assert calls == 1

        # Second call hits cached_routes SQLite table with zero HTTP calls
        second = dp.get_distance(
            origin_city_id="delhi",
            destination_city_id="varanasi",
            origin_lat=28.6139,
            origin_lng=77.2090,
            dest_lat=25.3176,
            dest_lng=82.9739,
        )
        assert second.from_cache is True
        assert second.distance_km == Decimal("882.4")
        assert calls == 1

    # Timeout / unavailable OSRM falls back cleanly to Haversine * 1.25
    def osrm_timeout_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("osrm unreachable")

    with httpx.Client(transport=httpx.MockTransport(osrm_timeout_handler)) as client:
        dp_fb = DistanceProvider(session_factory=session_factory, http_client=client)
        fb = dp_fb.get_distance(
            origin_city_id="delhi",
            destination_city_id="jaipur",
            origin_lat=28.6139,
            origin_lng=77.2090,
            dest_lat=26.9124,
            dest_lng=75.7873,
        )
        expected_km = Decimal(
            str(round(haversine_km(28.6139, 77.2090, 26.9124, 75.7873) * 1.25, 1))
        )
        assert fb.distance_source == "haversine_1.25_fallback"
        assert fb.distance_km == expected_km


def test_decimal_formula_fares_from_rates_json_and_policy_exclusions(tmp_path: Path) -> None:
    from app.db.session import create_session_factory, create_sqlite_engine

    db_path = _prepare_migrated_db(tmp_path, "formulas.db")
    session_factory = create_session_factory(create_sqlite_engine(str(db_path)))
    catalog = load_and_validate_catalog()
    rates = load_rates_card()

    def osrm_handler(_request: httpx.Request) -> httpx.Response:
        # Fixed 882.0 km driving corridor (e.g., Delhi -> Varanasi / Goa corridor > 800 km)
        return httpx.Response(
            200,
            json={"routes": [{"distance": 882000.0, "duration": 52920.0}]},
        )

    with httpx.Client(transport=httpx.MockTransport(osrm_handler)) as client:
        dp = DistanceProvider(session_factory=session_factory, http_client=client)
        provider = LocalTransportProvider(distance_provider=dp, rates_card=rates)
        options = provider.get_options(
            origin_city_id="delhi",
            destination_city_id="varanasi",
            num_travelers=2,
            catalog=catalog,
        )

    by_mode = {opt.mode: opt for opt in options}
    dist = Decimal("882.0")

    # Train 3AC exact Decimal math: 2 pax * round_trip(2) * (882.0 * 1.65)
    expected_train_rt = quantize_inr(dist * rates.train.three_ac_per_km_inr) * Decimal("4")
    expected_train_min = quantize_inr(dist * rates.train.sl_per_km_inr) * Decimal("4")
    expected_train_max = quantize_inr(dist * rates.train.two_ac_per_km_inr) * Decimal("4")
    assert by_mode["train"].round_trip_group_fare_inr == expected_train_rt
    assert by_mode["train"].min_round_trip_inr == expected_train_min
    assert by_mode["train"].max_round_trip_inr == expected_train_max
    assert by_mode["train"].fare_provenance == "ESTIMATE"
    assert "882 km via OSRM" in by_mode["train"].rationale
    assert "3AC" in by_mode["train"].rationale

    # Cab includes tolls and single 4-pax vehicle rounding
    expected_cab_one_way = quantize_inr(
        dist * (rates.cab.hatchback_sedan_per_km_inr + rates.cab.toll_per_km_inr)
    )
    assert by_mode["cab"].round_trip_group_fare_inr == quantize_inr(
        expected_cab_one_way * Decimal("2")
    )

    # Flight uses medium band (600-1200 km) range
    assert by_mode["flight"].min_round_trip_inr == quantize_inr(
        rates.flight.medium_band.min_round_trip_per_pax_inr * Decimal("2")
    )
    assert by_mode["flight"].max_round_trip_inr == quantize_inr(
        rates.flight.medium_band.max_round_trip_per_pax_inr * Decimal("2")
    )

    # > 800 km excludes bus and cab automatically unless explicitly restricted
    filtered_long, warnings, _ = apply_transport_policy(
        options=options,
        distance_km=dist,
        allowed_modes={"train", "bus", "cab", "flight"},
        origin_name="Delhi",
        destination_name="Varanasi",
    )
    assert {o.mode for o in filtered_long} == {"train", "flight"}
    assert warnings

    # < 250 km excludes flight automatically unless flight-only
    filtered_short, _, _ = apply_transport_policy(
        options=options,
        distance_km=Decimal("220.0"),
        allowed_modes={"train", "bus", "cab", "flight"},
        origin_name="Delhi",
        destination_name="Agra",
    )
    assert "flight" not in {o.mode for o in filtered_short}

    flight_only_short, _, _ = apply_transport_policy(
        options=options,
        distance_km=Decimal("220.0"),
        allowed_modes={"flight"},
        origin_name="Delhi",
        destination_name="Agra",
    )
    assert [o.mode for o in flight_only_short] == ["flight"]

"""Unit tests for Phase 4 reliability hardening and Phase 6 fallback/RailRadar adapter."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.agents.distance_provider import DistanceProvider
from app.agents.place_provider import (
    OVERPASS_INTERPRETER_URL,
    OVERPASS_MIRROR_URL,
    PlaceProvider,
)
from app.core.config import Settings
from app.core.provider_health import acquire_outbound_slot, get_provider_health_registry
from app.db.base import Base
from app.main import create_app
from app.models.entities import CachedRailScheduleModel
from app.services.catalog_service import load_and_validate_catalog
from app.services.railradar_provider import RailRadarProvider
from app.services.transport_provider import LocalTransportProvider, load_rates_card


def _make_session_factory(tmp_path: Path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'phase4_test.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def test_overpass_mirror_failover_and_health_timestamp(tmp_path: Path) -> None:
    registry = get_provider_health_registry()
    registry.reset()
    catalog = load_and_validate_catalog(Path("data"))
    session_factory = _make_session_factory(tmp_path)

    seen_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        seen_urls.append(url)
        if "nominatim" in url:
            return httpx.Response(
                200,
                json=[
                    {
                        "lat": "26.2389",
                        "lon": "73.0243",
                        "name": "Jodhpur",
                        "address": {"city": "Jodhpur", "state": "Rajasthan"},
                    }
                ],
            )
        if url.startswith(OVERPASS_INTERPRETER_URL):
            return httpx.Response(429, text="rate limited")
        if url.startswith(OVERPASS_MIRROR_URL):
            return httpx.Response(
                200,
                json={
                    "elements": [
                        {
                            "type": "node",
                            "id": 9101,
                            "lat": 26.2981,
                            "lon": 73.0189,
                            "tags": {"name": "Mehrangarh Fort", "tourism": "monument"},
                        },
                        {
                            "type": "node",
                            "id": 9201,
                            "lat": 26.2920,
                            "lon": 73.0210,
                            "tags": {"name": "Blue City Guesthouse", "tourism": "guest_house"},
                        },
                    ]
                },
            )
        return httpx.Response(500)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        provider = PlaceProvider(
            catalog=catalog,
            session_factory=session_factory,
            http_client=client,
            min_nominatim_interval_seconds=0.0,
        )
        resolved = provider.resolve_city("Jodhpur")

    assert resolved.source == "osm"
    assert any(u.startswith(OVERPASS_INTERPRETER_URL) for u in seen_urls)
    assert any(u.startswith(OVERPASS_MIRROR_URL) for u in seen_urls)
    assert any(a.name == "Mehrangarh Fort" for a in resolved.attractions)
    assert any(h.name == "Blue City Guesthouse" for h in resolved.hotels)

    snap = registry.snapshot()
    assert snap["nominatim_overpass"]["status"] == "ok"
    assert snap["nominatim_overpass"]["last_success_at"] != "not_called_yet"


def test_overpass_timeout_fails_over_to_mirror(tmp_path: Path) -> None:
    catalog = load_and_validate_catalog(Path("data"))
    session_factory = _make_session_factory(tmp_path)

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "nominatim" in url:
            return httpx.Response(
                200,
                json=[
                    {
                        "lat": "9.9312",
                        "lon": "76.2673",
                        "name": "Kochi",
                        "address": {"city": "Kochi", "state": "Kerala"},
                    }
                ],
            )
        if url.startswith(OVERPASS_INTERPRETER_URL):
            raise httpx.ReadTimeout("primary timeout", request=request)
        return httpx.Response(
            200,
            json={
                "elements": [
                    {
                        "type": "node",
                        "id": 9301,
                        "lat": 9.9658,
                        "lon": 76.2421,
                        "tags": {"name": "Fort Kochi Beach", "tourism": "viewpoint"},
                    }
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        provider = PlaceProvider(
            catalog=catalog,
            session_factory=session_factory,
            http_client=client,
            min_nominatim_interval_seconds=0.0,
        )
        resolved = provider.resolve_city("Kochi")

    assert resolved.source == "osm"
    assert any(a.name == "Fort Kochi Beach" for a in resolved.attractions)


def test_distance_fallback_tags_approximate_road_distance(tmp_path: Path) -> None:
    registry = get_provider_health_registry()
    registry.reset()
    catalog = load_and_validate_catalog(Path("data"))
    session_factory = _make_session_factory(tmp_path)
    rates = load_rates_card()

    def failing_osrm(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="osrm unavailable")

    with httpx.Client(transport=httpx.MockTransport(failing_osrm)) as client:
        dp = DistanceProvider(
            session_factory=session_factory,
            http_client=client,
            allow_live_network=True,
        )
        provider = LocalTransportProvider(distance_provider=dp, rates_card=rates)
        options = provider.get_options(
            origin_city_id="delhi",
            destination_city_id="jaipur",
            num_travelers=2,
            catalog=catalog,
        )

    assert len(options) >= 2
    assert all(opt.distance_source == "haversine_1.25_fallback" for opt in options)
    assert all(opt.distance_is_approximate is True for opt in options)
    assert any("approx. road distance" in opt.rationale for opt in options)
    assert registry.snapshot()["osrm"]["status"] == "degraded"


def test_railradar_24h_sqlite_cache_and_silent_fallback(tmp_path: Path) -> None:
    registry = get_provider_health_registry()
    registry.reset()
    catalog = load_and_validate_catalog(Path("data"))
    session_factory = _make_session_factory(tmp_path)
    rates = load_rates_card()

    def osrm_ok(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"routes": [{"distance": 305000.0, "duration": 18000.0}]})

    # 1. Unset key -> 0 HTTP requests, formula duration + ESTIMATE provenance
    with httpx.Client(transport=httpx.MockTransport(osrm_ok)) as osrm_client:
        dp = DistanceProvider(
            session_factory=session_factory, http_client=osrm_client, allow_live_network=True
        )
        rr_none = RailRadarProvider(api_key=None, session_factory=session_factory)
        tp_unset = LocalTransportProvider(
            distance_provider=dp, rates_card=rates, railradar_provider=rr_none
        )
        opts_unset = tp_unset.get_options(
            origin_city_id="delhi",
            destination_city_id="jaipur",
            num_travelers=2,
            catalog=catalog,
        )
    train_unset = next(o for o in opts_unset if o.mode == "train")
    assert train_unset.schedule_provenance == "ESTIMATE"
    assert train_unset.fare_provenance == "ESTIMATE"

    # 2. Configured key -> calls HTTP once, caches 24h in SQLite, preserves Decimal slab fare
    rail_calls = 0

    def rail_handler(request: httpx.Request) -> httpx.Response:
        nonlocal rail_calls
        rail_calls += 1
        return httpx.Response(
            200,
            json={
                "trains": [
                    {
                        "train_number": "12015",
                        "train_name": "Ajmer Shatabdi",
                        "duration": "04:15",
                    }
                ]
            },
        )

    with (
        httpx.Client(transport=httpx.MockTransport(osrm_ok)) as osrm_client,
        httpx.Client(transport=httpx.MockTransport(rail_handler)) as rail_client,
    ):
        dp = DistanceProvider(
            session_factory=session_factory, http_client=osrm_client, allow_live_network=True
        )
        rr_live = RailRadarProvider(
            api_key="test-rr-key",
            session_factory=session_factory,
            http_client=rail_client,
        )
        tp_live = LocalTransportProvider(
            distance_provider=dp, rates_card=rates, railradar_provider=rr_live
        )
        opts_first = tp_live.get_options(
            origin_city_id="delhi",
            destination_city_id="jaipur",
            num_travelers=2,
            catalog=catalog,
        )
        opts_cached = tp_live.get_options(
            origin_city_id="delhi",
            destination_city_id="jaipur",
            num_travelers=2,
            catalog=catalog,
        )

    assert rail_calls == 1
    train_first = next(o for o in opts_first if o.mode == "train")
    train_cached = next(o for o in opts_cached if o.mode == "train")
    assert train_first.duration_minutes == 255
    assert train_cached.duration_minutes == 255
    assert train_first.schedule_provenance == "LIVE"
    assert train_first.fare_provenance == "ESTIMATE"
    assert train_first.round_trip_group_fare_inr == train_unset.round_trip_group_fare_inr
    assert "Ajmer Shatabdi" in train_first.label
    assert registry.snapshot()["railradar"]["status"] == "ok"

    # 3. Expired cache + failing upstream -> silent fallback to formula without raising
    with session_factory() as db:
        row = db.get(CachedRailScheduleModel, "delhi__jaipur")
        assert row is not None
        row.fetched_at = datetime.now(UTC) - timedelta(hours=25)
        db.commit()

    def rail_fail(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="down")

    with (
        httpx.Client(transport=httpx.MockTransport(osrm_ok)) as osrm_client,
        httpx.Client(transport=httpx.MockTransport(rail_fail)) as fail_client,
    ):
        dp = DistanceProvider(
            session_factory=session_factory, http_client=osrm_client, allow_live_network=True
        )
        rr_fail = RailRadarProvider(
            api_key="test-rr-key",
            session_factory=session_factory,
            http_client=fail_client,
        )
        tp_fail = LocalTransportProvider(
            distance_provider=dp, rates_card=rates, railradar_provider=rr_fail
        )
        opts_fb = tp_fail.get_options(
            origin_city_id="delhi",
            destination_city_id="jaipur",
            num_travelers=2,
            catalog=catalog,
        )
    train_fb = next(o for o in opts_fb if o.mode == "train")
    assert train_fb.schedule_provenance == "ESTIMATE"
    assert train_fb.round_trip_group_fare_inr == train_unset.round_trip_group_fare_inr
    assert registry.snapshot()["railradar"]["status"] == "degraded"


def test_offline_fallback_sets_catalog_and_health_providers(tmp_path: Path) -> None:
    registry = get_provider_health_registry()
    registry.reset()
    catalog = load_and_validate_catalog(Path("data"))
    session_factory = _make_session_factory(tmp_path)

    provider = PlaceProvider(
        catalog=catalog,
        session_factory=session_factory,
        allow_live_network=False,
    )
    fallback_cat = provider.build_catalog_for_queries("Delhi", "Mysuru")
    assert any("verified catalog fallback" in n for n in fallback_cat.data_notices)

    with acquire_outbound_slot():
        registry.record_success("open_meteo")

    app = create_app(Settings(_env_file=None))  # type: ignore[call-arg]
    client = TestClient(app)
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    providers = resp.json()["providers"]
    assert providers["open_meteo"]["status"] == "ok"
    assert providers["open_meteo"]["last_success_at"] != "not_called_yet"
    assert providers["railradar"]["last_success_at"] == "not_called_yet"

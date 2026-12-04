"""Unit and API tests for dynamic PlaceProvider (curated priority, SQLite cache, OSM mock)."""

from __future__ import annotations

import json
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import httpx
from alembic.config import Config
from fastapi.testclient import TestClient

from alembic import command
from app.agents.place_provider import OSM_USER_AGENT, PlaceProvider
from app.core.config import Settings
from app.db.session import create_session_factory, create_sqlite_engine
from app.main import create_app
from app.models.entities import CachedCityCatalog, utc_now
from app.services.catalog_service import load_and_validate_catalog


def _prepare_migrated_db(tmp_path: Path, name: str = "place_provider.db") -> Path:
    db_path = tmp_path / name
    alembic_ini = Path(__file__).resolve().parents[2] / "backend" / "alembic.ini"
    cfg = Config(str(alembic_ini))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(cfg, "head")
    return db_path


def _bootstrap_session(client: TestClient) -> str:
    csrf = str(client.get("/api/v1/csrf").json()["csrf_token"])
    sess = client.post("/api/v1/sessions", headers={"X-CSRF-Token": csrf})
    assert sess.status_code == 201
    return str(sess.json()["csrf_token"])


def test_curated_city_priority_without_http_or_cache(tmp_path: Path) -> None:
    catalog = load_and_validate_catalog()
    db_path = _prepare_migrated_db(tmp_path, "curated.db")
    session_factory = create_session_factory(create_sqlite_engine(str(db_path)))

    def fail_if_called(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("HTTP must not be called for curated cities")

    with httpx.Client(transport=httpx.MockTransport(fail_if_called)) as client:
        provider = PlaceProvider(
            catalog=catalog,
            session_factory=session_factory,
            http_client=client,
            min_nominatim_interval_seconds=0.0,
        )
        jaipur = provider.resolve_city("  Jaipur ")
        delhi = provider.resolve_city("delhi")

    assert jaipur.is_verified is True
    assert jaipur.source == "curated"
    assert jaipur.city.city_id == "jaipur"
    assert len(jaipur.hotels) >= 6
    assert len(jaipur.attractions) >= 10

    assert delhi.is_verified is True
    assert delhi.source == "curated"
    assert delhi.city.city_id == "delhi"


def test_sqlite_cache_hit_and_30_day_ttl_expiry(tmp_path: Path) -> None:
    catalog = load_and_validate_catalog()
    db_path = _prepare_migrated_db(tmp_path, "cache.db")
    session_factory = create_session_factory(create_sqlite_engine(str(db_path)))

    fresh_hotels = json.dumps(
        [
            {
                "record_id": "osm_node_9001",
                "city_id": "shimla",
                "name": "Mall Road Stay",
                "category": "hotel",
                "tier": "midrange",
                "neighborhood": "Mall Road",
                "nightly_rate_inr": "2800.00",
                "currency": "INR",
                "max_guests": 2,
                "latitude": 31.1048,
                "longitude": 77.1734,
                "amenities": ["WiFi"],
                "provenance": "OSM_ESTIMATE",
                "source_note": "Cached OSM stay",
                "last_reviewed": "2026-12-01",
            }
        ]
    )
    fresh_attractions = json.dumps(
        [
            {
                "record_id": "osm_node_9002",
                "city_id": "shimla",
                "name": "Jakhoo Ridge Temple",
                "category": "heritage",
                "neighborhood": "Jakhoo",
                "entry_fee_inr": "0.00",
                "currency": "INR",
                "typical_duration_hours": "2.0",
                "closed_days": [],
                "latitude": 31.1008,
                "longitude": 77.1846,
                "provenance": "OSM_ESTIMATE",
                "source_note": "Cached OSM sight",
                "last_reviewed": "2026-12-01",
            }
        ]
    )

    with session_factory() as db:
        db.add(
            CachedCityCatalog(
                city_slug="shimla",
                city_name="Shimla",
                state="Himachal Pradesh",
                lat=31.1048,
                lng=77.1734,
                country_code="in",
                is_verified=False,
                attractions_json=fresh_attractions,
                hotels_json=fresh_hotels,
                fetched_at=utc_now() - timedelta(days=2),
            )
        )
        # Expired cache (> 30 days) for Kochi should trigger live OSM fetch
        db.add(
            CachedCityCatalog(
                city_slug="kochi",
                city_name="Kochi",
                state="Kerala",
                lat=9.9312,
                lng=76.2673,
                country_code="in",
                is_verified=False,
                attractions_json=fresh_attractions.replace("shimla", "kochi"),
                hotels_json=fresh_hotels.replace("shimla", "kochi"),
                fetched_at=utc_now() - timedelta(days=35),
            )
        )
        db.commit()

    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if "nominatim.openstreetmap.org" in str(request.url):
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
        return httpx.Response(
            200,
            json={
                "elements": [
                    {
                        "type": "node",
                        "id": 7701,
                        "lat": 9.9658,
                        "lon": 76.2421,
                        "tags": {"name": "Fort Kochi Beach", "tourism": "viewpoint"},
                    },
                    {
                        "type": "node",
                        "id": 7702,
                        "lat": 9.9670,
                        "lon": 76.2430,
                        "tags": {"name": "Backwater Hostel", "tourism": "hostel"},
                    },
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
        shimla = provider.resolve_city("Shimla")
        assert shimla.source == "cache"
        assert calls == []

        kochi = provider.resolve_city("Kochi")
        assert kochi.source == "osm"
        assert len(calls) == 2


def test_nominatim_overpass_normalization_caching_and_timeout_fallback(tmp_path: Path) -> None:
    catalog = load_and_validate_catalog()
    db_path = _prepare_migrated_db(tmp_path, "osm.db")
    session_factory = create_session_factory(create_sqlite_engine(str(db_path)))

    seen_headers: list[str] = []
    request_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal request_count
        request_count += 1
        seen_headers.append(request.headers.get("User-Agent", ""))
        url = str(request.url)
        if "nominatim.openstreetmap.org" in url:
            if "Bengaluru" in url:
                raise httpx.ReadTimeout("nominatim timed out")
            return httpx.Response(
                200,
                json=[
                    {
                        "lat": "19.0760",
                        "lon": "72.8777",
                        "name": "Mumbai",
                        "address": {"city": "Mumbai", "state": "Maharashtra"},
                    }
                ],
            )
        return httpx.Response(
            200,
            json={
                "elements": [
                    {
                        "type": "node",
                        "id": 1001,
                        "lat": 18.9220,
                        "lon": 72.8347,
                        "tags": {"name": "Gateway of India", "tourism": "monument"},
                    },
                    {
                        "type": "way",
                        "id": 2002,
                        "center": {"lat": 18.9269, "lon": 72.8325},
                        "tags": {"name": "CSMVS Museum", "tourism": "museum"},
                    },
                    {
                        "type": "node",
                        "id": 3003,
                        "lat": 18.9217,
                        "lon": 72.8330,
                        "tags": {"name": "Taj Mahal Palace", "tourism": "hotel", "stars": "5"},
                    },
                    {
                        "type": "node",
                        "id": 3004,
                        "lat": 18.9300,
                        "lon": 72.8310,
                        "tags": {"name": "Colaba Backpackers", "tourism": "hostel"},
                    },
                    {
                        "type": "node",
                        "id": 3005,
                        "lat": 19.0600,
                        "lon": 72.8650,
                        "tags": {"name": "Bandra Residency", "tourism": "hotel", "stars": "3"},
                    },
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
        mumbai = provider.resolve_city("Mumbai")
        assert mumbai.source == "osm"
        assert mumbai.is_verified is False
        assert seen_headers[0] == OSM_USER_AGENT
        assert any(a.record_id == "osm_node_1001" for a in mumbai.attractions)
        assert any(a.record_id == "osm_way_2002" for a in mumbai.attractions)
        assert all(a.provenance == "OSM_ESTIMATE" for a in mumbai.attractions)

        by_id = {h.record_id: h for h in mumbai.hotels}
        assert by_id["osm_node_3003"].tier == "comfort"
        assert by_id["osm_node_3004"].tier == "budget"
        assert by_id["osm_node_3005"].tier == "midrange"
        assert by_id["osm_node_3003"].provenance == "OSM_ESTIMATE"

        # Second lookup hits SQLite cache with zero additional HTTP calls
        calls_before = request_count
        mumbai_cached = provider.resolve_city("Mumbai")
        assert mumbai_cached.source == "cache"
        assert request_count == calls_before

        # Timeout on known Indian city gracefully uses offline baseline fallback
        bengaluru = provider.resolve_city("Bengaluru")
        assert bengaluru.source == "fallback"
        assert len(bengaluru.hotels) >= 3
        assert len(bengaluru.attractions) >= 3


def test_dynamic_city_estimate_and_full_planning_pipeline(tmp_path: Path) -> None:
    db_path = _prepare_migrated_db(tmp_path, "dynamic_e2e.db")
    app = create_app(Settings(db_path=str(db_path), llm_provider="fake"))

    def osm_handler(request: httpx.Request) -> httpx.Response:
        if "nominatim.openstreetmap.org" in str(request.url):
            return httpx.Response(
                200,
                json=[
                    {
                        "lat": "19.0760",
                        "lon": "72.8777",
                        "name": "Mumbai",
                        "address": {"city": "Mumbai", "state": "Maharashtra"},
                    }
                ],
            )
        return httpx.Response(
            200,
            json={
                "elements": [
                    {
                        "type": "node",
                        "id": 1001,
                        "lat": 18.9220,
                        "lon": 72.8347,
                        "tags": {"name": "Gateway of India", "tourism": "monument"},
                    },
                    {
                        "type": "node",
                        "id": 1002,
                        "lat": 18.9430,
                        "lon": 72.8235,
                        "tags": {"name": "Marine Drive Promenade", "tourism": "viewpoint"},
                    },
                    {
                        "type": "node",
                        "id": 1003,
                        "lat": 18.9269,
                        "lon": 72.8325,
                        "tags": {"name": "Jehangir Art Gallery", "tourism": "museum"},
                    },
                    {
                        "type": "node",
                        "id": 2001,
                        "lat": 18.9210,
                        "lon": 72.8310,
                        "tags": {"name": "Fort Budget Hostel", "tourism": "hostel"},
                    },
                ]
            },
        )

    with (
        TestClient(app) as client,
        httpx.Client(transport=httpx.MockTransport(osm_handler)) as http,
    ):
        app.state.place_provider = PlaceProvider(
            catalog=app.state.catalog,
            session_factory=app.state.session_factory,
            http_client=http,
            min_nominatim_interval_seconds=0.0,
        )
        csrf = _bootstrap_session(client)

        est = client.get(
            "/api/v1/catalog/estimate",
            params={
                "origin_city": "Delhi",
                "destination_city": "Mumbai",
                "nights": 2,
                "travelers": 2,
                "budget_inr": "30000",
            },
        )
        assert est.status_code == 200
        assert est.json()["destination_city_id"] == "mumbai"
        assert Decimal(est.json()["cheapest_realistic_total_inr"]) > Decimal("0")

        submit = client.post(
            "/api/v1/plans",
            json={
                "origin_city": "Delhi",
                "destination_city": "Mumbai",
                "start_date": "2026-12-20",
                "end_date": "2026-12-22",
                "num_travelers": 2,
                "total_budget_inr": "30000",
                "stay_tier": "budget",
                "continue_anyway": True,
            },
            headers={"X-CSRF-Token": csrf},
        )
        assert submit.status_code == 202
        job = client.get(f"/api/v1/jobs/{submit.json()['job_id']}").json()
        assert job["status"] == "completed"
        plan = client.get(f"/api/v1/plans/{job['plan_id']}").json()["plan"]
        assert plan["destination_city_name"] == "Mumbai"
        assert plan["hotel"]["provenance"] == "OSM_ESTIMATE"
        assert len(plan["itinerary"]["days"]) == 2
        assert client.get("/api/v1/destinations/mumbai/attractions").status_code == 200

"""Unit & pipeline tests for live-API provider grounding (Geoapify/SerpApi/Open-Meteo)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import httpx
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from alembic import command
from app.core.config import Settings
from app.providers.geoapify import (
    GEOAPIFY_GEOCODE_URL,
    GEOAPIFY_PLACES_URL,
    GeoapifyProvider,
)
from app.providers.open_meteo import OpenMeteoProvider
from app.providers.serpapi import SERPAPI_SEARCH_URL, SerpApiProvider
from app.services.provider_pipeline import (
    resolve_city_catalog_via_geoapify,
    resolve_trip_grounding,
)


def _prepare_sf(tmp_path: Path, name: str = "pipeline.db"):
    db_path = tmp_path / name
    alembic_ini = Path(__file__).resolve().parents[2] / "backend" / "alembic.ini"
    cfg = Config(str(alembic_ini))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(cfg, "head")
    engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def test_resolve_trip_grounding_live_mocked_and_haversine_fallback(tmp_path: Path) -> None:
    sf = _prepare_sf(tmp_path)

    def geo_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.startswith(GEOAPIFY_GEOCODE_URL):
            q = request.url.params.get("text", "").lower()
            if "delhi" in q:
                return httpx.Response(
                    200,
                    json={
                        "results": [
                            {
                                "lat": 28.6139,
                                "lon": 77.2090,
                                "formatted": "New Delhi, Delhi, India",
                                "country_code": "in",
                            }
                        ]
                    },
                )
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "lat": 9.9312,
                            "lon": 76.2673,
                            "formatted": "Kochi, Kerala, India",
                            "country_code": "in",
                        }
                    ]
                },
            )
        if url.startswith(GEOAPIFY_PLACES_URL):
            return httpx.Response(
                200,
                json={
                    "features": [
                        {
                            "properties": {
                                "place_id": "geo_kochi_fort",
                                "name": "Fort Kochi Beach",
                                "categories": ["tourism.sights"],
                                "formatted": "Fort Kochi, Kerala",
                                "lat": 9.9658,
                                "lon": 76.2421,
                            }
                        }
                    ]
                },
            )
        # Routing failure triggers automatic Haversine approximate fallback
        return httpx.Response(503, json={"error": "routing down"})

    def serp_handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url).startswith(SERPAPI_SEARCH_URL)
        if request.url.params.get("engine") == "google_flights":
            return httpx.Response(
                200,
                json={
                    "search_metadata": {"google_flights_url": "https://www.google.com/travel/flights"},
                    "best_flights": [
                        {
                            "price": 11200,
                            "total_duration": 180,
                            "flights": [
                                {
                                    "airline": "IndiGo",
                                    "flight_number": "6E 212",
                                    "departure_airport": {"time": "2026-12-10 06:00"},
                                    "arrival_airport": {"time": "2026-12-10 09:00"},
                                }
                            ],
                        }
                    ],
                },
            )
        return httpx.Response(
            200,
            json={
                "properties": [
                    {
                        "name": "Fort Heritage Hotel",
                        "overall_rating": 4.5,
                        "neighborhood": "Fort Kochi",
                        "gps_coordinates": {"latitude": 9.964, "longitude": 76.243},
                        "rate_per_night": {"extracted_lowest": 3200},
                        "link": "https://booking.com/hotel/fort-heritage",
                    }
                ]
            },
        )

    with (
        httpx.Client(transport=httpx.MockTransport(geo_handler)) as geo_http,
        httpx.Client(transport=httpx.MockTransport(serp_handler)) as serp_http,
    ):
        settings = Settings(_env_file=None, data_mode="live", llm_provider="fake")  # type: ignore[call-arg]
        geoapify = GeoapifyProvider(
            api_key="g-key", data_mode="live", session_factory=sf, http_client=geo_http
        )
        serpapi = SerpApiProvider(
            api_key="s-key", data_mode="live", session_factory=sf, http_client=serp_http
        )
        open_meteo = OpenMeteoProvider(data_mode="fixture")

        resources = resolve_trip_grounding(
            origin_query="Delhi",
            destination_query="Kochi",
            start_date=date(2026, 12, 10),
            end_date=date(2026, 12, 12),
            num_travelers=2,
            settings=settings,
            session_factory=sf,
            geoapify_provider=geoapify,
            serpapi_provider=serpapi,
            open_meteo_provider=open_meteo,
        )

        assert resources.catalog.cities[1].name == "Kochi"
        assert resources.catalog.routes[0].distance_source == "haversine_straight_line"
        assert any("straight-line distance (approximate)" in n for n in resources.data_notices)
        assert any("weather forecast unavailable" in n.lower() for n in resources.data_notices)
        assert any("hours" in n.lower() for n in resources.data_notices)
        assert resources.transport_options[0].distance_source == "haversine_straight_line"
        assert resources.transport_options[0].distance_is_approximate is True
        assert resources.transport_options[0].airline == "IndiGo"
        assert resources.transport_options[0].provenance_kind == "LIVE_API"
        assert resources.catalog.hotels[0].rating == 4.5
        assert resources.catalog.attractions[0].opening_hours_text == "hours unverified"

        # Editing catalog resolution hits 7d SQLite cache cleanly with zero SerpApi calls
        edit_catalog = resolve_city_catalog_via_geoapify(
            destination_query="Kochi",
            origin_query="Delhi",
            settings=settings,
            session_factory=sf,
            geoapify_provider=geoapify,
        )
        assert len(edit_catalog.attractions) == 1
        assert edit_catalog.attractions[0].provenance_kind == "CACHED_API"

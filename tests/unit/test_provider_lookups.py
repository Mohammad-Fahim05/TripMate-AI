"""Airport-code resolution, geocode country bias, and credential redaction.

Regression tests for a live run where "Delhi" geocoded to Delhi, Iowa; SerpApi got
``arrival_id=Tokyo`` and returned HTTP 400; and request logs printed provider API keys.
All HTTP is mocked; no network calls.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.airports import airport_codes_for, primary_airport_code
from app.core.logging import JsonLogFormatter, configure_logging, redact_secrets
from app.core.provider_health import ProviderHealthRegistry
from app.db.base import Base
from app.providers.geoapify import GEOAPIFY_GEOCODE_URL, GeoapifyProvider
from app.providers.serpapi import SerpApiProvider
from app.services.provider_pipeline import _estimated_flight_minutes, _iata_for

SECRET = "1f2640ed07623a5861f499a1f3f4eedc_fake_test_secret"


def _sf(tmp_path: Path):  # type: ignore[no-untyped-def]
    engine = create_engine(
        f"sqlite:///{tmp_path / 'lookups.db'}", connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


# --------------------------------------------------------------------------- airport codes


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("Delhi", "DEL"),
        ("  new delhi ", "DEL"),
        ("Tokyo", "HND,NRT"),
        ("London", "LHR,LGW"),
        ("Goa", "GOI,GOX"),  # 3 letters, but not the code GOA (Genoa)
        ("Leh", "IXL"),  # 3 letters, but not the code LEH (Le Havre)
        ("LHR", "LHR"),
        ("Atlantis", None),
        ("abc", None),  # lowercase 3 letters is a name, not a code
        ("", None),
    ],
)
def test_airport_codes_for(value: str, expected: str | None) -> None:
    assert airport_codes_for(value) == expected


def test_primary_code_and_placeholder_never_claims_india() -> None:
    assert primary_airport_code("Tokyo") == "HND"
    assert _iata_for("Tokyo", "tokyo") == "HND"
    # Unknown city: placeholder from its own letters, not the old constant "IND".
    assert _iata_for("Zermatt", "zermatt") == "ZER"
    assert _iata_for("??", "") == "XXX"


def test_estimated_flight_minutes_scales_with_distance() -> None:
    assert _estimated_flight_minutes(Decimal("6700")) == 547  # Delhi-London, ~9h
    assert _estimated_flight_minutes(Decimal("0")) == 60


# --------------------------------------------------------------------------- SerpApi


def test_serpapi_sends_airport_codes_not_city_names(tmp_path: Path) -> None:
    seen: list[httpx.QueryParams] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.params)
        return httpx.Response(200, json={"best_flights": []})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        provider = SerpApiProvider(
            api_key="k", data_mode="live", session_factory=_sf(tmp_path), http_client=client
        )
        provider.search_flights("Delhi", "Tokyo", "2026-12-16", "2026-12-18", 2)

    assert len(seen) == 1
    assert seen[0]["departure_id"] == "DEL"
    assert seen[0]["arrival_id"] == "HND,NRT"


def test_serpapi_skips_request_for_city_without_airport_code(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("must not call SerpApi with a free-text city name")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        provider = SerpApiProvider(
            api_key="k", data_mode="live", session_factory=_sf(tmp_path), http_client=client
        )
        flights = provider.search_flights("Delhi", "Zermatt", "2026-12-16", "2026-12-18", 2)

    assert flights == []
    assert provider.last_notice is not None
    assert "No airport code is known for Zermatt" in provider.last_notice
    assert provider.get_monthly_usage() == 0, "no quota spent on a request that would 400"


# --------------------------------------------------------------------------- geocoding


def _geo_result(lat: float, lon: float, formatted: str, cc: str) -> dict[str, Any]:
    return {"lat": lat, "lon": lon, "formatted": formatted, "country_code": cc}


def _geocode_with(
    tmp_path: Path, city: str, answer: Callable[[httpx.QueryParams], list[dict[str, Any]]]
) -> tuple[Any, list[httpx.QueryParams], Any]:
    seen: list[httpx.QueryParams] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url).startswith(GEOAPIFY_GEOCODE_URL)
        seen.append(request.url.params)
        return httpx.Response(200, json={"results": answer(request.url.params)})

    sf = _sf(tmp_path)
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        geo = GeoapifyProvider(
            api_key="k", data_mode="live", session_factory=sf, http_client=client
        )
        result = geo.geocode_city(city)
    return result, seen, sf


def test_geocode_tries_indian_city_first_and_uses_fresh_cache_key(tmp_path: Path) -> None:
    city, seen, sf = _geocode_with(
        tmp_path, "Delhi", lambda _p: [_geo_result(28.6139, 77.2090, "Delhi, India", "in")]
    )
    assert len(seen) == 1
    assert seen[0]["type"] == "city" and seen[0]["filter"] == "countrycode:in"
    assert city.lat == pytest.approx(28.6139)

    from app.models.entities import ProviderCacheEntryModel

    with sf() as db:
        keys = {row.cache_key for row in db.query(ProviderCacheEntryModel).all()}
    assert keys == {"geoapify:geocode:v3:delhi"}  # v1/v2 entries (Iowa, Philippines) bypassed


def test_goa_resolves_to_indian_state_not_philippines_town(tmp_path: Path) -> None:
    def answer(params: httpx.QueryParams) -> list[dict[str, Any]]:
        if params.get("filter") == "countrycode:in" and params["type"] == "city":
            return []  # no Indian *city* called Goa
        if params.get("filter") == "countrycode:in" and params["type"] == "state":
            return [_geo_result(15.30, 74.08, "Goa, India", "in")]
        return [_geo_result(13.70, 123.49, "Goa, Camarines Sur, Philippines", "ph")]

    city, seen, _ = _geocode_with(tmp_path, "goa", answer)
    assert city.formatted_name == "Goa, India"
    assert city.country_code == "in"
    assert [p["type"] for p in seen] == ["city", "state"]


def test_foreign_city_falls_back_to_global_search(tmp_path: Path) -> None:
    def answer(params: httpx.QueryParams) -> list[dict[str, Any]]:
        if params.get("filter") == "countrycode:in":
            return []
        return [_geo_result(47.02, 7.75, "Zermatt, Switzerland", "ch")]

    city, seen, _ = _geocode_with(tmp_path, "Zermatt", answer)
    assert city.country_code == "ch"
    assert len(seen) == 3 and "filter" not in seen[2]


def test_known_foreign_destination_skips_india_first(tmp_path: Path) -> None:
    # Bali is also a town in Rajasthan; a traveler typing "Bali" means Indonesia.
    city, seen, _ = _geocode_with(
        tmp_path, "Bali", lambda _p: [_geo_result(-8.65, 115.22, "Bali, Indonesia", "id")]
    )
    assert len(seen) == 1 and "filter" not in seen[0]
    assert city.country_code == "id"


def test_geocode_raises_when_nothing_found(tmp_path: Path) -> None:
    with pytest.raises(LookupError):
        _geocode_with(tmp_path, "Nowhereville", lambda _p: [])


# --------------------------------------------------------------------------- redaction


@pytest.mark.parametrize(
    "text",
    [
        f"GET https://serpapi.com/search.json?engine=google_flights&api_key={SECRET} 400",
        f"https://api.geoapify.com/v1/routing?mode=drive&apiKey={SECRET}",
        f"Client error for url 'https://x.test/a?key={SECRET}'\nFor more information",
        f"https://x.test/a?access_token={SECRET}&b=1",
    ],
)
def test_redact_secrets_masks_credentials(text: str) -> None:
    out = redact_secrets(text)
    assert SECRET not in out
    assert "[REDACTED]" in out


def test_redact_secrets_leaves_other_params() -> None:
    url = "https://x.test/search?engine=google_flights&arrival_id=HND&monkey=1"
    assert redact_secrets(url) == url


def test_json_log_formatter_redacts_message_and_extra_fields() -> None:
    record = logging.LogRecord(
        "tripmate.providers.serpapi",
        logging.WARNING,
        __file__,
        1,
        "HTTP Request: GET https://serpapi.com/search.json?api_key=%s",
        (SECRET,),
        None,
    )
    record.extra_fields = {"error": f"Client error for url '...&apiKey={SECRET}'"}
    line = JsonLogFormatter().format(record)
    assert SECRET not in line
    assert json.loads(line)["level"] == "WARNING"


def test_provider_health_last_error_is_redacted() -> None:
    registry = ProviderHealthRegistry()
    registry.record_error("serpapi_flights", f"400 for url 'https://serpapi.com/?api_key={SECRET}'")
    last_error = registry.snapshot()["serpapi_flights"]["last_error"]
    assert last_error is not None
    assert SECRET not in last_error


def test_configure_logging_quiets_httpx_request_lines() -> None:
    configure_logging("INFO")
    assert logging.getLogger("httpx").getEffectiveLevel() >= logging.WARNING
    assert logging.getLogger("httpcore").getEffectiveLevel() >= logging.WARNING

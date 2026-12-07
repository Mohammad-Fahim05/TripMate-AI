"""Geoapify Geocoding, Places, and Routing provider with 7-day SQLite cache & Haversine fallback."""

from __future__ import annotations

import logging
import math
import re
from datetime import timedelta
from decimal import Decimal
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session, sessionmaker

from app.core.decimal_utils import quantize_inr
from app.core.provider_health import acquire_outbound_slot, get_provider_health_registry
from app.guardrails.input_guardrails import sanitize_external_place_text
from app.providers._cache import read_provider_cache, utc_iso_now, write_provider_cache

logger = logging.getLogger("tripmate.providers.geoapify")

GEOAPIFY_GEOCODE_URL = "https://api.geoapify.com/v1/geocode/search"
GEOAPIFY_PLACES_URL = "https://api.geoapify.com/v2/places"
GEOAPIFY_ROUTING_URL = "https://api.geoapify.com/v1/routing"
GEOAPIFY_CACHE_TTL = timedelta(days=7)

_FIXTURE_CITY_COORDS: dict[str, tuple[float, float, str]] = {
    "delhi": (28.6139, 77.2090, "New Delhi, Delhi, India"),
    "jaipur": (26.9124, 75.7873, "Jaipur, Rajasthan, India"),
    "jodhpur": (26.2389, 73.0243, "Jodhpur, Rajasthan, India"),
    "mumbai": (19.0760, 72.8777, "Mumbai, Maharashtra, India"),
    "goa": (15.2993, 74.1240, "Panaji, Goa, India"),
    "kochi": (9.9312, 76.2673, "Kochi, Kerala, India"),
}


class GeocodedCity(BaseModel):
    """Resolved city coordinates and canonical formatted label."""

    model_config = ConfigDict(extra="forbid")

    lat: float
    lng: float
    formatted_name: str
    country_code: str = "in"
    source: str = "Geoapify Geocoding"
    retrieved_at: str
    provenance_kind: Literal["LIVE_API", "CACHED_API"] = "LIVE_API"


class AttractionPlace(BaseModel):
    """Sanitized real attraction discovered from Geoapify Places API."""

    model_config = ConfigDict(extra="forbid")

    place_id: str
    name: str
    category: str
    address: str
    lat: float
    lng: float
    opening_hours: str = "hours unverified"
    source: str = "Geoapify Places"
    retrieved_at: str
    provenance_kind: Literal["LIVE_API", "CACHED_API"] = "LIVE_API"


class RouteDistance(BaseModel):
    """Driving/transit route distance & duration with explicit Haversine approximation flag."""

    model_config = ConfigDict(extra="forbid")

    distance_km: Decimal
    duration_min: int
    is_approximate: bool = False
    source: str = "Geoapify Routing"
    retrieved_at: str
    provenance_kind: Literal["LIVE_API", "CACHED_API", "COMPUTED"] = "LIVE_API"


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Compute great-circle distance between two WGS84 coordinates in kilometers."""
    radius_km = 6371.0
    d_lat = math.radians(lat2 - lat1)
    d_lon = math.radians(lng2 - lng1)
    a = (
        math.sin(d_lat / 2) ** 2
        + math.cos(math.radians(lat1))
        * math.cos(math.radians(lat2))
        * math.sin(d_lon / 2) ** 2
    )
    return 2.0 * radius_km * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


class GeoapifyProvider:
    """Geoapify Geocoding, Places & Routing adapter with 7-day SQLite TTL caching."""

    def __init__(
        self,
        *,
        api_key: str = "",
        data_mode: Literal["live", "fixture"] = "fixture",
        session_factory: sessionmaker[Session] | None = None,
        http_client: httpx.Client | None = None,
        timeout_seconds: float = 12.0,
    ) -> None:
        self._api_key = api_key.strip()
        self._data_mode = data_mode
        self._session_factory = session_factory
        self._http_client = http_client
        self._timeout_seconds = timeout_seconds

    def geocode_city(self, city: str) -> GeocodedCity:
        """Resolve any city name to (lat, lng, formatted_name) via 7d SQLite cache -> Geoapify."""
        cleaned = city.strip()
        if not cleaned:
            raise ValueError("City name cannot be empty.")

        slug = re.sub(r"[^a-z0-9]+", "_", cleaned.lower()).strip("_")
        cache_key = f"geoapify:geocode:{slug}"
        cached = read_provider_cache(self._session_factory, cache_key, allow_expired=False)
        if cached is not None and isinstance(cached.payload, dict):
            return GeocodedCity.model_validate({**cached.payload, "provenance_kind": "CACHED_API"})

        if self._data_mode == "fixture" and self._http_client is None:
            lat, lng, fmt = _FIXTURE_CITY_COORDS.get(
                cleaned.lower(), (26.2389, 73.0243, f"{cleaned.title()}, India")
            )
            return GeocodedCity(
                lat=lat,
                lng=lng,
                formatted_name=fmt,
                source="Geoapify Geocoding (Fixture)",
                retrieved_at=utc_iso_now(),
                provenance_kind="CACHED_API",
            )

        if not self._api_key and self._http_client is None:
            raise ValueError("GEOAPIFY_API_KEY is required when DATA_MODE=live.")

        payload = self._get_json(
            GEOAPIFY_GEOCODE_URL,
            params={
                "text": cleaned,
                "type": "city",
                "format": "json",
                "limit": "1",
                "apiKey": self._api_key or "test-key",
            },
        )
        results = payload.get("results") if isinstance(payload, dict) else None
        if not isinstance(results, list) or not results:
            raise LookupError(f"Geoapify could not geocode city '{cleaned}'.")

        first = results[0]
        lat = float(first["lat"])
        lng = float(first["lon"])
        formatted = sanitize_external_place_text(
            str(first.get("formatted") or first.get("city") or cleaned),
            max_length=160,
            fallback=cleaned,
        )
        cc = str(first.get("country_code") or "in").lower()[:8]
        retrieved_at = utc_iso_now()
        result = GeocodedCity(
            lat=lat,
            lng=lng,
            formatted_name=formatted,
            country_code=cc,
            source="Geoapify Geocoding",
            retrieved_at=retrieved_at,
            provenance_kind="LIVE_API",
        )
        write_provider_cache(
            self._session_factory,
            cache_key=cache_key,
            provider="geoapify",
            payload=result.model_dump(mode="json"),
            ttl=GEOAPIFY_CACHE_TTL,
        )
        return result

    def search_attractions(self, lat: float, lng: float, limit: int = 15) -> list[AttractionPlace]:
        """Fetch and sanitize tourist sights/museums around ``(lat, lng)`` with 7d SQLite cache."""
        safe_limit = max(1, min(50, int(limit)))
        cache_key = f"geoapify:places:{round(lat, 3)}:{round(lng, 3)}:{safe_limit}"
        cached = read_provider_cache(self._session_factory, cache_key, allow_expired=False)
        if cached is not None and isinstance(cached.payload, list):
            return [
                AttractionPlace.model_validate({**item, "provenance_kind": "CACHED_API"})
                for item in cached.payload
            ]

        if self._data_mode == "fixture" and self._http_client is None:
            return self._fixture_attractions(lat, lng, safe_limit)

        if not self._api_key and self._http_client is None:
            return []

        try:
            payload = self._get_json(
                GEOAPIFY_PLACES_URL,
                params={
                    "categories": "tourism.attraction,tourism.sights,entertainment.museum",
                    "filter": f"circle:{lng:.5f},{lat:.5f},15000",
                    "limit": str(safe_limit),
                    "apiKey": self._api_key or "test-key",
                },
            )
        except (httpx.HTTPError, httpx.TimeoutException, ValueError):
            stale = read_provider_cache(self._session_factory, cache_key, allow_expired=True)
            if stale is not None and isinstance(stale.payload, list):
                return [
                    AttractionPlace.model_validate({**item, "provenance_kind": "CACHED_API"})
                    for item in stale.payload
                ]
            return []

        features = payload.get("features") if isinstance(payload, dict) else None
        if not isinstance(features, list):
            return []

        retrieved_at = utc_iso_now()
        places: list[AttractionPlace] = []
        seen_names: set[str] = set()
        for idx, feat in enumerate(features):
            if not isinstance(feat, dict):
                continue
            props = feat.get("properties")
            if not isinstance(props, dict):
                continue
            raw_name = str(props.get("name") or "").strip()
            clean_name = sanitize_external_place_text(raw_name, max_length=120)
            if not clean_name or clean_name.lower() in seen_names:
                continue

            raw_geom = feat.get("geometry")
            geom: dict[str, Any] = raw_geom if isinstance(raw_geom, dict) else {}
            raw_coords = geom.get("coordinates")
            coords: list[Any] = raw_coords if isinstance(raw_coords, list) else []
            p_lng = float(props.get("lon", coords[0] if len(coords) >= 2 else lng))
            p_lat = float(props.get("lat", coords[1] if len(coords) >= 2 else lat))

            cats = props.get("categories")
            raw_cat = (
                str(cats[0])
                if isinstance(cats, list) and cats
                else str(props.get("category") or "attraction")
            )
            clean_cat = sanitize_external_place_text(
                raw_cat.split(".")[-1], max_length=40, fallback="attraction"
            )
            clean_addr = sanitize_external_place_text(
                str(props.get("formatted") or props.get("address_line2") or "City Center"),
                max_length=160,
                fallback="City Center",
            )
            raw_hours = props.get("opening_hours")
            opening_hours = (
                sanitize_external_place_text(
                    str(raw_hours), max_length=120, fallback="hours unverified"
                )
                if raw_hours and str(raw_hours).strip()
                else "hours unverified"
            )
            place_id = str(props.get("place_id") or f"geo_{idx}_{abs(hash(clean_name)) % 100000}")
            places.append(
                AttractionPlace(
                    place_id=place_id,
                    name=clean_name,
                    category=clean_cat,
                    address=clean_addr,
                    lat=round(p_lat, 6),
                    lng=round(p_lng, 6),
                    opening_hours=opening_hours,
                    source="Geoapify Places",
                    retrieved_at=retrieved_at,
                    provenance_kind="LIVE_API",
                )
            )
            seen_names.add(clean_name.lower())
            if len(places) >= safe_limit:
                break

        write_provider_cache(
            self._session_factory,
            cache_key=cache_key,
            provider="geoapify",
            payload=[p.model_dump(mode="json") for p in places],
            ttl=GEOAPIFY_CACHE_TTL,
        )
        return places

    def route_distance(
        self,
        origin_coords: tuple[float, float],
        dest_coords: tuple[float, float],
    ) -> RouteDistance:
        """Compute driving distance via Geoapify Routing with Haversine approximate fallback."""
        o_lat, o_lng = origin_coords
        d_lat, d_lng = dest_coords
        cache_key = (
            f"geoapify:route:{round(o_lat, 3)}:{round(o_lng, 3)}:"
            f"{round(d_lat, 3)}:{round(d_lng, 3)}"
        )
        cached = read_provider_cache(self._session_factory, cache_key, allow_expired=False)
        if cached is not None and isinstance(cached.payload, dict):
            return RouteDistance.model_validate({**cached.payload, "provenance_kind": "CACHED_API"})

        if self._data_mode == "fixture" and self._http_client is None:
            return self._haversine_fallback(origin_coords, dest_coords)

        if not self._api_key and self._http_client is None:
            return self._haversine_fallback(origin_coords, dest_coords)

        try:
            payload = self._get_json(
                GEOAPIFY_ROUTING_URL,
                params={
                    "waypoints": f"{o_lat:.5f},{o_lng:.5f}|{d_lat:.5f},{d_lng:.5f}",
                    "mode": "drive",
                    "apiKey": self._api_key or "test-key",
                },
            )
            features = payload.get("features") if isinstance(payload, dict) else None
            if not isinstance(features, list) or not features:
                raise ValueError("Geoapify routing returned no routes")
            props = features[0].get("properties", {})
            meters = float(props["distance"])
            seconds = float(props["time"])
            if meters <= 0:
                raise ValueError("Geoapify routing returned non-positive distance")

            result = RouteDistance(
                distance_km=quantize_inr(Decimal(str(meters / 1000.0))),
                duration_min=max(1, int(round(seconds / 60.0))),
                is_approximate=False,
                source="Geoapify Routing",
                retrieved_at=utc_iso_now(),
                provenance_kind="LIVE_API",
            )
            write_provider_cache(
                self._session_factory,
                cache_key=cache_key,
                provider="geoapify",
                payload=result.model_dump(mode="json"),
                ttl=GEOAPIFY_CACHE_TTL,
            )
            return result
        except (httpx.HTTPError, httpx.TimeoutException, ValueError, KeyError, TypeError) as exc:
            logger.info(
                "geoapify_routing_haversine_fallback", extra={"extra_fields": {"error": str(exc)}}
            )
            return self._haversine_fallback(origin_coords, dest_coords)

    @staticmethod
    def _haversine_fallback(
        origin_coords: tuple[float, float],
        dest_coords: tuple[float, float],
    ) -> RouteDistance:
        straight_km = haversine_km(
            origin_coords[0], origin_coords[1], dest_coords[0], dest_coords[1]
        )
        approx_road_km = max(1.0, straight_km * 1.25)
        duration_min = max(5, int(round((approx_road_km / 45.0) * 60.0)))
        return RouteDistance(
            distance_km=quantize_inr(Decimal(str(approx_road_km))),
            duration_min=duration_min,
            is_approximate=True,
            source="Haversine Fallback (Approximate)",
            retrieved_at=utc_iso_now(),
            provenance_kind="COMPUTED",
        )

    def _get_json(self, url: str, *, params: dict[str, str]) -> dict[str, Any]:
        registry = get_provider_health_registry()
        try:
            with acquire_outbound_slot():
                if self._http_client is not None:
                    resp = self._http_client.get(url, params=params, timeout=self._timeout_seconds)
                else:
                    with httpx.Client(timeout=self._timeout_seconds) as client:
                        resp = client.get(url, params=params)
                resp.raise_for_status()
                payload = resp.json()
                if not isinstance(payload, dict):
                    raise ValueError("Geoapify returned invalid JSON payload")
                registry.record_success("geoapify")
                return payload
        except Exception as exc:
            registry.record_error("geoapify", str(exc))
            raise

    @staticmethod
    def _fixture_attractions(lat: float, lng: float, limit: int) -> list[AttractionPlace]:
        retrieved_at = utc_iso_now()
        samples = [
            (
                "fix_place_1",
                "Old Fort Overlook",
                "sights",
                "Old Quarter",
                0.01,
                0.01,
                "09:00-17:30",
            ),
            (
                "fix_place_2",
                "City Heritage Museum",
                "museum",
                "Museum Road",
                -0.008,
                0.012,
                "hours unverified",
            ),
            (
                "fix_place_3",
                "Clock Tower Market Square",
                "attraction",
                "Market Bazaar",
                0.004,
                -0.009,
                "hours unverified",
            ),
            (
                "fix_place_4",
                "Botanical Step Garden",
                "attraction",
                "Lakefront",
                -0.011,
                -0.005,
                "06:00-19:00",
            ),
        ]
        return [
            AttractionPlace(
                place_id=pid,
                name=name,
                category=cat,
                address=addr,
                lat=round(lat + d_lat, 6),
                lng=round(lng + d_lng, 6),
                opening_hours=hours,
                source="Geoapify Places (Fixture)",
                retrieved_at=retrieved_at,
                provenance_kind="CACHED_API",
            )
            for pid, name, cat, addr, d_lat, d_lng, hours in samples[:limit]
        ]

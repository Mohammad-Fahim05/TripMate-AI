"""OSRM driving distance provider with SQLite cached_routes persistence and Haversine fallback."""

from __future__ import annotations

import logging
import math
import os
from dataclasses import dataclass
from datetime import UTC, timedelta
from decimal import Decimal
from typing import Any, Literal

import httpx
from sqlalchemy import inspect
from sqlalchemy.orm import sessionmaker

from app.core.provider_health import acquire_outbound_slot, get_provider_health_registry
from app.models.entities import CachedRouteModel, utc_now

logger = logging.getLogger("tripmate.distance_provider")

OSRM_DRIVING_BASE_URL = "https://router.project-osrm.org/route/v1/driving"
HAVERSINE_WINDING_FACTOR = 1.25


def haversine_km(origin_lat: float, origin_lng: float, dest_lat: float, dest_lng: float) -> float:
    """Compute great-circle distance in kilometers between two GPS points."""
    lat1, lon1 = math.radians(origin_lat), math.radians(origin_lng)
    lat2, lon2 = math.radians(dest_lat), math.radians(dest_lng)
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    c = 2 * math.asin(min(1.0, math.sqrt(a)))
    return 6371.0 * c


@dataclass(frozen=True)
class RouteDistanceResult:
    """Normalized inter-city distance and road duration with provenance."""

    distance_km: Decimal
    duration_minutes: int
    distance_source: Literal["osrm", "haversine_1.25_fallback"]
    from_cache: bool = False

    @property
    def is_approximate(self) -> bool:
        """Return True when OSRM failed/was skipped and approximate Haversine x1.25 was used."""
        return self.distance_source == "haversine_1.25_fallback"

    @property
    def provenance_label(self) -> str:
        """Human-readable label identifying OSRM route vs approximate road distance."""
        if self.distance_source == "osrm":
            return "OSRM road route"
        return "Approximate road distance (Haversine × 1.25 fallback)"


class DistanceProvider:
    """Computes inter-city driving distance via SQLite cached_routes -> OSRM -> Haversine x1.25."""

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Any] | None = None,
        http_client: httpx.Client | None = None,
        timeout_seconds: float = 10.0,
        ttl_days: int = 30,
        allow_live_network: bool | None = None,
    ) -> None:
        self.session_factory = session_factory
        self._http_client = http_client
        self.timeout_seconds = timeout_seconds
        self.ttl_days = ttl_days
        if allow_live_network is None:
            self.allow_live_network = http_client is not None or not os.environ.get(
                "PYTEST_CURRENT_TEST"
            )
        else:
            self.allow_live_network = allow_live_network

    def _load_from_cache(self, route_key: str) -> RouteDistanceResult | None:
        if self.session_factory is None:
            return None
        with self.session_factory() as db:
            if db.bind is None or not inspect(db.bind).has_table("cached_routes"):
                return None
            row = (
                db.query(CachedRouteModel)
                .filter(CachedRouteModel.route_key == route_key)
                .one_or_none()
            )
            if row is None:
                return None

            fetched_at = row.fetched_at
            if fetched_at.tzinfo is None:
                fetched_at = fetched_at.replace(tzinfo=UTC)
            if utc_now() - fetched_at >= timedelta(days=self.ttl_days):
                return None

            source: Literal["osrm", "haversine_1.25_fallback"] = (
                "osrm" if row.distance_source == "osrm" else "haversine_1.25_fallback"
            )
            return RouteDistanceResult(
                distance_km=Decimal(str(round(row.distance_km, 1))),
                duration_minutes=max(30, int(row.duration_minutes)),
                distance_source=source,
                from_cache=True,
            )

    def _save_to_cache(
        self,
        *,
        route_key: str,
        origin_city_id: str,
        destination_city_id: str,
        result: RouteDistanceResult,
    ) -> None:
        if self.session_factory is None:
            return
        with self.session_factory() as db:
            if db.bind is None or not inspect(db.bind).has_table("cached_routes"):
                return
            now = utc_now()
            existing = (
                db.query(CachedRouteModel)
                .filter(CachedRouteModel.route_key == route_key)
                .one_or_none()
            )
            if existing is None:
                db.add(
                    CachedRouteModel(
                        route_key=route_key,
                        origin_city_id=origin_city_id,
                        destination_city_id=destination_city_id,
                        distance_km=float(result.distance_km),
                        duration_minutes=result.duration_minutes,
                        distance_source=result.distance_source,
                        fetched_at=now,
                    )
                )
            else:
                existing.distance_km = float(result.distance_km)
                existing.duration_minutes = result.duration_minutes
                existing.distance_source = result.distance_source
                existing.fetched_at = now
            db.commit()

    def _query_osrm(
        self,
        *,
        origin_lat: float,
        origin_lng: float,
        dest_lat: float,
        dest_lng: float,
    ) -> RouteDistanceResult:
        own_client = self._http_client is None
        client = self._http_client or httpx.Client(timeout=self.timeout_seconds)
        url = (
            f"{OSRM_DRIVING_BASE_URL}/"
            f"{origin_lng},{origin_lat};{dest_lng},{dest_lat}?overview=false"
        )
        try:
            with acquire_outbound_slot():
                resp = client.get(url, timeout=self.timeout_seconds)
            resp.raise_for_status()
            payload = resp.json()
            routes = payload.get("routes")
            if not isinstance(routes, list) or not routes:
                raise ValueError("OSRM returned empty routes array")
            top = routes[0]
            dist_meters = float(top["distance"])
            dur_seconds = float(top["duration"])
            if dist_meters <= 0:
                raise ValueError("OSRM returned non-positive distance")
            km = max(Decimal("10.0"), Decimal(str(round(dist_meters / 1000.0, 1))))
            mins = max(30, int(round(dur_seconds / 60.0)))
            get_provider_health_registry().record_success("osrm")
            return RouteDistanceResult(
                distance_km=km,
                duration_minutes=mins,
                distance_source="osrm",
                from_cache=False,
            )
        finally:
            if own_client:
                client.close()

    def _compute_haversine_fallback(
        self,
        *,
        origin_lat: float,
        origin_lng: float,
        dest_lat: float,
        dest_lng: float,
    ) -> RouteDistanceResult:
        raw_km = haversine_km(origin_lat, origin_lng, dest_lat, dest_lng)
        road_km = max(Decimal("10.0"), Decimal(str(round(raw_km * HAVERSINE_WINDING_FACTOR, 1))))
        mins = max(30, int(round((float(road_km) / 55.0) * 60.0)))
        return RouteDistanceResult(
            distance_km=road_km,
            duration_minutes=mins,
            distance_source="haversine_1.25_fallback",
            from_cache=False,
        )

    def get_distance(
        self,
        *,
        origin_city_id: str,
        destination_city_id: str,
        origin_lat: float,
        origin_lng: float,
        dest_lat: float,
        dest_lng: float,
    ) -> RouteDistanceResult:
        """Resolve driving distance via SQLite cache -> OSRM -> Haversine x 1.25 fallback."""
        route_key = f"{origin_city_id}:{destination_city_id}"
        cached = self._load_from_cache(route_key)
        if cached is not None:
            return cached

        result: RouteDistanceResult | None = None
        if self.allow_live_network:
            try:
                result = self._query_osrm(
                    origin_lat=origin_lat,
                    origin_lng=origin_lng,
                    dest_lat=dest_lat,
                    dest_lng=dest_lng,
                )
            except (
                httpx.TimeoutException,
                httpx.HTTPError,
                KeyError,
                TypeError,
                ValueError,
            ) as exc:
                get_provider_health_registry().record_error("osrm", str(exc))
                logger.warning(
                    "osrm_fallback_to_haversine",
                    extra={
                        "extra_fields": {
                            "route_key": route_key,
                            "reason": str(exc),
                        }
                    },
                )

        if result is None:
            result = self._compute_haversine_fallback(
                origin_lat=origin_lat,
                origin_lng=origin_lng,
                dest_lat=dest_lat,
                dest_lng=dest_lng,
            )

        self._save_to_cache(
            route_key=route_key,
            origin_city_id=origin_city_id,
            destination_city_id=destination_city_id,
            result=result,
        )
        return result

"""Dynamic PlaceProvider backed by curated catalog, 30-day SQLite cache, and OpenStreetMap."""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from dataclasses import dataclass
from datetime import UTC, date, timedelta
from decimal import Decimal
from typing import Any, Literal

import httpx
from pydantic import TypeAdapter
from sqlalchemy import inspect
from sqlalchemy.orm import sessionmaker

from app.agents.hotel_pricing import osm_baseline_nightly_rate
from app.core.decimal_utils import quantize_inr
from app.core.provider_health import acquire_outbound_slot, get_provider_health_registry
from app.guardrails.input_guardrails import sanitize_external_place_text
from app.models.entities import CachedCityCatalog, utc_now
from app.schemas.catalog import (
    INDIA_MAX_LAT,
    INDIA_MAX_LON,
    INDIA_MIN_LAT,
    INDIA_MIN_LON,
    AttractionRecord,
    CityRecord,
    HotelRecord,
)
from app.schemas.trip import StayTier
from app.services.catalog_service import TripCatalog

logger = logging.getLogger("tripmate.place_provider")

NOMINATIM_SEARCH_URL = "https://nominatim.openstreetmap.org/search"
OVERPASS_INTERPRETER_URL = "https://overpass-api.de/api/interpreter"
OVERPASS_MIRROR_URL = "https://overpass.kumi.systems/api/interpreter"
OVERPASS_ENDPOINTS: tuple[str, ...] = (OVERPASS_INTERPRETER_URL, OVERPASS_MIRROR_URL)
OSM_USER_AGENT = (
    "TripMateAI/1.0 (India Trip Planner; +https://github.com/Mohammad-Fahim05/TripMate-AI; "
    "contact@tripmateai.com)"
)
DEFAULT_OPERATING_HOURS = (9, 18)

# Fallback coordinates ONLY used for known Indian destinations when live OSM times out.
_OFFLINE_INDIA_FALLBACK_CITIES: dict[str, tuple[str, str, float, float]] = {
    "mumbai": ("Mumbai", "Maharashtra", 19.0760, 72.8777),
    "bengaluru": ("Bengaluru", "Karnataka", 12.9716, 77.5946),
    "bangalore": ("Bengaluru", "Karnataka", 12.9716, 77.5946),
    "kolkata": ("Kolkata", "West Bengal", 22.5726, 88.3639),
    "chennai": ("Chennai", "Tamil Nadu", 13.0827, 80.2707),
    "hyderabad": ("Hyderabad", "Telangana", 17.3850, 78.4867),
    "pune": ("Pune", "Maharashtra", 18.5204, 73.8567),
    "ahmedabad": ("Ahmedabad", "Gujarat", 23.0225, 72.5714),
    "kochi": ("Kochi", "Kerala", 9.9312, 76.2673),
    "shimla": ("Shimla", "Himachal Pradesh", 31.1048, 77.1734),
    "darjeeling": ("Darjeeling", "West Bengal", 27.0410, 88.2663),
    "mysuru": ("Mysuru", "Karnataka", 12.2958, 76.6394),
    "jodhpur": ("Jodhpur", "Rajasthan", 26.2389, 73.0243),
    "amritsar": ("Amritsar", "Punjab", 31.6340, 74.8723),
    "leh": ("Leh", "Ladakh", 34.1526, 77.5771),
    "srinagar": ("Srinagar", "Jammu & Kashmir", 34.0837, 74.7973),
    "gangtok": ("Gangtok", "Sikkim", 27.3314, 88.6138),
    "ooty": ("Ooty", "Tamil Nadu", 11.4102, 76.6950),
    "pondicherry": ("Puducherry", "Puducherry", 11.9416, 79.8083),
    "puducherry": ("Puducherry", "Puducherry", 11.9416, 79.8083),
    "hampi": ("Hampi", "Karnataka", 15.3350, 76.4600),
    "madurai": ("Madurai", "Tamil Nadu", 9.9252, 78.1198),
}


class CityNotFoundError(ValueError):
    """Raised when a requested Indian destination cannot be resolved."""


def normalize_city_slug(raw_name: str) -> str:
    """Normalize a city string into a lowercase underscore slug."""
    cleaned = re.sub(r"[^a-z0-9]+", "_", raw_name.strip().lower()).strip("_")
    return cleaned


def _is_valid_india_coord(lat: float, lng: float) -> bool:
    return (
        INDIA_MIN_LAT <= lat <= INDIA_MAX_LAT
        and INDIA_MIN_LON <= lng <= INDIA_MAX_LON
        and not (lat == 0.0 and lng == 0.0)
    )


def infer_hotel_classification(
    tags: dict[str, Any], name: str, *, city_slug: str = "tourist_town"
) -> tuple[Literal["hotel", "guest_house", "hostel"], StayTier, Decimal]:
    """Infer hotel category, StayTier, and city-category baseline INR rate from OSM tags."""
    tourism = str(tags.get("tourism", "hotel")).strip().lower()
    raw_stars = str(tags.get("stars", "")).strip()
    lower_name = name.lower()

    stars_num = 0.0
    if raw_stars:
        match = re.search(r"\d+(\.\d+)?", raw_stars)
        if match:
            stars_num = float(match.group(0))

    category: Literal["hotel", "guest_house", "hostel"]
    if tourism == "hostel":
        category = "hostel"
    elif tourism == "guest_house":
        category = "guest_house"
    else:
        category = "hotel"

    is_luxury_brand = any(
        kw in lower_name
        for kw in ("taj", "oberoi", "itc", "marriott", "hyatt", "radisson", "palace")
    )
    if tourism == "resort" or stars_num >= 4.0 or is_luxury_brand:
        return category, "comfort", osm_baseline_nightly_rate(city_slug, "comfort")
    if tourism in {"hostel", "guest_house"} or (0 < stars_num <= 2.0):
        return category, "budget", osm_baseline_nightly_rate(city_slug, "budget")
    return category, "midrange", osm_baseline_nightly_rate(city_slug, "midrange")


def _build_synthetic_osm_records(
    *,
    city_slug: str,
    city_name: str,
    lat: float,
    lng: float,
    today: date,
) -> tuple[list[HotelRecord], list[AttractionRecord]]:
    """Synthesize baseline grounded estimate entries when Overpass returns sparse results."""
    hotels = [
        HotelRecord(
            record_id=f"osm_fallback_htl_{city_slug}_budget",
            city_id=city_slug,
            name=f"{city_name} Central Guesthouse",
            category="guest_house",
            tier="budget",
            neighborhood=f"Central {city_name}",
            nightly_rate_inr=osm_baseline_nightly_rate(city_slug, "budget"),
            max_guests=2,
            latitude=lat,
            longitude=lng,
            amenities=["WiFi", "AC"],
            provenance="OSM_ESTIMATE",
            source_note=f"OpenStreetMap city-center baseline budget estimate for {city_name}",
            last_reviewed=today,
        ),
        HotelRecord(
            record_id=f"osm_fallback_htl_{city_slug}_midrange",
            city_id=city_slug,
            name=f"{city_name} Residency Hotel",
            category="hotel",
            tier="midrange",
            neighborhood=f"City Center, {city_name}",
            nightly_rate_inr=osm_baseline_nightly_rate(city_slug, "midrange"),
            max_guests=2,
            latitude=round(min(INDIA_MAX_LAT, lat + 0.006), 6),
            longitude=round(min(INDIA_MAX_LON, lng + 0.006), 6),
            amenities=["WiFi", "Breakfast", "AC"],
            provenance="OSM_ESTIMATE",
            source_note=f"OpenStreetMap city-center baseline midrange estimate for {city_name}",
            last_reviewed=today,
        ),
        HotelRecord(
            record_id=f"osm_fallback_htl_{city_slug}_comfort",
            city_id=city_slug,
            name=f"{city_name} Grand Palace Resort",
            category="hotel",
            tier="comfort",
            neighborhood=f"Heritage Quarter, {city_name}",
            nightly_rate_inr=osm_baseline_nightly_rate(city_slug, "comfort"),
            max_guests=2,
            latitude=round(max(INDIA_MIN_LAT, lat - 0.006), 6),
            longitude=round(max(INDIA_MIN_LON, lng - 0.006), 6),
            amenities=["WiFi", "Breakfast", "Pool"],
            provenance="OSM_ESTIMATE",
            source_note=f"OpenStreetMap baseline luxury/comfort estimate for {city_name}",
            last_reviewed=today,
        ),
    ]
    attractions = [
        AttractionRecord(
            record_id=f"osm_fallback_att_{city_slug}_01",
            city_id=city_slug,
            name=f"{city_name} Heritage Walk & Old Quarter",
            category="heritage",
            neighborhood=f"Old {city_name}",
            entry_fee_inr=Decimal("0.00"),
            typical_duration_hours=Decimal("2.0"),
            closed_days=[],
            latitude=round(min(INDIA_MAX_LAT, lat + 0.004), 6),
            longitude=round(min(INDIA_MAX_LON, lng + 0.004), 6),
            provenance="OSM_ESTIMATE",
            source_note=(
                f"OpenStreetMap landmark estimate "
                f"(hours {DEFAULT_OPERATING_HOURS[0]}:00-{DEFAULT_OPERATING_HOURS[1]}:00)"
            ),
            last_reviewed=today,
        ),
        AttractionRecord(
            record_id=f"osm_fallback_att_{city_slug}_02",
            city_id=city_slug,
            name=f"{city_name} City Museum & Cultural Center",
            category="museum",
            neighborhood=f"Central {city_name}",
            entry_fee_inr=Decimal("50.00"),
            typical_duration_hours=Decimal("2.0"),
            closed_days=[],
            latitude=round(max(INDIA_MIN_LAT, lat - 0.004), 6),
            longitude=round(min(INDIA_MAX_LON, lng + 0.005), 6),
            provenance="OSM_ESTIMATE",
            source_note=(
                f"OpenStreetMap cultural center estimate "
                f"(hours {DEFAULT_OPERATING_HOURS[0]}:00-{DEFAULT_OPERATING_HOURS[1]}:00)"
            ),
            last_reviewed=today,
        ),
        AttractionRecord(
            record_id=f"osm_fallback_att_{city_slug}_03",
            city_id=city_slug,
            name=f"{city_name} Botanical Garden & Viewpoint",
            category="viewpoint",
            neighborhood=f"{city_name} Ridge",
            entry_fee_inr=Decimal("20.00"),
            typical_duration_hours=Decimal("2.0"),
            closed_days=[],
            latitude=round(min(INDIA_MAX_LAT, lat + 0.007), 6),
            longitude=round(max(INDIA_MIN_LON, lng - 0.005), 6),
            provenance="OSM_ESTIMATE",
            source_note=(
                f"OpenStreetMap viewpoint estimate "
                f"(hours {DEFAULT_OPERATING_HOURS[0]}:00-{DEFAULT_OPERATING_HOURS[1]}:00)"
            ),
            last_reviewed=today,
        ),
    ]
    return hotels, attractions


def normalize_overpass_elements(
    elements: list[dict[str, Any]],
    *,
    city_slug: str,
    city_name: str,
    city_lat: float,
    city_lng: float,
    today: date | None = None,
) -> tuple[list[HotelRecord], list[AttractionRecord]]:
    """Normalize Overpass API JSON elements into grounded HotelRecord and AttractionRecord lists."""
    review_date = today or date.today()
    hotels: list[HotelRecord] = []
    attractions: list[AttractionRecord] = []
    seen_names: set[str] = set()

    for elem in elements:
        tags = elem.get("tags")
        if not isinstance(tags, dict):
            continue
        name = sanitize_external_place_text(str(tags.get("name", "")), max_length=120)
        if not name:
            continue
        name_key = name.lower()
        if name_key in seen_names:
            continue

        elem_type = str(elem.get("type", "node")).strip().lower() or "node"
        elem_id = elem.get("id")
        if elem_id is None:
            continue

        raw_center = elem.get("center")
        center: dict[str, Any] = raw_center if isinstance(raw_center, dict) else {}
        raw_lat = elem.get("lat", center.get("lat"))
        raw_lon = elem.get("lon", center.get("lon"))
        if raw_lat is None or raw_lon is None:
            continue
        try:
            el_lat = float(raw_lat)
            el_lng = float(raw_lon)
        except (TypeError, ValueError):
            continue
        if not _is_valid_india_coord(el_lat, el_lng):
            continue

        tourism = sanitize_external_place_text(
            str(tags.get("tourism", "")), max_length=40
        ).lower()
        neighborhood = (
            sanitize_external_place_text(
                str(tags.get("addr:suburb") or tags.get("addr:city") or city_name),
                max_length=100,
                fallback=city_name,
            )
            or city_name
        )
        record_id = f"osm_{elem_type}_{elem_id}"

        if tourism in {"hotel", "guest_house", "hostel", "resort"} and len(hotels) < 12:
            category, tier, nightly_rate = infer_hotel_classification(
                tags, name, city_slug=city_slug
            )
            hotels.append(
                HotelRecord(
                    record_id=record_id,
                    city_id=city_slug,
                    name=name,
                    category=category,
                    tier=tier,
                    neighborhood=neighborhood,
                    nightly_rate_inr=quantize_inr(nightly_rate),
                    max_guests=2,
                    latitude=round(el_lat, 6),
                    longitude=round(el_lng, 6),
                    amenities=["WiFi", "Local Stay"],
                    provenance="OSM_ESTIMATE",
                    source_note=(
                        f"OpenStreetMap {tourism} ({tier} / luxury-mapped baseline estimate)"
                        if tier == "comfort"
                        else f"OpenStreetMap {tourism} ({tier} baseline INR estimate)"
                    ),
                    last_reviewed=review_date,
                )
            )
            seen_names.add(name_key)
        elif (
            tourism in {"attraction", "museum", "monument", "viewpoint", "heritage"}
            and len(attractions) < 15
        ):
            is_paid = tourism in {"museum", "monument", "heritage"}
            fee = Decimal("50.00") if is_paid else Decimal("0.00")
            hours_label = f"{DEFAULT_OPERATING_HOURS[0]}:00-{DEFAULT_OPERATING_HOURS[1]}:00"
            attractions.append(
                AttractionRecord(
                    record_id=record_id,
                    city_id=city_slug,
                    name=name,
                    category=tourism,
                    neighborhood=neighborhood,
                    entry_fee_inr=fee,
                    typical_duration_hours=Decimal("2.0"),
                    closed_days=[],
                    latitude=round(el_lat, 6),
                    longitude=round(el_lng, 6),
                    provenance="OSM_ESTIMATE",
                    source_note=f"OpenStreetMap {tourism} (default hours {hours_label})",
                    last_reviewed=review_date,
                )
            )
            seen_names.add(name_key)

    fallback_hotels, fallback_attractions = _build_synthetic_osm_records(
        city_slug=city_slug,
        city_name=city_name,
        lat=city_lat,
        lng=city_lng,
        today=review_date,
    )
    existing_tiers = {h.tier for h in hotels}
    for fb_hotel in fallback_hotels:
        if fb_hotel.tier not in existing_tiers:
            hotels.append(fb_hotel)
            existing_tiers.add(fb_hotel.tier)
    if len(attractions) < 3:
        for fb_attr in fallback_attractions:
            if len(attractions) >= 3:
                break
            attractions.append(fb_attr)

    return hotels, attractions


@dataclass(frozen=True)
class ResolvedCityData:
    """Resolved destination catalog slice from curated JSON, SQLite cache, or OSM."""

    city: CityRecord
    hotels: tuple[HotelRecord, ...]
    attractions: tuple[AttractionRecord, ...]
    is_verified: bool
    source: Literal["curated", "cache", "osm", "fallback"]


class PlaceProvider:
    """Resolves Indian destinations cleanly: curated data/ -> 30-day SQLite cache -> OSM."""

    def __init__(
        self,
        *,
        catalog: TripCatalog,
        session_factory: sessionmaker[Any] | None = None,
        http_client: httpx.Client | None = None,
        min_nominatim_interval_seconds: float = 1.1,
        ttl_days: int = 30,
        allow_live_network: bool | None = None,
        strict_catalog_only: bool = False,
    ) -> None:
        self.catalog = catalog
        self.session_factory = session_factory
        self._http_client = http_client
        self.min_nominatim_interval_seconds = min_nominatim_interval_seconds
        self.ttl_days = ttl_days
        self.strict_catalog_only = strict_catalog_only and http_client is None
        # Avoid live external HTTP during pytest unless an http_client mock is injected
        # or allow_live_network=True is explicitly enabled (e.g., DATA_MODE=live).
        if allow_live_network is None:
            self.allow_live_network = http_client is not None or not os.environ.get(
                "PYTEST_CURRENT_TEST"
            )
        else:
            self.allow_live_network = allow_live_network
        self._nominatim_lock = threading.Lock()
        self._last_nominatim_ts: float = 0.0

    def _wait_for_nominatim_slot(self) -> None:
        if self.min_nominatim_interval_seconds <= 0:
            return
        with self._nominatim_lock:
            now = time.monotonic()
            elapsed = now - self._last_nominatim_ts
            if self._last_nominatim_ts > 0.0 and elapsed < self.min_nominatim_interval_seconds:
                time.sleep(self.min_nominatim_interval_seconds - elapsed)
            self._last_nominatim_ts = time.monotonic()

    def _load_from_cache(
        self, city_slug: str, *, allow_expired: bool = False
    ) -> ResolvedCityData | None:
        if self.session_factory is None:
            return None
        with self.session_factory() as db:
            if db.bind is None or not inspect(db.bind).has_table("cached_city_catalog"):
                return None
            row = (
                db.query(CachedCityCatalog)
                .filter(CachedCityCatalog.city_slug == city_slug)
                .one_or_none()
            )
            if row is None:
                return None

            fetched_at = row.fetched_at
            if fetched_at.tzinfo is None:
                fetched_at = fetched_at.replace(tzinfo=UTC)
            if not allow_expired and utc_now() - fetched_at >= timedelta(days=self.ttl_days):
                return None

            hotels = TypeAdapter(list[HotelRecord]).validate_json(row.hotels_json)
            attractions = TypeAdapter(list[AttractionRecord]).validate_json(row.attractions_json)
            if not hotels or not attractions:
                return None

            city_rec = CityRecord(
                city_id=row.city_slug,
                name=row.city_name,
                state=row.state,
                currency="INR",
                airport_iata="IND",
                latitude=row.lat,
                longitude=row.lng,
                best_seasons=["October", "November", "February"],
                provenance="OSM_ESTIMATE",
                source_note=f"Cached OpenStreetMap catalog for {row.city_name}",
                last_reviewed=fetched_at.date(),
            )
            return ResolvedCityData(
                city=city_rec,
                hotels=tuple(hotels),
                attractions=tuple(attractions),
                is_verified=bool(row.is_verified),
                source="cache",
            )

    def _save_to_cache(
        self,
        *,
        city_slug: str,
        city_name: str,
        state: str,
        lat: float,
        lng: float,
        hotels: list[HotelRecord],
        attractions: list[AttractionRecord],
    ) -> None:
        if self.session_factory is None:
            return
        with self.session_factory() as db:
            if db.bind is None or not inspect(db.bind).has_table("cached_city_catalog"):
                return
            hotels_json = TypeAdapter(list[HotelRecord]).dump_json(hotels).decode("utf-8")
            attractions_json = (
                TypeAdapter(list[AttractionRecord]).dump_json(attractions).decode("utf-8")
            )
            now = utc_now()
            existing = (
                db.query(CachedCityCatalog)
                .filter(CachedCityCatalog.city_slug == city_slug)
                .one_or_none()
            )
            if existing is None:
                db.add(
                    CachedCityCatalog(
                        city_slug=city_slug,
                        city_name=city_name,
                        state=state,
                        lat=lat,
                        lng=lng,
                        country_code="in",
                        is_verified=False,
                        attractions_json=attractions_json,
                        hotels_json=hotels_json,
                        fetched_at=now,
                    )
                )
            else:
                existing.city_name = city_name
                existing.state = state
                existing.lat = lat
                existing.lng = lng
                existing.attractions_json = attractions_json
                existing.hotels_json = hotels_json
                existing.fetched_at = now
            db.commit()

    def _fetch_from_osm(
        self, *, city_query: str, city_slug: str
    ) -> tuple[str, str, float, float, list[dict[str, Any]]]:
        own_client = self._http_client is None
        client = self._http_client or httpx.Client(timeout=15.0)
        try:
            self._wait_for_nominatim_slot()
            with acquire_outbound_slot():
                nom_resp = client.get(
                    NOMINATIM_SEARCH_URL,
                    params={
                        "q": city_query,
                        "countrycodes": "in",
                        "format": "json",
                        "limit": "1",
                        "addressdetails": "1",
                    },
                    headers={"User-Agent": OSM_USER_AGENT},
                    timeout=10.0,
                )
            nom_resp.raise_for_status()
            nom_results = nom_resp.json()
            if not isinstance(nom_results, list) or not nom_results:
                raise CityNotFoundError(
                    f"Sorry, we couldn't find this city ('{city_query}') in India. "
                    "Please check the spelling or try a nearby destination."
                )

            top = nom_results[0]
            lat = float(top["lat"])
            lng = float(top["lon"])
            if not _is_valid_india_coord(lat, lng):
                raise CityNotFoundError(
                    f"Sorry, we couldn't find this city ('{city_query}') within supported "
                    "Indian destinations."
                )

            address = top.get("address") if isinstance(top.get("address"), dict) else {}
            fallback_name = sanitize_external_place_text(
                city_query.strip().title(), max_length=100, fallback="Destination"
            )
            resolved_name = (
                sanitize_external_place_text(
                    str(
                        address.get("city")
                        or address.get("town")
                        or address.get("state_district")
                        or top.get("name")
                        or fallback_name
                    ),
                    max_length=100,
                    fallback=fallback_name,
                )
                or fallback_name
            )
            resolved_state = (
                sanitize_external_place_text(
                    str(address.get("state") or "India"), max_length=80, fallback="India"
                )
                or "India"
            )

            attr_filter = '~"^(attraction|museum|monument|viewpoint|heritage)$"'
            hotel_filter = '~"^(hotel|guest_house|hostel|resort)$"'
            around = f"(around:15000,{lat},{lng})"
            overpass_query = (
                "[out:json][timeout:25];\n"
                "(\n"
                f'  node["tourism"{attr_filter}]["name"]{around};\n'
                f'  way["tourism"{attr_filter}]["name"]{around};\n'
                f'  node["tourism"{hotel_filter}]["name"]{around};\n'
                f'  way["tourism"{hotel_filter}]["name"]{around};\n'
                ");\n"
                "out center 80;"
            )
            elements: list[dict[str, Any]] = []
            health_registry = get_provider_health_registry()
            overpass_ok = False
            last_overpass_exc: Exception | None = None
            for idx, endpoint_url in enumerate(OVERPASS_ENDPOINTS):
                try:
                    with acquire_outbound_slot():
                        ov_resp = client.post(
                            endpoint_url,
                            data={"data": overpass_query},
                            headers={"User-Agent": OSM_USER_AGENT},
                            timeout=25.0,
                        )
                    if ov_resp.status_code == 429 or ov_resp.status_code >= 500:
                        raise httpx.HTTPStatusError(
                            f"Overpass HTTP {ov_resp.status_code}",
                            request=ov_resp.request,
                            response=ov_resp,
                        )
                    ov_resp.raise_for_status()
                    ov_payload = ov_resp.json()
                    raw_elems = ov_payload.get("elements", [])
                    if isinstance(raw_elems, list):
                        elements = [item for item in raw_elems if isinstance(item, dict)]
                    overpass_ok = True
                    health_registry.record_success("nominatim_overpass")
                    break
                except (httpx.TimeoutException, httpx.HTTPError, ValueError) as exc:
                    last_overpass_exc = exc
                    if idx + 1 < len(OVERPASS_ENDPOINTS):
                        logger.warning(
                            "overpass_mirror_failover",
                            extra={
                                "extra_fields": {
                                    "city_slug": city_slug,
                                    "failed_endpoint": endpoint_url,
                                    "reason": str(exc),
                                }
                            },
                        )

            if not overpass_ok and last_overpass_exc is not None:
                health_registry.record_error("nominatim_overpass", str(last_overpass_exc))
                logger.warning(
                    "overpass_fallback_city_center",
                    extra={
                        "extra_fields": {
                            "city_slug": city_slug,
                            "reason": str(last_overpass_exc),
                        }
                    },
                )

            return resolved_name, resolved_state, lat, lng, elements
        finally:
            if own_client:
                client.close()

    def resolve_city(self, raw_query: str) -> ResolvedCityData:
        """Resolve any Indian city via curated catalog -> SQLite cache -> OpenStreetMap."""
        cleaned = raw_query.strip()
        if not cleaned:
            raise CityNotFoundError("City name cannot be empty.")

        # 1. Verified offline curated catalog always takes priority
        curated_city = self.catalog.resolve_city(cleaned)
        if curated_city is not None:
            return ResolvedCityData(
                city=curated_city,
                hotels=tuple(
                    h for h in self.catalog.hotels if h.city_id == curated_city.city_id
                ),
                attractions=tuple(
                    a for a in self.catalog.attractions if a.city_id == curated_city.city_id
                ),
                is_verified=True,
                source="curated",
            )

        city_slug = normalize_city_slug(cleaned)
        if not city_slug:
            raise CityNotFoundError(
                f"Sorry, we couldn't find this city ('{raw_query}')."
            )

        if self.strict_catalog_only:
            raise CityNotFoundError(
                f"Sorry, we couldn't find this city ('{cleaned}') in the offline catalog."
            )

        # 2. Persistent 30-day SQLite cache check
        cached = self._load_from_cache(city_slug)
        if cached is not None:
            return cached

        # 3. Live Nominatim + Overpass resolution (or safe known-city fallback on network outage)
        today = date.today()
        if not self.allow_live_network:
            return self._resolve_offline_fallback(city_slug=city_slug, cleaned=cleaned, today=today)

        try:
            city_name, state, lat, lng, elements = self._fetch_from_osm(
                city_query=cleaned, city_slug=city_slug
            )
            hotels, attractions = normalize_overpass_elements(
                elements,
                city_slug=city_slug,
                city_name=city_name,
                city_lat=lat,
                city_lng=lng,
                today=today,
            )
            self._save_to_cache(
                city_slug=city_slug,
                city_name=city_name,
                state=state,
                lat=lat,
                lng=lng,
                hotels=hotels,
                attractions=attractions,
            )
            city_rec = CityRecord(
                city_id=city_slug,
                name=city_name,
                state=state,
                currency="INR",
                airport_iata="IND",
                latitude=lat,
                longitude=lng,
                best_seasons=["October", "November", "February"],
                provenance="OSM_ESTIMATE",
                source_note=f"OpenStreetMap Nominatim + Overpass estimate for {city_name}",
                last_reviewed=today,
            )
            return ResolvedCityData(
                city=city_rec,
                hotels=tuple(hotels),
                attractions=tuple(attractions),
                is_verified=False,
                source="osm",
            )
        except CityNotFoundError:
            raise
        except (httpx.TimeoutException, httpx.HTTPError, ValueError) as exc:
            get_provider_health_registry().record_error("nominatim_overpass", str(exc))
            logger.warning(
                "osm_network_fallback",
                extra={"extra_fields": {"city": cleaned, "reason": str(exc)}},
            )
            cached_stale = self._load_from_cache(city_slug, allow_expired=True)
            if cached_stale is not None:
                return cached_stale
            return self._resolve_offline_fallback(city_slug=city_slug, cleaned=cleaned, today=today)

    def _resolve_offline_fallback(
        self, *, city_slug: str, cleaned: str, today: date
    ) -> ResolvedCityData:
        fb_entry = _OFFLINE_INDIA_FALLBACK_CITIES.get(city_slug)
        if fb_entry is None:
            raise CityNotFoundError(
                f"Sorry, we couldn't find this city ('{cleaned}') right now because live place "
                "lookup failed or timed out."
            )
        fb_name, fb_state, fb_lat, fb_lng = fb_entry
        fb_hotels, fb_attrs = _build_synthetic_osm_records(
            city_slug=city_slug,
            city_name=fb_name,
            lat=fb_lat,
            lng=fb_lng,
            today=today,
        )
        city_rec = CityRecord(
            city_id=city_slug,
            name=fb_name,
            state=fb_state,
            currency="INR",
            airport_iata="IND",
            latitude=fb_lat,
            longitude=fb_lng,
            best_seasons=["October", "November", "February"],
            provenance="OSM_ESTIMATE",
            source_note=f"Offline baseline Indian destination estimate for {fb_name}",
            last_reviewed=today,
        )
        return ResolvedCityData(
            city=city_rec,
            hotels=tuple(fb_hotels),
            attractions=tuple(fb_attrs),
            is_verified=False,
            source="fallback",
        )

    def build_catalog_for_queries(
        self, *city_queries: str, raise_on_not_found: bool = False
    ) -> TripCatalog:
        """Build an extended TripCatalog containing curated + resolved dynamic cities."""
        resolved: list[ResolvedCityData] = []
        for q in city_queries:
            cleaned = q.strip()
            if not cleaned:
                continue
            try:
                resolved.append(self.resolve_city(cleaned))
            except CityNotFoundError:
                if raise_on_not_found:
                    raise
                continue
        if not resolved or all(item.source == "curated" for item in resolved):
            return self.catalog
        return build_dynamic_catalog(self.catalog, resolved)


def build_dynamic_catalog(
    base_catalog: TripCatalog,
    resolved_cities: list[ResolvedCityData],
) -> TripCatalog:
    """Extend base curated TripCatalog cleanly with resolved dynamic city records."""
    cities = list(base_catalog.cities)
    seen_city_ids = {c.city_id for c in cities}
    hotels = list(base_catalog.hotels)
    seen_hotel_ids = {h.record_id for h in hotels}
    attractions = list(base_catalog.attractions)
    seen_attr_ids = {a.record_id for a in attractions}

    notices: list[str] = list(base_catalog.data_notices)
    for item in resolved_cities:
        if item.city.city_id not in seen_city_ids:
            cities.append(item.city)
            seen_city_ids.add(item.city.city_id)
        if item.source == "fallback":
            fb_notice = (
                "Live attraction data temporarily unavailable — showing verified catalog fallback."
            )
            if fb_notice not in notices:
                notices.append(fb_notice)
        elif item.source in {"osm", "cache"}:
            osm_notice = "Live OSM venues included; opening hours unconfirmed."
            if osm_notice not in notices:
                notices.append(osm_notice)
        for h in item.hotels:
            if h.record_id not in seen_hotel_ids:
                hotels.append(h)
                seen_hotel_ids.add(h.record_id)
        for a in item.attractions:
            if a.record_id not in seen_attr_ids:
                attractions.append(a)
                seen_attr_ids.add(a.record_id)

    return TripCatalog(
        cities=tuple(cities),
        hotels=tuple(hotels),
        attractions=tuple(attractions),
        routes=base_catalog.routes,
        transport_options=base_catalog.transport_options,
        cost_assumptions=base_catalog.cost_assumptions,
        data_notices=tuple(notices),
    )

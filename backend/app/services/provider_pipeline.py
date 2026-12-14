"""Bridge orchestrating SerpApi, Geoapify, Open-Meteo, and Gemini for trip planning."""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.core.decimal_utils import quantize_inr
from app.core.errors import CityNotFoundError
from app.providers.gemini import GeminiProvider
from app.providers.geoapify import (
    AttractionPlace,
    GeoapifyProvider,
    GeocodedCity,
    RestaurantPlace,
)
from app.providers.open_meteo import OpenMeteoProvider, WeatherDay
from app.providers.serpapi import FlightQuote, HotelQuote, SerpApiProvider
from app.schemas.catalog import (
    AttractionRecord,
    CityRecord,
    HotelRecord,
    RouteRecord,
    TripCatalog,
)
from app.schemas.trip import DietaryTag, ProvenanceKind, StayTier
from app.services.context_providers import DailyWeatherForecast, DayContextBundle
from app.services.transport_provider import TransportOption

logger = logging.getLogger("tripmate.provider_pipeline")

_CITY_IATA_HINTS: dict[str, str] = {
    "delhi": "DEL",
    "new delhi": "DEL",
    "mumbai": "BOM",
    "bengaluru": "BLR",
    "bangalore": "BLR",
    "chennai": "MAA",
    "kolkata": "CCU",
    "hyderabad": "HYD",
    "jaipur": "JAI",
    "goa": "GOI",
    "kochi": "COK",
    "jodhpur": "JDH",
    "udaipur": "UDR",
    "varanasi": "VNS",
    "amritsar": "ATQ",
    "srinagar": "SXR",
    "leh": "IXL",
    "pune": "PNQ",
    "ahmedabad": "AMD",
}


def _slugify(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_") or "city"


def _iata_for(city_name: str, slug: str) -> str:
    cleaned = city_name.strip().lower()
    if cleaned in _CITY_IATA_HINTS:
        return _CITY_IATA_HINTS[cleaned]
    letters = re.sub(r"[^a-z]", "", slug.upper())
    return (letters[:3] or "IND").ljust(3, "X")


def _extract_short_city(formatted_name: str, raw_query: str) -> str:
    first_part = formatted_name.split(",")[0].strip()
    return first_part or raw_query.strip()


@dataclass(frozen=True)
class GroundedTripResources:
    """Resolved live/cached providers bundle ready for LangGraph execution & budget check."""

    catalog: TripCatalog
    transport_options: list[TransportOption]
    day_context: DayContextBundle
    weather_by_date: dict[date, WeatherDay] = field(default_factory=dict)
    attractions: list[AttractionPlace] = field(default_factory=list)
    data_notices: list[str] = field(default_factory=list)
    restaurants: list[RestaurantPlace] = field(default_factory=list)
    restaurant_search_ok: bool = False


def _city_record_from_geocoded(raw_query: str, geo: GeocodedCity) -> CityRecord:
    short_name = _extract_short_city(geo.formatted_name, raw_query)
    slug = _slugify(short_name)
    state_parts = [p.strip() for p in geo.formatted_name.split(",") if p.strip()]
    state = state_parts[1] if len(state_parts) > 1 else "India"
    return CityRecord(
        city_id=slug,
        name=short_name,
        state=state,
        airport_iata=_iata_for(short_name, slug),
        latitude=geo.lat,
        longitude=geo.lng,
        best_seasons=["October", "November", "December", "January", "February", "March"],
        provenance="LIVE" if geo.provenance_kind == "LIVE_API" else "OSM_ESTIMATE",
        source_note=f"{geo.source} ({geo.retrieved_at})",
        last_reviewed=date.today(),
    )


def _transport_option_from_flight(
    idx: int,
    flight: FlightQuote,
    *,
    origin_city_id: str,
    dest_city_id: str,
    distance_source: Literal["geoapify", "osrm", "haversine_straight_line"] = "geoapify",
    distance_is_approximate: bool = False,
) -> TransportOption:
    prov_badge: Literal["LIVE", "ESTIMATE"] = (
        "LIVE" if flight.provenance_kind == "LIVE_API" else "ESTIMATE"
    )
    flight_code = re.sub(r"[^a-z0-9]+", "_", flight.flight_number.lower()).strip("_") or str(idx)
    label_num = f" {flight.flight_number}" if flight.flight_number else ""
    stops_label = "Direct" if flight.stops == 0 else f"{flight.stops} stop(s)"
    return TransportOption(
        record_id=f"serp_flt_{idx}_{flight_code}",
        mode="flight",
        label=f"{flight.airline}{label_num} ({stops_label})",
        origin_city_id=origin_city_id,
        destination_city_id=dest_city_id,
        duration_minutes=max(15, int(flight.duration_min)),
        one_way_group_fare_inr=quantize_inr(flight.price_inr),
        round_trip_group_fare_inr=quantize_inr(flight.price_inr),
        min_round_trip_inr=quantize_inr(flight.price_inr),
        max_round_trip_inr=quantize_inr(flight.price_inr),
        schedule_provenance=prov_badge,
        fare_provenance=prov_badge,
        provenance_kind=flight.provenance_kind,
        distance_source=distance_source,
        distance_is_approximate=distance_is_approximate,
        calculation_note=(
            f"SerpApi Google Flights total fare ₹{quantize_inr(flight.price_inr)} "
            f"({stops_label}, retrieved {flight.retrieved_at})."
        ),
        source_note=f"{flight.source} · Retrieved {flight.retrieved_at}",
        rationale=f"{flight.airline}{label_num} ({stops_label}) via {flight.source}.",
        airline=flight.airline,
        flight_number=flight.flight_number,
        departure_time=flight.departure_time,
        arrival_time=flight.arrival_time,
        stops=flight.stops,
        booking_link=flight.booking_link,
        source=flight.source,
        retrieved_at=flight.retrieved_at,
    )


def _classify_hotel_tier(
    idx: int, total_count: int, nightly_inr: Decimal
) -> StayTier:
    if nightly_inr > Decimal("0.00"):
        if nightly_inr <= Decimal("3000.00"):
            return "budget"
        if nightly_inr <= Decimal("7500.00"):
            return "midrange"
        return "comfort"
    if total_count <= 1 or idx % 3 == 0:
        return "budget"
    if idx % 3 == 1:
        return "midrange"
    return "comfort"


def _hotel_record_from_quote(
    idx: int,
    total_count: int,
    quote: HotelQuote,
    *,
    city_rec: CityRecord,
    nights: int,
) -> HotelRecord:
    nightly = quote.nightly_rate_inr
    if nightly is None and quote.total_rate_inr is not None and nights > 0:
        nightly = quantize_inr(quote.total_rate_inr / Decimal(nights))
    resolved_nightly = quantize_inr(nightly or Decimal("0.00"))
    prov_kind: ProvenanceKind = (
        quote.provenance_kind if resolved_nightly > Decimal("0.00") else "UNAVAILABLE"
    )
    lat = quote.lat if quote.lat is not None else city_rec.latitude
    lng = quote.lng if quote.lng is not None else city_rec.longitude
    return HotelRecord(
        record_id=f"serp_htl_{idx}_{_slugify(quote.name)[:24]}",
        city_id=city_rec.city_id,
        name=quote.name,
        category="hotel",
        tier=_classify_hotel_tier(idx, total_count, resolved_nightly),
        neighborhood=quote.address or city_rec.name,
        nightly_rate_inr=resolved_nightly,
        max_guests=2,
        latitude=lat,
        longitude=lng,
        amenities=[],
        rating=quote.rating,
        tax_status=quote.tax_status,
        booking_link=quote.booking_link,
        retrieved_at=quote.retrieved_at,
        provenance="LIVE" if prov_kind == "LIVE_API" else "ESTIMATE",
        provenance_kind=prov_kind,
        source_note=f"{quote.source} · Tax status: {quote.tax_status} · {quote.retrieved_at}",
        last_reviewed=date.today(),
    )


def _attraction_record_from_place(
    place: AttractionPlace,
    *,
    city_id: str,
) -> AttractionRecord:
    return AttractionRecord(
        record_id=place.place_id,
        city_id=city_id,
        name=place.name,
        category=place.category or "sight",
        neighborhood=place.address or "City Center",
        entry_fee_inr=Decimal("0.00"),
        foreign_fee_inr=None,
        typical_duration_hours=Decimal("2.0"),
        closed_days=[],
        opening_hours_text=place.opening_hours or "hours unverified",
        provenance_kind=place.provenance_kind,
        latitude=place.lat,
        longitude=place.lng,
        provenance="OSM_ESTIMATE",
        source_note=f"{place.source} · Hours: {place.opening_hours or 'hours unverified'}",
        last_reviewed=date.today(),
    )


def build_gemini_provider(settings: Settings) -> GeminiProvider:
    """Construct GeminiProvider aligned with application runtime settings."""
    return GeminiProvider(
        llm_provider=settings.llm_provider,
        api_key=settings.gemini_api_key,
        model=settings.gemini_model,
        timeout_seconds=settings.llm_request_timeout_seconds,
    )


def resolve_trip_grounding(
    *,
    origin_query: str,
    destination_query: str,
    start_date: date,
    end_date: date,
    num_travelers: int,
    settings: Settings,
    session_factory: sessionmaker[Session] | None = None,
    geoapify_provider: GeoapifyProvider | None = None,
    serpapi_provider: SerpApiProvider | None = None,
    open_meteo_provider: OpenMeteoProvider | None = None,
    dietary_preferences: Sequence[DietaryTag] = (),
) -> GroundedTripResources:
    """Fetch grounded Geoapify places/routing/restaurants, SerpApi flights/hotels, weather."""
    geoapify = geoapify_provider or GeoapifyProvider(
        api_key=settings.geoapify_api_key,
        data_mode=settings.data_mode,
        session_factory=session_factory,
    )
    serpapi = serpapi_provider or SerpApiProvider(
        api_key=settings.serpapi_api_key,
        data_mode=settings.data_mode,
        session_factory=session_factory,
    )
    open_meteo = open_meteo_provider or OpenMeteoProvider(
        base_url=settings.open_meteo_base_url,
        data_mode=settings.data_mode,
    )

    try:
        origin_geo = geoapify.geocode_city(origin_query)
        dest_geo = geoapify.geocode_city(destination_query)
    except (ValueError, LookupError, RuntimeError) as exc:
        raise CityNotFoundError(str(exc)) from exc

    origin_rec = _city_record_from_geocoded(origin_query, origin_geo)
    dest_rec = _city_record_from_geocoded(destination_query, dest_geo)
    if origin_rec.city_id == dest_rec.city_id:
        raise ValueError("origin_city and destination_city must resolve to different destinations")

    notices: list[str] = []

    route_dist = geoapify.route_distance(
        (origin_rec.latitude, origin_rec.longitude),
        (dest_rec.latitude, dest_rec.longitude),
    )
    if route_dist.is_approximate:
        notices.append(
            "Intercity distance uses straight-line distance (approximate) "
            "because Geoapify Routing was unavailable (not road distance)."
        )
    route_distance_source: Literal["geoapify", "osrm", "haversine_straight_line"] = (
        "geoapify" if not route_dist.is_approximate else "haversine_straight_line"
    )
    route_rec = RouteRecord(
        route_id=f"rt_{origin_rec.city_id}_{dest_rec.city_id}",
        origin_city_id=origin_rec.city_id,
        destination_city_id=dest_rec.city_id,
        distance_km=max(Decimal("1.00"), route_dist.distance_km),
        duration_minutes=max(1, route_dist.duration_min),
        distance_source=route_distance_source,
        provenance="LIVE" if not route_dist.is_approximate else "OSM_ESTIMATE",
        source_note=f"{route_dist.source} ({route_dist.retrieved_at})",
        last_reviewed=date.today(),
    )

    places = geoapify.search_attractions(dest_rec.latitude, dest_rec.longitude, limit=15)
    attractions = [_attraction_record_from_place(p, city_id=dest_rec.city_id) for p in places]
    if any(p.opening_hours == "hours unverified" for p in places):
        notices.append(
            "Opening hours for some Geoapify attractions are unverified; "
            "confirm gate timings locally."
        )

    restaurants: list[RestaurantPlace] = []
    restaurant_search_ok = False
    try:
        food_result = geoapify.search_restaurants(
            dest_rec.latitude,
            dest_rec.longitude,
            dietary=list(dietary_preferences),
            limit=20,
        )
        restaurants = list(food_result.places)
        restaurant_search_ok = food_result.search_ok
    except Exception:  # noqa: BLE001 - optional food search must never block planning
        logger.warning("restaurant_search_failed", exc_info=True)

    flights = serpapi.search_flights(
        origin=origin_rec.name,
        destination=dest_rec.name,
        outbound_date=start_date.isoformat(),
        return_date=end_date.isoformat(),
        adults=num_travelers,
        currency=settings.default_currency,
    )
    if serpapi.last_notice:
        notices.append(serpapi.last_notice)
    transport_options = [
        _transport_option_from_flight(
            idx,
            flt,
            origin_city_id=origin_rec.city_id,
            dest_city_id=dest_rec.city_id,
            distance_source=route_distance_source,
            distance_is_approximate=route_dist.is_approximate,
        )
        for idx, flt in enumerate(flights, start=1)
    ]
    if not transport_options:
        transport_options = [
            TransportOption(
                record_id=f"flight_unavailable_{origin_rec.city_id}_{dest_rec.city_id}",
                mode="flight",
                label=(
                    f"Flights ({origin_rec.airport_iata} -> {dest_rec.airport_iata}) "
                    "— Price Unavailable"
                ),
                origin_city_id=origin_rec.city_id,
                destination_city_id=dest_rec.city_id,
                duration_minutes=120,
                one_way_group_fare_inr=Decimal("0.00"),
                round_trip_group_fare_inr=Decimal("0.00"),
                schedule_provenance="ESTIMATE",
                fare_provenance="ESTIMATE",
                provenance_kind="UNAVAILABLE",
                distance_source=route_distance_source,
                distance_is_approximate=route_dist.is_approximate,
                calculation_note=(
                    serpapi.last_notice
                    or "SerpApi flight quotes unavailable; check live fares externally."
                ),
                source_note="SerpApi Google Flights unavailable",
                rationale="Check Google Flights directly for current live fares.",
            )
        ]

    hotels = serpapi.search_hotels(
        destination=dest_rec.name,
        check_in=start_date.isoformat(),
        check_out=end_date.isoformat(),
        adults=num_travelers,
        currency=settings.default_currency,
    )
    if serpapi.last_notice and serpapi.last_notice not in notices:
        notices.append(serpapi.last_notice)

    nights = max(1, (end_date - start_date).days)
    hotel_records = [
        _hotel_record_from_quote(idx, len(hotels), h, city_rec=dest_rec, nights=nights)
        for idx, h in enumerate(hotels, start=1)
    ]
    if not hotel_records:
        hotel_records = [
            HotelRecord(
                record_id=f"hotel_unavailable_{dest_rec.city_id}",
                city_id=dest_rec.city_id,
                name=f"{dest_rec.name} Stay (Price Unavailable)",
                category="hotel",
                tier="budget",
                neighborhood=dest_rec.name,
                nightly_rate_inr=Decimal("0.00"),
                max_guests=2,
                latitude=dest_rec.latitude,
                longitude=dest_rec.longitude,
                provenance="ESTIMATE",
                provenance_kind="UNAVAILABLE",
                tax_status="unknown",
                source_note=(
                    serpapi.last_notice
                    or "SerpApi Google Hotels quote unavailable; check live prices externally."
                ),
                last_reviewed=date.today(),
            )
        ]

    weather_raw = open_meteo.get_forecast(
        latitude=dest_rec.latitude,
        longitude=dest_rec.longitude,
        start_date=start_date,
        end_date=end_date,
    )
    weather_by_date: dict[date, DailyWeatherForecast] = {
        dt: DailyWeatherForecast(
            trip_date=w.trip_date,
            temp_max_c=w.temp_max_c,
            temp_min_c=w.temp_min_c,
            precip_prob=w.precip_prob,
            condition=w.condition,
        )
        for dt, w in weather_raw.items()
    }
    if not weather_by_date:
        notices.append("Weather forecast unavailable — itinerary not weather-adjusted.")

    catalog = TripCatalog(
        cities=tuple([origin_rec, dest_rec]),
        hotels=tuple(hotel_records),
        attractions=tuple(attractions),
        routes=tuple([route_rec]),
    )
    return GroundedTripResources(
        catalog=catalog,
        transport_options=transport_options,
        day_context=DayContextBundle(weather_by_date=weather_by_date, holidays_by_date={}),
        weather_by_date=weather_raw,
        attractions=places,
        data_notices=notices,
        restaurants=restaurants,
        restaurant_search_ok=restaurant_search_ok,
    )


def resolve_city_catalog_via_geoapify(
    *,
    destination_query: str,
    origin_query: str | None = None,
    settings: Settings,
    session_factory: sessionmaker[Session] | None = None,
    geoapify_provider: GeoapifyProvider | None = None,
) -> TripCatalog:
    """Resolve city coordinates and Geoapify attractions (7d cache) without SerpApi calls."""
    geoapify = geoapify_provider or GeoapifyProvider(
        api_key=settings.geoapify_api_key,
        data_mode=settings.data_mode,
        session_factory=session_factory,
    )
    cities: list[CityRecord] = []
    if origin_query:
        orig_geo = geoapify.geocode_city(origin_query)
        cities.append(_city_record_from_geocoded(origin_query, orig_geo))
    dest_geo = geoapify.geocode_city(destination_query)
    dest_rec = _city_record_from_geocoded(destination_query, dest_geo)
    cities.append(dest_rec)
    places = geoapify.search_attractions(dest_rec.latitude, dest_rec.longitude, limit=15)
    attractions = [_attraction_record_from_place(p, city_id=dest_rec.city_id) for p in places]
    return TripCatalog(
        cities=tuple(cities),
        hotels=(),
        attractions=tuple(attractions),
        routes=(),
    )


def ensure_min_valid_window(start_date: date, end_date: date) -> tuple[date, date]:
    """Guarantee at least 1 night between dates."""
    if end_date <= start_date:
        return start_date, start_date + timedelta(days=1)
    return start_date, end_date

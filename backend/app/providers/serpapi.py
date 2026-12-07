"""SerpApi Google Flights & Google Hotels provider with 6h SQLite cache and 240/250 quota."""

from __future__ import annotations

import logging
import re
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Literal
from urllib.parse import urlencode

import httpx
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session, sessionmaker

from app.core.decimal_utils import quantize_inr
from app.core.provider_health import acquire_outbound_slot, get_provider_health_registry
from app.providers._cache import (
    get_monthly_quota_count,
    increment_monthly_quota,
    read_provider_cache,
    utc_iso_now,
    write_provider_cache,
)

logger = logging.getLogger("tripmate.providers.serpapi")

SERPAPI_SEARCH_URL = "https://serpapi.com/search.json"
SERPAPI_CACHE_TTL = timedelta(hours=6)
SERPAPI_MONTHLY_HARD_LIMIT = 240
SERPAPI_MONTHLY_PLAN_LIMIT = 250

_INDIAN_CITY_IATA: dict[str, str] = {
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


class FlightQuote(BaseModel):
    """Normalized flight quote retrieved from SerpApi Google Flights or cache/fixture."""

    model_config = ConfigDict(extra="forbid")

    airline: str
    flight_number: str
    departure_time: str
    arrival_time: str
    duration_min: int
    stops: int
    price_inr: Decimal
    booking_link: str
    source: str = "SerpApi Google Flights"
    retrieved_at: str
    provenance_kind: Literal["LIVE_API", "CACHED_API"] = "LIVE_API"


class HotelQuote(BaseModel):
    """Normalized hotel quote retrieved from SerpApi Google Hotels or cache/fixture."""

    model_config = ConfigDict(extra="forbid")

    name: str
    rating: float | None = None
    address: str = ""
    lat: float | None = None
    lng: float | None = None
    nightly_rate_inr: Decimal | None = None
    total_rate_inr: Decimal | None = None
    tax_status: Literal["included", "excluded", "unknown"] = "unknown"
    booking_link: str
    source: str = "SerpApi Google Hotels"
    retrieved_at: str
    provenance_kind: Literal["LIVE_API", "CACHED_API"] = "LIVE_API"


def _resolve_iata_or_query(value: str) -> str:
    cleaned = value.strip()
    if len(cleaned) == 3 and cleaned.isalpha():
        return cleaned.upper()
    return _INDIAN_CITY_IATA.get(cleaned.lower(), cleaned)


def _to_decimal_or_none(raw: Any) -> Decimal | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float, Decimal)):
        try:
            dec = quantize_inr(Decimal(str(raw)))
            return dec if dec >= Decimal("0.00") else None
        except InvalidOperation:
            return None
    if isinstance(raw, str):
        digits = re.sub(r"[^\d.]", "", raw)
        if not digits:
            return None
        try:
            dec = quantize_inr(Decimal(digits))
            return dec if dec >= Decimal("0.00") else None
        except InvalidOperation:
            return None
    return None


def _build_google_flights_link(
    origin: str, destination: str, outbound_date: str, return_date: str | None
) -> str:
    parts = [f"Flights from {origin} to {destination} on {outbound_date}"]
    if return_date:
        parts.append(f"returning {return_date}")
    return f"https://www.google.com/travel/flights?{urlencode({'q': ' '.join(parts)})}"


def _build_booking_hotel_link(
    hotel_name: str, destination: str, check_in: str, check_out: str, adults: int
) -> str:
    params = {
        "ss": f"{hotel_name} {destination}".strip(),
        "checkin": check_in,
        "checkout": check_out,
        "group_adults": str(max(1, adults)),
    }
    return f"https://www.booking.com/searchresults.html?{urlencode(params)}"


class SerpApiProvider:
    """Queries SerpApi Google Flights & Google Hotels with 6h SQLite cache & 240/250 quota."""

    def __init__(
        self,
        *,
        api_key: str = "",
        data_mode: Literal["live", "fixture"] = "fixture",
        session_factory: sessionmaker[Session] | None = None,
        http_client: httpx.Client | None = None,
        timeout_seconds: float = 15.0,
        monthly_hard_limit: int = SERPAPI_MONTHLY_HARD_LIMIT,
    ) -> None:
        self._api_key = api_key.strip()
        self._data_mode = data_mode
        self._session_factory = session_factory
        self._http_client = http_client
        self._timeout_seconds = timeout_seconds
        self._monthly_hard_limit = monthly_hard_limit
        self.last_notice: str | None = None

    def get_monthly_usage(self) -> int:
        """Return current UTC-month SerpApi live request counter."""
        return get_monthly_quota_count(self._session_factory, provider="serpapi")

    def search_flights(
        self,
        origin: str,
        destination: str,
        outbound_date: str,
        return_date: str,
        adults: int,
        currency: str = "INR",
    ) -> list[FlightQuote]:
        """Search SerpApi google_flights with 6h SQLite cache, 240/250 quota, & fixture mode."""
        self.last_notice = None
        dep_id = _resolve_iata_or_query(origin)
        arr_id = _resolve_iata_or_query(destination)
        cache_key = (
            f"serpapi:flights:{dep_id}:{arr_id}:{outbound_date}:{return_date}:{adults}:{currency}"
        )

        cached = read_provider_cache(self._session_factory, cache_key, allow_expired=False)
        if cached is not None and isinstance(cached.payload, list):
            return [
                FlightQuote.model_validate({**item, "provenance_kind": "CACHED_API"})
                for item in cached.payload
            ]

        if self._data_mode == "fixture" and self._http_client is None:
            return self._fixture_flights(origin, destination, outbound_date, return_date, adults)

        if not self._api_key and self._http_client is None:
            self.last_notice = "SerpApi key not configured; flight quotes unavailable."
            return []

        allowed, current_count = increment_monthly_quota(
            self._session_factory,
            provider="serpapi",
            hard_limit=self._monthly_hard_limit,
        )
        if not allowed:
            self.last_notice = (
                f"Monthly SerpApi request limit reached "
                f"({current_count}/{SERPAPI_MONTHLY_PLAN_LIMIT}); "
                "using cached data where available."
            )
            stale = read_provider_cache(self._session_factory, cache_key, allow_expired=True)
            if stale is not None and isinstance(stale.payload, list):
                return [
                    FlightQuote.model_validate({**item, "provenance_kind": "CACHED_API"})
                    for item in stale.payload
                ]
            return []

        params = {
            "engine": "google_flights",
            "departure_id": dep_id,
            "arrival_id": arr_id,
            "outbound_date": outbound_date,
            "return_date": return_date,
            "adults": str(max(1, adults)),
            "currency": currency,
            "hl": "en",
            "gl": "in",
            "api_key": self._api_key or "test-key",
        }
        payload = self._fetch_serpapi_json(params)
        if payload is None:
            stale = read_provider_cache(self._session_factory, cache_key, allow_expired=True)
            if stale is not None and isinstance(stale.payload, list):
                self.last_notice = "SerpApi temporarily unreachable; showing cached flight quotes."
                return [
                    FlightQuote.model_validate({**item, "provenance_kind": "CACHED_API"})
                    for item in stale.payload
                ]
            self.last_notice = "SerpApi flight lookup unavailable; check live fares externally."
            return []

        retrieved_at = utc_iso_now()
        quotes = self._parse_flights_payload(
            payload,
            origin=origin,
            destination=destination,
            outbound_date=outbound_date,
            return_date=return_date,
            retrieved_at=retrieved_at,
        )
        write_provider_cache(
            self._session_factory,
            cache_key=cache_key,
            provider="serpapi",
            payload=[q.model_dump(mode="json") for q in quotes],
            ttl=SERPAPI_CACHE_TTL,
        )
        return quotes

    def search_hotels(
        self,
        destination: str,
        check_in: str,
        check_out: str,
        adults: int,
        currency: str = "INR",
    ) -> list[HotelQuote]:
        """Search SerpApi google_hotels with 6h SQLite cache, 240/250 quota, & fixture mode."""
        self.last_notice = None
        dest_norm = re.sub(r"\s+", "_", destination.strip().lower())
        cache_key = f"serpapi:hotels:{dest_norm}:{check_in}:{check_out}:{adults}:{currency}"

        cached = read_provider_cache(self._session_factory, cache_key, allow_expired=False)
        if cached is not None and isinstance(cached.payload, list):
            return [
                HotelQuote.model_validate({**item, "provenance_kind": "CACHED_API"})
                for item in cached.payload
            ]

        if self._data_mode == "fixture" and self._http_client is None:
            return self._fixture_hotels(destination, check_in, check_out, adults)

        if not self._api_key and self._http_client is None:
            self.last_notice = "SerpApi key not configured; hotel quotes unavailable."
            return []

        allowed, current_count = increment_monthly_quota(
            self._session_factory,
            provider="serpapi",
            hard_limit=self._monthly_hard_limit,
        )
        if not allowed:
            self.last_notice = (
                f"Monthly SerpApi request limit reached "
                f"({current_count}/{SERPAPI_MONTHLY_PLAN_LIMIT}); "
                "using cached data where available."
            )
            stale = read_provider_cache(self._session_factory, cache_key, allow_expired=True)
            if stale is not None and isinstance(stale.payload, list):
                return [
                    HotelQuote.model_validate({**item, "provenance_kind": "CACHED_API"})
                    for item in stale.payload
                ]
            return []

        params = {
            "engine": "google_hotels",
            "q": f"Hotels in {destination.strip()}",
            "check_in_date": check_in,
            "check_out_date": check_out,
            "adults": str(max(1, adults)),
            "currency": currency,
            "hl": "en",
            "gl": "in",
            "api_key": self._api_key or "test-key",
        }
        payload = self._fetch_serpapi_json(params)
        if payload is None:
            stale = read_provider_cache(self._session_factory, cache_key, allow_expired=True)
            if stale is not None and isinstance(stale.payload, list):
                self.last_notice = "SerpApi temporarily unreachable; showing cached hotel quotes."
                return [
                    HotelQuote.model_validate({**item, "provenance_kind": "CACHED_API"})
                    for item in stale.payload
                ]
            self.last_notice = "SerpApi hotel lookup unavailable; check live rates externally."
            return []

        retrieved_at = utc_iso_now()
        quotes = self._parse_hotels_payload(
            payload,
            destination=destination,
            check_in=check_in,
            check_out=check_out,
            adults=adults,
            retrieved_at=retrieved_at,
        )
        write_provider_cache(
            self._session_factory,
            cache_key=cache_key,
            provider="serpapi",
            payload=[q.model_dump(mode="json") for q in quotes],
            ttl=SERPAPI_CACHE_TTL,
        )
        return quotes

    def _fetch_serpapi_json(self, params: dict[str, str]) -> dict[str, Any] | None:
        registry = get_provider_health_registry()
        health_key: Literal["serpapi_flights", "serpapi_hotels"] = (
            "serpapi_hotels" if params.get("engine") == "google_hotels" else "serpapi_flights"
        )
        try:
            with acquire_outbound_slot():
                if self._http_client is not None:
                    resp = self._http_client.get(
                        SERPAPI_SEARCH_URL, params=params, timeout=self._timeout_seconds
                    )
                else:
                    with httpx.Client(timeout=self._timeout_seconds) as client:
                        resp = client.get(SERPAPI_SEARCH_URL, params=params)
                resp.raise_for_status()
                data = resp.json()
                if not isinstance(data, dict):
                    raise ValueError("Invalid non-object JSON from SerpApi")
                registry.record_success(health_key)
                return data
        except (httpx.HTTPError, httpx.TimeoutException, ValueError) as exc:
            registry.record_error(health_key, str(exc))
            logger.warning("serpapi_request_failed", extra={"extra_fields": {"error": str(exc)}})
            return None

    @staticmethod
    def _parse_flights_payload(
        payload: dict[str, Any],
        *,
        origin: str,
        destination: str,
        outbound_date: str,
        return_date: str,
        retrieved_at: str,
    ) -> list[FlightQuote]:
        raw_groups: list[Any] = []
        for key in ("best_flights", "other_flights"):
            items = payload.get(key)
            if isinstance(items, list):
                raw_groups.extend(items)

        meta_url = ""
        meta = payload.get("search_metadata")
        if isinstance(meta, dict) and isinstance(meta.get("google_flights_url"), str):
            meta_url = meta["google_flights_url"]
        fallback_link = meta_url or _build_google_flights_link(
            origin, destination, outbound_date, return_date
        )

        quotes: list[FlightQuote] = []
        for entry in raw_groups:
            if not isinstance(entry, dict):
                continue
            price = _to_decimal_or_none(entry.get("price"))
            if price is None or price <= Decimal("0.00"):
                continue

            legs = entry.get("flights")
            leg_list = (
                [leg for leg in legs if isinstance(leg, dict)]
                if isinstance(legs, list)
                else []
            )
            first_leg = leg_list[0] if leg_list else {}
            last_leg = leg_list[-1] if leg_list else {}

            dep_info = first_leg.get("departure_airport") or {}
            arr_info = last_leg.get("arrival_airport") or {}

            airline = str(first_leg.get("airline") or "Domestic Carrier").strip()
            flight_no = str(first_leg.get("flight_number") or "N/A").strip()
            dep_time = str(dep_info.get("time") or outbound_date).strip()
            arr_time = str(arr_info.get("time") or outbound_date).strip()
            duration_raw = entry.get("total_duration") or first_leg.get("duration") or 120
            duration_min = (
                max(1, int(duration_raw)) if isinstance(duration_raw, (int, float)) else 120
            )
            stops = max(0, len(leg_list) - 1) if leg_list else 0
            booking_link = str(entry.get("booking_link") or fallback_link)

            quotes.append(
                FlightQuote(
                    airline=airline,
                    flight_number=flight_no,
                    departure_time=dep_time,
                    arrival_time=arr_time,
                    duration_min=duration_min,
                    stops=stops,
                    price_inr=price,
                    booking_link=booking_link,
                    source="SerpApi Google Flights",
                    retrieved_at=retrieved_at,
                    provenance_kind="LIVE_API",
                )
            )
        return quotes

    @staticmethod
    def _parse_hotels_payload(
        payload: dict[str, Any],
        *,
        destination: str,
        check_in: str,
        check_out: str,
        adults: int,
        retrieved_at: str,
    ) -> list[HotelQuote]:
        props = payload.get("properties")
        if not isinstance(props, list):
            return []

        try:
            nights = max(1, (date.fromisoformat(check_out) - date.fromisoformat(check_in)).days)
        except ValueError:
            nights = 1

        quotes: list[HotelQuote] = []
        for prop in props:
            if not isinstance(prop, dict):
                continue
            name = str(prop.get("name") or "").strip()
            if not name:
                continue

            raw_rating = prop.get("overall_rating")
            rating = float(raw_rating) if isinstance(raw_rating, (int, float)) else None
            raw_gps = prop.get("gps_coordinates")
            gps: dict[str, Any] = raw_gps if isinstance(raw_gps, dict) else {}
            lat = (
                float(gps["latitude"]) if isinstance(gps.get("latitude"), (int, float)) else None
            )
            lng = (
                float(gps["longitude"])
                if isinstance(gps.get("longitude"), (int, float))
                else None
            )
            address = str(prop.get("address") or prop.get("neighborhood") or destination).strip()

            raw_rate = prop.get("rate_per_night")
            rate_obj: dict[str, Any] = raw_rate if isinstance(raw_rate, dict) else {}
            raw_total = prop.get("total_rate")
            total_obj: dict[str, Any] = raw_total if isinstance(raw_total, dict) else {}

            nightly_incl = _to_decimal_or_none(rate_obj.get("extracted_lowest"))
            nightly_excl = _to_decimal_or_none(rate_obj.get("extracted_before_taxes_fees"))
            nightly_rate = nightly_incl if nightly_incl is not None else nightly_excl

            total_incl = _to_decimal_or_none(total_obj.get("extracted_lowest"))
            total_excl = _to_decimal_or_none(total_obj.get("extracted_before_taxes_fees"))
            total_rate = total_incl if total_incl is not None else total_excl
            if total_rate is None and nightly_rate is not None:
                total_rate = quantize_inr(nightly_rate * Decimal(nights))

            tax_status: Literal["included", "excluded", "unknown"] = "unknown"
            if nightly_incl is not None and nightly_excl is not None:
                tax_status = "included" if nightly_incl >= nightly_excl else "excluded"
            elif nightly_excl is not None and nightly_incl is None:
                tax_status = "excluded"

            booking_link = str(
                prop.get("link")
                or _build_booking_hotel_link(name, destination, check_in, check_out, adults)
            )
            quotes.append(
                HotelQuote(
                    name=name,
                    rating=rating,
                    address=address,
                    lat=lat,
                    lng=lng,
                    nightly_rate_inr=nightly_rate,
                    total_rate_inr=total_rate,
                    tax_status=tax_status,
                    booking_link=booking_link,
                    source="SerpApi Google Hotels",
                    retrieved_at=retrieved_at,
                    provenance_kind="LIVE_API",
                )
            )
        return quotes

    @staticmethod
    def _fixture_flights(
        origin: str,
        destination: str,
        outbound_date: str,
        return_date: str,
        adults: int,
    ) -> list[FlightQuote]:
        retrieved_at = utc_iso_now()
        link = _build_google_flights_link(origin, destination, outbound_date, return_date)
        return [
            FlightQuote(
                airline="IndiGo",
                flight_number="6E 204",
                departure_time=f"{outbound_date} 08:15",
                arrival_time=f"{outbound_date} 10:25",
                duration_min=130,
                stops=0,
                price_inr=quantize_inr(Decimal("4850.00") * Decimal(max(1, adults))),
                booking_link=link,
                source="SerpApi Google Flights (Fixture)",
                retrieved_at=retrieved_at,
                provenance_kind="CACHED_API",
            ),
            FlightQuote(
                airline="Air India",
                flight_number="AI 471",
                departure_time=f"{outbound_date} 14:10",
                arrival_time=f"{outbound_date} 16:35",
                duration_min=145,
                stops=0,
                price_inr=quantize_inr(Decimal("5420.00") * Decimal(max(1, adults))),
                booking_link=link,
                source="SerpApi Google Flights (Fixture)",
                retrieved_at=retrieved_at,
                provenance_kind="CACHED_API",
            ),
        ]

    @staticmethod
    def _fixture_hotels(
        destination: str,
        check_in: str,
        check_out: str,
        adults: int,
    ) -> list[HotelQuote]:
        retrieved_at = utc_iso_now()
        try:
            nights = max(1, (date.fromisoformat(check_out) - date.fromisoformat(check_in)).days)
        except ValueError:
            nights = 1
        city = destination.strip() or "Jaipur"
        return [
            HotelQuote(
                name=f"Heritage Haveli {city}",
                rating=4.3,
                address=f"Central Quarter, {city}",
                lat=None,
                lng=None,
                nightly_rate_inr=Decimal("3200.00"),
                total_rate_inr=quantize_inr(Decimal("3200.00") * Decimal(nights)),
                tax_status="included",
                booking_link=_build_booking_hotel_link(
                    f"Heritage Haveli {city}", city, check_in, check_out, adults
                ),
                source="SerpApi Google Hotels (Fixture)",
                retrieved_at=retrieved_at,
                provenance_kind="CACHED_API",
            ),
            HotelQuote(
                name=f"Backpacker Hostel {city}",
                rating=4.1,
                address=f"Station Road, {city}",
                lat=None,
                lng=None,
                nightly_rate_inr=Decimal("1400.00"),
                total_rate_inr=quantize_inr(Decimal("1400.00") * Decimal(nights)),
                tax_status="excluded",
                booking_link=_build_booking_hotel_link(
                    f"Backpacker Hostel {city}", city, check_in, check_out, adults
                ),
                source="SerpApi Google Hotels (Fixture)",
                retrieved_at=retrieved_at,
                provenance_kind="CACHED_API",
            ),
        ]

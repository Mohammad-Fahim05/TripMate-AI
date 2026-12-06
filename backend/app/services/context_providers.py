"""Cached Open-Meteo weather and Nager.Date Indian holiday adapters with silent fallback."""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from datetime import date
from typing import Any

import httpx

from app.core.provider_health import acquire_outbound_slot, get_provider_health_registry

logger = logging.getLogger("tripmate.context")

OPEN_METEO_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
NAGER_PUBLIC_HOLIDAYS_URL = "https://date.nager.at/api/v4/PublicHolidays/{year}/IN"

RAINY_PRECIP_THRESHOLD = 60

INDOOR_CATEGORIES = frozenset({"museum", "gallery", "palace", "market", "cultural"})
_INDOOR_KEYWORDS = (
    "museum",
    "gallery",
    "palace",
    "indoor",
    "bazaar",
    "market",
    "haveli",
    "planetarium",
    "aquarium",
    "mall",
    "empress",
    "library",
)


def is_indoor_attraction(*, category: str, name: str = "") -> bool:
    """Return True if an attraction is primarily indoor or weather-sheltered."""
    cat_norm = category.strip().lower()
    if cat_norm in INDOOR_CATEGORIES:
        return True
    name_norm = name.strip().lower()
    return any(kw in name_norm or kw in cat_norm for kw in _INDOOR_KEYWORDS)


@dataclass(frozen=True)
class DailyWeatherForecast:
    """Daily destination weather forecast returned by Open-Meteo."""

    trip_date: date
    temp_max_c: float | None = None
    temp_min_c: float | None = None
    precip_prob: int | None = None

    @property
    def is_rainy(self) -> bool:
        """Return True when precipitation probability meets the rainy-day threshold (>= 60%)."""
        return self.precip_prob is not None and self.precip_prob >= RAINY_PRECIP_THRESHOLD


@dataclass(frozen=True)
class PublicHolidayInfo:
    """Indian national/public holiday returned by Nager.Date."""

    holiday_date: date
    name: str
    local_name: str


@dataclass(frozen=True)
class DayContextBundle:
    """Combined daily weather and holiday context keyed by calendar date."""

    weather_by_date: dict[date, DailyWeatherForecast]
    holidays_by_date: dict[date, PublicHolidayInfo]


class WeatherContextProvider:
    """Cached Open-Meteo daily forecast adapter with short timeout and silent fallback."""

    def __init__(
        self,
        *,
        http_client: httpx.Client | None = None,
        timeout_seconds: float = 2.5,
        cache_ttl_seconds: int = 1800,
        offline_mode: bool = False,
    ) -> None:
        self._http_client = http_client
        self.timeout_seconds = timeout_seconds
        self.cache_ttl_seconds = cache_ttl_seconds
        self.offline_mode = offline_mode
        self._cache: dict[
            tuple[float, float, str, str], tuple[float, dict[date, DailyWeatherForecast]]
        ] = {}
        self._lock = threading.Lock()

    def get_forecast(
        self,
        *,
        latitude: float,
        longitude: float,
        start_date: date,
        end_date: date,
    ) -> dict[date, DailyWeatherForecast]:
        """Fetch daily temperature & rain probability, returning {} silently on any error."""
        if self.offline_mode and self._http_client is None:
            return {}

        # Open-Meteo free forecast endpoint only serves roughly -2 to +16 days from today.
        if self._http_client is None and (start_date - date.today()).days > 16:
            return {}

        key = (
            round(latitude, 2),
            round(longitude, 2),
            start_date.isoformat(),
            end_date.isoformat(),
        )
        now = time.monotonic()
        with self._lock:
            cached = self._cache.get(key)
            if cached is not None and (now - cached[0]) < self.cache_ttl_seconds:
                return dict(cached[1])

        params = {
            "latitude": f"{latitude:.4f}",
            "longitude": f"{longitude:.4f}",
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "timezone": "Asia/Kolkata",
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
        }

        parsed: dict[date, DailyWeatherForecast] = {}
        try:
            with acquire_outbound_slot():
                if self._http_client is not None:
                    resp = self._http_client.get(
                        OPEN_METEO_FORECAST_URL, params=params, timeout=self.timeout_seconds
                    )
                else:
                    with httpx.Client(timeout=self.timeout_seconds) as client:
                        resp = client.get(OPEN_METEO_FORECAST_URL, params=params)
            resp.raise_for_status()
            payload = resp.json()
            parsed = _parse_open_meteo_payload(payload)
            get_provider_health_registry().record_success("open_meteo")
        except (httpx.HTTPError, httpx.TimeoutException, ValueError, TypeError, KeyError) as exc:
            get_provider_health_registry().record_error("open_meteo", str(exc))
            logger.debug("open_meteo_fallback", extra={"extra_fields": {"error": str(exc)}})
            return {}

        with self._lock:
            self._cache[key] = (now, parsed)
        return dict(parsed)


def _parse_open_meteo_payload(payload: Any) -> dict[date, DailyWeatherForecast]:
    if not isinstance(payload, dict):
        return {}
    daily = payload.get("daily")
    if not isinstance(daily, dict):
        return {}

    dates = daily.get("time") or []
    t_max_list = daily.get("temperature_2m_max") or []
    t_min_list = daily.get("temperature_2m_min") or []
    precip_list = daily.get("precipitation_probability_max") or []

    out: dict[date, DailyWeatherForecast] = {}
    for idx, raw_day in enumerate(dates):
        try:
            day_dt = date.fromisoformat(str(raw_day))
        except ValueError:
            continue

        raw_max = t_max_list[idx] if idx < len(t_max_list) else None
        raw_min = t_min_list[idx] if idx < len(t_min_list) else None
        raw_precip = precip_list[idx] if idx < len(precip_list) else None

        temp_max = float(raw_max) if isinstance(raw_max, (int, float)) else None
        temp_min = float(raw_min) if isinstance(raw_min, (int, float)) else None
        precip = (
            max(0, min(100, int(round(float(raw_precip)))))
            if isinstance(raw_precip, (int, float))
            else None
        )
        out[day_dt] = DailyWeatherForecast(
            trip_date=day_dt,
            temp_max_c=temp_max,
            temp_min_c=temp_min,
            precip_prob=precip,
        )
    return out


class HolidayContextProvider:
    """Cached Nager.Date India public holiday adapter with short timeout and silent fallback."""

    def __init__(
        self,
        *,
        http_client: httpx.Client | None = None,
        timeout_seconds: float = 2.5,
        cache_ttl_seconds: int = 86400,
        offline_mode: bool = False,
    ) -> None:
        self._http_client = http_client
        self.timeout_seconds = timeout_seconds
        self.cache_ttl_seconds = cache_ttl_seconds
        self.offline_mode = offline_mode
        self._cache: dict[int, tuple[float, dict[date, PublicHolidayInfo]]] = {}
        self._lock = threading.Lock()

    def get_holidays_for_year(self, year: int) -> dict[date, PublicHolidayInfo]:
        """Fetch Indian public holidays for ``year``, returning {} silently on any error."""
        if self.offline_mode and self._http_client is None:
            return {}

        now = time.monotonic()
        with self._lock:
            cached = self._cache.get(year)
            if cached is not None and (now - cached[0]) < self.cache_ttl_seconds:
                return dict(cached[1])

        url = NAGER_PUBLIC_HOLIDAYS_URL.format(year=year)
        parsed: dict[date, PublicHolidayInfo] = {}
        try:
            with acquire_outbound_slot():
                if self._http_client is not None:
                    resp = self._http_client.get(url, timeout=self.timeout_seconds)
                else:
                    with httpx.Client(timeout=self.timeout_seconds) as client:
                        resp = client.get(url)
            resp.raise_for_status()
            payload = resp.json()
            if isinstance(payload, list):
                for item in payload:
                    if not isinstance(item, dict):
                        continue
                    raw_dt = item.get("date")
                    if not raw_dt:
                        continue
                    try:
                        h_date = date.fromisoformat(str(raw_dt))
                    except ValueError:
                        continue
                    name = str(item.get("name") or "").strip()
                    local_name = str(item.get("localName") or name).strip()
                    if name or local_name:
                        parsed[h_date] = PublicHolidayInfo(
                            holiday_date=h_date,
                            name=name or local_name,
                            local_name=local_name or name,
                        )
            get_provider_health_registry().record_success("nager_date")
        except (httpx.HTTPError, httpx.TimeoutException, ValueError, TypeError, KeyError) as exc:
            get_provider_health_registry().record_error("nager_date", str(exc))
            logger.debug("nager_holiday_fallback", extra={"extra_fields": {"error": str(exc)}})
            return {}

        with self._lock:
            self._cache[year] = (now, parsed)
        return dict(parsed)

    def get_holidays_for_range(
        self, *, start_date: date, end_date: date
    ) -> dict[date, PublicHolidayInfo]:
        """Collect holidays across all calendar years spanned by ``[start_date, end_date]``."""
        merged: dict[date, PublicHolidayInfo] = {}
        for yr in range(start_date.year, end_date.year + 1):
            for h_dt, info in self.get_holidays_for_year(yr).items():
                if start_date <= h_dt <= end_date:
                    merged[h_dt] = info
        return merged


class TripContextProvider:
    """Unified wrapper fetching cached weather & holiday metadata without raising errors."""

    def __init__(
        self,
        *,
        weather_provider: WeatherContextProvider | None = None,
        holiday_provider: HolidayContextProvider | None = None,
        offline_mode: bool = False,
    ) -> None:
        self.weather_provider = weather_provider or WeatherContextProvider(
            offline_mode=offline_mode
        )
        self.holiday_provider = holiday_provider or HolidayContextProvider(
            offline_mode=offline_mode
        )

    def get_trip_context(
        self,
        *,
        latitude: float | None,
        longitude: float | None,
        start_date: date,
        end_date: date,
    ) -> DayContextBundle:
        """Fetch daily weather and holidays across trip dates with safe fallbacks."""
        weather_by_date: dict[date, DailyWeatherForecast] = {}
        if latitude is not None and longitude is not None:
            weather_by_date = self.weather_provider.get_forecast(
                latitude=latitude,
                longitude=longitude,
                start_date=start_date,
                end_date=end_date,
            )
        holidays_by_date = self.holiday_provider.get_holidays_for_range(
            start_date=start_date,
            end_date=end_date,
        )
        return DayContextBundle(
            weather_by_date=weather_by_date,
            holidays_by_date=holidays_by_date,
        )

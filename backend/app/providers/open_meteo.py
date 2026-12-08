"""Open-Meteo weather forecast provider with short timeout and silent {} fallback."""

from __future__ import annotations

import logging
from datetime import date
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict

from app.core.provider_health import acquire_outbound_slot, get_provider_health_registry

logger = logging.getLogger("tripmate.providers.open_meteo")

DEFAULT_OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"


class WeatherDay(BaseModel):
    """Daily weather summary returned by Open-Meteo."""

    model_config = ConfigDict(extra="forbid")

    trip_date: date
    temp_max_c: float | None = None
    temp_min_c: float | None = None
    precip_prob: int | None = None
    condition: str = "Clear"


def _wmo_condition(code: Any) -> str:
    if not isinstance(code, (int, float)) or isinstance(code, bool):
        return "Clear"
    c = int(code)
    if c == 0:
        return "Clear sky"
    if c in {1, 2, 3}:
        return "Partly cloudy"
    if c in {45, 48}:
        return "Foggy"
    if 51 <= c <= 67:
        return "Rain"
    if 71 <= c <= 77:
        return "Snow"
    if 80 <= c <= 82:
        return "Rain showers"
    if 95 <= c <= 99:
        return "Thunderstorm"
    return "Variable"


class OpenMeteoProvider:
    """Fetches daily weather forecasts with short timeout and silent {} fallback."""

    def __init__(
        self,
        *,
        base_url: str = DEFAULT_OPEN_METEO_URL,
        data_mode: Literal["live", "fixture"] = "fixture",
        http_client: httpx.Client | None = None,
        timeout_seconds: float = 2.5,
    ) -> None:
        self._base_url = base_url.strip() or DEFAULT_OPEN_METEO_URL
        self._data_mode = data_mode
        self._http_client = http_client
        self._timeout_seconds = timeout_seconds
        self.last_status: Literal["not_called", "ok", "unavailable", "fixture"] = "not_called"
        self.last_error: str | None = None

    def get_forecast(
        self,
        *,
        latitude: float,
        longitude: float,
        start_date: date,
        end_date: date,
    ) -> dict[date, WeatherDay]:
        """Return {date: WeatherDay} for trip dates, tracking availability on error/empty."""
        if self._data_mode == "fixture" and self._http_client is None:
            self.last_status = "fixture"
            self.last_error = None
            return {}
        if self._http_client is None and (start_date - date.today()).days > 16:
            self.last_status = "unavailable"
            self.last_error = "Selected dates are beyond the 16-day forecast window."
            return {}

        params = {
            "latitude": f"{latitude:.4f}",
            "longitude": f"{longitude:.4f}",
            "daily": (
                "temperature_2m_max,temperature_2m_min,"
                "precipitation_probability_max,weathercode"
            ),
            "timezone": "Asia/Kolkata",
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
        }
        registry = get_provider_health_registry()
        try:
            with acquire_outbound_slot():
                if self._http_client is not None:
                    resp = self._http_client.get(
                        self._base_url, params=params, timeout=self._timeout_seconds
                    )
                else:
                    with httpx.Client(timeout=self._timeout_seconds) as client:
                        resp = client.get(self._base_url, params=params)
                resp.raise_for_status()
                payload = resp.json()
        except (httpx.HTTPError, httpx.TimeoutException, ValueError) as exc:
            registry.record_error("open_meteo", str(exc))
            self.last_status = "unavailable"
            self.last_error = str(exc)
            logger.debug("open_meteo_silent_fallback", extra={"extra_fields": {"error": str(exc)}})
            return {}

        parsed = _parse_forecast_payload(payload)
        if not parsed:
            self.last_status = "unavailable"
            self.last_error = "Open-Meteo returned empty daily forecast."
            return {}
        self.last_status = "ok"
        self.last_error = None
        registry.record_success("open_meteo")
        return parsed


def _parse_forecast_payload(payload: Any) -> dict[date, WeatherDay]:
    if not isinstance(payload, dict):
        return {}
    daily = payload.get("daily")
    if not isinstance(daily, dict):
        return {}

    times = daily.get("time") or []
    t_max = daily.get("temperature_2m_max") or []
    t_min = daily.get("temperature_2m_min") or []
    precip = daily.get("precipitation_probability_max") or []
    codes = daily.get("weathercode") or []

    out: dict[date, WeatherDay] = {}
    for idx, raw_day in enumerate(times):
        try:
            dt = date.fromisoformat(str(raw_day))
        except ValueError:
            continue
        raw_hi = t_max[idx] if idx < len(t_max) else None
        raw_lo = t_min[idx] if idx < len(t_min) else None
        raw_pr = precip[idx] if idx < len(precip) else None
        raw_cd = codes[idx] if idx < len(codes) else None

        hi = float(raw_hi) if isinstance(raw_hi, (int, float)) else None
        lo = float(raw_lo) if isinstance(raw_lo, (int, float)) else None
        pr = (
            max(0, min(100, int(round(float(raw_pr)))))
            if isinstance(raw_pr, (int, float))
            else None
        )
        out[dt] = WeatherDay(
            trip_date=dt,
            temp_max_c=hi,
            temp_min_c=lo,
            precip_prob=pr,
            condition=_wmo_condition(raw_cd),
        )
    return out

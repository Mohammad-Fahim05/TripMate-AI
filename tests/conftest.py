"""Shared test helpers for TripMate AI unit and integration suites."""

from __future__ import annotations

from datetime import date, timedelta

from app.core.config import Settings
from app.services.provider_pipeline import GroundedTripResources, resolve_trip_grounding


def future_trip_dates(
    days_ahead: int = 7,
    nights: int = 2,
    *,
    target_weekday: int | None = None,
) -> tuple[date, date]:
    """Return a future `(start_date, end_date)` pair relative to `date.today()`."""
    start = date.today() + timedelta(days=days_ahead)
    if target_weekday is not None:
        offset = (target_weekday - start.weekday()) % 7
        start = start + timedelta(days=offset)
    return start, start + timedelta(days=nights)


def future_date_strs(
    days_ahead: int = 7,
    nights: int = 2,
    *,
    target_weekday: int | None = None,
) -> tuple[str, str]:
    """Return ISO date strings for a future `(start_date, end_date)` pair."""
    start, end = future_trip_dates(
        days_ahead=days_ahead, nights=nights, target_weekday=target_weekday
    )
    return start.isoformat(), end.isoformat()


def build_fixture_grounding(
    origin: str = "Delhi",
    destination: str = "Jaipur",
    *,
    start_date: date | None = None,
    end_date: date | None = None,
    num_travelers: int = 2,
) -> GroundedTripResources:
    """Resolve deterministic offline fixture catalog, flights, hotels, attractions, and weather."""
    default_start, default_end = future_trip_dates()
    resolved_start = start_date or default_start
    resolved_end = end_date or (
        default_end if start_date is None else resolved_start + timedelta(days=2)
    )
    settings = Settings(_env_file=None, data_mode="fixture", llm_provider="fake")  # type: ignore[call-arg]
    return resolve_trip_grounding(
        origin_query=origin,
        destination_query=destination,
        start_date=resolved_start,
        end_date=resolved_end,
        num_travelers=num_travelers,
        settings=settings,
    )

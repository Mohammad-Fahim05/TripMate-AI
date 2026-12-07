"""Shared test helpers for TripMate AI unit and integration suites."""

from __future__ import annotations

from datetime import date

from app.core.config import Settings
from app.services.provider_pipeline import GroundedTripResources, resolve_trip_grounding


def build_fixture_grounding(
    origin: str = "Delhi",
    destination: str = "Jaipur",
    *,
    start_date: date = date(2026, 12, 10),
    end_date: date = date(2026, 12, 12),
    num_travelers: int = 2,
) -> GroundedTripResources:
    """Resolve deterministic offline fixture catalog, flights, hotels, attractions, and weather."""
    settings = Settings(_env_file=None, data_mode="fixture", llm_provider="fake")  # type: ignore[call-arg]
    return resolve_trip_grounding(
        origin_query=origin,
        destination_query=destination,
        start_date=start_date,
        end_date=end_date,
        num_travelers=num_travelers,
        settings=settings,
    )

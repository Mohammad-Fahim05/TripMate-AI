"""Unit tests for deterministic TripProfile parsing and validation."""

from datetime import date
from decimal import Decimal

import pytest

from app.services.catalog_service import load_and_validate_catalog
from app.services.request_parser import RequestParseError, parse_trip_request


def test_parses_valid_trip_request_without_defaults_needed() -> None:
    catalog = load_and_validate_catalog()
    profile = parse_trip_request(
        {
            "origin_city": "delhi",
            "destination_city": "Jaipur",
            "start_date": "2026-12-10",
            "end_date": "2026-12-13",
            "num_travelers": 3,
            "total_budget_inr": "18000",
        },
        catalog,
    )

    assert profile.origin_city_id == "delhi"
    assert profile.destination_city_id == "jaipur"
    assert profile.start_date == date(2026, 12, 10)
    assert profile.end_date == date(2026, 12, 13)
    assert profile.nights == 3
    assert profile.days == 3
    assert profile.total_budget_inr == Decimal("18000.00")
    assert profile.currency == "INR"


def test_detects_missing_dates_without_silently_defaulting() -> None:
    catalog = load_and_validate_catalog()
    with pytest.raises(RequestParseError) as exc_info:
        parse_trip_request(
            {
                "origin_city": "Delhi",
                "destination_city": "Jaipur",
                "num_travelers": 2,
                "total_budget_inr": "15000",
            },
            catalog,
        )

    assert exc_info.value.missing_fields == ["start_date", "end_date"]


def test_rejects_invalid_date_order_and_same_day_trips() -> None:
    catalog = load_and_validate_catalog()
    with pytest.raises(RequestParseError) as exc_info:
        parse_trip_request(
            {
                "origin_city": "Delhi",
                "destination_city": "Agra",
                "start_date": "2026-12-15",
                "end_date": "2026-12-12",
                "num_travelers": 2,
                "total_budget_inr": "12000",
            },
            catalog,
        )

    assert "end_date" in exc_info.value.invalid_fields


def test_rejects_unsupported_city_identical_cities_and_float_budget() -> None:
    catalog = load_and_validate_catalog()
    with pytest.raises(RequestParseError) as exc_info:
        parse_trip_request(
            {
                "origin_city": "Mumbai",
                "destination_city": "Goa",
                "start_date": "2026-12-10",
                "end_date": "2026-12-13",
                "num_travelers": 2,
                "total_budget_inr": 15000.5,
            },
            catalog,
        )

    assert "origin_city" in exc_info.value.invalid_fields
    assert "total_budget_inr" in exc_info.value.invalid_fields

    with pytest.raises(RequestParseError) as same_city_exc:
        parse_trip_request(
            {
                "origin_city": "Jaipur",
                "destination_city": "Jaipur",
                "start_date": "2026-12-10",
                "end_date": "2026-12-12",
                "num_travelers": 1,
                "total_budget_inr": "10000",
            },
            catalog,
        )
    assert "destination_city" in same_city_exc.value.invalid_fields

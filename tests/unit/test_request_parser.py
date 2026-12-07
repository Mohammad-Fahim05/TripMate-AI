"""Unit tests for structured & NL TripProfile parsing and validation."""

from datetime import date
from decimal import Decimal

import pytest

from app.services.request_parser import RequestParseError, parse_trip_request


def test_parses_valid_trip_request_and_arbitrary_cities() -> None:
    profile = parse_trip_request(
        {
            "origin": "delhi",
            "destination": "Kochi",
            "start_date": "2026-12-10",
            "end_date": "2026-12-13",
            "passengers": 3,
            "budget_inr": "18000",
            "preferences": ["backwaters", "forts"],
        }
    )

    assert profile.origin_city_id == "delhi"
    assert profile.destination_city_id == "kochi"
    assert profile.destination_city_name == "Kochi"
    assert profile.start_date == date(2026, 12, 10)
    assert profile.end_date == date(2026, 12, 13)
    assert profile.nights == 3
    assert profile.days == 3
    assert profile.num_travelers == 3
    assert profile.total_budget_inr == Decimal("18000.00")
    assert profile.interests == ["backwaters", "forts"]
    assert profile.currency == "INR"


def test_parses_natural_language_prompt_into_profile() -> None:
    profile = parse_trip_request(
        {
            "prompt": (
                "Plan a trip from Mumbai to Jodhpur from 2026-12-15 to 2026-12-18 "
                "for 2 travelers under 32000 INR with palaces"
            )
        }
    )

    assert profile.origin_city_id == "mumbai"
    assert profile.destination_city_id == "jodhpur"
    assert profile.start_date == date(2026, 12, 15)
    assert profile.end_date == date(2026, 12, 18)
    assert profile.num_travelers == 2
    assert profile.total_budget_inr == Decimal("32000.00")


def test_detects_missing_dates_without_silently_defaulting() -> None:
    with pytest.raises(RequestParseError) as exc_info:
        parse_trip_request(
            {
                "origin_city": "Delhi",
                "destination_city": "Jaipur",
                "num_travelers": 2,
                "total_budget_inr": "15000",
            }
        )

    assert exc_info.value.missing_fields == ["start_date", "end_date"]


def test_rejects_invalid_date_order_and_identical_cities_and_float_budget() -> None:
    with pytest.raises(RequestParseError) as exc_info:
        parse_trip_request(
            {
                "origin_city": "Delhi",
                "destination_city": "Agra",
                "start_date": "2026-12-15",
                "end_date": "2026-12-12",
                "num_travelers": 2,
                "total_budget_inr": 15000.5,
            }
        )

    assert "end_date" in exc_info.value.invalid_fields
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
            }
        )
    assert "destination_city" in same_city_exc.value.invalid_fields

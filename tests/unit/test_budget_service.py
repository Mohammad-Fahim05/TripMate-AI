"""Unit tests for the Decimal-only INR budget and feasibility engine."""

from decimal import Decimal

from app.services.budget_service import evaluate_budget
from app.services.catalog_service import load_and_validate_catalog
from app.services.request_parser import parse_trip_request


def test_low_budget_2000_inr_3_people_3_days_triggers_warning_and_continue_flag() -> None:
    catalog = load_and_validate_catalog()
    profile = parse_trip_request(
        {
            "origin_city": "Delhi",
            "destination_city": "Jaipur",
            "start_date": "2026-12-10",
            "end_date": "2026-12-13",
            "num_travelers": 3,
            "total_budget_inr": "2000",
            "stay_tier": "budget",
        },
        catalog,
    )

    summary = evaluate_budget(profile, catalog)

    assert summary.currency == "INR"
    assert summary.nights == 3
    assert summary.rooms_required == 2
    assert summary.is_feasible is False
    assert summary.feasibility_status == "insufficient"
    assert summary.requires_continue_anyway is True
    assert summary.continue_anyway_acknowledged is False
    assert summary.can_proceed is False
    assert summary.warning_message is not None
    assert "2000.00" in summary.warning_message
    assert "continue_anyway=true" in summary.warning_message
    assert summary.difference_inr < Decimal("0.00")


def test_low_budget_with_continue_anyway_allows_proceeding_with_warning() -> None:
    catalog = load_and_validate_catalog()
    profile = parse_trip_request(
        {
            "origin_city": "Delhi",
            "destination_city": "Jaipur",
            "start_date": "2026-12-10",
            "end_date": "2026-12-13",
            "num_travelers": 3,
            "total_budget_inr": "2000",
            "continue_anyway": True,
        },
        catalog,
    )

    summary = evaluate_budget(profile, catalog)

    assert summary.is_feasible is False
    assert summary.requires_continue_anyway is True
    assert summary.continue_anyway_acknowledged is True
    assert summary.can_proceed is True
    assert summary.warning_message is not None


def test_feasible_budget_computes_exact_decimal_breakdown() -> None:
    catalog = load_and_validate_catalog()
    profile = parse_trip_request(
        {
            "origin_city": "Delhi",
            "destination_city": "Agra",
            "start_date": "2026-12-10",
            "end_date": "2026-12-13",
            "num_travelers": 2,
            "total_budget_inr": "25000",
            "stay_tier": "budget",
        },
        catalog,
    )

    summary = evaluate_budget(profile, catalog)
    b = summary.breakdown

    assert isinstance(b.transport_inr, Decimal)
    assert isinstance(b.hotel_inr, Decimal)
    assert isinstance(b.food_inr, Decimal)
    assert isinstance(b.local_transit_inr, Decimal)
    assert isinstance(b.contingency_inr, Decimal)
    assert b.subtotal_inr == (b.transport_inr + b.hotel_inr + b.food_inr + b.local_transit_inr)
    assert b.estimated_minimum_total_inr == b.subtotal_inr + b.contingency_inr
    assert summary.rooms_required == 1
    assert summary.is_feasible is True
    assert summary.feasibility_status == "feasible"
    assert summary.requires_continue_anyway is False
    assert summary.can_proceed is True
    assert summary.warning_message is None
    assert summary.provenance == "ESTIMATE"


def test_tight_budget_within_ten_percent_buffer_sets_tight_status() -> None:
    catalog = load_and_validate_catalog()
    probe = parse_trip_request(
        {
            "origin_city": "Delhi",
            "destination_city": "Agra",
            "start_date": "2026-12-10",
            "end_date": "2026-12-12",
            "num_travelers": 2,
            "total_budget_inr": "50000",
        },
        catalog,
    )
    baseline = evaluate_budget(probe, catalog)

    tight_budget = baseline.estimated_minimum_total_inr + Decimal("100.00")
    tight_profile = parse_trip_request(
        {
            "origin_city": "Delhi",
            "destination_city": "Agra",
            "start_date": "2026-12-10",
            "end_date": "2026-12-12",
            "num_travelers": 2,
            "total_budget_inr": str(tight_budget),
        },
        catalog,
    )
    tight_summary = evaluate_budget(tight_profile, catalog)

    assert tight_summary.is_feasible is True
    assert tight_summary.feasibility_status == "tight"
    assert tight_summary.requires_continue_anyway is False
    assert tight_summary.can_proceed is True
    assert tight_summary.warning_message is not None

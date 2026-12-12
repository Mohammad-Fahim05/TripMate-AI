"""Unit tests for the Decimal-only INR budget and feasibility engine."""

from decimal import Decimal

from tests.conftest import build_fixture_grounding, future_date_strs

from app.services.budget_service import evaluate_budget
from app.services.request_parser import parse_trip_request


def test_low_budget_2000_inr_3_people_3_days_triggers_warning_and_continue_flag() -> None:
    grounded = build_fixture_grounding("Delhi", "Jaipur", num_travelers=3)
    start_s, end_s = future_date_strs(days_ahead=7, nights=3)
    profile = parse_trip_request(
        {
            "origin_city": "Delhi",
            "destination_city": "Jaipur",
            "start_date": start_s,
            "end_date": end_s,
            "num_travelers": 3,
            "total_budget_inr": "2000",
            "stay_tier": "budget",
        },
        grounded.catalog,
    )

    summary = evaluate_budget(
        profile,
        grounded.catalog,
        transport_options=grounded.transport_options,
    )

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
    grounded = build_fixture_grounding("Delhi", "Jaipur", num_travelers=3)
    start_s, end_s = future_date_strs(days_ahead=7, nights=3)
    profile = parse_trip_request(
        {
            "origin_city": "Delhi",
            "destination_city": "Jaipur",
            "start_date": start_s,
            "end_date": end_s,
            "num_travelers": 3,
            "total_budget_inr": "2000",
            "continue_anyway": True,
        },
        grounded.catalog,
    )

    summary = evaluate_budget(
        profile,
        grounded.catalog,
        transport_options=grounded.transport_options,
    )

    assert summary.is_feasible is False
    assert summary.requires_continue_anyway is True
    assert summary.continue_anyway_acknowledged is True
    assert summary.can_proceed is True
    assert summary.warning_message is not None


def test_feasible_budget_computes_exact_verified_subtotal_and_marks_unpriced_items() -> None:
    grounded = build_fixture_grounding("Delhi", "Kochi", num_travelers=2)
    start_s, end_s = future_date_strs(days_ahead=7, nights=3)
    profile = parse_trip_request(
        {
            "origin_city": "Delhi",
            "destination_city": "Kochi",
            "start_date": start_s,
            "end_date": end_s,
            "num_travelers": 2,
            "total_budget_inr": "50000",
            "stay_tier": "budget",
        },
        grounded.catalog,
    )

    summary = evaluate_budget(
        profile,
        grounded.catalog,
        transport_options=grounded.transport_options,
    )
    b = summary.breakdown

    assert b.transport_inr > Decimal("0.00")
    assert b.hotel_inr > Decimal("0.00")
    assert b.food_inr == Decimal("0.00")
    assert b.local_transit_inr == Decimal("0.00")
    assert b.subtotal_inr == b.transport_inr + b.hotel_inr
    assert b.estimated_minimum_total_inr == b.subtotal_inr + b.contingency_inr
    by_key = {item.key: item for item in b.line_items}
    assert by_key["transport"].provenance_kind == "CACHED_API"
    assert by_key["hotel"].provenance_kind == "CACHED_API"
    assert by_key["food"].provenance_kind == "UNAVAILABLE"
    assert by_key["food"].amount is None
    assert by_key["local_transit"].provenance_kind == "UNAVAILABLE"
    assert by_key["local_transit"].amount is None
    assert by_key["entry_fees"].provenance_kind == "UNAVAILABLE"
    assert by_key["entry_fees"].amount is None
    assert summary.is_feasible is True
    assert summary.feasibility_status == "feasible"

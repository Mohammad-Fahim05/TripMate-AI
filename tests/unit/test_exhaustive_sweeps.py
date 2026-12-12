"""Exhaustive backend edge-case sweeps: days, closed days, boundaries & Hypothesis."""

from __future__ import annotations

import json
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from alembic.config import Config
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st
from tests.conftest import build_fixture_grounding, future_date_strs, future_trip_dates

from alembic import command
from app.agents.llm_provider import FakeLLM
from app.core.config import Settings
from app.core.decimal_utils import quantize_inr
from app.guardrails.output_verification import (
    deterministic_itinerary_fallback,
    is_valid_pacing_block_id,
    validate_and_build_itinerary,
)
from app.main import create_app
from app.schemas.agents import ItineraryDraftOutput, ItinerarySlotDraft
from app.services.budget_service import build_budget_summary, evaluate_budget
from app.services.request_parser import parse_trip_request


def test_arbitrary_cities_1_to_7_days_zero_duplicate_attractions() -> None:
    for origin_name, dest_name in (("Delhi", "Jaipur"), ("Mumbai", "Kochi")):
        grounded = build_fixture_grounding(origin_name, dest_name)
        catalog = grounded.catalog
        dest = catalog.cities[1]
        city_atts = [a for a in catalog.attractions if a.city_id == dest.city_id]
        candidates_payload = [
            {
                "record_id": a.record_id,
                "name": a.name,
                "category": a.category,
                "neighborhood": a.neighborhood,
                "closed_days": a.closed_days,
            }
            for a in city_atts
        ]

        for num_days in range(1, 8):
            start_d, end_d = future_trip_dates(days_ahead=7, nights=num_days)
            profile = parse_trip_request(
                {
                    "origin_city": origin_name,
                    "destination_city": dest.name,
                    "start_date": start_d.isoformat(),
                    "end_date": end_d.isoformat(),
                    "num_travelers": 2,
                    "total_budget_inr": "50000",
                },
                catalog,
            )
            days_meta = [
                {
                    "day_number": d_idx + 1,
                    "trip_date": (start_d + timedelta(days=d_idx)).isoformat(),
                    "weekday": (start_d + timedelta(days=d_idx)).strftime("%A"),
                }
                for d_idx in range(num_days)
            ]
            raw = FakeLLM(scenario="valid").generate_json(
                agent_name="itinerary",
                system_prompt="Plan day-by-day.",
                user_data={"days_meta": days_meta, "candidates": candidates_payload},
            )
            draft = ItineraryDraftOutput.model_validate(json.loads(raw))
            validated, errs, _viols = validate_and_build_itinerary(
                draft=draft,
                attractions=city_atts,
                profile=profile,
                destination_city=dest,
            )
            assert validated is not None, f"{dest.name} {num_days}d errors: {errs}"

            seen_ids: set[str] = set()
            valid_att_ids = {a.record_id for a in city_atts}
            for day in validated.days:
                expected_min = 2 if (1 < day.day_number < num_days) else 1
                assert len(day.slots) >= expected_min
                for slot in day.slots:
                    assert slot.attraction_record_id not in seen_ids
                    seen_ids.add(slot.attraction_record_id)
                    assert (
                        slot.attraction_record_id in valid_att_ids
                        or is_valid_pacing_block_id(slot.attraction_record_id)
                    )


def test_closed_day_attraction_rejected_deterministically() -> None:
    grounded = build_fixture_grounding("Delhi", "Jaipur")
    catalog = grounded.catalog
    dest = catalog.cities[1]
    att = catalog.attractions[0].model_copy(update={"closed_days": ["Thursday"]})
    other = catalog.attractions[1]
    thu_start, thu_end = future_date_strs(days_ahead=7, nights=1, target_weekday=3)
    profile = parse_trip_request(
        {
            "origin_city": "Delhi",
            "destination_city": dest.name,
            "start_date": thu_start,
            "end_date": thu_end,
            "num_travelers": 2,
            "total_budget_inr": "30000",
        },
        catalog,
    )
    bad_draft = ItineraryDraftOutput(
        slots=[
            ItinerarySlotDraft(
                attraction_record_id=att.record_id,
                day_number=1,
                start_hour=9,
                end_hour=12,
                activity_note="Visit landmark",
            ),
            ItinerarySlotDraft(
                attraction_record_id=other.record_id,
                day_number=1,
                start_hour=14,
                end_hour=17,
                activity_note="Afternoon visit",
            ),
        ]
    )
    validated, errors, _v = validate_and_build_itinerary(
        draft=bad_draft,
        attractions=[att, other],
        profile=profile,
        destination_city=dest,
    )
    assert validated is None
    assert any("is closed on" in err for err in errors)
    fb = deterministic_itinerary_fallback(
        attractions=[att, other],
        profile=profile,
        destination_city=dest,
    )
    assert len(fb.days) == 1


def test_date_traveler_boundaries_422_and_exact_room_rounding(tmp_path: Path) -> None:
    grounded = build_fixture_grounding("Delhi", "Jaipur")
    catalog = grounded.catalog
    expected_rooms = {1: 1, 2: 1, 3: 2, 4: 2}
    start_2n, end_2n = future_date_strs(days_ahead=7, nights=2)
    for travelers, exp_rooms in expected_rooms.items():
        profile = parse_trip_request(
            {
                "origin_city": "Delhi",
                "destination_city": "Jaipur",
                "start_date": start_2n,
                "end_date": end_2n,
                "num_travelers": travelers,
                "total_budget_inr": "50000",
            },
            catalog,
        )
        prelim = evaluate_budget(profile, catalog, transport_options=grounded.transport_options)
        assert prelim.rooms_required == exp_rooms
        summary = build_budget_summary(
            profile=profile,
            transport_inr=Decimal("2000.00"),
            hotel_inr=Decimal(exp_rooms) * Decimal("1000.00") * Decimal(profile.nights),
            rooms_required=exp_rooms,
            entry_fees_inr=Decimal("0.00"),
            transport_mode_assumed="flight:test",
            catalog=catalog,
            insufficient_mode="final",
        )
        assert summary.rooms_required == exp_rooms

    db_path = tmp_path / "bounds.db"
    alembic_ini = Path(__file__).resolve().parents[2] / "backend" / "alembic.ini"
    cfg = Config(str(alembic_ini))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(cfg, "head")

    app = create_app(
        Settings(_env_file=None, db_path=str(db_path), data_mode="fixture", rate_limit_requests=100)  # type: ignore[call-arg]
    )
    with TestClient(app) as client:
        csrf = str(client.get("/api/v1/csrf").json()["csrf_token"])
        s_res = client.post("/api/v1/sessions", headers={"X-CSRF-Token": csrf})
        assert s_res.status_code == 201
        sess_csrf = str(s_res.json()["csrf_token"])

        yesterday = (date.today() - timedelta(days=1)).isoformat()
        fut_start, fut_end = future_date_strs(days_ahead=7, nights=2)
        invalid_payloads: list[dict[str, object]] = [
            {
                "origin_city": "Delhi",
                "destination_city": "Jaipur",
                "start_date": yesterday,
                "end_date": (date.today() + timedelta(days=2)).isoformat(),
                "num_travelers": 2,
                "total_budget_inr": "20000",
            },
            {
                "origin_city": "Delhi",
                "destination_city": "Jaipur",
                "start_date": fut_end,
                "end_date": fut_start,
                "num_travelers": 2,
                "total_budget_inr": "20000",
            },
            {
                "origin_city": "Delhi",
                "destination_city": "Jaipur",
                "start_date": fut_start,
                "end_date": fut_start,
                "num_travelers": 2,
                "total_budget_inr": "20000",
            },
            {
                "origin_city": "Delhi",
                "destination_city": "Jaipur",
                "start_date": fut_start,
                "end_date": fut_end,
                "num_travelers": 0,
                "total_budget_inr": "20000",
            },
            {
                "origin_city": "Delhi",
                "destination_city": "Jaipur",
                "start_date": fut_start,
                "end_date": fut_end,
                "num_travelers": 21,
                "total_budget_inr": "200000",
            },
        ]

        for payload in invalid_payloads:
            res = client.post(
                "/api/v1/plans",
                json=payload,
                headers={"X-CSRF-Token": sess_csrf},
            )
            assert res.status_code == 422, f"Expected 422 for {payload}, got {res.status_code}"


@settings(max_examples=50, deadline=None)
@given(
    dest_name=st.sampled_from(["Jaipur", "Kochi", "Jodhpur", "Mumbai"]),
    nights=st.integers(min_value=1, max_value=30),
    travelers=st.integers(min_value=1, max_value=20),
    tier=st.sampled_from(["budget", "midrange", "comfort"]),
    transport_inr=st.decimals(min_value=Decimal("0.00"), max_value=Decimal("50000.00"), places=2),
    nightly_rate=st.decimals(min_value=Decimal("400.00"), max_value=Decimal("15000.00"), places=2),
    requested_budget=st.decimals(
        min_value=Decimal("500.00"), max_value=Decimal("500000.00"), places=2
    ),
    fees=st.lists(
        st.decimals(min_value=Decimal("0.00"), max_value=Decimal("2500.00"), places=2),
        min_size=0,
        max_size=10,
    ),
)
def test_property_decimal_budget_reconciles_to_exact_paisa(
    dest_name: str,
    nights: int,
    travelers: int,
    tier: str,
    transport_inr: Decimal,
    nightly_rate: Decimal,
    requested_budget: Decimal,
    fees: list[Decimal],
) -> None:
    grounded = build_fixture_grounding("Delhi", dest_name)
    start_d, end_d = future_trip_dates(days_ahead=7, nights=nights)

    profile = parse_trip_request(
        {
            "origin_city": "Delhi",
            "destination_city": dest_name,
            "start_date": start_d.isoformat(),
            "end_date": end_d.isoformat(),
            "num_travelers": travelers,
            "total_budget_inr": str(requested_budget),
            "stay_tier": tier,
            "continue_anyway": True,
        },
        grounded.catalog,
    )

    rooms_required = (travelers + 1) // 2
    hotel_inr = quantize_inr(Decimal(rooms_required) * nightly_rate * Decimal(nights))
    entry_fees_inr = quantize_inr(sum(fees, Decimal("0.00")))
    t_fare = quantize_inr(transport_inr)

    summary = build_budget_summary(
        profile=profile,
        transport_inr=t_fare,
        hotel_inr=hotel_inr,
        rooms_required=rooms_required,
        entry_fees_inr=entry_fees_inr,
        transport_mode_assumed="flight:test",
        catalog=grounded.catalog,
        insufficient_mode="final",
    )

    expected_subtotal = quantize_inr(t_fare + hotel_inr + entry_fees_inr)
    expected_contingency = quantize_inr(expected_subtotal * Decimal("10") / Decimal("100"))
    expected_total = quantize_inr(expected_subtotal + expected_contingency)

    assert summary.rooms_required == rooms_required
    assert summary.breakdown.food_inr == Decimal("0.00")
    assert summary.breakdown.local_transit_inr == Decimal("0.00")
    assert summary.breakdown.subtotal_inr == expected_subtotal
    assert summary.breakdown.contingency_inr == expected_contingency
    assert summary.breakdown.estimated_minimum_total_inr == expected_total
    assert summary.estimated_minimum_total_inr == expected_total
    assert summary.difference_inr == quantize_inr(requested_budget - expected_total)

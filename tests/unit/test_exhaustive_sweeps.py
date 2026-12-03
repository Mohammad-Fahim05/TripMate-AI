"""Exhaustive backend edge-case sweeps: cities x days, closed days, boundaries & Hypothesis."""

from __future__ import annotations

import json
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from alembic.config import Config
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st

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
from app.services.catalog_service import load_and_validate_catalog
from app.services.request_parser import parse_trip_request

ROOT_DIR = Path(__file__).resolve().parents[2]
ALEMBIC_INI = ROOT_DIR / "backend" / "alembic.ini"
CATALOG = load_and_validate_catalog()


def test_all_cities_1_to_7_days_zero_duplicate_attractions() -> None:
    city_ids = [c.city_id for c in CATALOG.cities]
    assert len(city_ids) == 8

    for dest in CATALOG.cities:
        origin = next(c for c in CATALOG.cities if c.city_id != dest.city_id)
        city_atts = [a for a in CATALOG.attractions if a.city_id == dest.city_id]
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
            start_d = date(2026, 12, 10)
            end_d = start_d + timedelta(days=num_days)
            profile = parse_trip_request(
                {
                    "origin_city": origin.name,
                    "destination_city": dest.name,
                    "start_date": start_d.isoformat(),
                    "end_date": end_d.isoformat(),
                    "num_travelers": 2,
                    "total_budget_inr": "120000",
                    "pace": "packed" if num_days == 7 else "balanced",
                },
                CATALOG,
            )

            days_meta = [
                {
                    "day_number": d_num,
                    "trip_date": (start_d + timedelta(days=d_num - 1)).isoformat(),
                    "weekday": (start_d + timedelta(days=d_num - 1)).strftime("%A"),
                }
                for d_num in range(1, profile.days + 1)
            ]

            fake = FakeLLM(scenario="valid")
            raw_json = fake.generate_json(
                agent_name="itinerary",
                system_prompt="Schedule unique activities.",
                user_data={
                    "destination": dest.name,
                    "pace": profile.pace,
                    "days_meta": days_meta,
                    "candidates": candidates_payload,
                },
            )
            draft = ItineraryDraftOutput.model_validate(json.loads(raw_json))
            validated, errors, violations = validate_and_build_itinerary(
                draft=draft,
                attractions=city_atts,
                profile=profile,
                destination_city=dest,
            )
            assert errors == [] and violations == []
            assert validated is not None and len(validated.days) == num_days

            seen_fake = [s.attraction_record_id for d in validated.days for s in d.slots]
            assert len(seen_fake) == len(set(seen_fake))
            valid_ids = {a.record_id for a in city_atts}
            assert all(
                sid in valid_ids or is_valid_pacing_block_id(sid) for sid in seen_fake
            )

            fallback = deterministic_itinerary_fallback(
                attractions=city_atts,
                profile=profile,
                destination_city=dest,
            )
            assert len(fallback.days) == num_days
            seen_fb = [s.attraction_record_id for d in fallback.days for s in d.slots]
            assert len(seen_fb) == len(set(seen_fb))
            if num_days == 7:
                assert any(is_valid_pacing_block_id(sid) for sid in seen_fake)


def test_all_104_attractions_across_all_7_weekdays_never_scheduled_on_closed_day() -> None:
    assert len(CATALOG.attractions) == 104
    by_id = {a.record_id: a for a in CATALOG.attractions}

    # 1. Sweep all 8 cities x all 7 start weekdays (Mon Dec 7 .. Sun Dec 13, 2026)
    for dest in CATALOG.cities:
        origin = next(c for c in CATALOG.cities if c.city_id != dest.city_id)
        city_atts = [a for a in CATALOG.attractions if a.city_id == dest.city_id]
        for offset in range(7):
            start_d = date(2026, 12, 7) + timedelta(days=offset)
            end_d = start_d + timedelta(days=7)
            profile = parse_trip_request(
                {
                    "origin_city": origin.name,
                    "destination_city": dest.name,
                    "start_date": start_d.isoformat(),
                    "end_date": end_d.isoformat(),
                    "num_travelers": 2,
                    "total_budget_inr": "120000",
                },
                CATALOG,
            )
            plan = deterministic_itinerary_fallback(
                attractions=city_atts,
                profile=profile,
                destination_city=dest,
            )
            for day in plan.days:
                for slot in day.slots:
                    att = by_id.get(slot.attraction_record_id)
                    if att is not None:
                        assert day.weekday not in att.closed_days

    # 2. Explicitly verify closed-day guard triggers for every single attraction with closed_days
    for att in CATALOG.attractions:
        if not att.closed_days:
            continue
        dest = CATALOG.cities_by_id[att.city_id]
        origin = next(c for c in CATALOG.cities if c.city_id != dest.city_id)
        city_atts = [a for a in CATALOG.attractions if a.city_id == dest.city_id]
        # Build a 7-day window starting Monday 2026-12-07 so every weekday 1..7 exists
        profile = parse_trip_request(
            {
                "origin_city": origin.name,
                "destination_city": dest.name,
                "start_date": "2026-12-07",
                "end_date": "2026-12-14",
                "num_travelers": 2,
                "total_budget_inr": "120000",
            },
            CATALOG,
        )
        weekday_to_day = {
            (date(2026, 12, 7) + timedelta(days=i)).strftime("%A"): i + 1 for i in range(7)
        }
        closed_day_num = weekday_to_day[att.closed_days[0]]
        bad_draft = ItineraryDraftOutput(
            slots=[
                ItinerarySlotDraft(
                    attraction_record_id=att.record_id,
                    day_number=closed_day_num,
                    start_hour=9,
                    end_hour=12,
                    activity_note="Attempt closed-day visit",
                )
            ]
        )
        validated, errors, _v = validate_and_build_itinerary(
            draft=bad_draft,
            attractions=city_atts,
            profile=profile,
            destination_city=dest,
        )
        assert validated is None
        assert any("is closed on" in err for err in errors)


def test_date_traveler_boundaries_422_and_exact_room_rounding(tmp_path: Path) -> None:
    # 1. Exact room rounding ceil(travelers / 2) for 1, 2, 3, and 4 travelers
    expected_rooms = {1: 1, 2: 1, 3: 2, 4: 2}
    for travelers, exp_rooms in expected_rooms.items():
        profile = parse_trip_request(
            {
                "origin_city": "Delhi",
                "destination_city": "Jaipur",
                "start_date": "2026-12-10",
                "end_date": "2026-12-12",
                "num_travelers": travelers,
                "total_budget_inr": "50000",
            },
            CATALOG,
        )
        prelim = evaluate_budget(profile, CATALOG)
        assert prelim.rooms_required == exp_rooms
        summary = build_budget_summary(
            profile=profile,
            transport_inr=Decimal("2000.00"),
            hotel_inr=Decimal(exp_rooms) * Decimal("1000.00") * Decimal(profile.nights),
            rooms_required=exp_rooms,
            entry_fees_inr=Decimal("0.00"),
            transport_mode_assumed="train:trn_del_jai",
            catalog=CATALOG,
            insufficient_mode="final",
        )
        assert summary.rooms_required == exp_rooms

    # 2. HTTP 422 API boundary enforcement
    db_path = tmp_path / "bounds.db"
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(cfg, "head")

    app = create_app(Settings(db_path=str(db_path), rate_limit_requests=100))
    with TestClient(app) as client:
        csrf = str(client.get("/api/v1/csrf").json()["csrf_token"])
        s_res = client.post("/api/v1/sessions", headers={"X-CSRF-Token": csrf})
        assert s_res.status_code == 201
        sess_csrf = str(s_res.json()["csrf_token"])

        yesterday = (date.today() - timedelta(days=1)).isoformat()
        invalid_payloads: list[dict[str, object]] = [
            # Past start date
            {
                "origin_city": "Delhi",
                "destination_city": "Jaipur",
                "start_date": yesterday,
                "end_date": (date.today() + timedelta(days=2)).isoformat(),
                "num_travelers": 2,
                "total_budget_inr": "20000",
            },
            # End date before start date
            {
                "origin_city": "Delhi",
                "destination_city": "Jaipur",
                "start_date": "2026-12-15",
                "end_date": "2026-12-10",
                "num_travelers": 2,
                "total_budget_inr": "20000",
            },
            # 0 days (start_date == end_date)
            {
                "origin_city": "Delhi",
                "destination_city": "Jaipur",
                "start_date": "2026-12-10",
                "end_date": "2026-12-10",
                "num_travelers": 2,
                "total_budget_inr": "20000",
            },
            # > 30 days (31 nights)
            {
                "origin_city": "Delhi",
                "destination_city": "Jaipur",
                "start_date": "2026-12-10",
                "end_date": (date(2026, 12, 10) + timedelta(days=31)).isoformat(),
                "num_travelers": 2,
                "total_budget_inr": "200000",
            },
            # 0 travelers
            {
                "origin_city": "Delhi",
                "destination_city": "Jaipur",
                "start_date": "2026-12-10",
                "end_date": "2026-12-12",
                "num_travelers": 0,
                "total_budget_inr": "20000",
            },
            # Negative travelers
            {
                "origin_city": "Delhi",
                "destination_city": "Jaipur",
                "start_date": "2026-12-10",
                "end_date": "2026-12-12",
                "num_travelers": -2,
                "total_budget_inr": "20000",
            },
            # > 20 travelers
            {
                "origin_city": "Delhi",
                "destination_city": "Jaipur",
                "start_date": "2026-12-10",
                "end_date": "2026-12-12",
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


@settings(max_examples=75, deadline=None)
@given(
    city_idx=st.integers(min_value=0, max_value=7),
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
    city_idx: int,
    nights: int,
    travelers: int,
    tier: str,
    transport_inr: Decimal,
    nightly_rate: Decimal,
    requested_budget: Decimal,
    fees: list[Decimal],
) -> None:
    dest = CATALOG.cities[city_idx]
    origin = CATALOG.cities[(city_idx + 1) % len(CATALOG.cities)]
    start_d = date(2026, 12, 10)
    end_d = start_d + timedelta(days=nights)

    profile = parse_trip_request(
        {
            "origin_city": origin.name,
            "destination_city": dest.name,
            "start_date": start_d.isoformat(),
            "end_date": end_d.isoformat(),
            "num_travelers": travelers,
            "total_budget_inr": str(requested_budget),
            "stay_tier": tier,
            "continue_anyway": True,
        },
        CATALOG,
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
        transport_mode_assumed="train:test",
        catalog=CATALOG,
        insufficient_mode="final",
    )

    city_rates = CATALOG.cost_assumptions.for_city_tier(dest.city_id, profile.stay_tier)
    expected_food = quantize_inr(city_rates.food_per_day_inr * Decimal(travelers * profile.days))
    expected_transit = quantize_inr(
        city_rates.local_transit_per_day_inr * Decimal(travelers * profile.days)
    )
    expected_subtotal = quantize_inr(
        t_fare + hotel_inr + expected_food + expected_transit + entry_fees_inr
    )
    expected_contingency = quantize_inr(
        expected_subtotal * CATALOG.cost_assumptions.contingency_percent / Decimal("100")
    )
    expected_total = quantize_inr(expected_subtotal + expected_contingency)

    assert summary.rooms_required == rooms_required
    assert summary.breakdown.food_inr == expected_food
    assert summary.breakdown.local_transit_inr == expected_transit
    assert summary.breakdown.subtotal_inr == expected_subtotal
    assert summary.breakdown.contingency_inr == expected_contingency
    assert summary.breakdown.estimated_minimum_total_inr == expected_total
    assert summary.estimated_minimum_total_inr == expected_total
    assert summary.difference_inr == quantize_inr(requested_budget - expected_total)
    assert summary.min_estimate_inr <= expected_total <= summary.max_estimate_inr

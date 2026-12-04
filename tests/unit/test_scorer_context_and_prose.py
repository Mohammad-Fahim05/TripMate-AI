"""Unit tests for scorer, weather/holiday context, provenance, and prose guardrails."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import httpx
from alembic.config import Config
from fastapi.testclient import TestClient

from alembic import command
from app.agents.llm_provider import FakeLLM
from app.agents.scorer import (
    PRESET_WEIGHTS,
    compute_weighted_score,
    score_hotel_options,
    score_transport_options,
)
from app.core.config import Settings
from app.guardrails.output_verification import (
    collect_ledger_amounts,
    deterministic_itinerary_fallback,
    find_ungrounded_currency_figures,
    validate_and_build_itinerary,
    verify_and_apply_editorial_prose,
    verify_and_render_final_prose,
)
from app.main import create_app
from app.schemas.agents import (
    DayProseItem,
    FinalProseOutput,
    HotelOptionSummary,
    ItineraryDraftOutput,
    ItinerarySlotDraft,
    StopProseItem,
)
from app.schemas.catalog import AttractionRecord
from app.services.budget_service import evaluate_budget
from app.services.catalog_service import load_and_validate_catalog
from app.services.context_providers import (
    DailyWeatherForecast,
    DayContextBundle,
    HolidayContextProvider,
    PublicHolidayInfo,
    TripContextProvider,
    WeatherContextProvider,
    is_indoor_attraction,
)
from app.services.request_parser import parse_trip_request
from app.services.transport_provider import LocalTransportProvider, TransportOption


def _prepare_migrated_db(tmp_path: Path) -> Path:
    db_path = tmp_path / "test_step_upgrade.db"
    alembic_ini = Path(__file__).resolve().parents[2] / "backend" / "alembic.ini"
    cfg = Config(str(alembic_ini))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(cfg, "head")
    return db_path


def _bootstrap_session(client: TestClient) -> str:
    csrf = str(client.get("/api/v1/csrf").json()["csrf_token"])
    sess = client.post("/api/v1/sessions", headers={"X-CSRF-Token": csrf})
    assert sess.status_code == 201
    return str(sess.json()["csrf_token"])


def test_scorer_weights_and_preset_reranking() -> None:
    for preset_name, w in PRESET_WEIGHTS.items():
        assert w.cost + w.time + w.comfort + w.confidence == Decimal("1.00"), preset_name

    train_opt = TransportOption(
        record_id="opt_train",
        mode="train",
        label="Intercity Express Train · 3AC",
        origin_city_id="delhi",
        destination_city_id="jaipur",
        duration_minutes=300,
        one_way_group_fare_inr=Decimal("1200.00"),
        round_trip_group_fare_inr=Decimal("2400.00"),
        schedule_provenance="ESTIMATE",
        fare_provenance="ESTIMATE",
        provenance_kind="RULE_BASED_ESTIMATE",
        source_note="Rail formula",
    )
    flight_opt = TransportOption(
        record_id="opt_flight",
        mode="flight",
        label="Domestic Economy Flight (DEL -> JAI)",
        origin_city_id="delhi",
        destination_city_id="jaipur",
        duration_minutes=120,
        one_way_group_fare_inr=Decimal("6000.00"),
        round_trip_group_fare_inr=Decimal("12000.00"),
        schedule_provenance="ESTIMATE",
        fare_provenance="ESTIMATE",
        provenance_kind="ASSUMPTION_ENVELOPE",
        source_note="Flight envelope",
    )

    scored = score_transport_options([train_opt, flight_opt], preset="balanced")
    for rec_id, bd in scored.items():
        assert Decimal("0.00") <= bd.total_score <= Decimal("100.00"), rec_id
        assert Decimal("0.00") <= bd.cost_score <= Decimal("100.00")
        assert Decimal("0.00") <= bd.time_score <= Decimal("100.00")
        assert Decimal("0.00") <= bd.comfort_score <= Decimal("100.00")
        assert Decimal("0.00") <= bd.confidence_score <= Decimal("100.00")
        assert set(bd.preset_scores.keys()) == {"balanced", "cheapest", "fastest"}

    # Cheapest preset strictly prefers train; fastest preset strictly prefers flight
    assert (
        scored["opt_train"].preset_scores["cheapest"]
        > scored["opt_flight"].preset_scores["cheapest"]
    )
    assert (
        scored["opt_flight"].preset_scores["fastest"]
        > scored["opt_train"].preset_scores["fastest"]
    )

    expected_balanced = compute_weighted_score(
        cost_score=scored["opt_train"].cost_score,
        time_score=scored["opt_train"].time_score,
        comfort_score=scored["opt_train"].comfort_score,
        confidence_score=scored["opt_train"].confidence_score,
        preset="balanced",
    )
    assert scored["opt_train"].total_score == expected_balanced

    hotels = [
        HotelOptionSummary(
            record_id="htl_cheap",
            city_id="jaipur",
            name="Budget Hostel",
            category="hostel",
            tier="budget",
            neighborhood="Bani Park",
            nightly_rate_inr=Decimal("900.00"),
            min_nightly_rate_inr=Decimal("810.00"),
            max_nightly_rate_inr=Decimal("1035.00"),
            nightly_range_inr=[Decimal("810.00"), Decimal("1035.00")],
            rooms_required=1,
            nights=2,
            total_hotel_inr=Decimal("1800.00"),
            latitude=26.9250,
            longitude=75.7920,
            provenance="ESTIMATE",
            source_note="Budget stay",
            rationale="Affordable.",
        ),
        HotelOptionSummary(
            record_id="htl_lux",
            city_id="jaipur",
            name="Central Palace Hotel",
            category="hotel",
            tier="comfort",
            neighborhood="MI Road",
            nightly_rate_inr=Decimal("5500.00"),
            min_nightly_rate_inr=Decimal("4950.00"),
            max_nightly_rate_inr=Decimal("6325.00"),
            nightly_range_inr=[Decimal("4950.00"), Decimal("6325.00")],
            rooms_required=1,
            nights=2,
            total_hotel_inr=Decimal("11000.00"),
            latitude=26.9124,
            longitude=75.7873,
            provenance="VERIFIED",
            source_note="Central heritage hotel",
            rationale="Premium location.",
        ),
    ]
    h_scores = score_hotel_options(hotels, center_lat=26.9124, center_lng=75.7873)
    assert h_scores["htl_cheap"].cost_score == Decimal("100.00")
    assert h_scores["htl_lux"].cost_score == Decimal("0.00")
    assert h_scores["htl_lux"].confidence_score > h_scores["htl_cheap"].confidence_score
    assert (
        h_scores["htl_cheap"].preset_scores["cheapest"]
        > h_scores["htl_lux"].preset_scores["cheapest"]
    )


def test_context_providers_caching_and_silent_fallback() -> None:
    weather_calls = 0
    holiday_calls = 0

    def mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal weather_calls, holiday_calls
        if "open-meteo.com" in str(request.url):
            weather_calls += 1
            return httpx.Response(
                200,
                json={
                    "daily": {
                        "time": ["2026-08-15", "2026-08-16"],
                        "temperature_2m_max": [31.5, 29.0],
                        "temperature_2m_min": [24.0, 23.5],
                        "precipitation_probability_max": [25, 80],
                    }
                },
            )
        if "date.nager.at" in str(request.url):
            holiday_calls += 1
            return httpx.Response(
                200,
                json=[
                    {
                        "date": "2026-08-15",
                        "localName": "Independence Day",
                        "name": "Independence Day",
                    }
                ],
            )
        return httpx.Response(404)

    mock_client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    weather_provider = WeatherContextProvider(http_client=mock_client)
    holiday_provider = HolidayContextProvider(http_client=mock_client)
    ctx_provider = TripContextProvider(
        weather_provider=weather_provider,
        holiday_provider=holiday_provider,
    )

    bundle1 = ctx_provider.get_trip_context(
        latitude=26.9124,
        longitude=75.7873,
        start_date=date(2026, 8, 15),
        end_date=date(2026, 8, 16),
    )
    bundle2 = ctx_provider.get_trip_context(
        latitude=26.9124,
        longitude=75.7873,
        start_date=date(2026, 8, 15),
        end_date=date(2026, 8, 16),
    )

    assert weather_calls == 1
    assert holiday_calls == 1
    assert bundle1 == bundle2
    assert bundle1.weather_by_date[date(2026, 8, 15)].temp_max_c == 31.5
    assert bundle1.weather_by_date[date(2026, 8, 15)].is_rainy is False
    assert bundle1.weather_by_date[date(2026, 8, 16)].precip_prob == 80
    assert bundle1.weather_by_date[date(2026, 8, 16)].is_rainy is True
    assert bundle1.holidays_by_date[date(2026, 8, 15)].local_name == "Independence Day"

    # Network failure or timeout must degrade silently to empty context
    def failing_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("Simulated upstream timeout")

    failing_client = httpx.Client(transport=httpx.MockTransport(failing_handler))
    failing_bundle = TripContextProvider(
        weather_provider=WeatherContextProvider(http_client=failing_client),
        holiday_provider=HolidayContextProvider(http_client=failing_client),
    ).get_trip_context(
        latitude=26.9124,
        longitude=75.7873,
        start_date=date(2026, 8, 15),
        end_date=date(2026, 8, 16),
    )
    assert failing_bundle.weather_by_date == {}
    assert failing_bundle.holidays_by_date == {}


def test_rainy_day_prioritizes_indoor_attractions_and_attaches_tip() -> None:
    catalog = load_and_validate_catalog()
    profile = parse_trip_request(
        {
            "origin_city": "Delhi",
            "destination_city": "Jaipur",
            "start_date": "2027-08-15",
            "end_date": "2027-08-17",
            "num_travelers": 2,
            "total_budget_inr": "30000",
        },
        catalog,
    )
    jaipur_atts = [a for a in catalog.attractions if a.city_id == "jaipur"]
    outdoor = next(
        a for a in jaipur_atts if not is_indoor_attraction(category=a.category, name=a.name)
    )
    indoor = next(
        a for a in jaipur_atts if is_indoor_attraction(category=a.category, name=a.name)
    )
    third = next(
        a for a in jaipur_atts if a.record_id not in {outdoor.record_id, indoor.record_id}
    )

    day_ctx = DayContextBundle(
        weather_by_date={
            date(2027, 8, 15): DailyWeatherForecast(
                trip_date=date(2027, 8, 15),
                temp_max_c=29.5,
                temp_min_c=23.0,
                precip_prob=75,
            )
        },
        holidays_by_date={
            date(2027, 8, 15): PublicHolidayInfo(
                holiday_date=date(2027, 8, 15),
                name="Independence Day",
                local_name="Independence Day",
            )
        },
    )

    # Deliberately put outdoor first and indoor second on rainy Day 1
    draft = ItineraryDraftOutput(
        slots=[
            ItinerarySlotDraft(
                attraction_record_id=outdoor.record_id,
                day_number=1,
                start_hour=9,
                end_hour=12,
                activity_note=f"Morning visit to {outdoor.name}.",
            ),
            ItinerarySlotDraft(
                attraction_record_id=indoor.record_id,
                day_number=1,
                start_hour=14,
                end_hour=17,
                activity_note=f"Afternoon visit to {indoor.name}.",
            ),
            ItinerarySlotDraft(
                attraction_record_id=third.record_id,
                day_number=2,
                start_hour=10,
                end_hour=13,
                activity_note=f"Explore {third.name}.",
            ),
        ]
    )
    plan, errs, _viols = validate_and_build_itinerary(
        draft=draft,
        attractions=jaipur_atts,
        profile=profile,
        day_context=day_ctx,
    )
    assert errs == [] and plan is not None
    day1 = plan.days[0]
    assert day1.precip_prob == 75
    assert day1.holiday_name == "Independence Day"
    assert day1.slots[0].attraction_record_id == indoor.record_id
    assert day1.slots[0].start_hour == 9
    assert day1.slots[1].attraction_record_id == outdoor.record_id
    assert day1.slots[1].start_hour == 14
    assert "75%" in day1.slots[0].contextual_tip or "rain" in day1.slots[0].contextual_tip.lower()

    # Fallback path must also pick an indoor attraction first on rainy Day 1
    fallback_plan = deterministic_itinerary_fallback(
        attractions=[outdoor, indoor, third],
        profile=profile,
        day_context=day_ctx,
    )
    assert fallback_plan.days[0].slots[0].attraction_record_id == indoor.record_id
    assert "rain" in fallback_plan.days[0].slots[0].contextual_tip.lower()


def test_provenance_kind_labels_and_numeric_prose_validator() -> None:
    catalog = load_and_validate_catalog()
    provider = LocalTransportProvider()
    options = provider.get_options(
        origin_city_id="delhi",
        destination_city_id="jaipur",
        num_travelers=2,
        catalog=catalog,
    )
    by_mode = {o.mode: o for o in options}
    assert by_mode["train"].provenance_kind == "RULE_BASED_ESTIMATE"
    assert by_mode["bus"].provenance_kind == "ASSUMPTION_ENVELOPE"
    assert by_mode["cab"].provenance_kind == "ASSUMPTION_ENVELOPE"
    assert by_mode["flight"].provenance_kind == "ASSUMPTION_ENVELOPE"
    assert all(o.calculation_note for o in options)

    profile = parse_trip_request(
        {
            "origin_city": "Delhi",
            "destination_city": "Jaipur",
            "start_date": "2027-10-10",
            "end_date": "2027-10-12",
            "num_travelers": 2,
            "total_budget_inr": "25000",
        },
        catalog,
    )
    summary = evaluate_budget(profile, catalog)
    keys = {item.key for item in summary.breakdown.line_items}
    assert {"transport", "hotel", "food", "local_transit", "entry_fees", "contingency"} <= keys
    assert all(item.calculation_note for item in summary.breakdown.line_items)

    # OSM attraction with unpublished fee gets provenance_kind == "UNKNOWN"
    osm_attr = AttractionRecord(
        record_id="osm_node_999111",
        city_id="jaipur",
        name="Unverified Craft Museum",
        category="museum",
        neighborhood="Central Jaipur",
        entry_fee_inr=Decimal("0.00"),
        typical_duration_hours=Decimal("1.5"),
        closed_days=[],
        latitude=26.9124,
        longitude=75.7873,
        provenance="OSM_ESTIMATE",
        source_note="OpenStreetMap museum (default hours 9:00-18:00)",
        last_reviewed=date(2026, 12, 3),
    )
    curated_attr = next(a for a in catalog.attractions if a.city_id == "jaipur")
    it_plan, errs, _ = validate_and_build_itinerary(
        draft=ItineraryDraftOutput(
            slots=[
                ItinerarySlotDraft(
                    attraction_record_id=osm_attr.record_id,
                    day_number=1,
                    start_hour=10,
                    end_hour=12,
                    activity_note="Visit museum.",
                ),
                ItinerarySlotDraft(
                    attraction_record_id=curated_attr.record_id,
                    day_number=2,
                    start_hour=10,
                    end_hour=12,
                    activity_note="Explore heritage landmark.",
                ),
            ]
        ),
        attractions=[osm_attr, curated_attr],
        profile=profile,
    )
    assert errs == [] and it_plan is not None
    assert it_plan.days[0].slots[0].provenance_kind == "UNKNOWN"
    assert it_plan.days[1].slots[0].provenance_kind == "RULE_BASED_ESTIMATE"

    # Numeric prose validator rejects hallucinated currencies & falls back deterministically
    allowed = collect_ledger_amounts(budget_summary=summary, itinerary_plan=it_plan)
    assert str(summary.estimated_minimum_total_inr)
    assert find_ungrounded_currency_figures("Total ₹9999 VIP upgrade", allowed) == ["₹9999"]
    assert (
        find_ungrounded_currency_figures(
            f"Budget estimate ₹{summary.estimated_minimum_total_inr}", allowed
        )
        == []
    )

    bad_prose = FinalProseOutput(
        summary_template=(
            "Planned {{days}}-day estimate for {{travelers}} traveler(s): "
            "INR {{total}} total, INR {{per_person}} each, variance INR {{remaining}}."
        ),
        highlights=[f"Entry tariff ₹{curated_attr.entry_fee_inr}", "Special ₹4321 secret fare"],
        travel_tips=["Carry water bottle."],
        day_strategies=[
            DayProseItem(day_number=1, day_strategy_note="Day 1 is light — pay ₹7777 VIP pass."),
            DayProseItem(day_number=2, day_strategy_note="Day 2 morning heritage walk."),
        ],
        stop_narratives=[
            StopProseItem(
                day_number=1,
                attraction_record_id=osm_attr.record_id,
                narrative="Enjoy great views for Rs 8888 special ticket at the hall.",
                contextual_tip="Check counter before entry.",
            )
        ],
    )
    _nar, hl, _tips, p_viols = verify_and_render_final_prose(
        prose_output=bad_prose,
        budget_summary=summary,
        profile=profile,
        allowed_amounts=allowed,
    )
    assert any("ungrounded_currency_in_prose" in v for v in p_viols)
    assert "4321" not in " ".join(hl)

    updated_it, ed_viols = verify_and_apply_editorial_prose(
        itinerary=it_plan,
        prose_output=bad_prose,
        profile=profile,
        attractions_by_id={osm_attr.record_id: osm_attr, curated_attr.record_id: curated_attr},
        allowed_amounts=allowed,
    )
    assert any("ungrounded_currency_in_day_strategy" in v for v in ed_viols)
    assert any("ungrounded_currency_in_stop_narrative" in v for v in ed_viols)
    assert "7777" not in updated_it.days[0].day_strategy_note
    assert "8888" not in updated_it.days[0].slots[0].narrative
    assert updated_it.days[1].day_strategy_note == "Day 2 morning heritage walk."

    # FakeLLM hallucinated_price scenario also emits fallback prose cleanly
    fake_bad = FakeLLM(scenario="hallucinated_price").generate_json(
        agent_name="final_response",
        system_prompt="test",
        user_data={"destination": "Jaipur", "days_detail": [{"day_number": 1, "slots": []}]},
    )
    parsed_fake_bad = FinalProseOutput.model_validate_json(fake_bad)
    assert find_ungrounded_currency_figures(
        parsed_fake_bad.day_strategies[0].day_strategy_note, allowed
    )


def test_end_to_end_api_plan_includes_scores_provenance_and_editorial_prose(tmp_path: Path) -> None:
    db_path = _prepare_migrated_db(tmp_path)
    app = create_app(Settings(db_path=str(db_path), llm_provider="fake"))

    with TestClient(app) as client:
        csrf = _bootstrap_session(client)

        create_res = client.post(
            "/api/v1/plans",
            json={
                "origin_city": "Delhi",
                "destination_city": "Jaipur",
                "start_date": "2027-10-15",
                "end_date": "2027-10-17",
                "num_travelers": 2,
                "total_budget_inr": "28000",
                "stay_tier": "midrange",
                "transport_preference": "any",
                "pace": "balanced",
                "continue_anyway": True,
                "notes": "Focus on heritage palaces and local bazaars.",
            },
            headers={"X-CSRF-Token": csrf},
        )
        assert create_res.status_code == 202
        job_id = create_res.json()["job_id"]

        job_res = client.get(f"/api/v1/jobs/{job_id}")
        assert job_res.status_code == 200
        plan_id = job_res.json()["plan_id"]
        assert plan_id

        plan_res = client.get(f"/api/v1/plans/{plan_id}")
        assert plan_res.status_code == 200
        plan = plan_res.json()["plan"]

        # Step 1 scores on transport & hotel options
        assert plan["ranked_transport_options"]
        for opt in plan["ranked_transport_options"]:
            assert Decimal(opt["total_score"]) > Decimal("0")
            assert set(opt["preset_scores"].keys()) == {"balanced", "cheapest", "fastest"}
            assert opt["option"]["calculation_note"]
        assert plan["hotel_options"]
        for h_opt in plan["hotel_options"]:
            assert Decimal(h_opt["total_score"]) > Decimal("0")
            assert h_opt["provenance_kind"] == "ASSUMPTION_ENVELOPE"
            assert h_opt["calculation_note"]

        # Step 3 provenance_kind + editorial prose per day and stop
        assert len(plan["budget_summary"]["breakdown"]["line_items"]) >= 5
        for day in plan["itinerary"]["days"]:
            assert day["day_strategy_note"]
            for slot in day["slots"]:
                assert slot["narrative"]
                assert slot["contextual_tip"]
                assert slot["calculation_note"]
                assert slot["provenance_kind"] in {
                    "RULE_BASED_ESTIMATE",
                    "ASSUMPTION_ENVELOPE",
                    "UNKNOWN",
                }

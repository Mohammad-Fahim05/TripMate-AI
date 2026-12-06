"""Sprint 1 unit & API tests: transport distance policy, mode switching, uniqueness & pacing."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from alembic.config import Config
from fastapi.testclient import TestClient

from alembic import command
from app.agents.graph import execute_trip_planning_graph
from app.agents.llm_provider import FakeLLM
from app.core.config import Settings
from app.db.checkpointer import CheckpointerManager
from app.guardrails.output_verification import (
    deterministic_itinerary_fallback,
    is_valid_pacing_block_id,
    validate_and_build_itinerary,
)
from app.main import create_app
from app.schemas.agents import ItineraryDraftOutput, ItinerarySlotDraft
from app.services.catalog_service import load_and_validate_catalog
from app.services.request_parser import parse_trip_request
from app.services.transport_provider import (
    LocalTransportProvider,
    apply_transport_policy,
    score_and_rank_transport_options,
)


def _prepare_migrated_db(tmp_path: Path, name: str = "sprint1.db") -> Path:
    db_path = tmp_path / name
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


def test_distance_band_policy_and_scoring_delhi_to_goa_and_short_routes() -> None:
    catalog = load_and_validate_catalog()
    provider = LocalTransportProvider()

    # 1. > 800 km (Delhi -> Goa 1968.3 km): excludes bus & cab by default, ranks flight #1, train #2
    goa_route = catalog.get_route("delhi", "goa")
    assert goa_route is not None and goa_route.distance_km > Decimal("800")
    raw_goa = provider.get_options(
        origin_city_id="delhi", destination_city_id="goa", num_travelers=2, catalog=catalog
    )
    filtered_goa, warnings_goa, excluded_bus_hrs = apply_transport_policy(
        options=raw_goa,
        distance_km=goa_route.distance_km,
        allowed_modes={"train", "bus", "cab", "flight"},
        origin_name="Delhi",
        destination_name="Goa",
    )
    assert {o.mode for o in filtered_goa} == {"flight", "train"}
    assert warnings_goa and excluded_bus_hrs is not None
    ranked_goa = score_and_rank_transport_options(
        options=filtered_goa,
        distance_km=goa_route.distance_km,
        origin_name="Delhi",
        destination_name="Goa",
        num_travelers=2,
        excluded_bus_hours=excluded_bus_hrs,
    )
    assert ranked_goa[0].option.mode == "flight"
    assert ranked_goa[1].option.mode == "train"
    assert "2h 45m" in ranked_goa[0].comparison_reason
    assert "Delhi–Goa" in ranked_goa[0].comparison_reason

    # Explicit user restriction to only bus is honored even > 800 km
    bus_only, _, _ = apply_transport_policy(
        options=raw_goa,
        distance_km=goa_route.distance_km,
        allowed_modes={"bus"},
        origin_name="Delhi",
        destination_name="Goa",
    )
    assert [o.mode for o in bus_only] == ["bus"]

    # 2. < 300 km (Delhi -> Agra 231.5 km): allows bus, cab, train
    agra_route = catalog.get_route("delhi", "agra")
    assert agra_route is not None and agra_route.distance_km < Decimal("300")
    raw_agra = provider.get_options(
        origin_city_id="delhi", destination_city_id="agra", num_travelers=2, catalog=catalog
    )
    filtered_agra, _, _ = apply_transport_policy(
        options=raw_agra,
        distance_km=agra_route.distance_km,
        allowed_modes={"train", "bus", "cab", "flight"},
        origin_name="Delhi",
        destination_name="Agra",
    )
    assert {"bus", "cab", "train"}.issubset({o.mode for o in filtered_agra})
    assert "flight" not in {o.mode for o in filtered_agra}


def test_patch_transport_mode_switching_and_security(tmp_path: Path) -> None:
    db_path = _prepare_migrated_db(tmp_path)
    app = create_app(Settings(db_path=str(db_path), llm_provider="fake"))

    with TestClient(app) as client_a, TestClient(app) as client_b:
        csrf_a = _bootstrap_session(client_a)
        _csrf_b = _bootstrap_session(client_b)

        submit = client_a.post(
            "/api/v1/plans",
            json={
                "origin_city": "Delhi",
                "destination_city": "Goa",
                "start_date": "2026-12-20",
                "end_date": "2026-12-24",
                "num_travelers": 2,
                "total_budget_inr": "65000",
                "stay_tier": "midrange",
                "transport_preference": "any",
            },
            headers={"X-CSRF-Token": csrf_a},
        )
        assert submit.status_code == 202
        job_data = client_a.get(f"/api/v1/jobs/{submit.json()['job_id']}").json()
        plan_id = str(job_data["plan_id"])

        initial = client_a.get(f"/api/v1/plans/{plan_id}").json()["plan"]
        assert initial["transport"]["option"]["mode"] == "flight"
        ranked = initial["ranked_transport_options"]
        assert [r["option"]["mode"] for r in ranked] == ["flight", "train"]

        # Switch to train via PATCH /api/v1/plans/{plan_id}/transport
        train_id = ranked[1]["option"]["record_id"]
        switched = client_a.patch(
            f"/api/v1/plans/{plan_id}/transport",
            json={"record_id": train_id},
            headers={"X-CSRF-Token": csrf_a},
        )
        assert switched.status_code == 200
        sw_plan = switched.json()["plan"]
        assert sw_plan["transport"]["option"]["record_id"] == train_id
        assert Decimal(sw_plan["budget_summary"]["estimated_minimum_total_inr"]) < Decimal(
            initial["budget_summary"]["estimated_minimum_total_inr"]
        )
        assert sw_plan["budget_summary"]["estimated_minimum_total_inr"] in sw_plan["narrative"]

        # Switching to an excluded bus mode returns HTTP 422
        bad_switch = client_a.patch(
            f"/api/v1/plans/{plan_id}/transport",
            json={"record_id": "rate_bus_intercity_delhi_goa"},
            headers={"X-CSRF-Token": csrf_a},
        )
        assert bad_switch.status_code == 422

        # Cross-session switch returns HTTP 403
        forbidden = client_b.patch(
            f"/api/v1/plans/{plan_id}/transport",
            json={"record_id": train_id},
            headers={"X-CSRF-Token": _csrf_b},
        )
        assert forbidden.status_code == 403


def test_itinerary_uniqueness_revision_and_long_trip_pacing(tmp_path: Path) -> None:
    catalog = load_and_validate_catalog()
    jaipur = catalog.cities_by_id["jaipur"]
    jaipur_atts = [a for a in catalog.attractions if a.city_id == "jaipur"]

    # 1. Duplicate attraction ID is rejected by validate_and_build_itinerary
    profile_2d = parse_trip_request(
        {
            "origin_city": "Delhi",
            "destination_city": "Jaipur",
            "start_date": "2026-12-10",
            "end_date": "2026-12-12",
            "num_travelers": 2,
            "total_budget_inr": "25000",
        },
        catalog,
    )
    dup_draft = ItineraryDraftOutput(
        slots=[
            ItinerarySlotDraft(
                attraction_record_id=jaipur_atts[0].record_id,
                day_number=1,
                start_hour=9,
                end_hour=12,
                activity_note="Day 1 fort.",
            ),
            ItinerarySlotDraft(
                attraction_record_id=jaipur_atts[0].record_id,
                day_number=2,
                start_hour=9,
                end_hour=12,
                activity_note="Repeated fort.",
            ),
        ]
    )
    validated, errs, viols = validate_and_build_itinerary(
        draft=dup_draft,
        attractions=jaipur_atts,
        profile=profile_2d,
        destination_city=jaipur,
    )
    assert validated is None
    assert any("Duplicate activity" in e for e in errs)
    assert any("duplicate_attraction:" in v for v in viols)

    # 2. Graph triggers revision loop when duplicate appears on first attempt and recovers
    mgr = CheckpointerManager(str(tmp_path / "dup_rev.db"))
    try:
        plan, events = execute_trip_planning_graph(
            session_id="sess-dup-rev",
            job_id="job-dup-rev",
            profile=profile_2d,
            sanitized_notes="",
            catalog=catalog,
            transport_provider=LocalTransportProvider(),
            llm_client=FakeLLM(scenario="duplicate_attraction_once"),
            checkpointer=mgr.saver,
            max_llm_calls=12,
            max_agent_retries=1,
            max_itinerary_revisions=2,
        )
    finally:
        mgr.close()

    revisions = [
        e
        for e in events
        if e["agent_name"] == "itinerary" and e["step_status"] == "revision_needed"
    ]
    assert len(revisions) == 1
    seen = [s.attraction_record_id for d in plan.itinerary.days for s in d.slots]
    assert len(seen) == len(set(seen))

    # 3. Long 18-day trip in fallback: zero wrap-around, >=2 middle slots, 0.00 pacing blocks
    start_18d = date.today() + timedelta(days=5)
    end_18d = start_18d + timedelta(days=18)
    profile_18d = parse_trip_request(
        {
            "origin_city": "Delhi",
            "destination_city": "Jaipur",
            "start_date": start_18d.isoformat(),
            "end_date": end_18d.isoformat(),
            "num_travelers": 2,
            "total_budget_inr": "150000",
        },
        catalog,
    )
    fallback = deterministic_itinerary_fallback(
        attractions=jaipur_atts, profile=profile_18d, destination_city=jaipur
    )
    all_ids = [s.attraction_record_id for d in fallback.days for s in d.slots]
    assert len(all_ids) == len(set(all_ids))
    # Day 1 light afternoon arrival, Day 18 light morning departure, middle days >= 2 slots
    assert fallback.days[0].slots[0].start_hour >= 14
    assert len(fallback.days[-1].slots) == 1
    for middle_day in fallback.days[1:-1]:
        assert len(middle_day.slots) >= 2

    pacing_slots = [
        s
        for d in fallback.days
        for s in d.slots
        if is_valid_pacing_block_id(s.attraction_record_id)
    ]
    assert pacing_slots
    assert all(s.entry_fee_per_person_inr == Decimal("0.00") for s in pacing_slots)

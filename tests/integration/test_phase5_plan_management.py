"""Integration and service tests for Phase 5 plan management and ownership checks."""

from decimal import Decimal
from pathlib import Path

from alembic.config import Config
from fastapi.testclient import TestClient
from tests.conftest import build_fixture_grounding, future_date_strs

from alembic import command
from app.core.config import Settings
from app.main import create_app
from app.models.entities import TripPlanModel
from app.services.planning_service import regenerate_day_itinerary


def _prepare_migrated_db(tmp_path: Path, name: str = "phase5.db") -> Path:
    db_path = tmp_path / name
    alembic_ini = Path(__file__).resolve().parents[2] / "backend" / "alembic.ini"
    cfg = Config(str(alembic_ini))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(cfg, "head")
    return db_path


def _bootstrap_session(client: TestClient) -> tuple[str, str]:
    csrf_resp = client.get("/api/v1/csrf")
    assert csrf_resp.status_code == 200
    csrf_token = str(csrf_resp.json()["csrf_token"])
    sess_resp = client.post("/api/v1/sessions", headers={"X-CSRF-Token": csrf_token})
    assert sess_resp.status_code == 201
    body = sess_resp.json()
    return str(body["session_id"]), str(body["csrf_token"])


def _create_plan(
    client: TestClient,
    csrf_token: str,
    *,
    destination: str = "Jaipur",
    start_date: str | None = None,
    end_date: str | None = None,
) -> tuple[str, str]:
    default_start, default_end = future_date_strs(days_ahead=7, nights=2)
    resolved_start = start_date or default_start
    resolved_end = end_date or default_end
    submit = client.post(
        "/api/v1/plans",
        json={
            "origin_city": "Delhi",
            "destination_city": destination,
            "start_date": resolved_start,
            "end_date": resolved_end,
            "num_travelers": 2,
            "total_budget_inr": "25000",
            "stay_tier": "budget",
        },
        headers={"X-CSRF-Token": csrf_token},
    )
    assert submit.status_code == 202
    job_id = str(submit.json()["job_id"])
    job_resp = client.get(f"/api/v1/jobs/{job_id}")
    assert job_resp.status_code == 200
    return job_id, str(job_resp.json()["plan_id"])


def test_list_session_plans_newest_first_and_restore_state(tmp_path: Path) -> None:
    db_path = _prepare_migrated_db(tmp_path)
    app = create_app(
        Settings(_env_file=None, db_path=str(db_path), llm_provider="fake", data_mode="fixture")  # type: ignore[call-arg]
    )

    with TestClient(app) as client_a, TestClient(app) as client_b:
        _sid_a, csrf_a = _bootstrap_session(client_a)
        _sid_b, _csrf_b = _bootstrap_session(client_b)

        _job1, plan1_id = _create_plan(client_a, csrf_a, destination="Jaipur")
        _job2, plan2_id = _create_plan(client_a, csrf_a, destination="Agra")

        list_a = client_a.get("/api/v1/plans")
        assert list_a.status_code == 200
        plans_a = list_a.json()
        assert len(plans_a) == 2
        assert plans_a[0]["id"] == plan2_id
        assert plans_a[1]["id"] == plan1_id
        assert plans_a[0]["destination_city_name"] == "Agra"

        alias_a = client_a.get("/api/v1/sessions/current/plans")
        assert alias_a.status_code == 200
        assert [p["id"] for p in alias_a.json()] == [plan2_id, plan1_id]

        # Session B sees zero plans
        assert client_b.get("/api/v1/plans").json() == []
        assert client_b.get("/api/v1/sessions/current/plans").json() == []

        # Restoring plan 1 returns full persisted structure
        restored = client_a.get(f"/api/v1/plans/{plan1_id}")
        assert restored.status_code == 200
        assert restored.json()["plan"]["destination_city_name"] == "Jaipur"


def test_edit_and_remove_day_activities_recalculates_decimal_budget(tmp_path: Path) -> None:
    db_path = _prepare_migrated_db(tmp_path)
    app = create_app(
        Settings(_env_file=None, db_path=str(db_path), llm_provider="fake", data_mode="fixture")  # type: ignore[call-arg]
    )

    with TestClient(app) as client:
        _sid, csrf = _bootstrap_session(client)
        _job_id, plan_id = _create_plan(client, csrf, destination="Jaipur")

        attractions = client.get("/api/v1/destinations/jaipur/attractions").json()
        assert len(attractions) >= 2
        target_att_id = attractions[0]["record_id"]
        second_att_id = attractions[1]["record_id"]

        initial = client.get(f"/api/v1/plans/{plan_id}").json()["plan"]
        day2_before = initial["itinerary"]["days"][1]
        day2_fees = sum(
            (Decimal(slot["group_entry_fee_inr"]) for slot in day2_before["slots"]),
            Decimal("0.00"),
        )

        # Edit Day 1 with verified attraction ID
        edited = client.patch(
            f"/api/v1/plans/{plan_id}/days/1/activities",
            json={
                "activities": [
                    {
                        "attraction_record_id": target_att_id,
                        "start_hour": 10,
                        "end_hour": 13,
                        "activity_note": "Morning landmark tour",
                    }
                ]
            },
            headers={"X-CSRF-Token": csrf},
        )
        assert edited.status_code == 200
        edited_plan = edited.json()["plan"]
        assert len(edited_plan["itinerary"]["days"][0]["slots"]) == 1
        assert (
            edited_plan["itinerary"]["days"][0]["slots"][0]["attraction_record_id"] == target_att_id
        )
        assert edited_plan["itinerary"]["days"][1] == day2_before

        day1_fee = Decimal(edited_plan["itinerary"]["days"][0]["slots"][0]["group_entry_fee_inr"])
        expected_total_fees = day2_fees + day1_fee
        assert Decimal(edited_plan["itinerary"]["total_entry_fees_inr"]) == expected_total_fees

        b1 = edited_plan["budget_summary"]["breakdown"]
        expected_subtotal = (
            Decimal(b1["transport_inr"])
            + Decimal(b1["hotel_inr"])
            + expected_total_fees
        )
        assert Decimal(b1["subtotal_inr"]) == expected_subtotal
        assert Decimal(b1["contingency_inr"]) == (expected_subtotal * Decimal("0.10")).quantize(
            Decimal("0.01")
        )
        assert Decimal(b1["estimated_minimum_total_inr"]) == expected_subtotal + Decimal(
            b1["contingency_inr"]
        )
        assert b1["estimated_minimum_total_inr"] in edited_plan["narrative"]

        # Remove all activities from Day 1
        cleared = client.patch(
            f"/api/v1/plans/{plan_id}/days/1/activities",
            json={"activities": []},
            headers={"X-CSRF-Token": csrf},
        )
        assert cleared.status_code == 200
        cleared_plan = cleared.json()["plan"]
        assert cleared_plan["itinerary"]["days"][0]["slots"] == []
        assert Decimal(cleared_plan["itinerary"]["total_entry_fees_inr"]) == day2_fees

        # Reject unknown attraction IDs and overlapping hours
        bad_id = client.patch(
            f"/api/v1/plans/{plan_id}/days/1/activities",
            json={
                "activities": [
                    {
                        "attraction_record_id": "unknown_att_id_xyz",
                        "start_hour": 10,
                        "end_hour": 12,
                    }
                ]
            },
            headers={"X-CSRF-Token": csrf},
        )
        assert bad_id.status_code == 422

        overlap = client.patch(
            f"/api/v1/plans/{plan_id}/days/1/activities",
            json={
                "activities": [
                    {"attraction_record_id": target_att_id, "start_hour": 9, "end_hour": 12},
                    {"attraction_record_id": second_att_id, "start_hour": 11, "end_hour": 13},
                ]
            },
            headers={"X-CSRF-Token": csrf},
        )
        assert overlap.status_code == 422


def test_single_day_regeneration_and_fallback_recovery(tmp_path: Path) -> None:
    db_path = _prepare_migrated_db(tmp_path)
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        db_path=str(db_path),
        llm_provider="fake",
        data_mode="fixture",
    )
    app = create_app(settings)

    with TestClient(app) as client:
        _sid, csrf = _bootstrap_session(client)
        job_id, plan_id = _create_plan(client, csrf, destination="Jaipur")

        before = client.get(f"/api/v1/plans/{plan_id}").json()["plan"]
        day2_before = before["itinerary"]["days"][1]

        regen = client.post(
            f"/api/v1/plans/{plan_id}/days/1/regenerate",
            json={"notes": "Prefer museums and viewpoints"},
            headers={"X-CSRF-Token": csrf},
        )
        assert regen.status_code == 200
        regen_data = regen.json()
        assert regen_data["plan"]["itinerary"]["days"][1] == day2_before
        assert len(regen_data["plan"]["itinerary"]["days"][0]["slots"]) >= 1
        assert any(e["agent_name"] == "itinerary_regenerate" for e in regen_data["events"])

        job_poll = client.get(f"/api/v1/jobs/{job_id}").json()
        assert job_poll["progress_metadata"]["plan_id"] == plan_id
        assert job_poll["total_duration_ms"] >= 4
        assert isinstance(job_poll["revision_count"], int)
        assert isinstance(job_poll["guardrail_audit"], list)

        catalog = build_fixture_grounding("Delhi", "Jaipur").catalog
        with app.state.session_factory() as db:
            plan_row = db.query(TripPlanModel).filter_by(id=plan_id).one()
            fallback_res = regenerate_day_itinerary(
                db=db,
                plan_row=plan_row,
                day_number=1,
                sanitized_notes="",
                settings=settings,
                catalog=catalog,
                fake_scenario="hallucinated_place_id",
            )
            assert len(fallback_res.plan.itinerary.days[0].slots) >= 1
            assert any(
                "single_day_deterministic_fallback" in e.guardrail_violations
                for e in fallback_res.events
            )


def test_cross_session_ownership_enforced_across_jobs_and_plans(tmp_path: Path) -> None:
    db_path = _prepare_migrated_db(tmp_path)
    app = create_app(
        Settings(_env_file=None, db_path=str(db_path), llm_provider="fake", data_mode="fixture")  # type: ignore[call-arg]
    )

    with TestClient(app) as client_a, TestClient(app) as client_b:
        _sid_a, csrf_a = _bootstrap_session(client_a)
        _sid_b, csrf_b = _bootstrap_session(client_b)

        job_id, plan_id = _create_plan(client_a, csrf_a, destination="Jaipur")

        # Session B denied on all job and plan endpoints
        assert client_b.get(f"/api/v1/jobs/{job_id}").status_code == 403
        assert client_b.get(f"/api/v1/plans/{plan_id}").status_code == 403
        assert (
            client_b.patch(
                f"/api/v1/plans/{plan_id}/days/1/activities",
                json={"activities": []},
                headers={"X-CSRF-Token": csrf_b},
            ).status_code
            == 403
        )
        assert (
            client_b.post(
                f"/api/v1/plans/{plan_id}/days/1/regenerate",
                json={"notes": "try hijack"},
                headers={"X-CSRF-Token": csrf_b},
            ).status_code
            == 403
        )

        # Nonexistent IDs return 404
        assert client_a.get("/api/v1/plans/nonexistent-plan").status_code == 404
        assert client_a.get("/api/v1/jobs/nonexistent-job").status_code == 404

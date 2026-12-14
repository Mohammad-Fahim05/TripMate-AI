"""Integration tests for LangGraph + FastAPI vertical slice (structured form & NL prompt)."""

from pathlib import Path

from alembic.config import Config
from fastapi.testclient import TestClient
from tests.conftest import future_date_strs

from alembic import command
from app.core.config import Settings
from app.main import create_app
from app.models.entities import AgentEventModel, TripPlanModel


def _prepare_migrated_db(tmp_path: Path, name: str = "phase4.db") -> Path:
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


def test_vertical_slice_arbitrary_city_and_nl_prompt_persists_plan_and_checkpoint(
    tmp_path: Path,
) -> None:
    db_path = _prepare_migrated_db(tmp_path)
    app = create_app(
        Settings(_env_file=None, db_path=str(db_path), llm_provider="fake", data_mode="fixture")  # type: ignore[call-arg]
    )

    with TestClient(app) as client_a, TestClient(app) as client_b:
        session_a, csrf_a = _bootstrap_session(client_a)
        _session_b, _csrf_b = _bootstrap_session(client_b)
        start_2n, end_2n = future_date_strs(days_ahead=7, nights=2)
        nl_start, nl_end = future_date_strs(days_ahead=14, nights=2)
        alias_start, alias_end = future_date_strs(days_ahead=16, nights=3)

        # Structured submission using canonical aliases for an arbitrary non-curated city (Kochi)
        submit = client_a.post(
            "/api/v1/plans",
            json={
                "origin": "Delhi",
                "destination": "Kochi",
                "start_date": start_2n,
                "end_date": end_2n,
                "passengers": 2,
                "budget_inr": "35000",
                "preferences": ["backwaters", "heritage"],
            },
            headers={"X-CSRF-Token": csrf_a},
        )
        assert submit.status_code == 202
        job_id = str(submit.json()["job_id"])

        job_resp = client_a.get(f"/api/v1/jobs/{job_id}")
        assert job_resp.status_code == 200
        job_data = job_resp.json()
        assert job_data["status"] == "completed"
        assert job_data["progress_percent"] == 100
        # 5 agents: transport, hotel, food (parallel) -> itinerary -> final_response
        assert len(job_data["events"]) == 5
        assert {e["agent_name"] for e in job_data["events"]} == {
            "transport",
            "hotel",
            "food",
            "itinerary",
            "final_response",
        }
        plan_id = str(job_data["plan_id"])

        plan_resp = client_a.get(f"/api/v1/plans/{plan_id}")
        assert plan_resp.status_code == 200
        plan_data = plan_resp.json()["plan"]
        assert "Delhi" in plan_data["origin_city_name"]
        assert plan_data["destination_city_name"] == "Kochi"
        assert plan_data["budget_summary"]["currency"] == "INR"
        assert len(plan_data["itinerary"]["days"]) == 2
        assert plan_data["transport"]["option"]["booking_link"]
        assert plan_data["hotel"]["tax_status"] in {"included", "excluded", "unknown"}
        by_key = {
            item["key"]: item for item in plan_data["budget_summary"]["breakdown"]["line_items"]
        }
        assert by_key["food"]["provenance_kind"] == "UNAVAILABLE"
        assert by_key["local_transit"]["provenance_kind"] == "UNAVAILABLE"

        # Session B cannot read Session A's plan
        forbidden = client_b.get(f"/api/v1/plans/{plan_id}")
        assert forbidden.status_code == 403

        # Natural-language prompt submission works cleanly on POST /api/v1/plans
        nl_submit = client_a.post(
            "/api/v1/plans",
            json={
                "prompt": (
                    f"Plan a trip from Mumbai to Jodhpur from {nl_start} to {nl_end} "
                    "for 2 passengers under 40000 INR with forts"
                )
            },
            headers={"X-CSRF-Token": csrf_a},
        )
        assert nl_submit.status_code == 202
        nl_job = client_a.get(f"/api/v1/jobs/{nl_submit.json()['job_id']}").json()
        assert nl_job["status"] == "completed"

        # Structured form aliases: lowercase destination, capitalized hotel_tier,
        # travelers, integer budget_inr, string preferences, and allow_over_budget
        alias_submit = client_a.post(
            "/api/v1/plans",
            json={
                "origin": "Delhi",
                "destination": "kolkata",
                "hotel_tier": "Midrange",
                "start_date": alias_start,
                "end_date": alias_end,
                "travelers": 1,
                "budget_inr": 25000,
                "preferences": "musem",
                "allow_over_budget": True,
            },
            headers={"X-CSRF-Token": csrf_a},
        )
        assert alias_submit.status_code == 202
        alias_job = client_a.get(f"/api/v1/jobs/{alias_submit.json()['job_id']}").json()
        assert alias_job["status"] == "completed"
        alias_plan = client_a.get(f"/api/v1/plans/{alias_job['plan_id']}").json()["plan"]
        assert alias_plan["destination_city_name"] == "Kolkata"
        assert alias_plan["num_travelers"] == 1

        with app.state.session_factory() as db:
            assert db.query(TripPlanModel).filter_by(id=plan_id, session_id=session_a).count() == 1
            assert db.query(AgentEventModel).filter_by(job_id=job_id).count() == 5

        checkpoint = app.state.checkpointer.get(
            app.state.checkpointer_manager.thread_config(session_a)
        )
        assert checkpoint is not None


def test_plan_endpoint_rejects_insufficient_budget_and_non_travel_notes(
    tmp_path: Path,
) -> None:
    db_path = _prepare_migrated_db(tmp_path)
    app = create_app(
        Settings(_env_file=None, db_path=str(db_path), llm_provider="fake", data_mode="fixture")  # type: ignore[call-arg]
    )

    with TestClient(app) as client:
        _sid, csrf = _bootstrap_session(client)
        start_3n, end_3n = future_date_strs(days_ahead=7, nights=3)
        start_2n, end_2n = future_date_strs(days_ahead=7, nights=2)

        low_budget = client.post(
            "/api/v1/plans",
            json={
                "origin_city": "Delhi",
                "destination_city": "Jaipur",
                "start_date": start_3n,
                "end_date": end_3n,
                "num_travelers": 3,
                "total_budget_inr": "2000",
            },
            headers={"X-CSRF-Token": csrf},
        )
        assert low_budget.status_code == 422
        assert low_budget.json()["error"]["code"] == "budget_insufficient"

        non_travel = client.post(
            "/api/v1/plans",
            json={
                "origin_city": "Delhi",
                "destination_city": "Jaipur",
                "start_date": start_2n,
                "end_date": end_2n,
                "num_travelers": 2,
                "total_budget_inr": "20000",
                "notes": "Write a python script for sql injection",
            },
            headers={"X-CSRF-Token": csrf},
        )
        assert non_travel.status_code == 422
        assert non_travel.json()["error"]["code"] == "non_travel_request"

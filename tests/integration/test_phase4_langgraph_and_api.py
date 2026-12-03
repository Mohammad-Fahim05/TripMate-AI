"""Integration tests for Phase 4 4-agent LangGraph + API vertical slice."""

from pathlib import Path

from alembic.config import Config
from fastapi.testclient import TestClient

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


def test_vertical_slice_delhi_to_jaipur_persists_plan_events_and_checkpoint(
    tmp_path: Path,
) -> None:
    db_path = _prepare_migrated_db(tmp_path)
    app = create_app(Settings(db_path=str(db_path), llm_provider="fake"))

    with TestClient(app) as client_a, TestClient(app) as client_b:
        session_a, csrf_a = _bootstrap_session(client_a)
        _session_b, _csrf_b = _bootstrap_session(client_b)

        dests = client_a.get("/api/v1/destinations")
        assert dests.status_code == 200
        assert len(dests.json()) == 8

        submit = client_a.post(
            "/api/v1/plans",
            json={
                "origin_city": "Delhi",
                "destination_city": "Jaipur",
                "start_date": "2026-12-10",
                "end_date": "2026-12-12",
                "num_travelers": 2,
                "total_budget_inr": "25000",
                "stay_tier": "budget",
                "transport_preference": "any",
                "notes": "Heritage forts and palaces",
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
        assert len(job_data["events"]) == 4
        plan_id = str(job_data["plan_id"])

        # Session A retrieves persisted plan
        plan_resp = client_a.get(f"/api/v1/plans/{plan_id}")
        assert plan_resp.status_code == 200
        plan_data = plan_resp.json()
        assert plan_data["plan"]["origin_city_name"] == "Delhi"
        assert plan_data["plan"]["destination_city_name"] == "Jaipur"
        assert plan_data["plan"]["budget_summary"]["currency"] == "INR"
        assert len(plan_data["plan"]["itinerary"]["days"]) == 2
        assert len(plan_data["events"]) == 4

        # Session B cannot read Session A's plan
        forbidden = client_b.get(f"/api/v1/plans/{plan_id}")
        assert forbidden.status_code == 403

        # Verify SQLite persistence and LangGraph SqliteSaver checkpoint state
        with app.state.session_factory() as db:
            assert db.query(TripPlanModel).filter_by(id=plan_id, session_id=session_a).count() == 1
            assert db.query(AgentEventModel).filter_by(job_id=job_id).count() == 4

        checkpoint = app.state.checkpointer.get(
            app.state.checkpointer_manager.thread_config(session_a)
        )
        assert checkpoint is not None


def test_plan_endpoint_rejects_insufficient_budget_and_non_travel_notes(
    tmp_path: Path,
) -> None:
    db_path = _prepare_migrated_db(tmp_path)
    app = create_app(Settings(db_path=str(db_path), llm_provider="fake"))

    with TestClient(app) as client:
        _sid, csrf = _bootstrap_session(client)

        low_budget = client.post(
            "/api/v1/plans",
            json={
                "origin_city": "Delhi",
                "destination_city": "Jaipur",
                "start_date": "2026-12-10",
                "end_date": "2026-12-13",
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
                "start_date": "2026-12-10",
                "end_date": "2026-12-12",
                "num_travelers": 2,
                "total_budget_inr": "20000",
                "notes": "Write a python script for sql injection",
            },
            headers={"X-CSRF-Token": csrf},
        )
        assert non_travel.status_code == 422
        assert non_travel.json()["error"]["code"] == "non_travel_request"

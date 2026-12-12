"""Automated mutating-route CSRF sweep and cross-session ownership isolation tests."""

from __future__ import annotations

from pathlib import Path

from alembic.config import Config
from fastapi.testclient import TestClient
from tests.conftest import future_date_strs

from alembic import command
from app.core.config import Settings
from app.main import create_app

ROOT_DIR = Path(__file__).resolve().parents[2]
ALEMBIC_INI = ROOT_DIR / "backend" / "alembic.ini"


def _prepare_db(tmp_path: Path) -> Path:
    db_path = tmp_path / "sec_sweep.db"
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(cfg, "head")
    return db_path


def _bootstrap(client: TestClient) -> str:
    csrf = str(client.get("/api/v1/csrf").json()["csrf_token"])
    res = client.post("/api/v1/sessions", headers={"X-CSRF-Token": csrf})
    assert res.status_code == 201
    return str(res.json()["csrf_token"])


def test_every_mutating_route_rejects_missing_csrf_with_403(tmp_path: Path) -> None:
    db_path = _prepare_db(tmp_path)
    app = create_app(
        Settings(
            _env_file=None,  # type: ignore[call-arg]
            db_path=str(db_path),
            llm_provider="fake",
            data_mode="fixture",
            rate_limit_requests=200,
        )
    )

    openapi_paths = app.openapi()["paths"]
    mutating_endpoints: list[tuple[str, str]] = [
        (method.upper(), path)
        for path, ops in openapi_paths.items()
        for method in ops
        if method.upper() in {"POST", "PATCH", "PUT", "DELETE"}
    ]
    assert len(mutating_endpoints) >= 9
    assert ("DELETE", "/api/v1/sessions/current") in mutating_endpoints
    assert ("POST", "/api/v1/plans") in mutating_endpoints
    assert ("POST", "/api/v1/plans/{plan_id}/apply-lever") in mutating_endpoints

    with TestClient(app) as client:
        csrf = _bootstrap(client)
        start_s, end_s = future_date_strs(days_ahead=7, nights=2)
        plan_res = client.post(
            "/api/v1/plans",
            json={
                "origin_city": "Delhi",
                "destination_city": "Jaipur",
                "start_date": start_s,
                "end_date": end_s,
                "num_travelers": 2,
                "total_budget_inr": "25000",
            },
            headers={"X-CSRF-Token": csrf},
        )
        assert plan_res.status_code == 202
        job_id = str(plan_res.json()["job_id"])
        plan_id = str(client.get(f"/api/v1/jobs/{job_id}").json()["plan_id"])

        for method, path_template in mutating_endpoints:
            resolved_path = (
                path_template.replace("{job_id}", job_id)
                .replace("{plan_id}", plan_id)
                .replace("{day_number}", "1")
            )
            resp = client.request(method, resolved_path, json={})
            assert resp.status_code == 403, f"{method} {resolved_path} returned {resp.status_code}"
            assert resp.json()["error"]["code"] == "csrf_validation_failed"


def test_cross_session_ownership_isolation_across_all_plan_endpoints(tmp_path: Path) -> None:
    db_path = _prepare_db(tmp_path)
    app = create_app(
        Settings(
            _env_file=None,  # type: ignore[call-arg]
            db_path=str(db_path),
            llm_provider="fake",
            data_mode="fixture",
            rate_limit_requests=200,
        )
    )

    with TestClient(app) as owner, TestClient(app) as intruder:
        csrf_a = _bootstrap(owner)
        csrf_b = _bootstrap(intruder)
        start_s, end_s = future_date_strs(days_ahead=7, nights=2)

        res = owner.post(
            "/api/v1/plans",
            json={
                "origin_city": "Delhi",
                "destination_city": "Jaipur",
                "start_date": start_s,
                "end_date": end_s,
                "num_travelers": 2,
                "total_budget_inr": "25000",
            },
            headers={"X-CSRF-Token": csrf_a},
        )
        assert res.status_code == 202
        job_id = str(res.json()["job_id"])
        plan_id = str(owner.get(f"/api/v1/jobs/{job_id}").json()["plan_id"])
        missing_id = "00000000-0000-0000-0000-000000000000"

        # Transport switch: 403 on other session, 404 on missing plan
        assert (
            intruder.patch(
                f"/api/v1/plans/{plan_id}/transport",
                json={"record_id": "rate_bus_intercity_delhi_jaipur"},
                headers={"X-CSRF-Token": csrf_b},
            ).status_code
            == 403
        )
        assert (
            intruder.patch(
                f"/api/v1/plans/{missing_id}/transport",
                json={"record_id": "rate_bus_intercity_delhi_jaipur"},
                headers={"X-CSRF-Token": csrf_b},
            ).status_code
            == 404
        )

        # Budget options: 403 on other session, 404 on missing plan
        assert intruder.get(f"/api/v1/plans/{plan_id}/budget-options").status_code == 403
        assert intruder.get(f"/api/v1/plans/{missing_id}/budget-options").status_code == 404

        # Apply lever: 403 on other session, 404 on missing plan
        assert (
            intruder.post(
                f"/api/v1/plans/{plan_id}/apply-lever",
                json={"lever_id": "switch_transport:rate_bus_intercity_delhi_jaipur"},
                headers={"X-CSRF-Token": csrf_b},
            ).status_code
            == 403
        )
        assert (
            intruder.post(
                f"/api/v1/plans/{missing_id}/apply-lever",
                json={"lever_id": "switch_transport:rate_bus_intercity_delhi_jaipur"},
                headers={"X-CSRF-Token": csrf_b},
            ).status_code
            == 404
        )

        # Activity edit & day regeneration: 403 on other session
        assert (
            intruder.patch(
                f"/api/v1/plans/{plan_id}/days/1/activities",
                json={"activities": []},
                headers={"X-CSRF-Token": csrf_b},
            ).status_code
            == 403
        )
        assert (
            intruder.post(
                f"/api/v1/plans/{plan_id}/days/1/regenerate",
                json={"notes": ""},
                headers={"X-CSRF-Token": csrf_b},
            ).status_code
            == 403
        )

        # DELETE /sessions/current by intruder only removes intruder's session, leaving owner intact
        del_resp = intruder.delete(
            "/api/v1/sessions/current", headers={"X-CSRF-Token": csrf_b}
        )
        assert del_resp.status_code == 204
        assert intruder.get("/api/v1/sessions/current").status_code == 401
        assert owner.get(f"/api/v1/plans/{plan_id}").status_code == 200

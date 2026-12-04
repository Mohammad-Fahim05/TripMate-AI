"""Step 2 tests: expanded hotel options, hotel switcher endpoint, and pre-submit estimate."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from alembic.config import Config
from fastapi.testclient import TestClient

from alembic import command
from app.core.config import Settings
from app.core.decimal_utils import quantize_inr
from app.main import create_app


def _prepare_migrated_db(tmp_path: Path, name: str = "step2.db") -> Path:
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


def test_catalog_estimate_endpoint_tier_recommendations_and_warning(tmp_path: Path) -> None:
    db_path = _prepare_migrated_db(tmp_path, "estimate.db")
    app = create_app(Settings(db_path=str(db_path), llm_provider="fake"))

    with TestClient(app) as client:
        high = client.get(
            "/api/v1/catalog/estimate",
            params={
                "origin_city": "Delhi",
                "destination_city": "Jaipur",
                "nights": 2,
                "travelers": 2,
                "budget_inr": "120000",
                "transport_preference": "any",
            },
        )
        assert high.status_code == 200
        high_data = high.json()
        assert high_data["recommended_tier"] == "comfort"
        assert high_data["fits_cheapest"] is True
        assert high_data["warning_message"] is None
        tiers = high_data["tier_estimates"]
        assert [item["tier"] for item in tiers] == ["budget", "midrange", "comfort"]
        assert Decimal(tiers[0]["estimated_total_inr"]) <= Decimal(
            tiers[1]["estimated_total_inr"]
        )
        assert Decimal(tiers[1]["estimated_total_inr"]) <= Decimal(
            tiers[2]["estimated_total_inr"]
        )

        low = client.get(
            "/api/v1/catalog/estimate",
            params={
                "origin_city": "Delhi",
                "destination_city": "Goa",
                "nights": 3,
                "travelers": 2,
                "budget_inr": "2000",
                "transport_preference": "any",
            },
        )
        assert low.status_code == 200
        low_data = low.json()
        assert low_data["recommended_tier"] == "budget"
        assert low_data["fits_cheapest"] is False
        assert low_data["warning_message"] is not None
        assert "cheapest realistic estimate" in low_data["warning_message"]

        bad = client.get(
            "/api/v1/catalog/estimate",
            params={
                "origin_city": "Atlantis",
                "destination_city": "Goa",
                "nights": 2,
                "travelers": 1,
                "budget_inr": "10000",
            },
        )
        assert bad.status_code == 422


def test_hotel_options_and_patch_hotel_switcher_with_session_and_csrf(tmp_path: Path) -> None:
    db_path = _prepare_migrated_db(tmp_path, "hotels_switch.db")
    app = create_app(Settings(db_path=str(db_path), llm_provider="fake"))

    with TestClient(app) as client_a, TestClient(app) as client_b:
        csrf_a = _bootstrap_session(client_a)
        csrf_b = _bootstrap_session(client_b)

        submit = client_a.post(
            "/api/v1/plans",
            json={
                "origin_city": "Delhi",
                "destination_city": "Goa",
                "start_date": "2026-12-20",
                "end_date": "2026-12-23",
                "num_travelers": 2,
                "total_budget_inr": "30000",
                "stay_tier": "comfort",
                "transport_preference": "any",
                "continue_anyway": True,
            },
            headers={"X-CSRF-Token": csrf_a},
        )
        assert submit.status_code == 202
        job_data = client_a.get(f"/api/v1/jobs/{submit.json()['job_id']}").json()
        plan_id = str(job_data["plan_id"])

        detail_resp = client_a.get(f"/api/v1/plans/{plan_id}")
        assert detail_resp.status_code == 200
        plan = detail_resp.json()["plan"]

        selected_hotel = plan["hotel"]
        assert Decimal(selected_hotel["min_nightly_rate_inr"]) < Decimal(
            selected_hotel["nightly_rate_inr"]
        )
        assert Decimal(selected_hotel["nightly_rate_inr"]) < Decimal(
            selected_hotel["max_nightly_rate_inr"]
        )

        options = plan["hotel_options"]
        tier_matches = [opt for opt in options if not opt["is_cheaper_alternative"]]
        cheaper_alts = [opt for opt in options if opt["is_cheaper_alternative"]]
        assert len(tier_matches) == 3
        assert len(cheaper_alts) == 1

        target = cheaper_alts[0]

        # CSRF check (no header) -> 403
        no_csrf = client_a.patch(
            f"/api/v1/plans/{plan_id}/hotel",
            json={"record_id": target["record_id"]},
        )
        assert no_csrf.status_code == 403

        # Session ownership check (client B) -> 403
        cross_session = client_b.patch(
            f"/api/v1/plans/{plan_id}/hotel",
            json={"record_id": target["record_id"]},
            headers={"X-CSRF-Token": csrf_b},
        )
        assert cross_session.status_code == 403

        # Switch to cheaper alternative -> 200 with exact Decimal recalculation
        switched = client_a.patch(
            f"/api/v1/plans/{plan_id}/hotel",
            json={"record_id": target["record_id"]},
            headers={"X-CSRF-Token": csrf_a},
        )
        assert switched.status_code == 200
        updated_plan = switched.json()["plan"]
        assert updated_plan["hotel"]["record_id"] == target["record_id"]
        assert Decimal(updated_plan["hotel"]["total_hotel_inr"]) == quantize_inr(
            Decimal(updated_plan["hotel"]["rooms_required"])
            * Decimal(target["nightly_rate_inr"])
            * Decimal(updated_plan["hotel"]["nights"])
        )
        assert Decimal(updated_plan["budget_summary"]["estimated_minimum_total_inr"]) < Decimal(
            plan["budget_summary"]["estimated_minimum_total_inr"]
        )
        assert any(
            opt["record_id"] == target["record_id"] and opt["is_selected"]
            for opt in updated_plan["hotel_options"]
        )

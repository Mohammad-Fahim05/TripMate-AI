"""Sprint 2 unit & integration tests: per-city/tier costs, honest ranges & budget levers."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from alembic.config import Config
from fastapi.testclient import TestClient

from alembic import command
from app.core.config import Settings
from app.main import create_app
from app.services.budget_service import evaluate_budget, format_budget_status_label
from app.services.catalog_service import load_and_validate_catalog
from app.services.request_parser import parse_trip_request


def _prepare_migrated_db(tmp_path: Path, name: str = "sprint2.db") -> Path:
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


def test_per_city_tier_costs_and_honest_variance_ranges() -> None:
    catalog = load_and_validate_catalog()

    vns_profile = parse_trip_request(
        {
            "origin_city": "Delhi",
            "destination_city": "Varanasi",
            "start_date": "2026-12-10",
            "end_date": "2026-12-13",
            "num_travelers": 2,
            "total_budget_inr": "50000",
            "stay_tier": "midrange",
            "transport_preference": "train",
        },
        catalog,
    )
    goa_profile = parse_trip_request(
        {
            "origin_city": "Delhi",
            "destination_city": "Goa",
            "start_date": "2026-12-10",
            "end_date": "2026-12-13",
            "num_travelers": 2,
            "total_budget_inr": "50000",
            "stay_tier": "midrange",
            "transport_preference": "train",
        },
        catalog,
    )

    vns_budget = evaluate_budget(vns_profile, catalog)
    goa_budget = evaluate_budget(goa_profile, catalog)

    assert vns_budget.assumptions_version == "2026.12.2"
    # Varanasi midrange food (450) < Goa midrange food (650)
    assert vns_budget.breakdown.food_inr == Decimal("2700.00")
    assert goa_budget.breakdown.food_inr == Decimal("3900.00")
    assert vns_budget.breakdown.hotel_inr < goa_budget.breakdown.hotel_inr

    # Honest Decimal range encloses estimated point total
    assert (
        vns_budget.min_estimate_inr
        < vns_budget.estimated_minimum_total_inr
        < vns_budget.max_estimate_inr
    )
    assert "under your" in format_budget_status_label(vns_budget)


def test_budget_levers_api_apply_and_ownership_checks(tmp_path: Path) -> None:
    db_path = _prepare_migrated_db(tmp_path)
    app = create_app(Settings(db_path=str(db_path), llm_provider="fake"))

    with TestClient(app) as client_a, TestClient(app) as client_b:
        csrf_a = _bootstrap_session(client_a)
        csrf_b = _bootstrap_session(client_b)

        # Create a 3-night Delhi -> Goa comfort flight trip with ₹30,000 target (over budget)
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
        detail = detail_resp.json()
        plan = detail["plan"]
        assert plan["budget_summary"]["is_feasible"] is False
        assert Decimal(plan["budget_summary"]["min_estimate_inr"]) > Decimal("0.00")
        assert len(detail["budget_levers"]) == 3
        kinds = {lv["kind"] for lv in detail["budget_levers"]}
        assert kinds == {"switch_transport", "downgrade_hotel_tier", "shorten_trip"}

        options_resp = client_a.get(f"/api/v1/plans/{plan_id}/budget-options")
        assert options_resp.status_code == 200
        options_data = options_resp.json()
        assert options_data["over_budget"] is True
        assert "over your" in options_data["budget_status_label"]
        assert len(options_data["levers"]) == 3

        # Apply hotel tier step-down lever (comfort -> midrange)
        hotel_lever = next(
            lv for lv in options_data["levers"] if lv["kind"] == "downgrade_hotel_tier"
        )
        after_hotel = client_a.post(
            f"/api/v1/plans/{plan_id}/apply-lever",
            json={"lever_id": hotel_lever["lever_id"]},
            headers={"X-CSRF-Token": csrf_a},
        )
        assert after_hotel.status_code == 200
        hotel_plan = after_hotel.json()["plan"]
        assert hotel_plan["hotel"]["tier"] == "midrange"
        assert Decimal(hotel_plan["budget_summary"]["estimated_minimum_total_inr"]) == Decimal(
            hotel_lever["new_total_inr"]
        )

        # Apply shorten-trip lever (3 nights -> 2 nights)
        shorten_lever = next(
            lv for lv in after_hotel.json()["budget_levers"] if lv["kind"] == "shorten_trip"
        )
        after_shorten = client_a.post(
            f"/api/v1/plans/{plan_id}/apply-lever",
            json={"lever_id": shorten_lever["lever_id"]},
            headers={"X-CSRF-Token": csrf_a},
        )
        assert after_shorten.status_code == 200
        short_plan = after_shorten.json()["plan"]
        assert short_plan["budget_summary"]["nights"] == 2
        assert len(short_plan["itinerary"]["days"]) == 2
        assert Decimal(short_plan["budget_summary"]["estimated_minimum_total_inr"]) == Decimal(
            shorten_lever["new_total_inr"]
        )

        # Apply switch-transport lever (flight -> train)
        switch_lever = next(
            lv for lv in after_shorten.json()["budget_levers"] if lv["kind"] == "switch_transport"
        )
        after_switch = client_a.post(
            f"/api/v1/plans/{plan_id}/apply-lever",
            json={"lever_id": switch_lever["lever_id"]},
            headers={"X-CSRF-Token": csrf_a},
        )
        assert after_switch.status_code == 200
        final_plan = after_switch.json()["plan"]
        assert final_plan["transport"]["option"]["mode"] == "train"
        assert Decimal(final_plan["budget_summary"]["estimated_minimum_total_inr"]) == Decimal(
            switch_lever["new_total_inr"]
        )

        # Invalid lever returns 422; cross-session access returns 403
        bad_lever = client_a.post(
            f"/api/v1/plans/{plan_id}/apply-lever",
            json={"lever_id": "nonexistent_lever"},
            headers={"X-CSRF-Token": csrf_a},
        )
        assert bad_lever.status_code == 422

        assert client_b.get(f"/api/v1/plans/{plan_id}/budget-options").status_code == 403
        assert (
            client_b.post(
                f"/api/v1/plans/{plan_id}/apply-lever",
                json={"lever_id": switch_lever["lever_id"]},
                headers={"X-CSRF-Token": csrf_b},
            ).status_code
            == 403
        )

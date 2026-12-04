"""Unit & API tests for hotel city-category baselines and seasonal Decimal multipliers."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import httpx
from alembic.config import Config
from fastapi.testclient import TestClient

from alembic import command
from app.agents.hotel_pricing import (
    classify_city_category,
    compute_seasonal_hotel_rates,
    osm_baseline_nightly_rate,
    resolve_travel_season,
)
from app.agents.place_provider import PlaceProvider
from app.core.config import Settings
from app.core.decimal_utils import quantize_inr
from app.main import create_app
from app.schemas.catalog import HotelRecord
from app.services.catalog_service import load_and_validate_catalog


def _prepare_migrated_db(tmp_path: Path, name: str = "season.db") -> Path:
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


def test_season_resolution_hill_stations_and_osm_city_baselines() -> None:
    assert classify_city_category("delhi") == "metro"
    assert classify_city_category("mumbai") == "metro"
    assert classify_city_category("jaipur") == "tourist_town"
    assert classify_city_category("manali") == "hill_station"
    assert classify_city_category("shimla") == "hill_station"

    # May-June is Peak for hill stations, Regular for plains/metros
    may_manali = resolve_travel_season(date(2027, 5, 15), "manali")
    may_jaipur = resolve_travel_season(date(2027, 5, 15), "jaipur")
    assert may_manali.season == "peak"
    assert may_manali.multiplier == Decimal("1.25")
    assert may_manali.label == "Peak Season (+25%)"
    assert may_jaipur.season == "normal"
    assert may_jaipur.multiplier == Decimal("1.00")
    assert may_jaipur.label == "Regular Season"

    # July monsoon is Off-Season (-15%)
    july_mumbai = resolve_travel_season(date(2027, 7, 10), "mumbai")
    assert july_mumbai.season == "off"
    assert july_mumbai.multiplier == Decimal("0.85")
    assert july_mumbai.label == "Off-Season (-15%)"

    # City-category baseline ordering: metro > tourist_town for luxury/comfort
    assert osm_baseline_nightly_rate("mumbai", "comfort") > osm_baseline_nightly_rate(
        "jaipur", "comfort"
    )


def test_curated_and_osm_seasonal_decimal_rounding_and_ranges() -> None:
    catalog = load_and_validate_catalog()
    curated_jaipur = next(h for h in catalog.hotels if h.city_id == "jaipur")

    peak_rate, peak_min, peak_max, peak_meta = compute_seasonal_hotel_rates(
        record=curated_jaipur,
        start_date=date(2027, 12, 10),
    )
    assert peak_meta.label == "Peak Season (+25%)"
    assert peak_rate == quantize_inr(curated_jaipur.nightly_rate_inr * Decimal("1.25"))
    assert peak_min < peak_rate < peak_max

    osm_hotel = HotelRecord(
        record_id="osm_node_999",
        city_id="mumbai",
        name="Colaba Metro Stay",
        category="hotel",
        tier="midrange",
        neighborhood="Colaba",
        nightly_rate_inr=Decimal("4000.00"),
        max_guests=2,
        latitude=18.922,
        longitude=72.834,
        provenance="OSM_ESTIMATE",
        source_note="OSM test hotel",
        last_reviewed=date(2026, 12, 3),
    )
    off_rate, off_min, off_max, off_meta = compute_seasonal_hotel_rates(
        record=osm_hotel,
        start_date=date(2027, 7, 15),
    )
    assert off_meta.label == "Off-Season (-15%)"
    assert off_rate == Decimal("3400.00")  # 4000 * 0.85
    # Metro midrange band [2800, 5200] * 0.85 = [2380.00, 4420.00]
    assert off_min == Decimal("2380.00")
    assert off_max == Decimal("4420.00")


def test_hotel_switcher_preserves_seasonal_multiplier(tmp_path: Path) -> None:
    db_path = _prepare_migrated_db(tmp_path, "switcher_season.db")
    app = create_app(Settings(db_path=str(db_path), llm_provider="fake"))
    catalog = load_and_validate_catalog()

    def osm_handler(request: httpx.Request) -> httpx.Response:
        if "nominatim.openstreetmap.org" in str(request.url):
            return httpx.Response(
                200,
                json=[
                    {
                        "lat": "19.0760",
                        "lon": "72.8777",
                        "name": "Mumbai",
                        "address": {"city": "Mumbai", "state": "Maharashtra"},
                    }
                ],
            )
        return httpx.Response(
            200,
            json={
                "elements": [
                    {
                        "type": "node",
                        "id": 4001,
                        "lat": 18.922,
                        "lon": 72.834,
                        "tags": {"name": "Gateway Monument", "tourism": "monument"},
                    },
                    {
                        "type": "node",
                        "id": 4002,
                        "lat": 18.943,
                        "lon": 72.823,
                        "tags": {"name": "Marine View", "tourism": "viewpoint"},
                    },
                    {
                        "type": "node",
                        "id": 4003,
                        "lat": 18.926,
                        "lon": 72.832,
                        "tags": {"name": "City Museum", "tourism": "museum"},
                    },
                ]
            },
        )

    with (
        TestClient(app) as client,
        httpx.Client(transport=httpx.MockTransport(osm_handler)) as http,
    ):
        app.state.place_provider = PlaceProvider(
            catalog=app.state.catalog,
            session_factory=app.state.session_factory,
            http_client=http,
            min_nominatim_interval_seconds=0.0,
        )
        csrf = _bootstrap_session(client)

        # Peak December curated Goa trip preserves +25% across hotel switches
        submit = client.post(
            "/api/v1/plans",
            json={
                "origin_city": "Delhi",
                "destination_city": "Goa",
                "start_date": "2026-12-20",
                "end_date": "2026-12-23",
                "num_travelers": 2,
                "total_budget_inr": "80000",
                "stay_tier": "comfort",
                "continue_anyway": True,
            },
            headers={"X-CSRF-Token": csrf},
        )
        assert submit.status_code == 202
        plan_id = str(client.get(f"/api/v1/jobs/{submit.json()['job_id']}").json()["plan_id"])
        plan = client.get(f"/api/v1/plans/{plan_id}").json()["plan"]

        assert plan["hotel"]["season_label"] == "Peak Season (+25%)"
        assert Decimal(plan["hotel"]["season_multiplier"]) == Decimal("1.25")
        assert len(plan["hotel"]["nightly_range_inr"]) == 2

        alt_opt = next(
            o for o in plan["hotel_options"] if o["record_id"] != plan["hotel"]["record_id"]
        )
        assert alt_opt["season_label"] == "Peak Season (+25%)"
        base_alt = next(h for h in catalog.hotels if h.record_id == alt_opt["record_id"])
        assert Decimal(alt_opt["nightly_rate_inr"]) == quantize_inr(
            base_alt.nightly_rate_inr * Decimal("1.25")
        )

        switched = client.patch(
            f"/api/v1/plans/{plan_id}/hotel",
            json={"record_id": alt_opt["record_id"]},
            headers={"X-CSRF-Token": csrf},
        ).json()["plan"]
        assert switched["hotel"]["season_label"] == "Peak Season (+25%)"
        assert Decimal(switched["hotel"]["season_multiplier"]) == Decimal("1.25")
        assert Decimal(switched["hotel"]["nightly_rate_inr"]) == quantize_inr(
            base_alt.nightly_rate_inr * Decimal("1.25")
        )

        # Off-season July dynamic OSM Mumbai trip applies 0.85 multiplier cleanly
        off_submit = client.post(
            "/api/v1/plans",
            json={
                "origin_city": "Delhi",
                "destination_city": "Mumbai",
                "start_date": "2027-07-15",
                "end_date": "2027-07-17",
                "num_travelers": 2,
                "total_budget_inr": "40000",
                "stay_tier": "budget",
                "continue_anyway": True,
            },
            headers={"X-CSRF-Token": csrf},
        )
        assert off_submit.status_code == 202
        off_plan_id = str(
            client.get(f"/api/v1/jobs/{off_submit.json()['job_id']}").json()["plan_id"]
        )
        off_plan = client.get(f"/api/v1/plans/{off_plan_id}").json()["plan"]
        assert off_plan["hotel"]["season_label"] == "Off-Season (-15%)"
        assert Decimal(off_plan["hotel"]["season_multiplier"]) == Decimal("0.85")
        assert off_plan["hotel"]["provenance"] == "OSM_ESTIMATE"

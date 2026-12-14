"""API-level tests for the dietary-aware Food Agent via POST /api/v1/plans.

Offline only: DATA_MODE=fixture + LLM_PROVIDER=fake; no Gemini, SerpApi, or Geoapify
network calls. Covers success, partial, no-match, provider failure, malformed input,
interleaved multi-session requests, backward-compatible fields, and the Tokyo prompt.
"""

from __future__ import annotations

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from tests.conftest import future_date_strs

from alembic import command
from app.core.config import Settings
from app.main import create_app
from app.providers.geoapify import GeoapifyProvider, RestaurantSearchResult

TOKYO_PROMPT = "Plan a 3-day trip to Tokyo with a budget of $1200"


def _migrated_app(tmp_path: Path) -> Any:
    db_path = tmp_path / "food_api.db"
    cfg = Config(str(Path(__file__).resolve().parents[2] / "backend" / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(cfg, "head")
    return create_app(
        Settings(  # type: ignore[call-arg]
            _env_file=None,
            db_path=str(db_path),
            llm_provider="fake",
            data_mode="fixture",
            rate_limit_requests=500,
        )
    )


def _session(client: TestClient) -> str:
    csrf = str(client.get("/api/v1/csrf").json()["csrf_token"])
    resp = client.post("/api/v1/sessions", headers={"X-CSRF-Token": csrf})
    assert resp.status_code == 201
    return str(resp.json()["csrf_token"])


def _form(diet: Any = None, nights: int = 3, **extra: Any) -> dict[str, Any]:
    start, end = future_date_strs(days_ahead=10, nights=nights)
    body: dict[str, Any] = {
        "origin": "Delhi",
        "destination": "Jaipur",
        "start_date": start,
        "end_date": end,
        "passengers": 2,
        "budget_inr": "60000",
        **extra,
    }
    if diet is not None:
        body["dietary_preferences"] = diet
    return body


def _submit_and_fetch(client: TestClient, csrf: str, body: dict[str, Any]) -> dict[str, Any]:
    submit = client.post("/api/v1/plans", json=body, headers={"X-CSRF-Token": csrf})
    assert submit.status_code == 202, submit.text
    job = client.get(f"/api/v1/jobs/{submit.json()['job_id']}").json()
    assert job["status"] == "completed", job.get("error_message")
    detail = client.get(f"/api/v1/plans/{job['plan_id']}").json()
    return {"submit": submit.json(), "job": job, "detail": detail, "plan": detail["plan"]}


@pytest.fixture()
def client_and_csrf(tmp_path: Path) -> Iterator[tuple[TestClient, str]]:
    app = _migrated_app(tmp_path)
    with TestClient(app) as client:
        yield client, _session(client)


def test_vegetarian_request_returns_only_evidenced_search_results(
    client_and_csrf: tuple[TestClient, str],
) -> None:
    client, csrf = client_and_csrf
    out = _submit_and_fetch(client, csrf, _form(["Vegetarian"]))
    food = out["plan"]["food"]
    assert food["status"] == "complete"
    assert food["dietary_preferences"] == ["vegetarian"]
    assert food["target_count"] == 3 and len(food["picks"]) == 3
    fixture = {
        p.place_id: p for p in GeoapifyProvider(data_mode="fixture")._fixture_restaurants(0, 0)
    }
    for pick in food["picks"]:
        assert pick["record_id"] in fixture, "venue must come from search results"
        assert pick["name"] == fixture[pick["record_id"]].name
        assert "vegetarian" in pick["dietary_matches"]
    assert not any(p["name"] in {"Al Noor Grill", "Spice Route Bistro"} for p in food["picks"])

    # Food is never priced: the budget's food line item stays UNAVAILABLE.
    items = {i["key"]: i for i in out["plan"]["budget_summary"]["breakdown"]["line_items"]}
    assert items["food"]["provenance_kind"] == "UNAVAILABLE"

    events = out["job"]["events"]
    food_evt = next(e for e in events if e["agent_name"] == "food")
    assert food_evt["metadata"]["status"] == "complete"
    assert food_evt["metadata"]["dietary"] == ["vegetarian"]


def test_backward_compatible_fields_still_present(client_and_csrf: tuple[TestClient, str]) -> None:
    client, csrf = client_and_csrf
    out = _submit_and_fetch(client, csrf, _form())  # no dietary field at all
    plan = out["plan"]
    # thread_id == session_id; answer == narrative; flight/hotel results; itinerary; llm calls
    assert out["submit"]["session_id"] == out["detail"]["session_id"]
    for key in (
        "narrative",
        "highlights",
        "transport",
        "ranked_transport_options",
        "hotel",
        "hotel_options",
        "itinerary",
        "budget_summary",
        "warnings",
        "data_notices",
        "provenance_summary",
    ):
        assert key in plan, key
    assert out["job"]["progress_metadata"]["token_usage"]["total_tokens"] > 0
    assert plan["food"]["dietary_preferences"] == []
    assert plan["food"]["status"] == "complete"


@pytest.mark.parametrize(
    ("diet", "status", "names"),
    [
        (["vegan"], "partial", ["Sprout Vegan Kitchen"]),
        (["kosher"], "no_matches", []),
        (["halal", "vegetarian"], "no_matches", []),
        (["gluten-free"], "partial", ["Millet & Rice Cafe"]),
    ],
)
def test_partial_and_no_match_are_reported_not_padded(
    client_and_csrf: tuple[TestClient, str], diet: list[str], status: str, names: list[str]
) -> None:
    client, csrf = client_and_csrf
    food = _submit_and_fetch(client, csrf, _form(diet))["plan"]["food"]
    assert food["status"] == status
    assert [p["name"] for p in food["picks"]] == names
    assert food["notices"], "shortfall must be explained to the user"


def test_dietary_need_in_free_text_is_not_ignored(client_and_csrf: tuple[TestClient, str]) -> None:
    client, csrf = client_and_csrf
    body = _form(notes="We are strictly vegan", preferences=["forts"])
    food = _submit_and_fetch(client, csrf, body)["plan"]["food"]
    assert food["dietary_preferences"] == ["vegan"]
    assert all("vegan" in p["dietary_matches"] for p in food["picks"])


@pytest.mark.parametrize(
    "bad_diet",
    [["paleo"], ["vegan", "carnivore"], ["vegan"] * 11, {"vegan": True}, [["nested"]]],
)
def test_malformed_dietary_input_is_rejected_cleanly(
    client_and_csrf: tuple[TestClient, str], bad_diet: Any
) -> None:
    client, csrf = client_and_csrf
    resp = client.post("/api/v1/plans", json=_form(bad_diet), headers={"X-CSRF-Token": csrf})
    assert resp.status_code == 422
    text = resp.text.lower()
    assert "traceback" not in text and 'file "' not in text


def test_unknown_diet_error_names_the_field_and_supported_values(
    client_and_csrf: tuple[TestClient, str],
) -> None:
    client, csrf = client_and_csrf
    resp = client.post("/api/v1/plans", json=_form(["paleo"]), headers={"X-CSRF-Token": csrf})
    error = resp.json()["error"]
    assert error["code"] == "request_parse_error"
    field_msg = error["details"]["invalid_fields"]["dietary_preferences"]
    assert "paleo" in field_msg
    assert "vegetarian" in field_msg


def test_restaurant_provider_outage_keeps_core_plan_and_reports_unavailable(
    client_and_csrf: tuple[TestClient, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_a: Any, **_k: Any) -> RestaurantSearchResult:
        raise RuntimeError("geoapify secret internal detail")

    monkeypatch.setattr(GeoapifyProvider, "search_restaurants", boom)
    client, csrf = client_and_csrf
    out = _submit_and_fetch(client, csrf, _form(["vegetarian"]))
    food = out["plan"]["food"]
    assert food["status"] == "unavailable" and food["picks"] == []
    assert "secret internal detail" not in str(out["detail"])
    assert out["plan"]["itinerary"]["days"] and out["plan"]["hotel"]["record_id"]


def test_interleaved_sessions_with_different_diets_stay_isolated(tmp_path: Path) -> None:
    app = _migrated_app(tmp_path)
    with TestClient(app) as a, TestClient(app) as b:
        csrf_a, csrf_b = _session(a), _session(b)

        def run(args: tuple[TestClient, str, list[str]]) -> dict[str, Any]:
            client, csrf, diet = args
            return dict(_submit_and_fetch(client, csrf, _form(diet))["plan"]["food"])

        jobs = [(a, csrf_a, ["vegan"]), (b, csrf_b, ["halal"])] * 2
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(run, jobs))

    for (_c, _t, diet), food in zip(jobs, results, strict=True):
        assert food["dietary_preferences"] == diet
        assert all(diet[0] in p["dietary_matches"] for p in food["picks"])
        assert food["picks"], diet


def test_tokyo_prompt_still_plans_successfully(client_and_csrf: tuple[TestClient, str]) -> None:
    client, csrf = client_and_csrf
    out = _submit_and_fetch(client, csrf, {"prompt": TOKYO_PROMPT})
    plan = out["plan"]
    assert {e["agent_name"] for e in out["job"]["events"]} == {
        "transport",
        "hotel",
        "food",
        "itinerary",
        "final_response",
    }
    assert plan["itinerary"]["days"]
    assert plan["narrative"]
    assert plan["food"]["dietary_preferences"] == []  # "$1200" must not trigger a diet
    assert plan["food"]["status"] in {"complete", "partial", "no_matches", "unavailable"}


def test_repeat_plans_in_one_session_do_not_accumulate_warnings_or_events(
    client_and_csrf: tuple[TestClient, str],
) -> None:
    # session_id is the LangGraph thread, so each new job resumes the same checkpoint.
    # Reducer fields (warnings, agent_events, llm_calls_used) must start clean per job.
    client, csrf = client_and_csrf
    first = _submit_and_fetch(client, csrf, _form())
    for _ in range(2):
        again = _submit_and_fetch(client, csrf, _form())
        warnings = again["plan"]["warnings"]
        assert warnings == first["plan"]["warnings"]
        assert len(warnings) == len(set(warnings)), "duplicate warnings leaked across jobs"
        assert len(again["job"]["events"]) == 5

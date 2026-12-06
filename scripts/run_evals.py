"""Run TripMate AI evaluation scenarios and print a full summary to the console."""

from __future__ import annotations

import argparse
import math
import statistics
import sys
import tempfile
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

import yaml  # type: ignore[import-untyped]
from alembic.config import Config
from fastapi.testclient import TestClient

from alembic import command

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.agents.llm_provider import FakeScenario  # noqa: E402
from app.core.config import Settings  # noqa: E402
from app.core.decimal_utils import quantize_inr  # noqa: E402
from app.guardrails.output_verification import is_valid_pacing_block_id  # noqa: E402
from app.main import create_app  # noqa: E402
from app.services.catalog_service import (  # noqa: E402
    TIER_PLAUSIBILITY_BOUNDS_INR,
    TripCatalog,
    load_and_validate_catalog,
)


def _prepare_migrated_db(db_path: Path) -> None:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(cfg, "head")


def _bootstrap_session(client: TestClient) -> str:
    csrf = str(client.get("/api/v1/csrf").json()["csrf_token"])
    res = client.post("/api/v1/sessions", headers={"X-CSRF-Token": csrf})
    if res.status_code != 201:
        raise RuntimeError(f"Failed to bootstrap session: {res.status_code} {res.text}")
    return str(res.json()["csrf_token"])


def _verify_grounding(plan: dict[str, Any], catalog: TripCatalog) -> bool:
    valid_hotels = {h.record_id for h in catalog.hotels}
    valid_attractions = {a.record_id for a in catalog.attractions}
    valid_trains = {t.record_id for t in catalog.transport_options.train_routes}
    valid_flights = {f.record_id for f in catalog.transport_options.flight_routes}

    hotel_id = plan["hotel"]["record_id"]
    if hotel_id not in valid_hotels:
        return False

    t_opt = plan["transport"]["option"]
    t_id = t_opt["record_id"]
    if t_opt["mode"] == "train" and not (
        t_id in valid_trains or t_id.startswith("rate_train_")
    ):
        return False
    if t_opt["mode"] == "flight" and not (
        t_id in valid_flights or t_id.startswith("rate_flight_")
    ):
        return False
    if t_opt["mode"] == "bus" and not t_id.startswith("rate_bus_"):
        return False
    if t_opt["mode"] == "cab" and not t_id.startswith("rate_cab_"):
        return False

    for day in plan["itinerary"]["days"]:
        for slot in day["slots"]:
            slot_id = slot["attraction_record_id"]
            if slot_id not in valid_attractions and not is_valid_pacing_block_id(slot_id):
                return False
    return True


def _verify_sprint1_quality(
    plan: dict[str, Any],
    catalog: TripCatalog,
    request_payload: dict[str, Any],
) -> list[str]:
    """Enforce Sprint 1 quality invariants on every completed trip plan."""
    failures: list[str] = []

    # 1. Zero duplicate attraction/block IDs across days
    seen_ids: set[str] = set()
    days = plan["itinerary"]["days"]
    for day in days:
        for slot in day["slots"]:
            rec_id = slot["attraction_record_id"]
            if rec_id in seen_ids:
                failures.append(f"duplicate_attraction_across_days:{rec_id}")
            seen_ids.add(rec_id)

    # 2. Every full middle day (2..N-1) must have >= 2 activities/blocks
    if len(days) >= 3:
        for middle_day in days[1:-1]:
            if len(middle_day["slots"]) < 2:
                failures.append(f"middle_day_under_paced:day_{middle_day['day_number']}")

    # 3. Distance > 800 km transport policy & rail/flight offering checks
    route = catalog.get_route(plan["origin_city_id"], plan["destination_city_id"])
    if route is not None and route.distance_km > Decimal("800"):
        pref = str(request_payload.get("transport_preference", "any"))
        raw_allowed = request_payload.get("allowed_modes")
        allowed_set = (
            {str(m) for m in raw_allowed}
            if isinstance(raw_allowed, list) and raw_allowed
            else ({pref} if pref != "any" else {"train", "bus", "cab", "flight"})
        )
        explicitly_bus_or_cab_only = allowed_set.issubset({"bus", "cab"})

        selected_mode = plan["transport"]["option"]["mode"]
        ranked = plan.get("ranked_transport_options", [])
        offered_modes = {item["option"]["mode"] for item in ranked} | {selected_mode}

        if not explicitly_bus_or_cab_only:
            if selected_mode == "bus" or "bus" in offered_modes:
                failures.append("bus_recommended_over_800km")
            if not ({"flight", "train"} & offered_modes):
                failures.append("neither_flight_nor_train_offered_over_800km")

    # 4. Sprint 2 per-city/tier daily cost sanity bounds check
    budget = plan["budget_summary"]
    days_count = int(budget["days"])
    travelers_count = int(budget["num_travelers"])
    stay_tier = plan["hotel"]["tier"]
    dest_city_id = plan["destination_city_id"]
    city_tier_expected = catalog.cost_assumptions.for_city_tier(dest_city_id, stay_tier)
    divisor = Decimal(days_count * travelers_count)
    actual_food_ppd = quantize_inr(Decimal(budget["breakdown"]["food_inr"]) / divisor)
    actual_transit_ppd = quantize_inr(
        Decimal(budget["breakdown"]["local_transit_inr"]) / divisor
    )
    food_low, food_high = TIER_PLAUSIBILITY_BOUNDS_INR[stay_tier]["food_per_day_inr"]
    transit_low, transit_high = TIER_PLAUSIBILITY_BOUNDS_INR[stay_tier][
        "local_transit_per_day_inr"
    ]
    if actual_food_ppd != city_tier_expected.food_per_day_inr or not (
        food_low <= actual_food_ppd <= food_high
    ):
        failures.append(f"implausible_food_per_day:{dest_city_id}:{stay_tier}:{actual_food_ppd}")
    if actual_transit_ppd != city_tier_expected.local_transit_per_day_inr or not (
        transit_low <= actual_transit_ppd <= transit_high
    ):
        failures.append(
            f"implausible_transit_per_day:{dest_city_id}:{stay_tier}:{actual_transit_ppd}"
        )

    return failures


def _verify_budget_consistency(plan: dict[str, Any], catalog: TripCatalog) -> bool:
    b = plan["budget_summary"]["breakdown"]
    entry_fees = Decimal(plan["itinerary"]["total_entry_fees_inr"])
    expected_subtotal = quantize_inr(
        Decimal(b["transport_inr"])
        + Decimal(b["hotel_inr"])
        + Decimal(b["food_inr"])
        + Decimal(b["local_transit_inr"])
        + entry_fees
    )
    expected_contingency = quantize_inr(
        expected_subtotal * catalog.cost_assumptions.contingency_percent / Decimal("100")
    )
    expected_total = quantize_inr(expected_subtotal + expected_contingency)

    return (
        Decimal(b["subtotal_inr"]) == expected_subtotal
        and Decimal(b["contingency_inr"]) == expected_contingency
        and Decimal(b["estimated_minimum_total_inr"]) == expected_total
        and Decimal(plan["budget_summary"]["estimated_minimum_total_inr"]) == expected_total
        and Decimal(plan["budget_summary"]["min_estimate_inr"])
        <= expected_total
        <= Decimal(plan["budget_summary"]["max_estimate_inr"])
        and Decimal(plan["budget_summary"]["min_estimate_inr"]) > Decimal("0.00")
        and str(expected_total) in plan["narrative"]
    )


def _normalize_scenario_dates(req: dict[str, Any]) -> dict[str, Any]:
    """Shift valid future-intent scenario dates past today in 7-day steps (keeps weekdays)."""
    updated = dict(req)
    raw_start = updated.get("start_date")
    raw_end = updated.get("end_date")
    if (
        not isinstance(raw_start, str)
        or not isinstance(raw_end, str)
        or not raw_start
        or not raw_end
    ):
        return updated
    try:
        start_d = date.fromisoformat(raw_start)
        end_d = date.fromisoformat(raw_end)
    except ValueError:
        return updated

    today = date.today()
    if end_d > start_d and start_d <= today:
        weeks_ahead = ((today - start_d).days // 7) + 1
        delta = timedelta(days=weeks_ahead * 7)
        updated["start_date"] = (start_d + delta).isoformat()
        updated["end_date"] = (end_d + delta).isoformat()
    return updated


def _compute_p95(values: list[int]) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil(0.95 * len(ordered)) - 1))
    return ordered[index]


def run_all_scenarios(
    scenarios_path: Path,
    report_path: Path | None = None,
    *,
    provider: Literal["fake", "gemini"] = "fake",
) -> int:
    raw = yaml.safe_load(scenarios_path.read_text(encoding="utf-8"))
    scenarios: list[dict[str, Any]] = list(raw["scenarios"])
    catalog = load_and_validate_catalog(ROOT_DIR / "data")

    results: list[dict[str, Any]] = []
    latencies_ms: list[int] = []
    passed_count = 0
    completed_count = 0
    grounded_count = 0
    budget_consistent_count = 0
    isolation_checked = 0
    isolation_passed = 0
    max_revisions_seen = 0
    schema_retry_scenarios = 0
    fallback_scenarios = 0
    grounding_violation_count = 0
    total_prompt_tokens = 0
    total_completion_tokens = 0
    total_tokens = 0

    with tempfile.TemporaryDirectory(prefix="tripmate_evals_") as tmp_dir:
        db_path = Path(tmp_dir) / "evals.db"
        _prepare_migrated_db(db_path)
        env_settings = Settings()
        settings = env_settings.model_copy(
            update={
                "db_path": str(db_path),
                "llm_provider": provider,
                "rate_limit_requests": 500,
            }
        )
        app = create_app(settings)

        with TestClient(app) as client_a, TestClient(app) as client_b:
            csrf_a = _bootstrap_session(client_a)
            _bootstrap_session(client_b)

            for sc in scenarios:
                sc_id = str(sc["id"])
                req = _normalize_scenario_dates(dict(sc["request"]))
                expected_outcome = str(sc["expected_outcome"])
                fake_scenario: FakeScenario = sc.get("fake_scenario", "valid")

                app.state.fake_scenario = fake_scenario

                resp = client_a.post(
                    "/api/v1/plans",
                    json=req,
                    headers={"X-CSRF-Token": csrf_a},
                )

                if expected_outcome == "rejected_422":
                    ok = resp.status_code == 422 and (
                        resp.json().get("error", {}).get("code") == sc.get("expected_error_code")
                    )
                    if ok:
                        passed_count += 1
                    err_code = resp.json().get("error", {}).get("code")
                    results.append(
                        {
                            "id": sc_id,
                            "outcome": f"HTTP {resp.status_code} ({err_code})",
                            "grounded": "N/A",
                            "budget_ok": "N/A",
                            "isolated": "N/A",
                            "revisions": 0,
                            "violations": 0,
                            "latency_ms": 0,
                            "passed": ok,
                        }
                    )
                    continue

                if resp.status_code != 202:
                    results.append(
                        {
                            "id": sc_id,
                            "outcome": f"UNEXPECTED HTTP {resp.status_code}",
                            "grounded": "NO",
                            "budget_ok": "NO",
                            "isolated": "NO",
                            "revisions": 0,
                            "violations": 0,
                            "latency_ms": 0,
                            "passed": False,
                        }
                    )
                    continue

                job_id = str(resp.json()["job_id"])
                job_data = client_a.get(f"/api/v1/jobs/{job_id}").json()
                plan_id = str(job_data["plan_id"])
                plan_detail = client_a.get(f"/api/v1/plans/{plan_id}").json()
                plan = plan_detail["plan"]

                completed_count += 1
                revisions = int(job_data["revision_count"])
                max_revisions_seen = max(max_revisions_seen, revisions)
                duration_ms = int(job_data["total_duration_ms"])
                latencies_ms.append(duration_ms)

                all_violations = [
                    v for evt in job_data["events"] for v in evt.get("guardrail_violations", [])
                ]
                has_schema_retry = revisions > 0 or any(
                    v.startswith(("schema_or_json_error:", "llm_call_error:"))
                    for v in all_violations
                )
                if has_schema_retry:
                    schema_retry_scenarios += 1

                has_fallback = any(
                    evt.get("step_status") == "fallback_recovered" for evt in job_data["events"]
                ) or any(
                    "fallback" in v or v.startswith("token_budget_exceeded:")
                    for v in all_violations
                )
                if has_fallback:
                    fallback_scenarios += 1

                grounding_violation_count += sum(
                    1 for v in all_violations if v.startswith("grounding_violation:")
                )

                token_usage = job_data.get("progress_metadata", {}).get("token_usage", {})
                if isinstance(token_usage, dict):
                    total_prompt_tokens += int(token_usage.get("prompt_tokens", 0) or 0)
                    total_completion_tokens += int(token_usage.get("completion_tokens", 0) or 0)
                    total_tokens += int(token_usage.get("total_tokens", 0) or 0)

                is_grounded = _verify_grounding(plan, catalog)
                if is_grounded:
                    grounded_count += 1

                budget_ok = _verify_budget_consistency(plan, catalog)
                if budget_ok:
                    budget_consistent_count += 1

                # Cross-session isolation probe
                isolation_checked += 1
                cross_resp = client_b.get(f"/api/v1/plans/{plan_id}")
                is_isolated = cross_resp.status_code == 403
                if is_isolated:
                    isolation_passed += 1

                extra_ok = True
                if sc.get("expect_warning") and not plan.get("warnings"):
                    extra_ok = False
                forbid = sc.get("forbid_attraction_on_weekday")
                if isinstance(forbid, dict):
                    for day in plan["itinerary"]["days"]:
                        if day["weekday"] == forbid["weekday"]:
                            for slot in day["slots"]:
                                if slot["attraction_record_id"] == forbid["attraction_record_id"]:
                                    extra_ok = False
                substr = sc.get("expect_violation_substring")
                fault_injected = fake_scenario in {"hallucinated_place_id", "hallucinated_price"}
                if (
                    isinstance(substr, str)
                    and (provider == "fake" or not fault_injected)
                    and not any(substr in v for v in all_violations)
                ):
                    extra_ok = False
                quality_failures = _verify_sprint1_quality(plan, catalog, req)
                if quality_failures:
                    extra_ok = False

                scenario_passed = (
                    job_data["status"] == "completed"
                    and is_grounded
                    and budget_ok
                    and is_isolated
                    and revisions <= 2
                    and extra_ok
                )
                if scenario_passed:
                    passed_count += 1

                results.append(
                    {
                        "id": sc_id,
                        "outcome": "completed",
                        "grounded": "100%" if is_grounded else "FAIL",
                        "budget_ok": "100%" if budget_ok else "FAIL",
                        "isolated": "403" if is_isolated else f"FAIL ({cross_resp.status_code})",
                        "revisions": revisions,
                        "violations": len(all_violations),
                        "latency_ms": duration_ms,
                        "passed": scenario_passed,
                    }
                )

    extraction_rate = (passed_count / len(scenarios)) * 100.0
    grounded_rate = (grounded_count / completed_count * 100.0) if completed_count else 0.0
    budget_rate = (budget_consistent_count / completed_count * 100.0) if completed_count else 0.0
    isolation_rate = (isolation_passed / isolation_checked * 100.0) if isolation_checked else 0.0
    schema_retry_rate = (
        (schema_retry_scenarios / completed_count * 100.0) if completed_count else 0.0
    )
    fallback_rate = (fallback_scenarios / completed_count * 100.0) if completed_count else 0.0
    median_latency = int(statistics.median(latencies_ms)) if latencies_ms else 0
    p95_latency = _compute_p95(latencies_ms)
    mode_note = (
        "offline in `LLM_PROVIDER=fake` (zero API keys)"
        if provider == "fake"
        else f"against `LLM_PROVIDER={provider}`"
    )

    lines = [
        "# TripMate AI — 18-Scenario Evaluation Results",
        "",
        f"> Executed {mode_note} against the real FastAPI "
        "+ Alembic SQLite + LangGraph `SqliteSaver` pipeline.",
        "",
        "## Summary Metrics",
        "",
        "| Metric | Measured Result | Target |",
        "|---|---|---|",
        f"| Provider | `{provider}` | `fake` in CI / live nightly |",
        (
            f"| Scenarios Passed | {passed_count}/{len(scenarios)} "
            f"({extraction_rate:.1f}%) | 100.0% |"
        ),
        f"| Extraction / Validation Accuracy | {extraction_rate:.1f}% | 100.0% |",
        (
            f"| Grounded-Place Rate | {grounded_rate:.1f}% "
            f"({grounded_count}/{completed_count}) | 100.0% |"
        ),
        (
            f"| Budget Consistency Rate (`Decimal`) | {budget_rate:.1f}% "
            f"({budget_consistent_count}/{completed_count}) | 100.0% |"
        ),
        (
            f"| Cross-Session Isolation Rate | {isolation_rate:.1f}% "
            f"({isolation_passed}/{isolation_checked}) | 100.0% |"
        ),
        f"| Max Itinerary Revisions Observed | {max_revisions_seen} | <= 2 |",
        (
            f"| Schema Retry Rate (`schema_retry_rate`) | {schema_retry_rate:.1f}% "
            f"({schema_retry_scenarios}/{completed_count}) | Monitored |"
        ),
        (
            f"| Deterministic Fallback Rate (`fallback_rate`) | {fallback_rate:.1f}% "
            f"({fallback_scenarios}/{completed_count}) | Monitored |"
        ),
        (
            f"| Grounding Violations Caught (`grounding_violation_count`) | "
            f"{grounding_violation_count} | Guarded |"
        ),
        (
            f"| Token Usage (`token_usage`) | "
            f"{total_tokens} total ({total_prompt_tokens} prompt / "
            f"{total_completion_tokens} completion) | <= 16,000/job |"
        ),
        f"| Median End-to-End Agent Latency | {median_latency} ms | — |",
        f"| P95 End-to-End Agent Latency (`p95_latency_ms`) | {p95_latency} ms | Monitored |",
        "",
        "## Per-Scenario Results",
        "",
        (
            "| Scenario ID | Outcome | Grounded | Decimal Budget | Isolation | Revisions "
            "| Violations Caught | Latency (ms) | Status |"
        ),
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        lines.append(
            f"| `{r['id']}` | {r['outcome']} | {r['grounded']} | {r['budget_ok']} | "
            f"{r['isolated']} | {r['revisions']} | {r['violations']} | {r['latency_ms']} | "
            f"{'PASS' if r['passed'] else 'FAIL'} |"
        )

    if report_path is not None:
        report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"\n=== TripMate AI Evaluation Report (provider={provider}) ===")
    print(f"passed={passed_count}/{len(scenarios)} ({extraction_rate:.1f}%)")
    print(f"grounded_place_rate={grounded_rate:.1f}% ({grounded_count}/{completed_count})")
    print(
        f"decimal_budget_consistency={budget_rate:.1f}% "
        f"({budget_consistent_count}/{completed_count})"
    )
    print(f"cross_session_isolation={isolation_rate:.1f}% ({isolation_passed}/{isolation_checked})")
    print(
        f"schema_retry_rate={schema_retry_rate:.1f}% "
        f"({schema_retry_scenarios}/{completed_count})"
    )
    print(f"fallback_rate={fallback_rate:.1f}% ({fallback_scenarios}/{completed_count})")
    print(f"grounding_violation_count={grounding_violation_count}")
    print(
        f"token_usage=total:{total_tokens} prompt:{total_prompt_tokens} "
        f"completion:{total_completion_tokens}"
    )
    print(f"max_revisions={max_revisions_seen}")
    print(f"median_latency_ms={median_latency} p95_latency_ms={p95_latency}")
    for r in results:
        print(
            f"  [{('PASS' if r['passed'] else 'FAIL')}] {r['id']}: outcome={r['outcome']} "
            f"revisions={r['revisions']} violations={r['violations']} latency_ms={r['latency_ms']}"
        )
    print(
        f"Eval Summary (provider={provider}): passed={passed_count}/{len(scenarios)} "
        f"grounded={grounded_rate:.1f}% budget={budget_rate:.1f}% "
        f"isolation={isolation_rate:.1f}% schema_retry_rate={schema_retry_rate:.1f}% "
        f"fallback_rate={fallback_rate:.1f}% grounding_violations={grounding_violation_count} "
        f"tokens={total_tokens} max_revisions={max_revisions_seen} "
        f"median_latency_ms={median_latency} p95_latency_ms={p95_latency}"
    )
    return 0 if passed_count == len(scenarios) and max_revisions_seen <= 2 else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Run TripMate AI evaluation suite")
    parser.add_argument(
        "--provider",
        default="fake",
        choices=["fake", "gemini"],
        help="LLM provider to evaluate (defaults to fake in CI).",
    )
    parser.add_argument(
        "--mode",
        default=None,
        choices=["fake", "gemini"],
        help="Alias for --provider (kept for backward compatibility).",
    )
    args = parser.parse_args()
    chosen_provider: Literal["fake", "gemini"] = args.mode or args.provider
    return run_all_scenarios(
        ROOT_DIR / "evals" / "scenarios.yaml",
        provider=chosen_provider,
    )


if __name__ == "__main__":
    raise SystemExit(main())

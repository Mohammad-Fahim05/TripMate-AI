"""Post-deployment end-to-end smoke test for TripMate AI.

Uses only Python standard library modules so it can run on bare CI/CD runners or
production bastion hosts without installing extra packages.
"""

from __future__ import annotations

import argparse
import http.cookiejar
import json
import sys
import time
import urllib.error
import urllib.request
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

ALLOWED_PROVENANCE = frozenset({"LIVE", "ESTIMATE", "DEMO", "VERIFIED", "OSM_ESTIMATE"})


def _quantize_inr(value: Any) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class SmokeClient:
    """Minimal cookie-aware HTTP JSON client backed by urllib."""

    def __init__(self, base_url: str, timeout: float = 15.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.cookies = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.cookies))

    def request_json(
        self,
        method: str,
        path: str,
        *,
        payload: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, Any]]:
        url = f"{self.base_url}{path}"
        req_headers = {"Accept": "application/json"}
        if headers:
            req_headers.update(headers)
        body: bytes | None = None
        if payload is not None:
            body = json.dumps(payload).encode("utf-8")
            req_headers["Content-Type"] = "application/json"

        req = urllib.request.Request(url=url, data=body, headers=req_headers, method=method)
        try:
            with self.opener.open(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8")
                return int(resp.status), dict(json.loads(raw)) if raw else {}
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"HTTP {exc.code} for {method} {url}: {err_body}") from exc


def run_smoke_test(base_url: str, *, poll_timeout_seconds: float = 60.0) -> dict[str, Any]:
    """Execute full health -> CSRF -> session -> plan -> polling -> Decimal/provenance checks."""
    client = SmokeClient(base_url=base_url)

    # 1. Health endpoint
    health_status, health = client.request_json("GET", "/api/v1/health")
    if health_status != 200 or health.get("status") != "ok":
        raise AssertionError(f"Unexpected health response: {health_status} {health}")

    # 2. Fetch CSRF cookie & create anonymous session
    csrf_status, csrf_data = client.request_json("GET", "/api/v1/csrf")
    if csrf_status != 200 or not csrf_data.get("csrf_token"):
        raise AssertionError(f"CSRF bootstrap failed: {csrf_status} {csrf_data}")
    csrf_token = str(csrf_data["csrf_token"])

    sess_status, session_data = client.request_json(
        "POST",
        "/api/v1/sessions",
        headers={"X-CSRF-Token": csrf_token},
    )
    if sess_status != 201 or not session_data.get("session_id"):
        raise AssertionError(f"Session creation failed: {sess_status} {session_data}")
    csrf_token = str(session_data["csrf_token"])

    # 3. Submit Delhi -> Jaipur planning job in demo/fake mode
    plan_payload = {
        "origin_city": "Delhi",
        "destination_city": "Jaipur",
        "start_date": "2026-12-10",
        "end_date": "2026-12-12",
        "num_travelers": 2,
        "total_budget_inr": "25000",
        "stay_tier": "budget",
        "transport_preference": "any",
        "pace": "balanced",
        "continue_anyway": False,
        "notes": "Phase 8 post-deploy smoke test",
    }
    create_status, create_data = client.request_json(
        "POST",
        "/api/v1/plans",
        payload=plan_payload,
        headers={"X-CSRF-Token": csrf_token},
    )
    if create_status != 202 or not create_data.get("job_id"):
        raise AssertionError(f"Plan submission failed: {create_status} {create_data}")
    job_id = str(create_data["job_id"])

    # 4. Poll job until completion (progressive backoff avoids tripping session rate limits)
    deadline = time.monotonic() + poll_timeout_seconds
    job_data: dict[str, Any] = {}
    poll_interval = 0.5
    while time.monotonic() < deadline:
        job_status, job_data = client.request_json("GET", f"/api/v1/jobs/{job_id}")
        if job_status != 200:
            raise AssertionError(f"Job polling failed: {job_status} {job_data}")
        status_val = job_data.get("status")
        if status_val == "completed":
            break
        if status_val == "failed":
            raise AssertionError(f"Planning job failed: {job_data.get('error_message')}")
        time.sleep(poll_interval)
        poll_interval = min(2.0, poll_interval * 1.25)
    else:
        raise TimeoutError(f"Planning job {job_id} did not complete within {poll_timeout_seconds}s")

    plan_id = job_data.get("plan_id")
    if not isinstance(plan_id, str) or not plan_id:
        raise AssertionError(f"Completed job missing plan_id: {job_data}")

    # 5. Fetch plan detail and verify Decimal BudgetSummary + Provenance badges
    detail_status, detail = client.request_json("GET", f"/api/v1/plans/{plan_id}")
    if detail_status != 200:
        raise AssertionError(f"Failed to fetch plan {plan_id}: {detail_status} {detail}")

    plan = detail["plan"]
    if plan["origin_city_name"] != "Delhi" or plan["destination_city_name"] != "Jaipur":
        raise AssertionError("Unexpected route returned in smoke test plan")

    budget = plan["budget_summary"]
    breakdown = budget["breakdown"]
    entry_fees = _quantize_inr(plan["itinerary"]["total_entry_fees_inr"])
    expected_subtotal = _quantize_inr(
        _quantize_inr(breakdown["transport_inr"])
        + _quantize_inr(breakdown["hotel_inr"])
        + _quantize_inr(breakdown["food_inr"])
        + _quantize_inr(breakdown["local_transit_inr"])
        + entry_fees
    )
    if _quantize_inr(breakdown["subtotal_inr"]) != expected_subtotal:
        raise AssertionError(
            f"Subtotal mismatch: {breakdown['subtotal_inr']} != {expected_subtotal}"
        )

    expected_total = _quantize_inr(expected_subtotal + _quantize_inr(breakdown["contingency_inr"]))
    breakdown_total = _quantize_inr(breakdown["estimated_minimum_total_inr"])
    if breakdown_total != expected_total:
        raise AssertionError(f"Breakdown total mismatch: {breakdown_total} != {expected_total}")
    summary_total = _quantize_inr(budget["estimated_minimum_total_inr"])
    if summary_total != expected_total:
        raise AssertionError(f"BudgetSummary total mismatch: {summary_total} != {expected_total}")

    hotel = plan["hotel"]
    expected_hotel_total = _quantize_inr(
        _quantize_inr(hotel["nightly_rate_inr"])
        * int(hotel["rooms_required"])
        * int(hotel["nights"])
    )
    if _quantize_inr(hotel["total_hotel_inr"]) != expected_hotel_total:
        raise AssertionError("Hotel Decimal calculation mismatch")

    if str(expected_total) not in plan["narrative"]:
        raise AssertionError("Narrative missing server-computed Decimal budget total")

    # Assert LIVE | ESTIMATE | DEMO provenance labels
    provenance_values: set[str] = set()
    transport_opt = plan["transport"]["option"]
    provenance_values.add(transport_opt["schedule_provenance"])
    provenance_values.add(transport_opt["fare_provenance"])
    provenance_values.add(hotel["provenance"])

    for prov_val in plan["provenance_summary"].values():
        provenance_values.add(prov_val)

    for day in plan["itinerary"]["days"]:
        for slot in day["slots"]:
            provenance_values.add(slot["provenance"])

    if not provenance_values or not provenance_values.issubset(ALLOWED_PROVENANCE):
        raise AssertionError(f"Invalid provenance labels detected: {provenance_values}")

    return {
        "base_url": base_url,
        "health_status": health["status"],
        "environment": health["environment"],
        "llm_provider": health["llm_provider"],
        "plan_id": plan_id,
        "estimated_minimum_total_inr": str(expected_total),
        "provenance_badges": sorted(provenance_values),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run TripMate AI deployment smoke test.")
    parser.add_argument(
        "--base-url",
        default="http://localhost:3000",
        help="Base URL of TripMate AI (frontend Nginx proxy or backend API).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=60.0,
        help="Maximum seconds to wait for planning job completion.",
    )
    args = parser.parse_args()

    try:
        summary = run_smoke_test(args.base_url, poll_timeout_seconds=args.timeout)
    except Exception as exc:
        print(f"SMOKE TEST FAILED: {exc}", file=sys.stderr)
        return 1

    print(
        "SMOKE TEST PASSED: "
        f"base_url={summary['base_url']} "
        f"env={summary['environment']} "
        f"llm={summary['llm_provider']} "
        f"plan_id={summary['plan_id']} "
        f"total_inr={summary['estimated_minimum_total_inr']} "
        f"provenance={','.join(summary['provenance_badges'])}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

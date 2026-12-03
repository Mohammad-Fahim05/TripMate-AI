"""Async SQLite concurrency & load verification script (20 simultaneous trip requests)."""

from __future__ import annotations

import argparse
import asyncio
import math
import statistics
import time
from typing import Any

import httpx


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return ordered[index]


async def _run_single_trip(
    *,
    worker_id: int,
    base_url: str,
    barrier: asyncio.Barrier,
    timeout_seconds: float = 30.0,
) -> tuple[bool, float, str | None]:
    async with httpx.AsyncClient(base_url=base_url, timeout=timeout_seconds) as client:
        csrf_res = await client.get("/api/v1/csrf")
        if csrf_res.status_code != 200:
            return False, 0.0, f"worker_{worker_id}:csrf_status_{csrf_res.status_code}"
        csrf = str(csrf_res.json()["csrf_token"])

        sess_res = await client.post("/api/v1/sessions", headers={"X-CSRF-Token": csrf})
        if sess_res.status_code != 201:
            return False, 0.0, f"worker_{worker_id}:session_status_{sess_res.status_code}"
        sess_csrf = str(sess_res.json()["csrf_token"])

        # Synchronize all workers so the 20 planning writes fire concurrently
        await barrier.wait()
        started = time.perf_counter()

        destinations = ("Jaipur", "Agra", "Varanasi", "Udaipur", "Manali", "Rishikesh", "Goa")
        dest_city = destinations[worker_id % len(destinations)]
        plan_res = await client.post(
            "/api/v1/plans",
            json={
                "origin_city": "Delhi",
                "destination_city": dest_city,
                "start_date": "2026-12-10",
                "end_date": "2026-12-12",
                "num_travelers": 2,
                "total_budget_inr": "35000",
                "stay_tier": "budget",
                "notes": f"Concurrent load test worker {worker_id}",
            },
            headers={"X-CSRF-Token": sess_csrf},
        )
        if plan_res.status_code != 202:
            elapsed = (time.perf_counter() - started) * 1000.0
            body_text = plan_res.text
            return False, elapsed, f"worker_{worker_id}:plan_{plan_res.status_code}:{body_text}"

        job_id = str(plan_res.json()["job_id"])
        deadline = time.perf_counter() + timeout_seconds
        while time.perf_counter() < deadline:
            job_res = await client.get(f"/api/v1/jobs/{job_id}")
            if job_res.status_code != 200:
                elapsed = (time.perf_counter() - started) * 1000.0
                return (
                    False,
                    elapsed,
                    f"worker_{worker_id}:job_{job_res.status_code}:{job_res.text}",
                )
            job_data: dict[str, Any] = job_res.json()
            status_val = str(job_data.get("status", ""))
            if status_val == "completed":
                elapsed = (time.perf_counter() - started) * 1000.0
                return True, elapsed, None
            if status_val == "failed":
                elapsed = (time.perf_counter() - started) * 1000.0
                return (
                    False,
                    elapsed,
                    f"worker_{worker_id}:job_failed:{job_data.get('error_message')}",
                )
            await asyncio.sleep(0.05)

        elapsed = (time.perf_counter() - started) * 1000.0
        return False, elapsed, f"worker_{worker_id}:timeout"


async def run_load_test(base_url: str, num_requests: int = 20) -> int:
    barrier = asyncio.Barrier(num_requests)
    tasks = [
        asyncio.create_task(
            _run_single_trip(worker_id=i, base_url=base_url, barrier=barrier)
        )
        for i in range(num_requests)
    ]
    outcomes = await asyncio.gather(*tasks, return_exceptions=True)

    latencies_ms: list[float] = []
    errors: list[str] = []
    db_lock_errors = 0
    succeeded = 0

    for idx, outcome in enumerate(outcomes):
        if isinstance(outcome, BaseException):
            err_str = f"worker_{idx}:exception:{outcome}"
            errors.append(err_str)
            if "database is locked" in err_str.lower():
                db_lock_errors += 1
            continue

        ok, latency, err = outcome
        latencies_ms.append(latency)
        if ok:
            succeeded += 1
        elif err is not None:
            errors.append(err)
            if "database is locked" in err.lower():
                db_lock_errors += 1

    success_rate = (succeeded / num_requests * 100.0) if num_requests else 0.0
    p50_ms = round(statistics.median(latencies_ms), 2) if latencies_ms else 0.0
    p95_ms = round(_percentile(latencies_ms, 95.0), 2) if latencies_ms else 0.0

    print(
        f"Load Test Results: requests={num_requests} succeeded={succeeded} "
        f"failed={num_requests - succeeded} db_lock_errors={db_lock_errors} "
        f"success_rate={success_rate:.1f}% p50_latency_ms={p50_ms} p95_latency_ms={p95_ms}"
    )
    for err in errors:
        print(f"  ERROR: {err}")

    return 0 if succeeded == num_requests and db_lock_errors == 0 else 1


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run concurrent SQLite load test against TripMate AI"
    )
    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:8000",
        help="Running TripMate AI backend/proxy base URL.",
    )
    parser.add_argument(
        "--requests",
        type=int,
        default=20,
        help="Number of simultaneous trip planning requests (default: 20).",
    )
    args = parser.parse_args()
    return asyncio.run(run_load_test(args.base_url, args.requests))


if __name__ == "__main__":
    raise SystemExit(main())

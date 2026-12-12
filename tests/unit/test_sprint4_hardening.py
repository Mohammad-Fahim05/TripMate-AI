"""Sprint 4 hardening tests: token-budget failover, timeout handling, Nginx CSP & evals."""

from __future__ import annotations

import json
import re
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from scripts.run_evals import run_all_scenarios
from tests.conftest import build_fixture_grounding, future_date_strs

from app.agents.graph import execute_trip_planning_graph
from app.agents.llm_provider import (
    FakeLLM,
    GeminiJSONClient,
    JobTokenBudget,
    build_llm_client,
)
from app.core.config import Settings
from app.db.checkpointer import CheckpointerManager
from app.guardrails.input_guardrails import TokenBudgetExceededError
from app.guardrails.output_verification import parse_with_schema_retry
from app.schemas.agents import TransportSelectionOutput
from app.services.request_parser import parse_trip_request

ROOT_DIR = Path(__file__).resolve().parents[2]


def test_token_budget_exceeded_fails_over_deterministically_without_crash(
    tmp_path: Path,
) -> None:
    budget = JobTokenBudget(max_tokens=200)
    fake = FakeLLM(scenario="valid", token_budget=budget)
    calls = 0

    def invoke_fn(_feedback: str | None) -> str:
        nonlocal calls
        calls += 1
        if calls == 1:
            return fake.generate_json(
                agent_name="transport",
                system_prompt="Select transport option cleanly.",
                user_data={
                    "transport_preference": "any",
                    "candidates": [
                        {"record_id": "flight_del_jai", "mode": "flight", "label": "IndiGo"}
                    ],
                },
            )
        raise TokenBudgetExceededError("Simulated token exhaustion")

    first_out, first_viol = parse_with_schema_retry(
        invoke_fn=invoke_fn, schema_cls=TransportSelectionOutput, max_retries=1
    )
    assert first_out is not None and not first_viol

    fallback_out, second_viol = parse_with_schema_retry(
        invoke_fn=invoke_fn, schema_cls=TransportSelectionOutput, max_retries=2
    )
    assert fallback_out is None
    assert second_viol == ["token_budget_exceeded:attempt_1"]

    grounded = build_fixture_grounding("Delhi", "Jaipur")
    start_s, end_s = future_date_strs(days_ahead=7, nights=2)
    parsed = parse_trip_request(
        {
            "origin_city": "Delhi",
            "destination_city": "Jaipur",
            "start_date": start_s,
            "end_date": end_s,
            "num_travelers": 2,
            "total_budget_inr": "35000",
        },
        grounded.catalog,
    )
    constrained_client = FakeLLM(scenario="valid", max_tokens_per_job=700)
    checkpointer = CheckpointerManager(str(tmp_path / "token_budget.db"))
    try:
        final_plan, events = execute_trip_planning_graph(
            session_id="sess-tok-1",
            job_id="job-tok-1",
            profile=parsed,
            sanitized_notes="",
            catalog=grounded.catalog,
            raw_transport_options=grounded.transport_options,
            data_notices=grounded.data_notices,
            llm_client=constrained_client,
            checkpointer=checkpointer.saver,
            max_llm_calls=12,
            day_context=grounded.day_context,
        )
    finally:
        checkpointer.close()

    assert final_plan.budget_summary.estimated_minimum_total_inr > Decimal("0.00")
    assert constrained_client.get_token_usage()["budget_exceeded"] is True
    assert any(
        any(v.startswith("token_budget_exceeded:") for v in evt.get("guardrail_violations", []))
        for evt in events
    )


def test_real_llm_client_timeout_and_usage_tracking() -> None:
    def timeout_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("upstream slow")

    timeout_client = GeminiJSONClient(
        provider="gemini",
        model="gemini-3.5-flash-lite",
        api_key="test-key",
        timeout_seconds=1.5,
        http_client=httpx.Client(transport=httpx.MockTransport(timeout_handler)),
    )
    with pytest.raises(TimeoutError, match="timed out after 1.5s"):
        timeout_client.generate_json(
            agent_name="transport", system_prompt="sys", user_data={"x": 1}
        )

    seen_urls: list[str] = []
    seen_headers: list[httpx.Headers] = []
    seen_bodies: list[dict[str, Any]] = []

    def gemini_ok_handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        seen_headers.append(request.headers)
        seen_bodies.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {"content": {"parts": [{"text": '{"selected_record_id":"trn_del_jai"}'}]}}
                ],
                "usageMetadata": {"promptTokenCount": 50, "candidatesTokenCount": 15},
            },
        )

    gemini_client = GeminiJSONClient(
        provider="gemini",
        model="",
        api_key="test-key",
        timeout_seconds=5.0,
        max_tokens_per_job=500,
        http_client=httpx.Client(transport=httpx.MockTransport(gemini_ok_handler)),
    )
    gemini_raw = gemini_client.generate_json(
        agent_name="transport", system_prompt="sys", user_data={"x": 1}
    )
    assert json.loads(gemini_raw)["selected_record_id"] == "trn_del_jai"
    usage = gemini_client.get_token_usage()
    assert usage["prompt_tokens"] == 50
    assert usage["completion_tokens"] == 15
    assert usage["total_tokens"] == 65
    assert seen_urls and "/v1beta/models/gemini-3.5-flash-lite:generateContent" in seen_urls[0]
    assert "key=" not in seen_urls[0]
    assert seen_headers[0].get("x-goog-api-key") == "test-key"
    gen_cfg = seen_bodies[0]["generationConfig"]
    assert gen_cfg["responseMimeType"] == "application/json"
    assert gen_cfg["responseSchema"]["required"] == ["selected_record_id", "rationale"]
    assert gen_cfg["thinkingConfig"] == {"thinkingLevel": "MINIMAL"}

    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        llm_provider="fake",
        max_tokens_per_job=2500,
        llm_request_timeout_seconds=7.5,
    )
    built = build_llm_client(settings)
    assert built.get_token_usage()["max_tokens"] == 2500


def test_nginx_csp_allows_openstreetmap_tiles_and_data_uris() -> None:
    nginx_conf = (ROOT_DIR / "frontend" / "nginx.conf").read_text(encoding="utf-8")
    csp_match = re.search(r'Content-Security-Policy\s+"([^"]+)"', nginx_conf)
    assert csp_match is not None, "Content-Security-Policy header missing from frontend/nginx.conf"
    csp = csp_match.group(1)

    img_src_match = re.search(r"img-src\s+([^;]+)", csp)
    assert img_src_match is not None, "img-src directive missing from Content-Security-Policy"
    img_src = img_src_match.group(1)

    assert "'self'" in img_src
    assert "data:" in img_src
    assert "https://*.tile.openstreetmap.org" in img_src


def test_eval_harness_reports_retry_fallback_grounding_tokens_and_p95(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    scenarios_yml = tmp_path / "mini_scenarios.yaml"
    scenarios_yml.write_text(
        """scenarios:
  - id: mini_valid
    request:
      origin_city: Delhi
      destination_city: Jaipur
      start_date: "2026-12-10"
      end_date: "2026-12-12"
      num_travelers: 2
      total_budget_inr: "35000"
    fake_scenario: valid
    expected_outcome: completed
  - id: mini_hallucinated
    request:
      origin_city: Delhi
      destination_city: Kochi
      start_date: "2026-12-10"
      end_date: "2026-12-12"
      num_travelers: 2
      total_budget_inr: "40000"
    fake_scenario: hallucinated_place_id
    expected_outcome: completed
    expect_violation_substring: grounding_violation
""",
        encoding="utf-8",
    )
    exit_code = run_all_scenarios(scenarios_yml, provider="fake")
    assert exit_code == 0
    stdout = capsys.readouterr().out
    assert "schema_retry_rate=" in stdout
    assert "fallback_rate=" in stdout
    assert "grounding_violation_count=" in stdout
    assert "token_usage=" in stdout
    assert "p95_latency_ms=" in stdout

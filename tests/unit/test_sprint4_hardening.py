"""Sprint 4 unit tests: token-budget failover, timeout handling, Nginx CSP, freshness & evals."""

from __future__ import annotations

import json
import re
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from scripts.run_evals import run_all_scenarios
from scripts.validate_data import check_data_freshness
from scripts.validate_data import main as validate_data_main

from app.agents.graph import execute_trip_planning_graph
from app.agents.llm_provider import (
    FakeLLM,
    JobTokenBudget,
    OpenAICompatibleJSONClient,
    build_llm_client,
)
from app.core.config import Settings
from app.db.checkpointer import CheckpointerManager
from app.guardrails.input_guardrails import TokenBudgetExceededError
from app.guardrails.output_verification import parse_with_schema_retry
from app.schemas.agents import TransportSelectionOutput
from app.services.catalog_service import load_and_validate_catalog
from app.services.request_parser import parse_trip_request
from app.services.transport_provider import LocalTransportProvider

ROOT_DIR = Path(__file__).resolve().parents[2]


def test_token_budget_exceeded_fails_over_deterministically_without_crash(
    tmp_path: Path,
) -> None:
    budget = JobTokenBudget(max_tokens=200)
    fake = FakeLLM(scenario="valid", token_budget=budget)

    # First call consumes ~80-120 tokens, second call exceeds 200 and stops immediately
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
                        {"record_id": "trn_del_jai", "mode": "train", "label": "Shatabdi"}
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

    # Full 4-agent graph run with tight token budget (700 tokens) hits deterministic fallbacks
    catalog = load_and_validate_catalog()
    parsed = parse_trip_request(
        {
            "origin_city": "Delhi",
            "destination_city": "Jaipur",
            "start_date": "2026-12-10",
            "end_date": "2026-12-12",
            "num_travelers": 2,
            "total_budget_inr": "25000",
        },
        catalog,
    )
    constrained_client = FakeLLM(scenario="valid", max_tokens_per_job=700)
    checkpointer = CheckpointerManager(str(tmp_path / "token_budget.db"))
    try:
        final_plan, events = execute_trip_planning_graph(
            session_id="sess-tok-1",
            job_id="job-tok-1",
            profile=parsed,
            sanitized_notes="",
            catalog=catalog,
            transport_provider=LocalTransportProvider(),
            llm_client=constrained_client,
            checkpointer=checkpointer.saver,
            max_llm_calls=12,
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

    timeout_client = OpenAICompatibleJSONClient(
        provider="groq",
        model="llama-3.1-8b-instant",
        api_key="test-key",
        ollama_base_url="http://localhost:11434",
        timeout_seconds=1.5,
        http_client=httpx.Client(transport=httpx.MockTransport(timeout_handler)),
    )
    with pytest.raises(TimeoutError, match="timed out after 1.5s"):
        timeout_client.generate_json(
            agent_name="transport", system_prompt="sys", user_data={"x": 1}
        )

    def groq_ok_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": '{"selected_record_id":"trn_del_jai","rationale":"Fast"}'
                        }
                    }
                ],
                "usage": {"prompt_tokens": 120, "completion_tokens": 30},
            },
        )

    groq_client = OpenAICompatibleJSONClient(
        provider="groq",
        model="llama-3.1-8b-instant",
        api_key="test-key",
        ollama_base_url="http://localhost:11434",
        timeout_seconds=5.0,
        max_tokens_per_job=500,
        http_client=httpx.Client(transport=httpx.MockTransport(groq_ok_handler)),
    )
    raw = groq_client.generate_json(
        agent_name="transport", system_prompt="sys", user_data={"x": 1}
    )
    assert json.loads(raw)["selected_record_id"] == "trn_del_jai"
    usage = groq_client.get_token_usage()
    assert usage["prompt_tokens"] == 120
    assert usage["completion_tokens"] == 30
    assert usage["total_tokens"] == 150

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

    gemini_client = OpenAICompatibleJSONClient(
        provider="gemini",
        model="",
        api_key="test-key",
        ollama_base_url="http://localhost:11434",
        timeout_seconds=5.0,
        max_tokens_per_job=500,
        http_client=httpx.Client(transport=httpx.MockTransport(gemini_ok_handler)),
    )
    gemini_raw = gemini_client.generate_json(
        agent_name="transport", system_prompt="sys", user_data={"x": 1}
    )
    assert json.loads(gemini_raw)["selected_record_id"] == "trn_del_jai"
    assert seen_urls and "/v1beta/models/gemini-3.5-flash-lite:generateContent" in seen_urls[0]
    assert "key=" not in seen_urls[0]
    assert seen_headers[0].get("x-goog-api-key") == "test-key"
    gen_cfg = seen_bodies[0]["generationConfig"]
    assert gen_cfg["responseMimeType"] == "application/json"
    assert gen_cfg["responseSchema"]["required"] == ["selected_record_id", "rationale"]
    assert gen_cfg["thinkingConfig"] == {"thinkingLevel": "MINIMAL"}

    settings = Settings(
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


def test_data_freshness_warns_when_records_exceed_90_days(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    catalog = load_and_validate_catalog()
    # Fresh check on current review date -> 0 warnings
    assert check_data_freshness(catalog, max_age_days=90, reference_date=date(2026, 12, 3)) == []

    # 95 days later -> every record exceeds 90 days
    stale = check_data_freshness(catalog, max_age_days=90, reference_date=date(2027, 3, 8))
    assert len(stale) > 0
    assert "95 days > 90 days" in stale[0]

    # End-to-end CLI fixture with an old date emits WARNING to stderr cleanly with exit 0
    data_dir = ROOT_DIR / "data"
    for sub in ("cities", "hotels", "attractions"):
        (tmp_path / sub).mkdir(parents=True, exist_ok=True)
    for rel in (
        "cities/cities.json",
        "hotels/hotels.json",
        "attractions/attractions.json",
        "route_data.json",
        "transport_options.json",
        "cost_assumptions.json",
    ):
        (tmp_path / rel).write_text((data_dir / rel).read_text(encoding="utf-8"), encoding="utf-8")

    cities = json.loads((tmp_path / "cities/cities.json").read_text(encoding="utf-8"))
    cities[0]["last_reviewed"] = "2025-01-01"
    (tmp_path / "cities/cities.json").write_text(json.dumps(cities), encoding="utf-8")

    with pytest.warns(UserWarning, match="Stale data"):
        exit_code = validate_data_main(["--data-dir", str(tmp_path), "--max-age-days", "90"])
    assert exit_code == 0
    captured = capsys.readouterr()
    assert "WARNING: Stale data" in captured.err
    assert "stale_warnings=1" in captured.out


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
      total_budget_inr: "25000"
    fake_scenario: valid
    expected_outcome: completed
  - id: mini_hallucinated
    request:
      origin_city: Delhi
      destination_city: Varanasi
      start_date: "2026-12-10"
      end_date: "2026-12-12"
      num_travelers: 2
      total_budget_inr: "30000"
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

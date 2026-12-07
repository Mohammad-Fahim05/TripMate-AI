"""Unit tests for Phase 1 health endpoint, logging, request IDs, errors, and CORS."""

import json

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


def test_health_endpoint_generates_request_id_and_returns_metadata() -> None:
    app = create_app(Settings(_env_file=None))  # type: ignore[call-arg]
    client = TestClient(app)

    response = client.get("/api/v1/health")

    assert response.status_code == 200
    request_id = response.headers.get("X-Request-ID")
    assert request_id is not None and len(request_id) > 0

    body = response.json()
    assert body["status"] == "ok"
    assert body["app_name"] == "TripMate AI"
    assert body["data_mode"] == "fixture"
    assert body["default_currency"] == "INR"
    assert body["llm_provider"] == "fake"
    assert body["request_id"] == request_id
    assert body["remaining_serpapi_quota"] == 240
    assert body["serpapi_monthly_used"] == 0
    assert body["serpapi_monthly_limit"] == 240
    for key in ("gemini", "serpapi_flights", "serpapi_hotels", "geoapify", "open_meteo"):
        assert key in body["providers"]
        assert "last_success_at" in body["providers"][key]


def test_health_endpoint_echoes_incoming_request_id() -> None:
    app = create_app(Settings(_env_file=None))  # type: ignore[call-arg]
    client = TestClient(app)

    response = client.get("/api/v1/health", headers={"X-Request-ID": "req-test-123"})

    assert response.status_code == 200
    assert response.headers.get("X-Request-ID") == "req-test-123"
    assert response.json()["request_id"] == "req-test-123"


def test_structured_json_logs_include_request_id(
    capsys: pytest.CaptureFixture[str],
) -> None:
    app = create_app(Settings(log_level="INFO"))
    client = TestClient(app)

    response = client.get("/api/v1/health", headers={"X-Request-ID": "log-trace-42"})

    assert response.status_code == 200
    captured = capsys.readouterr().out.strip().splitlines()
    json_lines = [json.loads(line) for line in captured if line.startswith("{")]
    http_logs = [entry for entry in json_lines if entry.get("logger") == "tripmate.http"]
    assert len(http_logs) >= 1

    latest = http_logs[-1]
    assert latest["message"] == "request_completed"
    assert latest["level"] == "INFO"
    assert latest["request_id"] == "log-trace-42"
    assert latest["path"] == "/api/v1/health"
    assert latest["status_code"] == 200


def test_global_error_handler_returns_structured_500_without_leaking_traceback() -> None:
    app = create_app(Settings())

    @app.get("/api/v1/_test-boom")
    def boom() -> dict[str, str]:
        raise RuntimeError("sensitive internal database path")

    client = TestClient(app, raise_server_exceptions=False)
    response = client.get("/api/v1/_test-boom", headers={"X-Request-ID": "err-999"})

    assert response.status_code == 500
    body = response.json()
    assert body["error"]["code"] == "internal_server_error"
    assert body["error"]["request_id"] == "err-999"
    assert "sensitive internal" not in body["error"]["message"]


def test_http_404_returns_structured_error_with_request_id() -> None:
    app = create_app(Settings())
    client = TestClient(app)

    response = client.get("/api/v1/does-not-exist", headers={"X-Request-ID": "not-found-1"})

    assert response.status_code == 404
    body = response.json()
    assert body["error"]["code"] == "http_404"
    assert body["error"]["request_id"] == "not-found-1"


def test_cors_allows_configured_origin_and_exposes_request_id() -> None:
    app = create_app(Settings(cors_origins="http://localhost:5173"))
    client = TestClient(app)

    allowed = client.options(
        "/api/v1/health",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert allowed.status_code == 200
    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:5173"
    assert "GET" in (allowed.headers.get("access-control-allow-methods") or "")

    get_resp = client.get("/api/v1/health", headers={"Origin": "http://localhost:5173"})
    assert get_resp.headers.get("access-control-allow-origin") == "http://localhost:5173"
    assert "X-Request-ID" in (get_resp.headers.get("access-control-expose-headers") or "")

    blocked = client.get("/api/v1/health", headers={"Origin": "http://evil.example.com"})
    assert blocked.headers.get("access-control-allow-origin") is None

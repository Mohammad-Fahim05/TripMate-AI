"""Priority 1 security, privacy, per-IP rate limiting, cookie, and daily token quota tests."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from tests.conftest import future_date_strs

from alembic import command
from app.core.config import Settings
from app.db.session import create_session_factory, create_sqlite_engine
from app.main import create_app
from app.models.entities import (
    AgentEventModel,
    DailyTokenUsageModel,
    PlanningJobModel,
    SessionModel,
    TripPlanModel,
)

ROOT_DIR = Path(__file__).resolve().parents[2]
ALEMBIC_INI = ROOT_DIR / "backend" / "alembic.ini"


def _prepare_migrated_db(tmp_path: Path, name: str = "p1.db") -> Path:
    db_path = tmp_path / name
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(cfg, "head")
    return db_path


def _bootstrap_session(
    client: TestClient, headers: dict[str, str] | None = None
) -> tuple[str, str]:
    csrf_resp = client.get("/api/v1/csrf", headers=headers or {})
    assert csrf_resp.status_code == 200
    csrf = str(csrf_resp.json()["csrf_token"])
    merged = dict(headers or {})
    merged["X-CSRF-Token"] = csrf
    res = client.post("/api/v1/sessions", headers=merged)
    assert res.status_code == 201
    payload = res.json()
    return str(payload["session_id"]), str(payload["csrf_token"])


def test_delete_current_session_enforces_csrf_cascades_all_tables_and_clears_cookies(
    tmp_path: Path,
) -> None:
    db_path = _prepare_migrated_db(tmp_path)
    app = create_app(
        Settings(_env_file=None, db_path=str(db_path), llm_provider="fake", data_mode="fixture")  # type: ignore[call-arg]
    )

    with TestClient(app) as client:
        session_id, csrf = _bootstrap_session(client)
        start_s, end_s = future_date_strs(days_ahead=7, nights=2)
        plan_res = client.post(
            "/api/v1/plans",
            json={
                "origin_city": "Delhi",
                "destination_city": "Jaipur",
                "start_date": start_s,
                "end_date": end_s,
                "num_travelers": 2,
                "total_budget_inr": "25000",
                "notes": "Heritage tour",
            },
            headers={"X-CSRF-Token": csrf},
        )
        assert plan_res.status_code == 202
        job_id = str(plan_res.json()["job_id"])
        job_data = client.get(f"/api/v1/jobs/{job_id}").json()
        assert job_data["status"] == "completed"
        plan_id = str(job_data["plan_id"])

        # Missing CSRF -> 403 and session still exists
        assert client.delete("/api/v1/sessions/current").status_code == 403
        assert client.get(f"/api/v1/plans/{plan_id}").status_code == 200

        # Valid CSRF -> 204, clears cookies (max-age=0) and purges all DB tables for session
        del_res = client.delete(
            "/api/v1/sessions/current",
            headers={"X-CSRF-Token": csrf},
        )
        assert del_res.status_code == 204
        set_cookies = del_res.headers.get_list("set-cookie")
        assert any("tripmate_session=" in c and "max-age=0" in c.lower() for c in set_cookies)
        assert any("tripmate_csrf=" in c and "max-age=0" in c.lower() for c in set_cookies)

        # Subsequent authenticated calls reject deleted session
        assert client.get("/api/v1/sessions/current").status_code == 401
        assert client.get(f"/api/v1/plans/{plan_id}").status_code == 401

    engine = create_sqlite_engine(str(db_path))
    sf = create_session_factory(engine)
    with sf() as db:
        assert db.query(SessionModel).filter(SessionModel.id == session_id).count() == 0
        assert (
            db.query(PlanningJobModel).filter(PlanningJobModel.session_id == session_id).count()
            == 0
        )
        assert (
            db.query(AgentEventModel).filter(AgentEventModel.session_id == session_id).count()
            == 0
        )
        assert db.query(TripPlanModel).filter(TripPlanModel.session_id == session_id).count() == 0
    engine.dispose()


def test_secure_and_samesite_cookie_flags_in_production_and_cookie_secure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path_prod = _prepare_migrated_db(tmp_path, "prod.db")
    prod_settings = Settings(
        db_path=str(db_path_prod),
        environment="production",
        secret_key="a" * 40,
    )
    assert prod_settings.effective_cookie_secure is True

    monkeypatch.setenv("COOKIE_SECURE", "true")
    env_settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert env_settings.effective_cookie_secure is True

    app = create_app(prod_settings)
    with TestClient(app, base_url="https://testserver") as client:
        csrf_res = client.get("/api/v1/csrf")
        csrf_cookie_header = next(
            h for h in csrf_res.headers.get_list("set-cookie") if h.startswith("tripmate_csrf=")
        )
        assert "secure" in csrf_cookie_header.lower()
        assert "samesite=lax" in csrf_cookie_header.lower()

        csrf = str(csrf_res.json()["csrf_token"])
        sess_res = client.post("/api/v1/sessions", headers={"X-CSRF-Token": csrf})
        assert sess_res.status_code == 201

        raw_headers = sess_res.headers.get_list("set-cookie")
        session_cookie = next(h for h in raw_headers if h.startswith("tripmate_session="))
        lowered = session_cookie.lower()
        assert "httponly" in lowered
        assert "samesite=lax" in lowered
        assert "secure" in lowered


def test_ip_rate_limiting_blocks_cookie_minting_bypass_and_nginx_forwards_headers(
    tmp_path: Path,
) -> None:
    nginx_conf = (ROOT_DIR / "frontend" / "nginx.conf").read_text(encoding="utf-8")
    assert "proxy_set_header X-Real-IP $remote_addr;" in nginx_conf
    assert "proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;" in nginx_conf

    db_path = _prepare_migrated_db(tmp_path)
    app = create_app(
        Settings(
            _env_file=None,  # type: ignore[call-arg]
            db_path=str(db_path),
            llm_provider="fake",
            data_mode="fixture",
            rate_limit_requests=60,
            ip_rate_limit_requests=3,
            rate_limit_window_seconds=60,
        )
    )
    ip_one = {"X-Real-IP": "203.0.113.42"}
    ip_two = {"X-Real-IP": "198.51.100.7"}

    with (
        TestClient(app) as c1,
        TestClient(app) as c2,
        TestClient(app) as c3,
        TestClient(app) as c4,
        TestClient(app) as c_other,
    ):
        # IP 1 uses 3 creation calls across completely distinct cookie sessions
        _sid1, csrf1 = _bootstrap_session(c1, headers=ip_one)
        _sid2, _csrf2 = _bootstrap_session(c2, headers=ip_one)
        start_s, end_s = future_date_strs(days_ahead=7, nights=2)
        p_res = c1.post(
            "/api/v1/plans",
            json={
                "origin_city": "Delhi",
                "destination_city": "Jaipur",
                "start_date": start_s,
                "end_date": end_s,
                "num_travelers": 2,
                "total_budget_inr": "25000",
            },
            headers={"X-CSRF-Token": csrf1, **ip_one},
        )
        assert p_res.status_code == 202

        # 4th creation attempt on IP 1 (minting a fresh cookie in c3) hits 429
        csrf3 = str(c3.get("/api/v1/csrf", headers=ip_one).json()["csrf_token"])
        blocked_session = c3.post(
            "/api/v1/sessions",
            headers={"X-CSRF-Token": csrf3, **ip_one},
        )
        assert blocked_session.status_code == 429
        assert blocked_session.json()["error"]["code"] == "rate_limit_exceeded"
        assert "Retry-After" in blocked_session.headers

        # Even if a client tries yet another cookie in c4
        csrf4 = str(c4.get("/api/v1/csrf", headers=ip_one).json()["csrf_token"])
        assert (
            c4.post(
                "/api/v1/sessions", headers={"X-CSRF-Token": csrf4, **ip_one}
            ).status_code
            == 429
        )

        # Distinct client IP remains unaffected
        sid_other, _ = _bootstrap_session(c_other, headers=ip_two)
        assert sid_other


def test_global_daily_token_cap_persists_in_sqlite_and_fails_over_with_warning(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert (ROOT_DIR / "LICENSE").exists()
    assert "MIT License" in (ROOT_DIR / "LICENSE").read_text(encoding="utf-8")

    db_path = _prepare_migrated_db(tmp_path)
    app = create_app(
        Settings(
            _env_file=None,  # type: ignore[call-arg]
            db_path=str(db_path),
            llm_provider="fake",
            data_mode="fixture",
            max_daily_tokens=400,
        )
    )

    with TestClient(app) as client:
        _sid, csrf = _bootstrap_session(client)
        start_s1, end_s1 = future_date_strs(days_ahead=7, nights=2)
        start_s2, end_s2 = future_date_strs(days_ahead=9, nights=2)
        r1 = client.post(
            "/api/v1/plans",
            json={
                "origin_city": "Delhi",
                "destination_city": "Jaipur",
                "start_date": start_s1,
                "end_date": end_s1,
                "num_travelers": 2,
                "total_budget_inr": "25000",
            },
            headers={"X-CSRF-Token": csrf},
        )
        assert r1.status_code == 202
        job1 = client.get(f"/api/v1/jobs/{r1.json()['job_id']}").json()
        assert job1["status"] == "completed"
        plan1 = client.get(f"/api/v1/plans/{job1['plan_id']}").json()
        assert Decimal(plan1["plan"]["budget_summary"]["estimated_minimum_total_inr"]) > Decimal(
            "0.00"
        )

        # Second job sees persisted daily cap already exceeded and still completes deterministically
        r2 = client.post(
            "/api/v1/plans",
            json={
                "origin_city": "Delhi",
                "destination_city": "Agra",
                "start_date": start_s2,
                "end_date": end_s2,
                "num_travelers": 2,
                "total_budget_inr": "25000",
            },
            headers={"X-CSRF-Token": csrf},
        )
        assert r2.status_code == 202
        job2 = client.get(f"/api/v1/jobs/{r2.json()['job_id']}").json()
        assert job2["status"] == "completed"
        assert job2["progress_metadata"]["token_usage"]["daily_cap_reached"] is True

    stdout = capsys.readouterr().out
    assert "daily_llm_token_cap_reached" in stdout
    assert '"level": "WARNING"' in stdout

    today = datetime.now(UTC).date().isoformat()
    engine = create_sqlite_engine(str(db_path))
    sf = create_session_factory(engine)
    with sf() as db:
        row = (
            db.query(DailyTokenUsageModel)
            .filter(DailyTokenUsageModel.usage_date == today)
            .one()
        )
        assert row.total_tokens > 0
    engine.dispose()

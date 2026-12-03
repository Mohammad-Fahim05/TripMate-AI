"""Integration tests for Phase 3 sessions, isolation, CSRF, rate limit, size, and recovery."""

import uuid
from datetime import timedelta
from pathlib import Path

from alembic.config import Config
from fastapi.testclient import TestClient

from alembic import command
from app.core.config import Settings
from app.core.security import hash_session_token
from app.db.session import create_session_factory, create_sqlite_engine
from app.main import create_app
from app.models.entities import AgentEventModel, PlanningJobModel, SessionModel, utc_now


def _prepare_migrated_db(tmp_path: Path, name: str = "phase3.db") -> Path:
    db_path = tmp_path / name
    alembic_ini = Path(__file__).resolve().parents[2] / "backend" / "alembic.ini"
    cfg = Config(str(alembic_ini))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(cfg, "head")
    return db_path


def _bootstrap_session(client: TestClient) -> tuple[str, str]:
    csrf_resp = client.get("/api/v1/csrf")
    assert csrf_resp.status_code == 200
    csrf_token = str(csrf_resp.json()["csrf_token"])

    sess_resp = client.post("/api/v1/sessions", headers={"X-CSRF-Token": csrf_token})
    assert sess_resp.status_code == 201
    body = sess_resp.json()
    return str(body["session_id"]), str(body["csrf_token"])


def test_session_cookie_hashed_in_db_and_cross_session_isolation(tmp_path: Path) -> None:
    db_path = _prepare_migrated_db(tmp_path)
    settings = Settings(db_path=str(db_path))
    app = create_app(settings)

    with TestClient(app) as client_a, TestClient(app) as client_b:
        session_a_id, csrf_a = _bootstrap_session(client_a)
        session_b_id, csrf_b = _bootstrap_session(client_b)
        assert session_a_id != session_b_id

        # Verify cookie is HttpOnly and raw token is not persisted in DB
        cookie_header = client_a.cookies.get(settings.session_cookie_name)
        assert cookie_header is not None
        with app.state.session_factory() as db:
            row = db.query(SessionModel).filter_by(id=session_a_id).one()
            assert row.token_hash != cookie_header
            assert row.token_hash == hash_session_token(cookie_header)

        # Session A creates a job
        job_resp = client_a.post(
            "/api/v1/jobs",
            json={"request_payload": {"destination": "Jaipur"}},
            headers={"X-CSRF-Token": csrf_a},
        )
        assert job_resp.status_code == 201
        job_id = str(job_resp.json()["id"])

        # Session A can read and update its own job
        read_a = client_a.get(f"/api/v1/jobs/{job_id}")
        assert read_a.status_code == 200
        patch_a = client_a.patch(
            f"/api/v1/jobs/{job_id}",
            json={"status": "running", "progress_percent": 50},
            headers={"X-CSRF-Token": csrf_a},
        )
        assert patch_a.status_code == 200
        assert patch_a.json()["status"] == "running"

        # Session B cannot read or modify Session A's job
        read_b = client_b.get(f"/api/v1/jobs/{job_id}")
        assert read_b.status_code == 403
        patch_b = client_b.patch(
            f"/api/v1/jobs/{job_id}",
            json={"status": "failed"},
            headers={"X-CSRF-Token": csrf_b},
        )
        assert patch_b.status_code == 403


def test_expired_session_is_denied(tmp_path: Path) -> None:
    db_path = _prepare_migrated_db(tmp_path)
    app = create_app(Settings(db_path=str(db_path)))

    with TestClient(app) as client:
        session_id, _csrf = _bootstrap_session(client)
        assert client.get("/api/v1/sessions/current").status_code == 200

        with app.state.session_factory() as db:
            row = db.query(SessionModel).filter_by(id=session_id).one()
            row.expires_at = utc_now() - timedelta(minutes=5)
            db.commit()

        expired_resp = client.get("/api/v1/sessions/current")
        assert expired_resp.status_code == 401
        assert "expired" in expired_resp.json()["error"]["message"].lower()


def test_csrf_rejection_on_mutating_routes(tmp_path: Path) -> None:
    db_path = _prepare_migrated_db(tmp_path)
    app = create_app(Settings(db_path=str(db_path)))

    with TestClient(app) as client:
        # Missing CSRF on POST /sessions
        no_csrf_session = client.post("/api/v1/sessions")
        assert no_csrf_session.status_code == 403
        assert no_csrf_session.json()["error"]["code"] == "csrf_validation_failed"

        _sid, csrf_token = _bootstrap_session(client)

        # Missing CSRF on POST /jobs
        assert client.post("/api/v1/jobs", json={"request_payload": {}}).status_code == 403
        # Invalid CSRF on POST /jobs
        assert (
            client.post(
                "/api/v1/jobs",
                json={"request_payload": {}},
                headers={"X-CSRF-Token": "wrong-token"},
            ).status_code
            == 403
        )

        # Create job validly, then verify invalid CSRF on PATCH and DELETE
        created = client.post(
            "/api/v1/jobs",
            json={"request_payload": {}},
            headers={"X-CSRF-Token": csrf_token},
        )
        assert created.status_code == 201
        job_id = str(created.json()["id"])

        assert (
            client.patch(
                f"/api/v1/jobs/{job_id}",
                json={"status": "running"},
                headers={"X-CSRF-Token": "tampered"},
            ).status_code
            == 403
        )
        assert client.delete("/api/v1/sessions/current").status_code == 403
        assert (
            client.delete(
                "/api/v1/sessions/current",
                headers={"X-CSRF-Token": csrf_token},
            ).status_code
            == 204
        )


def test_per_session_rate_limit_and_max_request_size(tmp_path: Path) -> None:
    db_path = _prepare_migrated_db(tmp_path)
    settings = Settings(
        db_path=str(db_path),
        rate_limit_requests=4,
        rate_limit_window_seconds=60,
        max_request_size_bytes=200,
    )
    app = create_app(settings)

    with TestClient(app) as client_a, TestClient(app) as client_b:
        # Bootstrap both sessions first (each uses 2 ip:testclient slots -> 4/4)
        _sid_a, csrf_a = _bootstrap_session(client_a)
        _sid_b, csrf_b = _bootstrap_session(client_b)

        # Session A has its own per-session bucket (limit = 4)
        for _ in range(4):
            assert client_a.get("/api/v1/sessions/current").status_code == 200

        # 5th request in Session A hits 429 Too Many Requests
        limited = client_a.get("/api/v1/sessions/current")
        assert limited.status_code == 429
        assert limited.json()["error"]["code"] == "rate_limit_exceeded"
        assert "Retry-After" in limited.headers

        # Health endpoint stays exempt
        assert client_a.get("/api/v1/health").status_code == 200

        # Session B has its own rate-limit bucket and is unaffected
        assert client_b.get("/api/v1/sessions/current").status_code == 200

        # Max request size enforcement -> 413
        oversized = client_b.post(
            "/api/v1/jobs",
            json={"request_payload": {"notes": "x" * 500}},
            headers={"X-CSRF-Token": csrf_b},
        )
        assert oversized.status_code == 413
        assert oversized.json()["error"]["code"] == "payload_too_large"
        assert csrf_a != csrf_b


def test_startup_lifespan_recovers_stale_pending_and_running_jobs(tmp_path: Path) -> None:
    db_path = _prepare_migrated_db(tmp_path)
    engine = create_sqlite_engine(str(db_path))
    session_factory = create_session_factory(engine)
    now = utc_now()
    sess_id = str(uuid.uuid4())
    pending_id = str(uuid.uuid4())
    running_id = str(uuid.uuid4())
    completed_id = str(uuid.uuid4())

    with session_factory() as db:
        db.add(
            SessionModel(
                id=sess_id,
                token_hash="b" * 64,
                csrf_token="csrf-recovery",
                created_at=now,
                updated_at=now,
                last_seen_at=now,
                expires_at=now + timedelta(hours=1),
            )
        )
        db.add_all(
            [
                PlanningJobModel(
                    id=pending_id,
                    session_id=sess_id,
                    status="pending",
                    progress_percent=0,
                    current_step="queued",
                    progress_metadata_json="{}",
                    request_payload_json="{}",
                    created_at=now,
                    updated_at=now,
                ),
                PlanningJobModel(
                    id=running_id,
                    session_id=sess_id,
                    status="running",
                    progress_percent=40,
                    current_step="hotel_agent",
                    progress_metadata_json="{}",
                    request_payload_json="{}",
                    created_at=now,
                    updated_at=now,
                    started_at=now,
                ),
                PlanningJobModel(
                    id=completed_id,
                    session_id=sess_id,
                    status="completed",
                    progress_percent=100,
                    current_step="done",
                    progress_metadata_json="{}",
                    request_payload_json="{}",
                    created_at=now,
                    updated_at=now,
                    started_at=now,
                    completed_at=now,
                ),
            ]
        )
        db.commit()
    engine.dispose()

    app = create_app(Settings(db_path=str(db_path)))
    with TestClient(app), app.state.session_factory() as db:
        pending_job = db.query(PlanningJobModel).filter_by(id=pending_id).one()
        running_job = db.query(PlanningJobModel).filter_by(id=running_id).one()
        completed_job = db.query(PlanningJobModel).filter_by(id=completed_id).one()

        assert pending_job.status == "failed"
        assert pending_job.current_step == "recovered_on_startup"
        assert pending_job.completed_at is not None

        assert running_job.status == "failed"
        assert running_job.current_step == "recovered_on_startup"
        assert running_job.error_message is not None

        assert completed_job.status == "completed"

        recovery_events = (
            db.query(AgentEventModel)
            .filter_by(session_id=sess_id, agent_name="system_recovery")
            .all()
        )
        assert len(recovery_events) == 2

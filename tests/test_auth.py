"""Unit & integration tests for Signup, Login, Logout, /auth/me, and session claiming."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient

from alembic import command
from app.core.config import Settings
from app.main import create_app
from app.models.entities import SessionModel, UserModel
from app.services.auth_service import decode_access_token


def _prepare_migrated_db(tmp_path: Path, name: str = "auth.db") -> Path:
    db_path = tmp_path / name
    alembic_ini = Path(__file__).resolve().parents[1] / "backend" / "alembic.ini"
    cfg = Config(str(alembic_ini))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(cfg, "head")
    return db_path


def _fetch_csrf(client: TestClient) -> str:
    res = client.get("/api/v1/csrf")
    assert res.status_code == 200
    return str(res.json()["csrf_token"])


def test_signup_login_me_logout_and_security_guards(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    db_path = _prepare_migrated_db(tmp_path)
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        db_path=str(db_path),
        llm_provider="fake",
        data_mode="fixture",
        secret_key="test-auth-secret-key-at-least-32-chars",
    )
    app = create_app(settings)

    with TestClient(app) as client:
        # Anonymous /auth/me returns {user: null} with HTTP 200
        me_anon = client.get("/api/v1/auth/me")
        assert me_anon.status_code == 200
        assert me_anon.json() == {"user": None}

        # CSRF required on signup/login/logout
        no_csrf = client.post(
            "/api/v1/auth/signup",
            json={
                "full_name": "Alice Traveler",
                "email": "alice@example.com",
                "password": "StrongPassword!1",
            },
        )
        assert no_csrf.status_code == 403

        csrf = _fetch_csrf(client)

        # Weak password -> 422
        weak = client.post(
            "/api/v1/auth/signup",
            json={
                "full_name": "Alice Traveler",
                "email": "alice@example.com",
                "password": "short",
            },
            headers={"X-CSRF-Token": csrf},
        )
        assert weak.status_code == 422

        # Signup success -> 201, Argon2 hash persisted, HttpOnly cookie set, no secret returned
        signup_res = client.post(
            "/api/v1/auth/signup",
            json={
                "full_name": "Alice Traveler",
                "email": "Alice@Example.com",
                "password": "StrongPassword!1",
            },
            headers={"X-CSRF-Token": csrf},
        )
        assert signup_res.status_code == 201
        body = signup_res.json()
        assert body["email"] == "alice@example.com"
        assert body["full_name"] == "Alice Traveler"
        assert "password" not in body
        assert "password_hash" not in body

        auth_cookie_val = client.cookies.get("tripmate_auth")
        assert auth_cookie_val is not None
        assert decode_access_token(auth_cookie_val, settings) == body["id"]
        set_cookies = " | ".join(signup_res.headers.get_list("set-cookie")).lower()
        assert "tripmate_auth=" in set_cookies
        assert "httponly" in set_cookies
        assert "samesite=lax" in set_cookies

        # Stored DB hash uses Argon2
        with app.state.session_factory() as db:
            user_row = db.query(UserModel).filter(UserModel.id == body["id"]).one()
            assert user_row.password_hash.startswith("$argon2")

        # Duplicate email -> 409 Conflict (read rotated CSRF cookie after session minting)
        csrf = str(client.cookies.get("tripmate_csrf") or csrf)
        dup = client.post(
            "/api/v1/auth/signup",
            json={
                "full_name": "Alice Clone",
                "email": "alice@example.com",
                "password": "AnotherPassword!9",
            },
            headers={"X-CSRF-Token": csrf},
        )
        assert dup.status_code == 409

        # Authenticated /auth/me returns UserPublic
        me_auth = client.get("/api/v1/auth/me")
        assert me_auth.status_code == 200
        assert me_auth.json()["email"] == "alice@example.com"
        assert "password_hash" not in me_auth.json()

        # Logout clears auth cookie
        out = client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
        assert out.status_code == 204
        assert client.get("/api/v1/auth/me").json() == {"user": None}
        csrf = _fetch_csrf(client)

        # Wrong password & unknown email -> 401
        bad_pw = client.post(
            "/api/v1/auth/login",
            json={"email": "alice@example.com", "password": "WrongPassword!1"},
            headers={"X-CSRF-Token": csrf},
        )
        assert bad_pw.status_code == 401

        unknown = client.post(
            "/api/v1/auth/login",
            json={"email": "nobody@example.com", "password": "StrongPassword!1"},
            headers={"X-CSRF-Token": csrf},
        )
        assert unknown.status_code == 401

        # Valid login restores /auth/me
        ok_login = client.post(
            "/api/v1/auth/login",
            json={"email": "Alice@Example.com", "password": "StrongPassword!1"},
            headers={"X-CSRF-Token": csrf},
        )
        assert ok_login.status_code == 200
        assert ok_login.json()["id"] == body["id"]
        assert client.get("/api/v1/auth/me").json()["id"] == body["id"]

    # Passwords / hashes never leak in captured logs
    assert "StrongPassword!1" not in caplog.text
    assert "$argon2" not in caplog.text


def test_anonymous_session_claim_cross_device_history_and_user_isolation(
    tmp_path: Path,
) -> None:
    db_path = _prepare_migrated_db(tmp_path, "auth_isolation.db")
    app = create_app(
        Settings(
            _env_file=None,  # type: ignore[call-arg]
            db_path=str(db_path),
            llm_provider="fake",
            data_mode="fixture",
            secret_key="test-auth-secret-key-at-least-32-chars",
        )
    )
    start_d = (date.today() + timedelta(days=7)).isoformat()
    end_d = (date.today() + timedelta(days=9)).isoformat()

    with (
        TestClient(app) as client_dev1,
        TestClient(app) as client_dev2,
        TestClient(app) as client_user_b,
    ):
        # 1. Anonymous user creates a trip plan on Device 1
        csrf1 = _fetch_csrf(client_dev1)
        sess1_res = client_dev1.post("/api/v1/sessions", headers={"X-CSRF-Token": csrf1})
        assert sess1_res.status_code == 201
        sess1_id = str(sess1_res.json()["session_id"])
        csrf1 = str(sess1_res.json()["csrf_token"])

        plan_submit = client_dev1.post(
            "/api/v1/plans",
            json={
                "origin": "Delhi",
                "destination": "Jaipur",
                "start_date": start_d,
                "end_date": end_d,
                "passengers": 2,
                "budget_inr": "25000",
            },
            headers={"X-CSRF-Token": csrf1},
        )
        assert plan_submit.status_code == 202
        job_id = str(plan_submit.json()["job_id"])
        plan_id = str(client_dev1.get(f"/api/v1/jobs/{job_id}").json()["plan_id"])

        # 2. User A signs up on Device 1 -> claims active anonymous session cleanly
        signup_a = client_dev1.post(
            "/api/v1/auth/signup",
            json={
                "full_name": "User A",
                "email": "usera@example.com",
                "password": "PasswordUserA!1",
            },
            headers={"X-CSRF-Token": csrf1},
        )
        assert signup_a.status_code == 201
        user_a_id = str(signup_a.json()["id"])

        with app.state.session_factory() as db:
            linked_sess = db.query(SessionModel).filter(SessionModel.id == sess1_id).one()
            assert linked_sess.user_id == user_a_id

        # 3. User A logs in on Device 2 (fresh client with zero prior tripmate_session cookie)
        csrf2 = _fetch_csrf(client_dev2)
        login_a = client_dev2.post(
            "/api/v1/auth/login",
            json={"email": "usera@example.com", "password": "PasswordUserA!1"},
            headers={"X-CSRF-Token": csrf2},
        )
        assert login_a.status_code == 200

        sessions_dev2 = client_dev2.get("/api/v1/sessions")
        assert sessions_dev2.status_code == 200
        assert any(item["session_id"] == sess1_id for item in sessions_dev2.json())

        plans_dev2 = client_dev2.get("/api/v1/plans")
        assert plans_dev2.status_code == 200
        assert [p["id"] for p in plans_dev2.json()] == [plan_id]

        current_plans_dev2 = client_dev2.get("/api/v1/sessions/current/plans")
        assert current_plans_dev2.status_code == 200
        assert [p["id"] for p in current_plans_dev2.json()] == [plan_id]

        # User A can also open Device 1's plan and job directly from Device 2
        assert client_dev2.get(f"/api/v1/plans/{plan_id}").status_code == 200
        assert client_dev2.get(f"/api/v1/jobs/{job_id}").status_code == 200

        # 4. User B signs up -> strictly isolated from User A's sessions, plans & jobs
        csrf_b = _fetch_csrf(client_user_b)
        signup_b = client_user_b.post(
            "/api/v1/auth/signup",
            json={
                "full_name": "User B",
                "email": "userb@example.com",
                "password": "PasswordUserB!1",
            },
            headers={"X-CSRF-Token": csrf_b},
        )
        assert signup_b.status_code == 201
        assert client_user_b.get("/api/v1/plans").json() == []
        assert client_user_b.get(f"/api/v1/plans/{plan_id}").status_code == 403
        assert client_user_b.get(f"/api/v1/jobs/{job_id}").status_code == 403

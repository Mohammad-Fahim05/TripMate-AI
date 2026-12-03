"""Unit tests for Phase 8 production config guardrails, SQLite backup, and smoke verification."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import Settings

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.backup_sqlite import backup_sqlite_database  # noqa: E402


def test_production_settings_require_strong_secret_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """APP_ENV=production must fail fast when SECRET_KEY is missing or insecure."""
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("SECRET_KEY", raising=False)
    with pytest.raises(ValidationError, match="SECRET_KEY"):
        Settings(_env_file=None)  # type: ignore[call-arg]

    for weak_secret in ("changeme", "secret", "short-secret-123"):
        monkeypatch.setenv("SECRET_KEY", weak_secret)
        with pytest.raises(ValidationError, match="SECRET_KEY"):
            Settings(_env_file=None)  # type: ignore[call-arg]

    monkeypatch.setenv("SECRET_KEY", "x" * 32)
    prod_settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert prod_settings.environment == "production"
    assert prod_settings.app_env == "production"


def test_development_settings_allow_empty_secret_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Zero-config local/CI fake mode works without SECRET_KEY outside production."""
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.delenv("SECRET_KEY", raising=False)
    dev_settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert dev_settings.environment == "development"


def test_sqlite_backup_helper_creates_valid_snapshot_and_prunes(tmp_path: Path) -> None:
    """Verify sqlite3 .backup creates an integrity-checked copy and enforces retention."""
    db_path = tmp_path / "tripmate.db"
    backup_dir = tmp_path / "backups"

    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, label TEXT NOT NULL);")
    conn.execute("INSERT INTO items (label) VALUES ('delhi-jaipur');")
    conn.commit()
    conn.close()

    # Pre-seed two older backups so retention=2 prunes the oldest after creating the new one
    backup_dir.mkdir(parents=True, exist_ok=True)
    older_1 = backup_dir / "tripmate-20260101T000001Z.db"
    older_2 = backup_dir / "tripmate-20260102T000001Z.db"
    older_1.write_bytes(b"old1")
    older_2.write_bytes(b"old2")

    out_file = backup_sqlite_database(db_path, backup_dir, keep=2)
    assert out_file.exists()

    verify_conn = sqlite3.connect(str(out_file))
    row = verify_conn.execute("SELECT label FROM items WHERE id = 1;").fetchone()
    verify_conn.close()
    assert row == ("delhi-jaipur",)

    remaining = list(backup_dir.glob("tripmate-*.db"))
    assert len(remaining) == 2
    assert out_file in remaining


def test_production_hardening_docker_nginx_caddy_and_ci() -> None:
    """Verify unprivileged Nginx, caching, log rotation, Caddy TLS, prod compose & gitleaks."""
    dockerfile = (ROOT_DIR / "frontend" / "Dockerfile").read_text(encoding="utf-8")
    assert "nginxinc/nginx-unprivileged:alpine" in dockerfile
    assert "USER nginx" in dockerfile
    assert "EXPOSE 8080" in dockerfile

    nginx_conf = (ROOT_DIR / "frontend" / "nginx.conf").read_text(encoding="utf-8")
    assert "listen 8080;" in nginx_conf
    assert "gzip on;" in nginx_conf
    assert "max-age=31536000, immutable" in nginx_conf
    assert "no-cache" in nginx_conf

    caddyfile = (ROOT_DIR / "Caddyfile").read_text(encoding="utf-8")
    assert "Strict-Transport-Security" in caddyfile
    assert "redir https://{host}{uri} permanent" in caddyfile
    assert "reverse_proxy frontend:8080" in caddyfile

    compose = (ROOT_DIR / "docker-compose.yml").read_text(encoding="utf-8")
    assert "${FRONTEND_PORT:-3000}:8080" in compose
    assert 'driver: "json-file"' in compose
    assert 'max-size: "10m"' in compose
    assert 'max-file: "3"' in compose

    prod_compose = (ROOT_DIR / "docker-compose.prod.yml").read_text(encoding="utf-8")
    assert "caddy:" in prod_compose
    assert "sqlite-backup:" in prod_compose
    assert "backup_sqlite.py" in prod_compose
    assert "86400" in prod_compose

    ci_yml = (ROOT_DIR / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "fetch-depth: 0" in ci_yml
    assert "gitleaks/gitleaks-action" in ci_yml

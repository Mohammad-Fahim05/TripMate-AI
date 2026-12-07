"""Shared SQLite TTL cache and monthly API quota persistence helpers."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import inspect
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.models.entities import MonthlyApiQuotaModel, ProviderCacheEntryModel

logger = logging.getLogger("tripmate.providers.cache")


@dataclass(frozen=True)
class CachedPayload:
    """Cached upstream JSON payload with retrieval timestamp and freshness flag."""

    payload: Any
    retrieved_at: str
    is_expired: bool


def utc_iso_now() -> str:
    """Return current UTC ISO-8601 timestamp string."""
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def read_provider_cache(
    session_factory: sessionmaker[Session] | None,
    cache_key: str,
    *,
    allow_expired: bool = False,
) -> CachedPayload | None:
    """Read cached JSON payload from SQLite ``provider_cache_entries`` if present."""
    if session_factory is None:
        return None
    try:
        with session_factory() as db:
            if db.bind is None or not inspect(db.bind).has_table("provider_cache_entries"):
                return None
            row = db.get(ProviderCacheEntryModel, cache_key)
            if row is None:
                return None
            expires_at = row.expires_at
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=UTC)
            now = datetime.now(UTC)
            is_expired = expires_at < now
            if is_expired and not allow_expired:
                return None
            retrieved_at = row.retrieved_at
            if retrieved_at.tzinfo is None:
                retrieved_at = retrieved_at.replace(tzinfo=UTC)
            return CachedPayload(
                payload=json.loads(row.payload_json),
                retrieved_at=retrieved_at.isoformat().replace("+00:00", "Z"),
                is_expired=is_expired,
            )
    except (SQLAlchemyError, ValueError) as exc:
        logger.debug("provider_cache_read_failed", extra={"extra_fields": {"error": str(exc)}})
        return None


def write_provider_cache(
    session_factory: sessionmaker[Session] | None,
    *,
    cache_key: str,
    provider: str,
    payload: Any,
    ttl: timedelta,
) -> str:
    """Persist JSON-serializable upstream payload with explicit TTL in SQLite."""
    now = datetime.now(UTC)
    retrieved_iso = now.isoformat().replace("+00:00", "Z")
    if session_factory is None:
        return retrieved_iso
    try:
        serialized = json.dumps(payload, ensure_ascii=False, default=str)
        with session_factory() as db:
            if db.bind is None or not inspect(db.bind).has_table("provider_cache_entries"):
                return retrieved_iso
            existing = db.get(ProviderCacheEntryModel, cache_key)
            if existing is None:
                db.add(
                    ProviderCacheEntryModel(
                        cache_key=cache_key,
                        provider=provider,
                        payload_json=serialized,
                        retrieved_at=now,
                        expires_at=now + ttl,
                    )
                )
            else:
                existing.provider = provider
                existing.payload_json = serialized
                existing.retrieved_at = now
                existing.expires_at = now + ttl
            db.commit()
    except (SQLAlchemyError, TypeError, ValueError) as exc:
        logger.debug("provider_cache_write_failed", extra={"extra_fields": {"error": str(exc)}})
    return retrieved_iso


def get_monthly_quota_count(
    session_factory: sessionmaker[Session] | None,
    *,
    provider: str,
    year_month: str | None = None,
) -> int:
    """Read current monthly upstream API request count for ``provider``."""
    if session_factory is None:
        return 0
    ym = year_month or datetime.now(UTC).strftime("%Y-%m")
    quota_key = f"{provider}:{ym}"
    try:
        with session_factory() as db:
            if db.bind is None or not inspect(db.bind).has_table("monthly_api_quotas"):
                return 0
            row = db.get(MonthlyApiQuotaModel, quota_key)
            return int(row.request_count) if row is not None else 0
    except SQLAlchemyError:
        return 0


def increment_monthly_quota(
    session_factory: sessionmaker[Session] | None,
    *,
    provider: str,
    hard_limit: int,
    year_month: str | None = None,
) -> tuple[bool, int]:
    """Atomically check and increment monthly request count if under ``hard_limit``."""
    ym = year_month or datetime.now(UTC).strftime("%Y-%m")
    if session_factory is None:
        return True, 1
    quota_key = f"{provider}:{ym}"
    try:
        with session_factory() as db:
            if db.bind is None or not inspect(db.bind).has_table("monthly_api_quotas"):
                return True, 1
            row = db.get(MonthlyApiQuotaModel, quota_key)
            current = int(row.request_count) if row is not None else 0
            if current >= hard_limit:
                return False, current
            now = datetime.now(UTC)
            if row is None:
                row = MonthlyApiQuotaModel(
                    quota_key=quota_key,
                    provider=provider,
                    year_month=ym,
                    request_count=1,
                    updated_at=now,
                )
                db.add(row)
            else:
                row.request_count = current + 1
                row.updated_at = now
            db.commit()
            return True, int(row.request_count)
    except SQLAlchemyError as exc:
        logger.debug("monthly_quota_update_failed", extra={"extra_fields": {"error": str(exc)}})
        return True, 1

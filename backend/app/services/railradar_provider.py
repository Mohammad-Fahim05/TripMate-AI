"""Optional RailRadar live train schedule adapter with 24-hour SQLite cache and silent fallback."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import httpx
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.provider_health import acquire_outbound_slot, get_provider_health_registry
from app.models.entities import CachedRailScheduleModel

logger = logging.getLogger(__name__)

RAILRADAR_API_URL = "https://api.railradar.in/api/v1/trains/between"
RAILRADAR_CACHE_TTL_HOURS = 24
RAILRADAR_TIMEOUT_SECONDS = 12.0


@dataclass(frozen=True, slots=True)
class RailScheduleResult:
    """Resolved live or 24h-cached Indian Railways train duration between two cities."""

    train_number: str
    train_name: str
    duration_minutes: int
    source: Literal["live", "cache"]


def _parse_duration_minutes(raw_value: Any) -> int | None:
    """Parse integer minutes or 'HH:MM' / 'Xh Ym' duration formats safely."""
    if isinstance(raw_value, int) and not isinstance(raw_value, bool) and raw_value > 0:
        return raw_value
    if isinstance(raw_value, float) and raw_value > 0:
        return int(round(raw_value))
    if isinstance(raw_value, str):
        stripped = raw_value.strip()
        if stripped.isdigit() and int(stripped) > 0:
            return int(stripped)
        hhmm = re.match(r"^(\d{1,3}):(\d{1,2})$", stripped)
        if hhmm:
            hours, mins = int(hhmm.group(1)), int(hhmm.group(2))
            total = hours * 60 + mins
            return total if total > 0 else None
        hm_text = re.search(r"(\d+)\s*h(?:\s*(\d+)\s*m)?", stripped, re.IGNORECASE)
        if hm_text:
            hours = int(hm_text.group(1))
            mins = int(hm_text.group(2) or 0)
            total = hours * 60 + mins
            return total if total > 0 else None
    return None


class RailRadarProvider:
    """Fetches fastest live train schedule when RAILRADAR_API_KEY is set, else returns None."""

    def __init__(
        self,
        api_key: str | None = None,
        session_factory: sessionmaker[Session] | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        self._api_key = (api_key or "").strip() or None
        self._session_factory = session_factory
        self._http_client = http_client

    @property
    def is_configured(self) -> bool:
        """Whether an explicit RAILRADAR_API_KEY is available."""
        return self._api_key is not None

    def get_fastest_train(
        self,
        origin_city_id: str,
        destination_city_id: str,
        origin_name: str,
        destination_name: str,
    ) -> RailScheduleResult | None:
        """Return live or cached train duration; silently return None on unset key or failure."""
        if not self.is_configured:
            return None

        route_key = f"{origin_city_id}__{destination_city_id}"
        cached = self._read_cache(route_key)
        if cached is not None:
            return cached

        return self._fetch_and_cache(
            route_key=route_key,
            origin_city_id=origin_city_id,
            destination_city_id=destination_city_id,
            origin_name=origin_name,
            destination_name=destination_name,
        )

    def _read_cache(self, route_key: str) -> RailScheduleResult | None:
        if self._session_factory is None:
            return None
        try:
            with self._session_factory() as session:
                row = session.get(CachedRailScheduleModel, route_key)
                if row is None:
                    return None
                fetched_at = row.fetched_at
                if fetched_at.tzinfo is None:
                    fetched_at = fetched_at.replace(tzinfo=UTC)
                cutoff = datetime.now(UTC) - timedelta(hours=RAILRADAR_CACHE_TTL_HOURS)
                if fetched_at < cutoff:
                    return None
                return RailScheduleResult(
                    train_number=row.train_number,
                    train_name=row.train_name,
                    duration_minutes=row.duration_minutes,
                    source="cache",
                )
        except SQLAlchemyError as exc:
            logger.debug("RailRadar cache read failed for %s: %s", route_key, exc)
            return None

    def _write_cache(
        self,
        route_key: str,
        origin_city_id: str,
        destination_city_id: str,
        result: RailScheduleResult,
    ) -> None:
        if self._session_factory is None:
            return
        try:
            with self._session_factory() as session:
                existing = session.get(CachedRailScheduleModel, route_key)
                now = datetime.now(UTC)
                if existing is None:
                    session.add(
                        CachedRailScheduleModel(
                            route_key=route_key,
                            origin_city_id=origin_city_id,
                            destination_city_id=destination_city_id,
                            train_number=result.train_number,
                            train_name=result.train_name,
                            duration_minutes=result.duration_minutes,
                            fetched_at=now,
                        )
                    )
                else:
                    existing.train_number = result.train_number
                    existing.train_name = result.train_name
                    existing.duration_minutes = result.duration_minutes
                    existing.fetched_at = now
                session.commit()
        except SQLAlchemyError as exc:
            logger.debug("RailRadar cache write failed for %s: %s", route_key, exc)

    def _fetch_and_cache(
        self,
        route_key: str,
        origin_city_id: str,
        destination_city_id: str,
        origin_name: str,
        destination_name: str,
    ) -> RailScheduleResult | None:
        registry = get_provider_health_registry()
        headers = {
            "X-API-Key": self._api_key or "",
            "Authorization": f"Bearer {self._api_key or ''}",
            "Accept": "application/json",
            "User-Agent": "TripMateAI/1.0 (+https://github.com/tripmate-ai/tripmate)",
        }
        params = {"from": origin_name, "to": destination_name}

        try:
            with acquire_outbound_slot():
                if self._http_client is not None:
                    resp = self._http_client.get(
                        RAILRADAR_API_URL,
                        params=params,
                        headers=headers,
                        timeout=RAILRADAR_TIMEOUT_SECONDS,
                    )
                else:
                    with httpx.Client(timeout=RAILRADAR_TIMEOUT_SECONDS) as client:
                        resp = client.get(RAILRADAR_API_URL, params=params, headers=headers)
                resp.raise_for_status()
                payload = resp.json()
        except Exception as exc:
            registry.record_error("railradar", f"{type(exc).__name__}: {exc}")
            logger.info(
                "RailRadar lookup failed for %s -> %s, falling back to formula schedule: %s",
                origin_city_id,
                destination_city_id,
                exc,
            )
            return None

        parsed = self._extract_fastest_train(payload)
        if parsed is None:
            registry.record_error("railradar", "no_valid_trains_in_payload")
            return None

        registry.record_success("railradar")
        self._write_cache(route_key, origin_city_id, destination_city_id, parsed)
        return parsed

    @staticmethod
    def _extract_fastest_train(payload: Any) -> RailScheduleResult | None:
        candidates: list[dict[str, Any]] = []
        if isinstance(payload, list):
            candidates = [item for item in payload if isinstance(item, dict)]
        elif isinstance(payload, dict):
            raw_list = payload.get("trains") or payload.get("data") or []
            if isinstance(raw_list, list):
                candidates = [item for item in raw_list if isinstance(item, dict)]

        best: RailScheduleResult | None = None
        for item in candidates:
            duration = _parse_duration_minutes(
                item.get("duration_minutes")
                or item.get("durationMinutes")
                or item.get("duration")
                or item.get("travel_time")
            )
            if duration is None or duration <= 0:
                continue
            train_number = str(
                item.get("train_number")
                or item.get("trainNo")
                or item.get("number")
                or "EXPRESS"
            ).strip()
            train_name = str(
                item.get("train_name")
                or item.get("trainName")
                or item.get("name")
                or "Express Train"
            ).strip()
            candidate = RailScheduleResult(
                train_number=train_number,
                train_name=train_name,
                duration_minutes=duration,
                source="live",
            )
            if best is None or candidate.duration_minutes < best.duration_minutes:
                best = candidate
        return best

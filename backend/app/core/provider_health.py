"""Thread-safe provider health tracker and global outbound concurrency cap."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from app.core.logging import redact_secrets

ProviderKey = Literal[
    "gemini",
    "serpapi_flights",
    "serpapi_hotels",
    "geoapify",
    "open_meteo",
]

PROVIDER_KEYS: tuple[ProviderKey, ...] = (
    "gemini",
    "serpapi_flights",
    "serpapi_hotels",
    "geoapify",
    "open_meteo",
)

# Cap concurrent outbound HTTP requests to upstream travel/geo/weather APIs at 3.
GLOBAL_OUTBOUND_SEMAPHORE = asyncio.Semaphore(3)
GLOBAL_OUTBOUND_SYNC_SEMAPHORE = threading.BoundedSemaphore(3)


@contextmanager
def acquire_outbound_slot() -> Iterator[None]:
    """Acquire one of 3 global outbound HTTP slots for synchronous HTTP clients."""
    with GLOBAL_OUTBOUND_SYNC_SEMAPHORE:
        yield


@asynccontextmanager
async def acquire_async_outbound_slot() -> AsyncIterator[None]:
    """Acquire one of 3 global outbound HTTP slots for async callers."""
    async with GLOBAL_OUTBOUND_SEMAPHORE:
        yield


@dataclass
class _ProviderRecord:
    status: Literal["ok", "degraded", "idle"] = "idle"
    last_success_at: str = "not_called_yet"
    last_error: str | None = None


class ProviderHealthRegistry:
    """In-memory thread-safe status and last_success_at tracker for external APIs."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._records: dict[ProviderKey, _ProviderRecord] = {
            key: _ProviderRecord() for key in PROVIDER_KEYS
        }

    def record_success(self, provider: ProviderKey) -> str:
        """Record a successful upstream API response timestamp in UTC ISO-8601 format."""
        ts = datetime.now(UTC).isoformat().replace("+00:00", "Z")
        with self._lock:
            rec = self._records[provider]
            rec.status = "ok"
            rec.last_success_at = ts
            rec.last_error = None
        return ts

    def record_error(self, provider: ProviderKey, reason: str) -> None:
        """Mark provider as degraded on timeout/429/5xx while keeping prior last_success_at."""
        cleaned = redact_secrets(reason.strip())[:240] if reason else "upstream_error"
        with self._lock:
            rec = self._records[provider]
            rec.status = "degraded"
            rec.last_error = cleaned

    def snapshot(self) -> dict[str, dict[str, str | None]]:
        """Return JSON-serializable status map for /api/v1/health."""
        with self._lock:
            return {
                key: {
                    "status": rec.status,
                    "last_success_at": rec.last_success_at,
                    "last_error": rec.last_error,
                }
                for key, rec in self._records.items()
            }

    def reset(self) -> None:
        """Reset all provider timestamps to not_called_yet (for deterministic tests)."""
        with self._lock:
            self._records = {key: _ProviderRecord() for key in PROVIDER_KEYS}


_GLOBAL_HEALTH_REGISTRY = ProviderHealthRegistry()


def get_provider_health_registry() -> ProviderHealthRegistry:
    """Return the process-wide ProviderHealthRegistry singleton."""
    return _GLOBAL_HEALTH_REGISTRY

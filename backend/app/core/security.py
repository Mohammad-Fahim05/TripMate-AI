"""Cryptographic token helpers and per-session sliding-window rate limiter."""

import hashlib
import hmac
import math
import secrets
import threading
import time
from collections import deque
from datetime import UTC, datetime


def hash_session_token(raw_token: str) -> str:
    """Return SHA-256 hex digest of a raw session cookie token."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_random_token() -> str:
    """Generate a URL-safe 256-bit random token."""
    return secrets.token_urlsafe(32)


def constant_time_equals(expected: str, provided: str) -> bool:
    """Compare two secrets in constant time."""
    return hmac.compare_digest(expected.encode("utf-8"), provided.encode("utf-8"))


def ensure_utc(dt: datetime) -> datetime:
    """Normalize naive SQLite datetimes to timezone-aware UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


class SlidingWindowRateLimiter:
    """Thread-safe in-memory per-session / per-client sliding-window rate limiter."""

    def __init__(self, max_requests: int, window_seconds: int) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}

    def allow(self, key: str) -> tuple[bool, int]:
        """Record request if within budget; return (allowed, retry_after_seconds)."""
        now = time.monotonic()
        cutoff = now - self.window_seconds

        with self._lock:
            bucket = self._buckets.setdefault(key, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= self.max_requests:
                retry_after = max(1, math.ceil(self.window_seconds - (now - bucket[0])))
                return False, retry_after

            bucket.append(now)
            return True, 0

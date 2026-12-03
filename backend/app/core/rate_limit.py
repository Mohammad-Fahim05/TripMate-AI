"""Client IP extraction and per-IP sliding-window rate limiting helpers."""

from starlette.requests import Request

from app.core.security import SlidingWindowRateLimiter

__all__ = ["SlidingWindowRateLimiter", "extract_client_ip"]


def extract_client_ip(request: Request) -> str:
    """Resolve originating client IP behind Nginx reverse proxy headers."""
    real_ip = request.headers.get("X-Real-IP", "").strip()
    if real_ip:
        return real_ip

    forwarded_for = request.headers.get("X-Forwarded-For", "").strip()
    if forwarded_for:
        first_hop = forwarded_for.split(",")[0].strip()
        if first_hop:
            return first_hop

    if request.client is not None and request.client.host:
        return request.client.host
    return "unknown"

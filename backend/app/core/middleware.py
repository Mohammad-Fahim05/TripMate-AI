"""HTTP middlewares for request IDs, max request size, CSRF validation, and rate limiting."""

import logging
import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp

from app.core.config import Settings
from app.core.logging import request_id_ctx
from app.core.rate_limit import SlidingWindowRateLimiter, extract_client_ip
from app.core.security import constant_time_equals, hash_session_token
from app.models.entities import SessionModel

logger = logging.getLogger("tripmate.http")

REQUEST_ID_HEADER = "X-Request-ID"
MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def _json_security_error(
    *,
    status_code: int,
    code: str,
    message: str,
    request_id: str | None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    merged_headers = dict(headers or {})
    if request_id:
        merged_headers[REQUEST_ID_HEADER] = request_id
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "code": code,
                "message": message,
                "request_id": request_id,
            }
        },
        headers=merged_headers,
    )


class RequestIDMiddleware(BaseHTTPMiddleware):
    """Attach a correlation request_id to every request, log, and response."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        incoming_id = request.headers.get(REQUEST_ID_HEADER, "").strip()
        request_id = incoming_id if incoming_id else str(uuid.uuid4())

        request.state.request_id = request_id
        token = request_id_ctx.set(request_id)
        started_at = time.perf_counter()

        try:
            response = await call_next(request)
        except Exception:
            duration_ms = round((time.perf_counter() - started_at) * 1000, 2)
            logger.error(
                "request_failed",
                extra={
                    "extra_fields": {
                        "method": request.method,
                        "path": request.url.path,
                        "duration_ms": duration_ms,
                    }
                },
            )
            raise
        finally:
            request_id_ctx.reset(token)

        duration_ms = round((time.perf_counter() - started_at) * 1000, 2)
        response.headers[REQUEST_ID_HEADER] = request_id

        log_token = request_id_ctx.set(request_id)
        try:
            logger.info(
                "request_completed",
                extra={
                    "extra_fields": {
                        "method": request.method,
                        "path": request.url.path,
                        "status_code": response.status_code,
                        "duration_ms": duration_ms,
                    }
                },
            )
        finally:
            request_id_ctx.reset(log_token)

        return response


class MaxRequestSizeMiddleware(BaseHTTPMiddleware):
    """Reject requests whose body exceeds the configured byte limit."""

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        super().__init__(app)
        self.max_bytes = max_bytes

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        request_id: str | None = getattr(request.state, "request_id", None)
        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                if int(content_length) > self.max_bytes:
                    return _json_security_error(
                        status_code=413,
                        code="payload_too_large",
                        message=f"Request body exceeds maximum size of {self.max_bytes} bytes.",
                        request_id=request_id,
                    )
            except ValueError:
                return _json_security_error(
                    status_code=400,
                    code="invalid_content_length",
                    message="Invalid Content-Length header.",
                    request_id=request_id,
                )

        if request.method in MUTATING_METHODS:
            body = await request.body()
            if len(body) > self.max_bytes:
                return _json_security_error(
                    status_code=413,
                    code="payload_too_large",
                    message=f"Request body exceeds maximum size of {self.max_bytes} bytes.",
                    request_id=request_id,
                )

        return await call_next(request)


class CSRFMiddleware(BaseHTTPMiddleware):
    """Enforce CSRF token validation on all mutating HTTP methods."""

    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        super().__init__(app)
        self.settings = settings

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.method not in MUTATING_METHODS:
            return await call_next(request)

        request_id: str | None = getattr(request.state, "request_id", None)
        header_token = request.headers.get(self.settings.csrf_header_name, "").strip()
        cookie_csrf = request.cookies.get(self.settings.csrf_cookie_name, "").strip()

        if (
            not header_token
            or not cookie_csrf
            or not constant_time_equals(cookie_csrf, header_token)
        ):
            return _json_security_error(
                status_code=403,
                code="csrf_validation_failed",
                message="Missing or invalid CSRF token.",
                request_id=request_id,
            )

        raw_session_token = request.cookies.get(self.settings.session_cookie_name)
        session_factory = getattr(request.app.state, "session_factory", None)
        if raw_session_token and session_factory is not None:
            db = session_factory()
            try:
                token_hash = hash_session_token(raw_session_token)
                session_row = (
                    db.query(SessionModel)
                    .filter(SessionModel.token_hash == token_hash)
                    .one_or_none()
                )
                if session_row is not None and not constant_time_equals(
                    session_row.csrf_token, header_token
                ):
                    return _json_security_error(
                        status_code=403,
                        code="csrf_validation_failed",
                        message="CSRF token does not match active session.",
                        request_id=request_id,
                    )
            finally:
                db.close()

        return await call_next(request)


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Enforce per-session and per-IP creation request rate limits."""

    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        super().__init__(app)
        self.settings = settings

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.url.path == "/api/v1/health":
            return await call_next(request)

        request_id: str | None = getattr(request.state, "request_id", None)
        client_ip = extract_client_ip(request)

        # Enforce IP-level limit on session/plan creation so new cookies cannot bypass limits
        ip_limiter: SlidingWindowRateLimiter | None = getattr(
            request.app.state, "ip_rate_limiter", None
        )
        if (
            ip_limiter is not None
            and request.method == "POST"
            and request.url.path in {"/api/v1/sessions", "/api/v1/plans"}
        ):
            ip_allowed, ip_retry_after = ip_limiter.allow(f"ip:{client_ip}")
            if not ip_allowed:
                return _json_security_error(
                    status_code=429,
                    code="rate_limit_exceeded",
                    message="Too many requests from this IP address. Please retry shortly.",
                    request_id=request_id,
                    headers={"Retry-After": str(ip_retry_after)},
                )

        limiter: SlidingWindowRateLimiter | None = getattr(request.app.state, "rate_limiter", None)
        if limiter is None:
            return await call_next(request)

        raw_session = request.cookies.get(self.settings.session_cookie_name)
        if raw_session:
            rate_key = f"session:{hash_session_token(raw_session)}"
        else:
            rate_key = f"ip:{client_ip}"

        allowed, retry_after = limiter.allow(rate_key)
        if not allowed:
            return _json_security_error(
                status_code=429,
                code="rate_limit_exceeded",
                message="Too many requests for this session. Please retry shortly.",
                request_id=request_id,
                headers={"Retry-After": str(retry_after)},
            )

        return await call_next(request)

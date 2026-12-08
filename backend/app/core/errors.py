"""Global exception handlers returning structured JSON error payloads."""

import logging
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import request_id_ctx
from app.core.middleware import REQUEST_ID_HEADER

logger = logging.getLogger("tripmate.errors")


class CityNotFoundError(ValueError):
    """Raised when a requested destination or origin city cannot be resolved."""


def _resolve_request_id(request: Request) -> str | None:
    state_id = getattr(request.state, "request_id", None)
    if isinstance(state_id, str) and state_id:
        return state_id
    return request_id_ctx.get()


def _error_response(
    *,
    status_code: int,
    code: str,
    message: str,
    request_id: str | None,
    details: Any = None,
) -> JSONResponse:
    error_body: dict[str, Any] = {
        "code": code,
        "message": message,
        "request_id": request_id,
    }
    if details is not None:
        error_body["details"] = details

    headers = {REQUEST_ID_HEADER: request_id} if request_id else {}
    return JSONResponse(
        status_code=status_code,
        content={"error": error_body},
        headers=headers,
    )


async def http_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Handle FastAPI and Starlette HTTP exceptions with structured JSON."""
    request_id = _resolve_request_id(request)
    if isinstance(exc, StarletteHTTPException):
        code = f"http_{exc.status_code}"
        message = str(exc.detail)
        details: Any = None
        if isinstance(exc.detail, dict):
            code = str(exc.detail.get("code") or code)
            message = str(exc.detail.get("message") or message)
            extra_details = {k: v for k, v in exc.detail.items() if k not in {"code", "message"}}
            details = extra_details if extra_details else None

        logger.warning(
            "http_exception",
            extra={
                "extra_fields": {
                    "status_code": exc.status_code,
                    "path": request.url.path,
                    "detail": message,
                }
            },
        )
        return _error_response(
            status_code=exc.status_code,
            code=code,
            message=message,
            request_id=request_id,
            details=details,
        )
    return await unhandled_exception_handler(request, exc)


async def validation_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Handle Pydantic / FastAPI request validation errors."""
    request_id = _resolve_request_id(request)
    details: Any = exc.errors() if isinstance(exc, RequestValidationError) else None
    logger.warning(
        "validation_error",
        extra={"extra_fields": {"path": request.url.path, "details": details}},
    )
    return _error_response(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        code="validation_error",
        message="Request validation failed.",
        request_id=request_id,
        details=details,
    )


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Catch all unhandled exceptions without leaking internal tracebacks."""
    request_id = _resolve_request_id(request)
    logger.exception(
        "unhandled_exception",
        exc_info=exc,
        extra={"extra_fields": {"path": request.url.path}},
    )
    return _error_response(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        code="internal_server_error",
        message="An unexpected internal error occurred.",
        request_id=request_id,
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Attach all global exception handlers to the FastAPI application."""
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.add_exception_handler(Exception, unhandled_exception_handler)

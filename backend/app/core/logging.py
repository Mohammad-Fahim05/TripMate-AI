"""Structured JSON logging with automatic request_id correlation."""

import contextvars
import json
import logging
import re
import sys
from datetime import UTC, datetime
from typing import Any

request_id_ctx: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "request_id", default=None
)


# Provider URLs carry credentials as query params (SerpApi ``api_key``, Geoapify ``apiKey``);
# httpx error messages and request logs include the full URL.
_SECRET_QUERY_PARAM = re.compile(
    r"(?i)\b(api_?key|access_token|token|key)=([^&\s'\"\\]+)"
)


def redact_secrets(text: str) -> str:
    """Mask credential query-string values such as ``api_key=...`` in free text."""
    return _SECRET_QUERY_PARAM.sub(r"\1=[REDACTED]", text)


class RequestIDFilter(logging.Filter):
    """Attach the active request_id to each LogRecord at emit time."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "request_id"):
            record.request_id = request_id_ctx.get()
        return True


class JsonLogFormatter(logging.Formatter):
    """Format log records as single-line JSON objects."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": getattr(record, "request_id", None) or request_id_ctx.get(),
        }

        extra_fields = getattr(record, "extra_fields", None)
        if isinstance(extra_fields, dict):
            payload.update(extra_fields)

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)

        return redact_secrets(json.dumps(payload, default=str))


def configure_logging(log_level: str = "INFO") -> None:
    """Configure root logger to emit structured JSON logs to stdout."""
    level = getattr(logging, log_level.upper(), logging.INFO)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonLogFormatter())
    handler.addFilter(RequestIDFilter())

    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.addFilter(RequestIDFilter())
    root_logger.addHandler(handler)
    root_logger.setLevel(level)

    # httpx/httpcore log every request URL at INFO, credentials included; keep warnings only.
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(max(level, logging.WARNING))

    for logger_name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        uv_logger = logging.getLogger(logger_name)
        uv_logger.handlers.clear()
        uv_logger.propagate = True

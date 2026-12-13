"""Pydantic v2 schemas for user authentication endpoints."""

from __future__ import annotations

import re
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _normalize_email(raw: str) -> str:
    cleaned = raw.strip().lower()
    if not cleaned or len(cleaned) > 320 or not _EMAIL_RE.match(cleaned):
        raise ValueError("Please enter a valid email address.")
    return cleaned


class SignupRequest(BaseModel):
    """Account registration payload validated strictly without exposing secrets."""

    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(min_length=1, max_length=120)
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("full_name")
    @classmethod
    def validate_full_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Full name cannot be empty.")
        return cleaned

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        return _normalize_email(value)

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: str) -> str:
        if len(value.strip()) < 8:
            raise ValueError("Password must be at least 8 non-whitespace characters.")
        return value


class LoginRequest(BaseModel):
    """Account login payload."""

    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        return _normalize_email(value)


class UserPublic(BaseModel):
    """Public user profile returned by auth endpoints (never includes password hash)."""

    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: str
    email: str
    full_name: str
    created_at: datetime


class AuthAnonymousResponse(BaseModel):
    """Clean 200 response returned by GET /api/v1/auth/me when signed out."""

    model_config = ConfigDict(extra="forbid")

    user: None = None

"""Password hashing, HS256 JWT management, and account authentication service."""

from __future__ import annotations

import hashlib
import logging
import uuid
from datetime import UTC, datetime, timedelta

import jwt
from fastapi import Depends, HTTPException, Request, Response, status
from pwdlib import PasswordHash
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models.entities import UserModel, utc_now

logger = logging.getLogger("tripmate.auth")

_PASSWORD_HASHER = PasswordHash.recommended()
_DUMMY_PASSWORD_HASH = _PASSWORD_HASHER.hash("tripmate-constant-time-dummy-secret")


def _resolve_jwt_signing_key(settings: Settings) -> str:
    """Return configured production SECRET_KEY or a >=256-bit dev fallback key."""
    configured = settings.secret_key.strip()
    if configured:
        return configured
    # Non-production environments allow empty SECRET_KEY; derive a >=256-bit HMAC key
    # per DB path so HS256 signing never warns about short keys.
    return hashlib.sha256(f"tripmate-dev-jwt:{settings.db_path}".encode()).hexdigest()


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using pwdlib's recommended Argon2id hasher."""
    return _PASSWORD_HASHER.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored Argon2 hash safely."""
    try:
        return bool(_PASSWORD_HASHER.verify(plain_password, password_hash))
    except Exception:
        return False


def create_access_token(*, user_id: str, settings: Settings) -> str:
    """Sign an HS256 JWT carrying subject and 7-day UTC expiration."""
    now = datetime.now(UTC)
    exp = now + timedelta(days=settings.auth_token_ttl_days)
    payload = {
        "sub": user_id,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    return str(jwt.encode(payload, _resolve_jwt_signing_key(settings), algorithm="HS256"))


def decode_access_token(token: str, settings: Settings) -> str | None:
    """Decode and validate an HS256 JWT, returning subject user_id or None."""
    try:
        payload = jwt.decode(
            token,
            _resolve_jwt_signing_key(settings),
            algorithms=["HS256"],
            options={"require": ["sub", "exp"]},
        )
    except jwt.InvalidTokenError:
        return None
    sub = payload.get("sub")
    return str(sub) if isinstance(sub, str) and sub.strip() else None


def register_user(
    db: Session,
    *,
    full_name: str,
    email: str,
    password: str,
) -> UserModel:
    """Create a new user account with Argon2 password hashing, enforcing unique emails."""
    normalized_email = email.strip().lower()
    existing = db.query(UserModel).filter(UserModel.email == normalized_email).one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "email_already_registered",
                "message": "An account with this email address already exists.",
            },
        )

    user = UserModel(
        id=str(uuid.uuid4()),
        email=normalized_email,
        full_name=full_name.strip(),
        password_hash=hash_password(password),
        created_at=utc_now(),
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "email_already_registered",
                "message": "An account with this email address already exists.",
            },
        ) from exc
    db.refresh(user)
    logger.info("user_registered", extra={"extra_fields": {"user_id": user.id}})
    return user


def authenticate_user(db: Session, *, email: str, password: str) -> UserModel:
    """Authenticate email + password with constant-time dummy verification on misses."""
    normalized_email = email.strip().lower()
    user = db.query(UserModel).filter(UserModel.email == normalized_email).one_or_none()
    if user is None:
        verify_password(password, _DUMMY_PASSWORD_HASH)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "code": "invalid_credentials",
                "message": "Invalid email or password.",
            },
        )

    if not verify_password(password, user.password_hash):
        logger.warning("user_login_failed", extra={"extra_fields": {"user_id": user.id}})
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "code": "invalid_credentials",
                "message": "Invalid email or password.",
            },
        )
    logger.info("user_logged_in", extra={"extra_fields": {"user_id": user.id}})
    return user


def get_optional_current_user(
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> UserModel | None:
    """Return authenticated UserModel from HttpOnly auth cookie, or None when anonymous."""
    token = request.cookies.get(settings.auth_cookie_name)
    if not token:
        return None
    user_id = decode_access_token(token, settings)
    if not user_id:
        return None
    return db.query(UserModel).filter(UserModel.id == user_id).one_or_none()


def set_auth_cookie(response: Response, *, token: str, settings: Settings) -> None:
    """Set HttpOnly SameSite=Lax JWT auth cookie respecting COOKIE_SECURE."""
    response.set_cookie(
        key=settings.auth_cookie_name,
        value=token,
        httponly=True,
        samesite="lax",
        secure=settings.effective_cookie_secure,
        max_age=settings.auth_token_ttl_days * 86_400,
        path="/",
    )


def clear_auth_cookie(response: Response, *, settings: Settings) -> None:
    """Expire the HttpOnly JWT auth cookie immediately."""
    response.set_cookie(
        key=settings.auth_cookie_name,
        value="",
        httponly=True,
        samesite="lax",
        secure=settings.effective_cookie_secure,
        max_age=0,
        expires=0,
        path="/",
    )

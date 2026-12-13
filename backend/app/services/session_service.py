"""Session management, ownership checks, and startup stale-job recovery."""

import json
import logging
import uuid
from dataclasses import dataclass
from datetime import timedelta

from fastapi import Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.security import ensure_utc, generate_random_token, hash_session_token
from app.db.session import get_db
from app.models.entities import (
    AgentEventModel,
    PlanningJobModel,
    SessionModel,
    TripPlanModel,
    UserModel,
    utc_now,
)
from app.services.auth_service import get_optional_current_user

logger = logging.getLogger("tripmate.sessions")


@dataclass(frozen=True)
class ActorScope:
    """Resolved request identity across optional browser session cookie and account JWT."""

    session: SessionModel | None
    user: UserModel | None
    accessible_session_ids: tuple[str, ...]

    @property
    def session_id(self) -> str | None:
        return self.session.id if self.session is not None else None

    @property
    def user_id(self) -> str | None:
        return self.user.id if self.user is not None else None


def set_session_cookies(
    response: Response,
    *,
    session_row: SessionModel,
    raw_token: str,
    settings: Settings,
) -> None:
    """Attach session HttpOnly cookie and double-submit CSRF cookie to response."""
    max_age = settings.session_ttl_hours * 3600
    cookie_secure = settings.effective_cookie_secure
    response.set_cookie(
        key=settings.session_cookie_name,
        value=raw_token,
        httponly=True,
        samesite="lax",
        secure=cookie_secure,
        max_age=max_age,
        path="/",
    )
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=session_row.csrf_token,
        httponly=False,
        samesite="lax",
        secure=cookie_secure,
        max_age=max_age,
        path="/",
    )


def clear_session_cookie(response: Response, *, settings: Settings) -> None:
    """Expire the HttpOnly session cookie on logout or session deletion."""
    response.set_cookie(
        key=settings.session_cookie_name,
        value="",
        httponly=True,
        samesite="lax",
        secure=settings.effective_cookie_secure,
        max_age=0,
        expires=0,
        path="/",
    )


def create_anonymous_session(
    db: Session,
    settings: Settings,
    *,
    user_id: str | None = None,
) -> tuple[SessionModel, str]:
    """Create a new browser session (anonymous or user-linked) storing hashed token."""
    raw_token = generate_random_token()
    csrf_token = generate_random_token()
    now = utc_now()
    expires_at = now + timedelta(hours=settings.session_ttl_hours)

    session_row = SessionModel(
        id=str(uuid.uuid4()),
        user_id=user_id,
        token_hash=hash_session_token(raw_token),
        csrf_token=csrf_token,
        created_at=now,
        updated_at=now,
        last_seen_at=now,
        expires_at=expires_at,
    )
    db.add(session_row)
    db.commit()
    db.refresh(session_row)
    return session_row, raw_token


def get_optional_session(
    request: Request,
    db: Session,
    settings: Settings,
) -> SessionModel | None:
    """Resolve active browser session if cookie exists and has not expired."""
    raw_token = request.cookies.get(settings.session_cookie_name)
    if not raw_token:
        return None
    token_hash = hash_session_token(raw_token)
    session_row = db.query(SessionModel).filter(SessionModel.token_hash == token_hash).one_or_none()
    if session_row is None:
        return None
    now = utc_now()
    if ensure_utc(session_row.expires_at) <= now:
        return None
    session_row.last_seen_at = now
    db.commit()
    return session_row


def link_session_to_user_on_auth(
    *,
    db: Session,
    response: Response,
    active_session: SessionModel | None,
    user: UserModel,
    settings: Settings,
) -> SessionModel:
    """Claim current anonymous session or issue a fresh user session when switching users."""
    if active_session is not None and active_session.user_id is None:
        active_session.user_id = user.id
        db.commit()
        db.refresh(active_session)
        return active_session

    if active_session is not None and active_session.user_id == user.id:
        return active_session

    fresh_session, raw_token = create_anonymous_session(db, settings, user_id=user.id)
    set_session_cookies(response, session_row=fresh_session, raw_token=raw_token, settings=settings)
    return fresh_session


def get_current_session(
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> SessionModel:
    """Resolve and validate the active HttpOnly session cookie."""
    raw_token = request.cookies.get(settings.session_cookie_name)
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing session cookie.",
        )

    token_hash = hash_session_token(raw_token)
    session_row = db.query(SessionModel).filter(SessionModel.token_hash == token_hash).one_or_none()
    if session_row is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid session.",
        )

    now = utc_now()
    if ensure_utc(session_row.expires_at) <= now:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session has expired.",
        )

    session_row.last_seen_at = now
    db.commit()
    return session_row


def get_actor_scope(
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
    current_user: UserModel | None = Depends(get_optional_current_user),  # noqa: B008
) -> ActorScope:
    """Resolve anonymous session and/or logged-in user and compute accessible sessions."""
    session_row = get_optional_session(request, db=db, settings=settings)
    if session_row is None and current_user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing session cookie.",
        )

    accessible_ids: list[str] = []
    seen: set[str] = set()
    if current_user is not None:
        user_sessions = (
            db.query(SessionModel.id)
            .filter(SessionModel.user_id == current_user.id)
            .order_by(SessionModel.created_at.desc())
            .all()
        )
        for (sid,) in user_sessions:
            if sid not in seen:
                seen.add(sid)
                accessible_ids.append(sid)

    if (
        session_row is not None
        and (
            current_user is None
            or session_row.user_id is None
            or session_row.user_id == current_user.id
        )
        and session_row.id not in seen
    ):
        seen.add(session_row.id)
        accessible_ids.append(session_row.id)

    return ActorScope(
        session=session_row,
        user=current_user,
        accessible_session_ids=tuple(accessible_ids),
    )


def get_or_create_plan_session(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
    current_user: UserModel | None = Depends(get_optional_current_user),  # noqa: B008
) -> SessionModel:
    """Resolve valid browser session or mint a user-linked session when signed in."""
    active_session = get_optional_session(request, db=db, settings=settings)
    if current_user is not None:
        if active_session is not None and active_session.user_id is None:
            active_session.user_id = current_user.id
            db.commit()
            db.refresh(active_session)
            return active_session
        if active_session is not None and active_session.user_id == current_user.id:
            return active_session
        fresh_session, raw_token = create_anonymous_session(
            db, settings, user_id=current_user.id
        )
        set_session_cookies(
            response, session_row=fresh_session, raw_token=raw_token, settings=settings
        )
        return fresh_session

    if active_session is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing session cookie.",
        )
    return active_session


def delete_session_and_data(db: Session, session_row: SessionModel) -> None:
    """Permanently delete a session and all its plans, agent events, and planning jobs."""
    session_id = session_row.id
    db.query(TripPlanModel).filter(TripPlanModel.session_id == session_id).delete(
        synchronize_session=False
    )
    db.query(AgentEventModel).filter(AgentEventModel.session_id == session_id).delete(
        synchronize_session=False
    )
    db.query(PlanningJobModel).filter(PlanningJobModel.session_id == session_id).delete(
        synchronize_session=False
    )
    db.query(SessionModel).filter(SessionModel.id == session_id).delete(
        synchronize_session=False
    )
    db.commit()
    logger.info("session_data_deleted", extra={"extra_fields": {"session_id": session_id}})


def _is_owned_by_actor(
    *,
    owner_session: SessionModel,
    session_id: str | None,
    user_id: str | None,
) -> bool:
    session_matches = (
        session_id is not None
        and owner_session.id == session_id
        and (user_id is None or owner_session.user_id in (None, user_id))
    )
    user_matches = user_id is not None and owner_session.user_id == user_id
    return bool(session_matches or user_matches)


def get_owned_job(
    db: Session,
    job_id: str,
    session_id: str | None,
    *,
    user_id: str | None = None,
) -> PlanningJobModel:
    """Fetch a planning job and enforce strict session and account ownership."""
    job = db.query(PlanningJobModel).filter(PlanningJobModel.id == job_id).one_or_none()
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Planning job '{job_id}' not found.",
        )
    if not _is_owned_by_actor(owner_session=job.session, session_id=session_id, user_id=user_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: job belongs to a different session.",
        )
    return job


def get_owned_plan(
    db: Session,
    plan_id: str,
    session_id: str | None,
    *,
    user_id: str | None = None,
) -> TripPlanModel:
    """Fetch a trip plan and enforce strict session and account ownership."""
    plan = db.query(TripPlanModel).filter(TripPlanModel.id == plan_id).one_or_none()
    if plan is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Trip plan '{plan_id}' not found.",
        )
    if not _is_owned_by_actor(owner_session=plan.session, session_id=session_id, user_id=user_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: plan belongs to a different session.",
        )
    return plan


def recover_stale_jobs(session_factory: sessionmaker[Session]) -> int:
    """Mark any interrupted pending/running planning jobs as failed on startup."""
    db = session_factory()
    try:
        stale_jobs = (
            db.query(PlanningJobModel)
            .filter(PlanningJobModel.status.in_(["pending", "running"]))
            .all()
        )
        if not stale_jobs:
            return 0

        now = utc_now()
        for job in stale_jobs:
            previous_status = job.status
            job.status = "failed"
            job.current_step = "recovered_on_startup"
            job.error_message = "Job interrupted by server restart and recovered on startup."
            job.completed_at = now
            job.updated_at = now

            db.add(
                AgentEventModel(
                    id=str(uuid.uuid4()),
                    session_id=job.session_id,
                    job_id=job.id,
                    agent_name="system_recovery",
                    step_status="error",
                    attempt=1,
                    duration_ms=0,
                    guardrail_violations_json="[]",
                    metadata_json=json.dumps({"previous_status": previous_status}),
                    created_at=now,
                )
            )

        db.commit()
        logger.warning(
            "stale_jobs_recovered",
            extra={"extra_fields": {"recovered_count": len(stale_jobs)}},
        )
        return len(stale_jobs)
    finally:
        db.close()

"""Session management, ownership checks, and startup stale-job recovery."""

import json
import logging
import uuid
from datetime import timedelta

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.security import ensure_utc, generate_random_token, hash_session_token
from app.db.session import get_db
from app.models.entities import (
    AgentEventModel,
    PlanningJobModel,
    SessionModel,
    TripPlanModel,
    utc_now,
)

logger = logging.getLogger("tripmate.sessions")


def create_anonymous_session(db: Session, settings: Settings) -> tuple[SessionModel, str]:
    """Create a new anonymous session storing only the SHA-256 hash of its token."""
    raw_token = generate_random_token()
    csrf_token = generate_random_token()
    now = utc_now()
    expires_at = now + timedelta(hours=settings.session_ttl_hours)

    session_row = SessionModel(
        id=str(uuid.uuid4()),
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


def get_owned_job(db: Session, job_id: str, session_id: str) -> PlanningJobModel:
    """Fetch a planning job and enforce strict cross-session ownership."""
    job = db.query(PlanningJobModel).filter(PlanningJobModel.id == job_id).one_or_none()
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Planning job '{job_id}' not found.",
        )
    if job.session_id != session_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: job belongs to a different session.",
        )
    return job


def get_owned_plan(db: Session, plan_id: str, session_id: str) -> TripPlanModel:
    """Fetch a trip plan and enforce strict cross-session ownership."""
    plan = db.query(TripPlanModel).filter(TripPlanModel.id == plan_id).one_or_none()
    if plan is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Trip plan '{plan_id}' not found.",
        )
    if plan.session_id != session_id:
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

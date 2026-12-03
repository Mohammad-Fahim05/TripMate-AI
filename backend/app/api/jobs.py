"""Session-scoped planning job endpoints."""

import json
import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.entities import AgentEventModel, PlanningJobModel, SessionModel, utc_now
from app.schemas.plans import AgentEventItem
from app.schemas.session import (
    PlanningJobCreateRequest,
    PlanningJobResponse,
    PlanningJobUpdateRequest,
)
from app.services.session_service import get_current_session, get_owned_job

router = APIRouter(prefix="/api/v1/jobs", tags=["jobs"])


def _to_response(job: PlanningJobModel, db: Session) -> PlanningJobResponse:
    meta = json.loads(job.progress_metadata_json or "{}")
    plan_id = meta.get("plan_id") if isinstance(meta, dict) else None
    event_rows = (
        db.query(AgentEventModel)
        .filter(AgentEventModel.job_id == job.id)
        .order_by(AgentEventModel.created_at.asc())
        .all()
    )
    events = [
        AgentEventItem(
            id=e.id,
            agent_name=e.agent_name,
            step_status=e.step_status,
            attempt=e.attempt,
            duration_ms=e.duration_ms,
            guardrail_violations=list(json.loads(e.guardrail_violations_json)),
            metadata=dict(json.loads(e.metadata_json)),
            created_at=e.created_at,
        )
        for e in event_rows
    ]
    return PlanningJobResponse(
        id=job.id,
        session_id=job.session_id,
        status=job.status,
        progress_percent=job.progress_percent,
        current_step=job.current_step,
        plan_id=str(plan_id) if isinstance(plan_id, str) else None,
        error_message=job.error_message,
        events=events,
        created_at=job.created_at,
        updated_at=job.updated_at,
        started_at=job.started_at,
        completed_at=job.completed_at,
    )


@router.post(
    "",
    response_model=PlanningJobResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a session-scoped planning job",
)
def create_planning_job(
    payload: PlanningJobCreateRequest,
    db: Session = Depends(get_db),  # noqa: B008
    current_session: SessionModel = Depends(get_current_session),  # noqa: B008
) -> PlanningJobResponse:
    """Create a pending planning job owned by the current anonymous session."""
    now = utc_now()
    job = PlanningJobModel(
        id=str(uuid.uuid4()),
        session_id=current_session.id,
        status="pending",
        progress_percent=0,
        current_step="queued",
        progress_metadata_json="{}",
        request_payload_json=json.dumps(payload.request_payload),
        created_at=now,
        updated_at=now,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return _to_response(job, db)


@router.get("/{job_id}", response_model=PlanningJobResponse, summary="Get planning job")
def read_planning_job(
    job_id: str,
    db: Session = Depends(get_db),  # noqa: B008
    current_session: SessionModel = Depends(get_current_session),  # noqa: B008
) -> PlanningJobResponse:
    """Fetch a planning job belonging to the current session."""
    job = get_owned_job(db, job_id, current_session.id)
    return _to_response(job, db)


@router.patch("/{job_id}", response_model=PlanningJobResponse, summary="Update planning job")
def update_planning_job(
    job_id: str,
    payload: PlanningJobUpdateRequest,
    db: Session = Depends(get_db),  # noqa: B008
    current_session: SessionModel = Depends(get_current_session),  # noqa: B008
) -> PlanningJobResponse:
    """Update a planning job belonging to the current session."""
    job = get_owned_job(db, job_id, current_session.id)
    now = utc_now()
    if payload.status is not None:
        job.status = payload.status
        if payload.status == "running" and job.started_at is None:
            job.started_at = now
        if payload.status in {"completed", "failed"}:
            job.completed_at = now
    if payload.progress_percent is not None:
        job.progress_percent = payload.progress_percent
    if payload.current_step is not None:
        job.current_step = payload.current_step
    if payload.error_message is not None:
        job.error_message = payload.error_message
    job.updated_at = now
    db.commit()
    db.refresh(job)
    return _to_response(job, db)

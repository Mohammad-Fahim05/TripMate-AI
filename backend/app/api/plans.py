"""Trip planning and persisted plan retrieval endpoints."""

import json
import uuid
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.guardrails.input_guardrails import InputGuardrailError, sanitize_and_validate_input
from app.models.entities import (
    AgentEventModel,
    PlanningJobModel,
    SessionModel,
    TripPlanModel,
    utc_now,
)
from app.schemas.agents import FinalTripPlanPayload
from app.schemas.plans import (
    AgentEventItem,
    TripPlanCreateRequest,
    TripPlanCreateResponse,
    TripPlanDetailResponse,
)
from app.services.budget_service import evaluate_budget
from app.services.catalog_service import TripCatalog
from app.services.planning_service import run_planning_job
from app.services.request_parser import RequestParseError, parse_trip_request
from app.services.session_service import get_current_session

router = APIRouter(prefix="/api/v1/plans", tags=["plans"])


@router.post(
    "",
    response_model=TripPlanCreateResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Submit a trip planning request",
)
def create_trip_plan(
    payload: TripPlanCreateRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),  # noqa: B008
    current_session: SessionModel = Depends(get_current_session),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> TripPlanCreateResponse:
    """Validate input, evaluate Decimal budget feasibility, and enqueue 4-agent LangGraph job."""
    catalog: TripCatalog = request.app.state.catalog

    try:
        guardrail_res = sanitize_and_validate_input(payload.notes)
    except InputGuardrailError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc

    raw_dict: dict[str, Any] = {
        "origin_city": payload.origin_city,
        "destination_city": payload.destination_city,
        "start_date": payload.start_date,
        "end_date": payload.end_date,
        "num_travelers": payload.num_travelers,
        "total_budget_inr": payload.total_budget_inr,
        "stay_tier": payload.stay_tier,
        "transport_preference": payload.transport_preference,
        "pace": payload.pace,
        "continue_anyway": payload.continue_anyway,
    }
    try:
        profile = parse_trip_request(raw_dict, catalog)
    except RequestParseError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "request_parse_error",
                "message": str(exc),
                "missing_fields": exc.missing_fields,
                "invalid_fields": exc.invalid_fields,
            },
        ) from exc

    preliminary = evaluate_budget(profile, catalog)
    if not preliminary.can_proceed:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "budget_insufficient",
                "message": preliminary.warning_message or "Requested budget is insufficient.",
                "budget_summary": json.loads(preliminary.model_dump_json()),
            },
        )

    now = utc_now()
    job_id = str(uuid.uuid4())
    job = PlanningJobModel(
        id=job_id,
        session_id=current_session.id,
        status="pending",
        progress_percent=5,
        current_step="queued",
        progress_metadata_json="{}",
        request_payload_json=profile.model_dump_json(),
        created_at=now,
        updated_at=now,
    )
    db.add(job)

    if guardrail_res.injection_detected:
        db.add(
            AgentEventModel(
                id=str(uuid.uuid4()),
                session_id=current_session.id,
                job_id=job_id,
                agent_name="input_guardrail",
                step_status="warning",
                attempt=1,
                duration_ms=0,
                guardrail_violations_json=json.dumps(
                    [f"prompt_injection:{p}" for p in guardrail_res.matched_patterns]
                ),
                metadata_json="{}",
                created_at=now,
            )
        )

    db.commit()

    background_tasks.add_task(
        run_planning_job,
        job_id=job_id,
        session_id=current_session.id,
        profile=profile,
        sanitized_notes=guardrail_res.sanitized_text,
        settings=settings,
        session_factory=request.app.state.session_factory,
        catalog=catalog,
        transport_provider=request.app.state.transport_provider,
        checkpointer_manager=request.app.state.checkpointer_manager,
    )

    return TripPlanCreateResponse(
        job_id=job_id,
        session_id=current_session.id,
        status="pending",
        preliminary_budget=preliminary,
    )


@router.get(
    "/{plan_id}",
    response_model=TripPlanDetailResponse,
    summary="Fetch a validated trip plan owned by the current session",
)
def read_trip_plan(
    plan_id: str,
    db: Session = Depends(get_db),  # noqa: B008
    current_session: SessionModel = Depends(get_current_session),  # noqa: B008
) -> TripPlanDetailResponse:
    """Return a persisted TripPlanModel enforcing strict cross-session ownership."""
    plan_row = db.query(TripPlanModel).filter(TripPlanModel.id == plan_id).one_or_none()
    if plan_row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Trip plan '{plan_id}' not found.",
        )
    if plan_row.session_id != current_session.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: plan belongs to a different session.",
        )

    event_rows = (
        db.query(AgentEventModel)
        .filter(AgentEventModel.job_id == plan_row.job_id)
        .order_by(AgentEventModel.created_at.asc())
        .all()
        if plan_row.job_id
        else []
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

    return TripPlanDetailResponse(
        id=plan_row.id,
        session_id=plan_row.session_id,
        job_id=plan_row.job_id,
        created_at=plan_row.created_at,
        plan=FinalTripPlanPayload.model_validate_json(plan_row.itinerary_json),
        events=events,
    )

"""Trip planning, listing, editing, and single-day regeneration endpoints."""

import json
import uuid
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Body, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.agents.place_provider import CityNotFoundError, PlaceProvider
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.guardrails.input_guardrails import InputGuardrailError, sanitize_and_validate_input
from app.models.entities import AgentEventModel, PlanningJobModel, SessionModel, utc_now
from app.schemas.plans import (
    ApplyBudgetLeverRequest,
    BudgetOptionsResponse,
    DayActivitiesUpdateRequest,
    DayRegenerateRequest,
    HotelSwitchRequest,
    TransportSwitchRequest,
    TripPlanCreateRequest,
    TripPlanCreateResponse,
    TripPlanDetailResponse,
    TripPlanSummaryItem,
)
from app.services.budget_service import evaluate_budget
from app.services.catalog_service import TripCatalog
from app.services.planning_service import (
    apply_plan_budget_lever,
    build_plan_detail_response,
    get_plan_budget_options,
    list_session_plans,
    regenerate_day_itinerary,
    run_planning_job,
    switch_plan_hotel,
    switch_plan_transport,
    update_day_activities,
)
from app.services.request_parser import RequestParseError, parse_trip_request
from app.services.session_service import get_current_session, get_owned_plan

router = APIRouter(prefix="/api/v1/plans", tags=["plans"])


def _resolve_catalog(
    request: Request, *city_queries: str, raise_on_not_found: bool = False
) -> TripCatalog:
    base_catalog: TripCatalog = request.app.state.catalog
    place_provider: PlaceProvider | None = getattr(request.app.state, "place_provider", None)
    if place_provider is None:
        return base_catalog
    return place_provider.build_catalog_for_queries(
        *city_queries, raise_on_not_found=raise_on_not_found
    )


@router.get(
    "",
    response_model=list[TripPlanSummaryItem],
    summary="List saved trip plans for the active session (newest first)",
)
def list_plans(
    db: Session = Depends(get_db),  # noqa: B008
    current_session: SessionModel = Depends(get_current_session),  # noqa: B008
) -> list[TripPlanSummaryItem]:
    """Return all saved trip plans owned by the active anonymous session."""
    return list_session_plans(db, current_session.id)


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
    try:
        catalog = _resolve_catalog(
            request, payload.origin_city, payload.destination_city, raise_on_not_found=True
        )
    except CityNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "city_not_found", "message": str(exc)},
        ) from exc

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
        "allowed_modes": payload.allowed_modes,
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

    preliminary = evaluate_budget(
        profile,
        catalog,
        transport_provider=getattr(request.app.state, "transport_provider", None),
    )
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
        fake_scenario=getattr(request.app.state, "fake_scenario", "valid"),
        daily_tracker=getattr(request.app.state, "daily_token_tracker", None),
        context_provider=getattr(request.app.state, "context_provider", None),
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
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    current_session: SessionModel = Depends(get_current_session),  # noqa: B008
) -> TripPlanDetailResponse:
    """Return a persisted TripPlanModel enforcing strict cross-session ownership."""
    plan_row = get_owned_plan(db, plan_id, current_session.id)
    catalog = _resolve_catalog(request, plan_row.origin_city_id, plan_row.destination_city_id)
    return build_plan_detail_response(db, plan_row, catalog=catalog)


@router.get(
    "/{plan_id}/budget-options",
    response_model=BudgetOptionsResponse,
    summary="Compute deterministic Decimal cost-saving levers for an over-budget plan",
)
def read_budget_options(
    plan_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    current_session: SessionModel = Depends(get_current_session),  # noqa: B008
) -> BudgetOptionsResponse:
    """Return deterministic transport, hotel-tier, and trip-length levers."""
    plan_row = get_owned_plan(db, plan_id, current_session.id)
    catalog = _resolve_catalog(request, plan_row.origin_city_id, plan_row.destination_city_id)
    return get_plan_budget_options(plan_row=plan_row, catalog=catalog)


@router.post(
    "/{plan_id}/apply-lever",
    response_model=TripPlanDetailResponse,
    summary="Apply a budget-fit lever deterministically and recalculate Decimal budget",
)
def post_apply_budget_lever(
    plan_id: str,
    payload: ApplyBudgetLeverRequest,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    current_session: SessionModel = Depends(get_current_session),  # noqa: B008
) -> TripPlanDetailResponse:
    """Apply selected savings lever without calling any LLM and persist Decimal budget."""
    plan_row = get_owned_plan(db, plan_id, current_session.id)
    catalog = _resolve_catalog(request, plan_row.origin_city_id, plan_row.destination_city_id)
    return apply_plan_budget_lever(
        db=db,
        plan_row=plan_row,
        lever_id=payload.lever_id,
        catalog=catalog,
    )


@router.patch(
    "/{plan_id}/days/{day_number}/activities",
    response_model=TripPlanDetailResponse,
    summary="Edit or remove activities on a specific day and recalculate Decimal budget",
)
def patch_day_activities(
    plan_id: str,
    day_number: int,
    payload: DayActivitiesUpdateRequest,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    current_session: SessionModel = Depends(get_current_session),  # noqa: B008
) -> TripPlanDetailResponse:
    """Update a single day's activities, verify grounding, and recompute INR Decimal totals."""
    plan_row = get_owned_plan(db, plan_id, current_session.id)
    catalog = _resolve_catalog(request, plan_row.origin_city_id, plan_row.destination_city_id)
    return update_day_activities(
        db=db,
        plan_row=plan_row,
        day_number=day_number,
        activities=payload.activities,
        catalog=catalog,
    )


@router.patch(
    "/{plan_id}/transport",
    response_model=TripPlanDetailResponse,
    summary="Switch selected transport mode deterministically and recalculate Decimal budget",
)
def patch_plan_transport(
    plan_id: str,
    payload: TransportSwitchRequest,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    current_session: SessionModel = Depends(get_current_session),  # noqa: B008
) -> TripPlanDetailResponse:
    """Switch between ranked valid transport options and recompute INR Decimal totals."""
    plan_row = get_owned_plan(db, plan_id, current_session.id)
    catalog = _resolve_catalog(request, plan_row.origin_city_id, plan_row.destination_city_id)
    return switch_plan_transport(
        db=db,
        plan_row=plan_row,
        record_id=payload.record_id,
        catalog=catalog,
    )


@router.patch(
    "/{plan_id}/hotel",
    response_model=TripPlanDetailResponse,
    summary="Switch selected hotel deterministically and recalculate Decimal budget",
)
def patch_plan_hotel(
    plan_id: str,
    payload: HotelSwitchRequest,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    current_session: SessionModel = Depends(get_current_session),  # noqa: B008
) -> TripPlanDetailResponse:
    """Switch between grounded hotel options and recompute INR Decimal totals."""
    plan_row = get_owned_plan(db, plan_id, current_session.id)
    catalog = _resolve_catalog(request, plan_row.origin_city_id, plan_row.destination_city_id)
    return switch_plan_hotel(
        db=db,
        plan_row=plan_row,
        record_id=payload.record_id,
        catalog=catalog,
    )


@router.post(
    "/{plan_id}/days/{day_number}/regenerate",
    response_model=TripPlanDetailResponse,
    summary="Regenerate a single day's itinerary and recalculate Decimal budget",
)
def regenerate_single_day(
    plan_id: str,
    day_number: int,
    request: Request,
    payload: DayRegenerateRequest | None = Body(default=None),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
    current_session: SessionModel = Depends(get_current_session),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> TripPlanDetailResponse:
    """Regenerate one day via Itinerary Agent + validator while keeping other days intact."""
    plan_row = get_owned_plan(db, plan_id, current_session.id)
    notes = payload.notes if payload is not None else ""
    try:
        guardrail_res = sanitize_and_validate_input(notes)
    except InputGuardrailError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc

    catalog = _resolve_catalog(request, plan_row.origin_city_id, plan_row.destination_city_id)
    return regenerate_day_itinerary(
        db=db,
        plan_row=plan_row,
        day_number=day_number,
        sanitized_notes=guardrail_res.sanitized_text,
        settings=settings,
        catalog=catalog,
    )

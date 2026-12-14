"""Trip planning orchestration, history listing, editing, and single-day regeneration."""

import json
import logging
import threading
import time
import uuid
from collections.abc import Sequence
from datetime import timedelta
from decimal import Decimal
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy.orm import Session, sessionmaker

from app.agents.graph import compute_final_budget_summary, execute_trip_planning_graph
from app.agents.llm_provider import DailyTokenTracker, FakeScenario, build_llm_client
from app.core.config import Settings
from app.core.decimal_utils import quantize_inr
from app.db.checkpointer import CheckpointerManager
from app.guardrails.input_guardrails import LLMCallBudget
from app.guardrails.output_verification import (
    build_deterministic_day_strategy_note,
    build_deterministic_stop_prose,
    build_hotel_options_list,
    compute_nightly_rate_range,
    parse_with_schema_retry,
    resolve_attraction_provenance_kind,
    resolve_pacing_block_record,
    sanitize_prose_text,
    verify_and_render_final_prose,
)
from app.models.entities import AgentEventModel, PlanningJobModel, TripPlanModel, utc_now
from app.schemas.agents import (
    FinalTripPlanPayload,
    ItineraryDraftOutput,
    ValidatedActivitySlot,
    ValidatedHotelPlan,
    ValidatedItineraryDay,
    ValidatedTransportPlan,
)
from app.schemas.catalog import AttractionRecord, TripCatalog
from app.schemas.plans import (
    AgentEventItem,
    BudgetOptionsResponse,
    DayActivityEditItem,
    TripPlanDetailResponse,
    TripPlanSummaryItem,
)
from app.schemas.trip import BudgetSummary, TripProfile
from app.services.budget_service import build_budget_options_response, compute_budget_levers
from app.services.context_providers import DailyWeatherForecast, TripContextProvider
from app.services.provider_pipeline import GroundedTripResources, resolve_trip_grounding
from app.services.transport_provider import TransportProvider

logger = logging.getLogger("tripmate.planning")

STEP_PROGRESS_MAP = {
    "transport": 35,
    "hotel": 55,
    "food": 60,
    "itinerary": 80,
    "final_response": 95,
}


def run_planning_job(
    *,
    job_id: str,
    session_id: str,
    profile: TripProfile,
    sanitized_notes: str,
    settings: Settings,
    session_factory: sessionmaker[Any],
    catalog: TripCatalog,
    transport_provider: TransportProvider | None = None,
    grounded_resources: GroundedTripResources | None = None,
    checkpointer_manager: CheckpointerManager,
    fake_scenario: FakeScenario = "valid",
    daily_tracker: DailyTokenTracker | None = None,
    context_provider: TripContextProvider | None = None,
) -> None:
    """Execute the 4-agent LangGraph pipeline and persist events and final TripPlanModel."""
    with session_factory() as init_db:
        job = init_db.query(PlanningJobModel).filter(PlanningJobModel.id == job_id).one()
        job.status = "running"
        job.started_at = utc_now()
        job.current_step = "transport_and_hotel"
        job.progress_percent = 15
        job.updated_at = utc_now()
        init_db.commit()

    try:
        event_lock = threading.Lock()

        def record_event(
            agent_name: str,
            step_status: str,
            attempt: int,
            duration_ms: int,
            violations: list[str],
            meta: dict[str, Any],
        ) -> None:
            with event_lock, session_factory() as event_db:
                now = utc_now()
                event_db.add(
                    AgentEventModel(
                        id=str(uuid.uuid4()),
                        session_id=session_id,
                        job_id=job_id,
                        agent_name=agent_name,
                        step_status=step_status,
                        attempt=attempt,
                        duration_ms=duration_ms,
                        guardrail_violations_json=json.dumps(violations),
                        metadata_json=json.dumps(meta),
                        created_at=now,
                    )
                )
                current_job = (
                    event_db.query(PlanningJobModel).filter(PlanningJobModel.id == job_id).one()
                )
                current_job.current_step = agent_name
                current_job.progress_percent = max(
                    current_job.progress_percent, STEP_PROGRESS_MAP.get(agent_name, 50)
                )
                current_job.updated_at = now
                event_db.commit()

        tracker = daily_tracker or DailyTokenTracker(
            max_daily_tokens=settings.max_daily_tokens,
            session_factory=session_factory,
        )
        llm_client = build_llm_client(
            settings, fake_scenario=fake_scenario, daily_tracker=tracker
        )
        resolved_resources = grounded_resources
        if resolved_resources is None and not catalog.cities:
            resolved_resources = resolve_trip_grounding(
                origin_query=profile.origin_city_name,
                destination_query=profile.destination_city_name,
                start_date=profile.start_date,
                end_date=profile.end_date,
                num_travelers=profile.num_travelers,
                settings=settings,
                session_factory=session_factory,
                dietary_preferences=profile.dietary_preferences,
            )

        effective_catalog = (
            resolved_resources.catalog if resolved_resources is not None else catalog
        )
        effective_day_context = (
            resolved_resources.day_context if resolved_resources is not None else None
        )
        resolved_context_provider = (
            None
            if effective_day_context is not None
            else (
                context_provider
                or TripContextProvider(offline_mode=(settings.data_mode != "live"))
            )
        )
        final_plan, _events = execute_trip_planning_graph(
            session_id=session_id,
            job_id=job_id,
            profile=profile,
            sanitized_notes=sanitized_notes,
            catalog=effective_catalog,
            transport_provider=transport_provider,
            raw_transport_options=(
                resolved_resources.transport_options if resolved_resources is not None else None
            ),
            data_notices=(
                resolved_resources.data_notices if resolved_resources is not None else None
            ),
            llm_client=llm_client,
            checkpointer=checkpointer_manager.saver,
            max_llm_calls=settings.max_llm_calls_per_job,
            max_agent_retries=settings.max_agent_retries,
            max_itinerary_revisions=settings.max_itinerary_revisions,
            on_event=record_event,
            context_provider=resolved_context_provider,
            day_context=effective_day_context,
            restaurant_candidates=(
                resolved_resources.restaurants if resolved_resources is not None else None
            ),
            restaurant_search_ok=(
                resolved_resources.restaurant_search_ok
                if resolved_resources is not None
                else False
            ),
            food_llm_enabled=settings.food_agent_use_llm,
        )

        with session_factory() as finish_db:
            now = utc_now()
            plan_id = str(uuid.uuid4())
            plan_row = TripPlanModel(
                id=plan_id,
                session_id=session_id,
                job_id=job_id,
                origin_city_id=final_plan.origin_city_id,
                destination_city_id=final_plan.destination_city_id,
                start_date=final_plan.start_date.isoformat(),
                end_date=final_plan.end_date.isoformat(),
                num_travelers=final_plan.num_travelers,
                itinerary_json=final_plan.model_dump_json(),
                budget_summary_json=final_plan.budget_summary.model_dump_json(),
                provenance=final_plan.budget_summary.provenance,
                created_at=now,
            )
            finish_db.add(plan_row)

            job = finish_db.query(PlanningJobModel).filter(PlanningJobModel.id == job_id).one()
            job.status = "completed"
            job.progress_percent = 100
            job.current_step = "completed"
            job.progress_metadata_json = json.dumps(
                {
                    "plan_id": plan_id,
                    "token_usage": llm_client.get_token_usage(),
                }
            )
            job.completed_at = now
            job.updated_at = now
            finish_db.commit()
    except Exception as exc:
        logger.exception("planning_job_failed", extra={"extra_fields": {"job_id": job_id}})
        with session_factory() as fail_db:
            failed_job = (
                fail_db.query(PlanningJobModel).filter(PlanningJobModel.id == job_id).one_or_none()
            )
            if failed_job is not None:
                now = utc_now()
                failed_job.status = "failed"
                failed_job.current_step = "failed"
                failed_job.error_message = str(exc)
                failed_job.completed_at = now
                failed_job.updated_at = now
                fail_db.commit()


def _profile_from_plan(plan: FinalTripPlanPayload) -> TripProfile:
    return TripProfile(
        origin_city_id=plan.origin_city_id,
        origin_city_name=plan.origin_city_name,
        destination_city_id=plan.destination_city_id,
        destination_city_name=plan.destination_city_name,
        start_date=plan.start_date,
        end_date=plan.end_date,
        num_travelers=plan.num_travelers,
        total_budget_inr=plan.budget_summary.requested_budget_inr,
        stay_tier=plan.hotel.tier,
        transport_preference=plan.transport.option.mode,
        continue_anyway=plan.budget_summary.continue_anyway_acknowledged,
    )


def _recompute_plan_financials(
    *,
    plan: FinalTripPlanPayload,
    catalog: TripCatalog,
) -> FinalTripPlanPayload:
    """Recalculate entry fees, BudgetSummary, warnings, and narrative strictly in Decimal."""
    total_entry = Decimal("0.00")
    for day in plan.itinerary.days:
        for slot in day.slots:
            total_entry = quantize_inr(total_entry + slot.group_entry_fee_inr)
    plan.itinerary.total_entry_fees_inr = total_entry

    profile = _profile_from_plan(plan)
    updated_budget = compute_final_budget_summary(
        profile=profile,
        transport_plan=plan.transport,
        hotel_plan=plan.hotel,
        itinerary_plan=plan.itinerary,
        catalog=catalog,
    )
    plan.budget_summary = updated_budget

    narrative, _hl, _tips, _violations = verify_and_render_final_prose(
        prose_output=None,
        budget_summary=updated_budget,
        profile=profile,
        allow_live_phrase=plan.transport.option.schedule_provenance == "LIVE",
    )
    plan.narrative = narrative

    warnings = list(plan.itinerary.warnings)
    if updated_budget.warning_message:
        warnings.append(updated_budget.warning_message)
    plan.warnings = warnings

    low_mult = (
        catalog.cost_assumptions.variance_bands.low_multiplier
        if catalog.cost_assumptions is not None
        else Decimal("1.00")
    )
    high_mult = (
        catalog.cost_assumptions.variance_bands.high_multiplier
        if catalog.cost_assumptions is not None
        else Decimal("1.00")
    )
    city_hotels = [h for h in catalog.hotels if h.city_id == plan.destination_city_id]
    if plan.hotel.min_nightly_rate_inr is None or plan.hotel.max_nightly_rate_inr is None:
        min_n, max_n = compute_nightly_rate_range(
            plan.hotel.nightly_rate_inr,
            low_multiplier=low_mult,
            high_multiplier=high_mult,
        )
        plan.hotel.min_nightly_rate_inr = min_n
        plan.hotel.max_nightly_rate_inr = max_n
    dest_city = catalog.cities_by_id.get(plan.destination_city_id)
    if city_hotels:
        plan.hotel_options = build_hotel_options_list(
            selected=plan.hotel,
            candidates=city_hotels,
            requested_tier=plan.hotel.tier,
            start_date=plan.start_date,
            is_over_budget=not updated_budget.is_feasible,
            low_multiplier=low_mult,
            high_multiplier=high_mult,
            center_lat=dest_city.latitude if dest_city else None,
            center_lng=dest_city.longitude if dest_city else None,
        )
    elif plan.hotel_options:
        plan.hotel_options = [
            opt.model_copy(update={"is_selected": opt.record_id == plan.hotel.record_id})
            for opt in plan.hotel_options
        ]
    return plan


def _build_validated_hotel_from_record(
    *,
    hotel_rec: Any,
    plan: FinalTripPlanPayload,
    catalog: TripCatalog,
    rationale: str,
) -> ValidatedHotelPlan:
    rooms_req = plan.hotel.rooms_required
    nights = plan.hotel.nights
    _ = catalog
    eff_nightly = quantize_inr(hotel_rec.nightly_rate_inr)
    min_n = eff_nightly
    max_n = eff_nightly
    total_hotel = quantize_inr(Decimal(rooms_req) * eff_nightly * Decimal(nights))
    calc_note = f"{rooms_req} room(s) × {nights} night(s) × ₹{eff_nightly}/night"
    prov_kind = getattr(hotel_rec, "provenance_kind", "UNAVAILABLE")
    if prov_kind == "UNAVAILABLE" and eff_nightly > Decimal("0.00"):
        prov_kind = "LIVE_API"
    return ValidatedHotelPlan(
        record_id=hotel_rec.record_id,
        city_id=getattr(hotel_rec, "city_id", plan.destination_city_id),
        name=hotel_rec.name,
        category=hotel_rec.category,
        tier=hotel_rec.tier,
        neighborhood=hotel_rec.neighborhood,
        nightly_rate_inr=eff_nightly,
        min_nightly_rate_inr=min_n,
        max_nightly_rate_inr=max_n,
        nightly_range_inr=[min_n, max_n],
        season_label="Live Quote",
        season_multiplier=Decimal("1.00"),
        rooms_required=rooms_req,
        nights=nights,
        total_hotel_inr=total_hotel,
        latitude=getattr(hotel_rec, "latitude", plan.hotel.latitude),
        longitude=getattr(hotel_rec, "longitude", plan.hotel.longitude),
        provenance=hotel_rec.provenance,
        provenance_kind=prov_kind,
        calculation_note=calc_note,
        source_note=getattr(hotel_rec, "source_note", ""),
        rationale=rationale,
        rating=getattr(hotel_rec, "rating", None),
        tax_status=getattr(hotel_rec, "tax_status", "unknown"),
        booking_link=getattr(hotel_rec, "booking_link", ""),
        retrieved_at=getattr(hotel_rec, "retrieved_at", ""),
    )


def build_plan_detail_response(
    db: Session,
    plan_row: TripPlanModel,
    *,
    catalog: TripCatalog | None = None,
) -> TripPlanDetailResponse:
    """Serialize TripPlanModel + associated AgentEventModel rows + budget levers."""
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
    parsed_plan = FinalTripPlanPayload.model_validate_json(plan_row.itinerary_json)
    levers = (
        compute_budget_levers(plan=parsed_plan, catalog=catalog) if catalog is not None else []
    )
    return TripPlanDetailResponse(
        id=plan_row.id,
        session_id=plan_row.session_id,
        job_id=plan_row.job_id,
        created_at=plan_row.created_at,
        plan=parsed_plan,
        events=events,
        budget_levers=levers,
    )


def list_session_plans(db: Session, session_id: str | Sequence[str]) -> list[TripPlanSummaryItem]:
    """Return all saved trip plans for one or more sessions ordered newest first."""
    session_ids = [session_id] if isinstance(session_id, str) else list(session_id)
    if not session_ids:
        return []
    rows = (
        db.query(TripPlanModel)
        .filter(TripPlanModel.session_id.in_(session_ids))
        .order_by(TripPlanModel.created_at.desc())
        .all()
    )
    summaries: list[TripPlanSummaryItem] = []
    for row in rows:
        payload = FinalTripPlanPayload.model_validate_json(row.itinerary_json)
        budget = BudgetSummary.model_validate_json(row.budget_summary_json)
        summaries.append(
            TripPlanSummaryItem(
                id=row.id,
                session_id=row.session_id,
                job_id=row.job_id,
                origin_city_id=row.origin_city_id,
                origin_city_name=payload.origin_city_name,
                destination_city_id=row.destination_city_id,
                destination_city_name=payload.destination_city_name,
                start_date=row.start_date,
                end_date=row.end_date,
                num_travelers=row.num_travelers,
                requested_budget_inr=budget.requested_budget_inr,
                estimated_minimum_total_inr=budget.estimated_minimum_total_inr,
                feasibility_status=budget.feasibility_status,
                provenance=budget.provenance,
                created_at=row.created_at,
            )
        )
    return summaries


def _validate_single_day_slots(
    *,
    day_number: int,
    activities: list[DayActivityEditItem],
    city_attractions: dict[str, AttractionRecord],
    plan: FinalTripPlanPayload,
) -> ValidatedItineraryDay:
    """Validate and build one day's grounded, conflict-free activity slots."""
    trip_date = plan.start_date + timedelta(days=day_number - 1)
    weekday = trip_date.strftime("%A")
    existing_day = (
        plan.itinerary.days[day_number - 1]
        if 1 <= day_number <= len(plan.itinerary.days)
        else None
    )
    weather = (
        DailyWeatherForecast(
            trip_date=trip_date,
            temp_max_c=existing_day.temp_max_c,
            temp_min_c=existing_day.temp_min_c,
            precip_prob=existing_day.precip_prob,
        )
        if existing_day is not None
        and (existing_day.temp_max_c is not None or existing_day.precip_prob is not None)
        else None
    )
    holiday_name = existing_day.holiday_name if existing_day is not None else None

    slots: list[ValidatedActivitySlot] = []
    errors: list[str] = []

    for item in activities:
        attraction = city_attractions.get(item.attraction_record_id)
        if attraction is None:
            attraction = resolve_pacing_block_record(
                item.attraction_record_id,
                city_id=plan.destination_city_id,
                city_name=plan.destination_city_name,
            )
        if attraction is None:
            errors.append(
                f"Unknown or out-of-city attraction_record_id '{item.attraction_record_id}'."
            )
            continue

        if weekday in attraction.closed_days:
            errors.append(f"{attraction.name} is closed on {weekday}.")
            continue

        raw_note = item.activity_note.strip() or (
            f"Visit {attraction.name} ({attraction.neighborhood})."
        )
        cleaned_note, _ = sanitize_prose_text(raw_note)
        group_fee = quantize_inr(attraction.entry_fee_inr * Decimal(plan.num_travelers))
        prov_kind, calc_note = resolve_attraction_provenance_kind(
            attraction, num_travelers=plan.num_travelers
        )

        slot_obj = ValidatedActivitySlot(
            attraction_record_id=attraction.record_id,
            name=attraction.name,
            category=attraction.category,
            neighborhood=attraction.neighborhood,
            day_number=day_number,
            trip_date=trip_date,
            start_hour=item.start_hour,
            end_hour=item.end_hour,
            entry_fee_per_person_inr=attraction.entry_fee_inr,
            foreign_fee_inr=attraction.foreign_fee_inr,
            group_entry_fee_inr=group_fee,
            latitude=attraction.latitude,
            longitude=attraction.longitude,
            provenance=attraction.provenance,
            provenance_kind=prov_kind,
            calculation_note=calc_note,
            activity_note=cleaned_note,
        )
        det_nar, det_tip = build_deterministic_stop_prose(
            slot_obj,
            attraction=attraction,
            destination_name=plan.destination_city_name,
            weather=weather,
            holiday_name=holiday_name,
        )
        slots.append(
            slot_obj.model_copy(update={"narrative": det_nar, "contextual_tip": det_tip})
        )

    slots.sort(key=lambda s: (s.start_hour, s.end_hour))
    for prev, nxt in zip(slots, slots[1:], strict=False):
        if prev.end_hour > nxt.start_hour:
            errors.append(
                f"Overlapping activities on day {day_number}: {prev.name} and {nxt.name}."
            )

    if errors:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "itinerary_validation_error",
                "message": "; ".join(errors),
                "errors": errors,
            },
        )

    day_strategy = build_deterministic_day_strategy_note(
        day_number=day_number,
        total_days=len(plan.itinerary.days),
        pace="balanced",
        weather=weather,
        holiday_name=holiday_name,
    )
    return ValidatedItineraryDay(
        day_number=day_number,
        trip_date=trip_date,
        weekday=weekday,
        day_strategy_note=day_strategy,
        temp_max_c=existing_day.temp_max_c if existing_day else None,
        temp_min_c=existing_day.temp_min_c if existing_day else None,
        precip_prob=existing_day.precip_prob if existing_day else None,
        holiday_name=holiday_name,
        slots=slots,
    )


def update_day_activities(
    *,
    db: Session,
    plan_row: TripPlanModel,
    day_number: int,
    activities: list[DayActivityEditItem],
    catalog: TripCatalog,
) -> TripPlanDetailResponse:
    """Replace activities on one day, re-validate grounding, and recalculate Decimal budget."""
    plan = FinalTripPlanPayload.model_validate_json(plan_row.itinerary_json)
    if day_number < 1 or day_number > len(plan.itinerary.days):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "invalid_day_number",
                "message": f"day_number must be between 1 and {len(plan.itinerary.days)}.",
            },
        )

    city_attractions = {
        a.record_id: a for a in catalog.attractions if a.city_id == plan.destination_city_id
    }
    updated_day = _validate_single_day_slots(
        day_number=day_number,
        activities=activities,
        city_attractions=city_attractions,
        plan=plan,
    )

    plan.itinerary.days[day_number - 1] = updated_day
    plan = _recompute_plan_financials(plan=plan, catalog=catalog)

    plan_row.itinerary_json = plan.model_dump_json()
    plan_row.budget_summary_json = plan.budget_summary.model_dump_json()
    plan_row.provenance = plan.budget_summary.provenance
    db.commit()
    db.refresh(plan_row)
    return build_plan_detail_response(db, plan_row, catalog=catalog)


def switch_plan_transport(
    *,
    db: Session,
    plan_row: TripPlanModel,
    record_id: str,
    catalog: TripCatalog,
) -> TripPlanDetailResponse:
    """Switch selected transport option among ranked valid modes without calling any LLM."""
    plan = FinalTripPlanPayload.model_validate_json(plan_row.itinerary_json)
    matched = next(
        (item for item in plan.ranked_transport_options if item.option.record_id == record_id),
        None,
    )
    if matched is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "transport_option_not_available",
                "message": (
                    f"Transport option '{record_id}' is not valid for this route under "
                    "deterministic transport policy."
                ),
            },
        )

    plan.transport = ValidatedTransportPlan(
        option=matched.option,
        rationale=matched.comparison_reason,
    )
    plan = _recompute_plan_financials(plan=plan, catalog=catalog)

    plan_row.itinerary_json = plan.model_dump_json()
    plan_row.budget_summary_json = plan.budget_summary.model_dump_json()
    plan_row.provenance = plan.budget_summary.provenance
    db.commit()
    db.refresh(plan_row)
    return build_plan_detail_response(db, plan_row, catalog=catalog)


def switch_plan_hotel(
    *,
    db: Session,
    plan_row: TripPlanModel,
    record_id: str,
    catalog: TripCatalog,
) -> TripPlanDetailResponse:
    """Switch selected hotel option deterministically and recalculate Decimal budget without LLM."""
    plan = FinalTripPlanPayload.model_validate_json(plan_row.itinerary_json)
    city_hotels = [h for h in catalog.hotels if h.city_id == plan.destination_city_id]
    option_match = next(
        (item for item in plan.hotel_options if item.record_id == record_id),
        None,
    )
    hotel_rec: Any = next((h for h in city_hotels if h.record_id == record_id), None)
    if hotel_rec is None:
        hotel_rec = option_match
    if hotel_rec is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "hotel_option_not_available",
                "message": (
                    f"Hotel option '{record_id}' is not grounded for {plan.destination_city_name}."
                ),
            },
        )

    rationale = (
        option_match.rationale
        if option_match is not None
        else (
            f"Selected {hotel_rec.tier}-tier {hotel_rec.category.replace('_', ' ')} "
            f"in {hotel_rec.neighborhood}."
        )
    )
    plan.hotel = _build_validated_hotel_from_record(
        hotel_rec=hotel_rec,
        plan=plan,
        catalog=catalog,
        rationale=rationale,
    )
    plan = _recompute_plan_financials(plan=plan, catalog=catalog)

    plan_row.itinerary_json = plan.model_dump_json()
    plan_row.budget_summary_json = plan.budget_summary.model_dump_json()
    plan_row.provenance = plan.budget_summary.provenance
    db.commit()
    db.refresh(plan_row)
    return build_plan_detail_response(db, plan_row, catalog=catalog)


def get_plan_budget_options(
    *,
    plan_row: TripPlanModel,
    catalog: TripCatalog,
) -> BudgetOptionsResponse:
    """Return over/under budget summary and deterministic savings levers for a saved plan."""
    plan = FinalTripPlanPayload.model_validate_json(plan_row.itinerary_json)
    return build_budget_options_response(plan_id=plan_row.id, plan=plan, catalog=catalog)


def apply_plan_budget_lever(
    *,
    db: Session,
    plan_row: TripPlanModel,
    lever_id: str,
    catalog: TripCatalog,
) -> TripPlanDetailResponse:
    """Apply a deterministic budget-fit lever and recalculate Decimal budget without LLM."""
    plan = FinalTripPlanPayload.model_validate_json(plan_row.itinerary_json)
    levers = compute_budget_levers(plan=plan, catalog=catalog)
    matched = next((item for item in levers if item.lever_id == lever_id), None)
    if matched is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "invalid_budget_lever",
                "message": f"Budget lever '{lever_id}' is not applicable to this trip plan.",
            },
        )

    if matched.kind == "switch_transport":
        ranked_match = next(
            (
                item
                for item in plan.ranked_transport_options
                if item.option.record_id == matched.target_record_id
            ),
            None,
        )
        if ranked_match is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "code": "transport_option_not_available",
                    "message": "Target transport option is no longer available.",
                },
            )
        plan.transport = ValidatedTransportPlan(
            option=ranked_match.option,
            rationale=ranked_match.comparison_reason,
        )
    elif matched.kind == "downgrade_hotel_tier":
        hotel_rec = next(
            (h for h in catalog.hotels if h.record_id == matched.target_record_id),
            None,
        )
        if hotel_rec is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"code": "hotel_not_found", "message": "Target grounded hotel not found."},
            )
        plan.hotel = _build_validated_hotel_from_record(
            hotel_rec=hotel_rec,
            plan=plan,
            catalog=catalog,
            rationale=(
                f"Budget-fit adjustment: stepped down to {hotel_rec.tier}-tier "
                f"{hotel_rec.name}."
            ),
        )
    elif matched.kind == "shorten_trip":
        target_nights = matched.target_nights or (len(plan.itinerary.days) - 1)
        if target_nights < 2 or target_nights >= len(plan.itinerary.days):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "code": "cannot_shorten_trip",
                    "message": "Trip cannot be shortened further cleanly.",
                },
            )
        plan.itinerary.days = plan.itinerary.days[:target_nights]
        plan.end_date = plan.start_date + timedelta(days=target_nights)
        plan.hotel.nights = target_nights
        plan.hotel.total_hotel_inr = quantize_inr(
            Decimal(plan.hotel.rooms_required)
            * plan.hotel.nightly_rate_inr
            * Decimal(target_nights)
        )
        plan_row.end_date = plan.end_date.isoformat()

    plan = _recompute_plan_financials(plan=plan, catalog=catalog)
    plan_row.itinerary_json = plan.model_dump_json()
    plan_row.budget_summary_json = plan.budget_summary.model_dump_json()
    plan_row.provenance = plan.budget_summary.provenance
    db.commit()
    db.refresh(plan_row)
    return build_plan_detail_response(db, plan_row, catalog=catalog)


def regenerate_day_itinerary(
    *,
    db: Session,
    plan_row: TripPlanModel,
    day_number: int,
    sanitized_notes: str,
    settings: Settings,
    catalog: TripCatalog,
    fake_scenario: FakeScenario = "valid",
) -> TripPlanDetailResponse:
    """Regenerate a single day using the Itinerary Agent + validator while preserving other days."""
    plan = FinalTripPlanPayload.model_validate_json(plan_row.itinerary_json)
    if day_number < 1 or day_number > len(plan.itinerary.days):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "invalid_day_number",
                "message": f"day_number must be between 1 and {len(plan.itinerary.days)}.",
            },
        )

    city_attractions_list = [
        a for a in catalog.attractions if a.city_id == plan.destination_city_id
    ]
    city_attractions = {a.record_id: a for a in city_attractions_list}

    other_used_ids = {
        slot.attraction_record_id
        for d in plan.itinerary.days
        if d.day_number != day_number
        for slot in d.slots
    }
    preferred_pool = [a for a in city_attractions_list if a.record_id not in other_used_ids]
    candidate_pool = preferred_pool if preferred_pool else city_attractions_list

    trip_date = plan.start_date + timedelta(days=day_number - 1)
    weekday = trip_date.strftime("%A")

    llm_client = build_llm_client(settings, fake_scenario=fake_scenario)
    call_budget = LLMCallBudget(max_calls=settings.max_llm_calls_per_job)

    t0 = time.perf_counter()
    violations: list[str] = []
    regenerated_day: ValidatedItineraryDay | None = None
    attempts_used = 0
    feedback_acc: str | None = None

    for rev in range(settings.max_itinerary_revisions + 1):
        attempts_used = rev + 1

        def invoke_regen(
            retry_feedback: str | None, prior_feedback: str | None = feedback_acc
        ) -> str:
            call_budget.consume()
            return llm_client.generate_json(
                agent_name="itinerary",
                system_prompt=(
                    "You are the Itinerary Agent regenerating one day. Select grounded "
                    "attraction_record_id values avoiding closed_days and time overlaps."
                ),
                user_data={
                    "destination": plan.destination_city_name,
                    "days_meta": [
                        {
                            "day_number": day_number,
                            "trip_date": trip_date.isoformat(),
                            "weekday": weekday,
                        }
                    ],
                    "user_notes": sanitized_notes,
                    "candidates": [
                        {
                            "record_id": a.record_id,
                            "name": a.name,
                            "category": a.category,
                            "neighborhood": a.neighborhood,
                            "closed_days": a.closed_days,
                        }
                        for a in candidate_pool
                    ],
                },
                retry_feedback=retry_feedback or prior_feedback,
            )

        draft, schema_violations = parse_with_schema_retry(
            invoke_fn=invoke_regen,
            schema_cls=ItineraryDraftOutput,
            max_retries=settings.max_agent_retries,
        )
        violations.extend(schema_violations)
        if draft is None:
            feedback_acc = "Previous draft could not be parsed as valid JSON."
            continue

        edit_items = [
            DayActivityEditItem(
                attraction_record_id=s.attraction_record_id,
                start_hour=s.start_hour,
                end_hour=s.end_hour,
                activity_note=s.activity_note,
            )
            for s in draft.slots
            if s.day_number == day_number and s.end_hour > s.start_hour
        ]
        if not edit_items:
            violations.append(f"empty_or_invalid_day_slots:rev_{attempts_used}")
            feedback_acc = f"Include at least one valid activity for day {day_number}."
            continue

        try:
            regenerated_day = _validate_single_day_slots(
                day_number=day_number,
                activities=edit_items,
                city_attractions=city_attractions,
                plan=plan,
            )
            break
        except HTTPException as exc:
            detail_msg = (
                exc.detail.get("message") if isinstance(exc.detail, dict) else str(exc.detail)
            )
            violations.append(f"day_validation_failed:rev_{attempts_used}")
            feedback_acc = str(detail_msg)

    if regenerated_day is None:
        open_pool = [a for a in candidate_pool if weekday not in a.closed_days]
        if not open_pool:
            open_pool = [a for a in city_attractions_list if weekday not in a.closed_days]
        if not open_pool:
            open_pool = city_attractions_list

        fallback_items = [
            DayActivityEditItem(
                attraction_record_id=a.record_id,
                start_hour=9 if idx == 0 else 14,
                end_hour=12 if idx == 0 else 17,
                activity_note=f"Explore {a.name} ({a.neighborhood}).",
            )
            for idx, a in enumerate(open_pool[:2])
        ]
        regenerated_day = _validate_single_day_slots(
            day_number=day_number,
            activities=fallback_items,
            city_attractions=city_attractions,
            plan=plan,
        )
        violations.append("single_day_deterministic_fallback")
        plan.itinerary.warnings.append(
            f"Day {day_number}: We built a simplified schedule tailored to your route and hours."
        )

    plan.itinerary.days[day_number - 1] = regenerated_day
    plan = _recompute_plan_financials(plan=plan, catalog=catalog)

    duration_ms = max(1, int((time.perf_counter() - t0) * 1000))
    if plan_row.job_id:
        db.add(
            AgentEventModel(
                id=str(uuid.uuid4()),
                session_id=plan_row.session_id,
                job_id=plan_row.job_id,
                agent_name="itinerary_regenerate",
                step_status="passed" if not violations else "fallback_recovered",
                attempt=attempts_used,
                duration_ms=duration_ms,
                guardrail_violations_json=json.dumps(violations),
                metadata_json=json.dumps({"day_number": day_number}),
                created_at=utc_now(),
            )
        )

    plan_row.itinerary_json = plan.model_dump_json()
    plan_row.budget_summary_json = plan.budget_summary.model_dump_json()
    plan_row.provenance = plan.budget_summary.provenance
    db.commit()
    db.refresh(plan_row)
    return build_plan_detail_response(db, plan_row, catalog=catalog)

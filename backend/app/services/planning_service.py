"""Background trip planning orchestration and SQLite persistence."""

import json
import logging
import threading
import uuid
from typing import Any

from sqlalchemy.orm import sessionmaker

from app.agents.graph import execute_trip_planning_graph
from app.agents.llm_provider import FakeScenario, build_llm_client
from app.core.config import Settings
from app.db.checkpointer import CheckpointerManager
from app.models.entities import AgentEventModel, PlanningJobModel, TripPlanModel, utc_now
from app.schemas.trip import TripProfile
from app.services.catalog_service import TripCatalog
from app.services.transport_provider import TransportProvider

logger = logging.getLogger("tripmate.planning")

STEP_PROGRESS_MAP = {
    "transport": 35,
    "hotel": 55,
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
    transport_provider: TransportProvider,
    checkpointer_manager: CheckpointerManager,
    fake_scenario: FakeScenario = "valid",
) -> None:
    """Execute the 4-agent LangGraph pipeline and persist events and final TripPlanModel."""
    db = session_factory()
    try:
        job = db.query(PlanningJobModel).filter(PlanningJobModel.id == job_id).one()
        job.status = "running"
        job.started_at = utc_now()
        job.current_step = "transport_and_hotel"
        job.progress_percent = 15
        job.updated_at = utc_now()
        db.commit()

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

        llm_client = build_llm_client(settings, fake_scenario=fake_scenario)
        final_plan, _events = execute_trip_planning_graph(
            session_id=session_id,
            job_id=job_id,
            profile=profile,
            sanitized_notes=sanitized_notes,
            catalog=catalog,
            transport_provider=transport_provider,
            llm_client=llm_client,
            checkpointer=checkpointer_manager.saver,
            max_llm_calls=settings.max_llm_calls_per_job,
            max_agent_retries=settings.max_agent_retries,
            max_itinerary_revisions=settings.max_itinerary_revisions,
            on_event=record_event,
        )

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
        db.add(plan_row)

        job = db.query(PlanningJobModel).filter(PlanningJobModel.id == job_id).one()
        job.status = "completed"
        job.progress_percent = 100
        job.current_step = "completed"
        job.progress_metadata_json = json.dumps({"plan_id": plan_id})
        job.completed_at = now
        job.updated_at = now
        db.commit()
    except Exception as exc:
        logger.exception("planning_job_failed", extra={"extra_fields": {"job_id": job_id}})
        db.rollback()
        failed_job = db.query(PlanningJobModel).filter(PlanningJobModel.id == job_id).one_or_none()
        if failed_job is not None:
            now = utc_now()
            failed_job.status = "failed"
            failed_job.current_step = "failed"
            failed_job.error_message = str(exc)
            failed_job.completed_at = now
            failed_job.updated_at = now
            db.commit()
    finally:
        db.close()

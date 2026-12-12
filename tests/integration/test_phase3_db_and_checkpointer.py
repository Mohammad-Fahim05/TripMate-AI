"""Integration tests for Alembic migrations, SQLite WAL mode, and LangGraph checkpointer."""

import uuid
from pathlib import Path
from typing import TypedDict

from alembic.config import Config
from langgraph.graph import END, START, StateGraph
from sqlalchemy import inspect, text
from tests.conftest import future_date_strs

from alembic import command
from app.db.checkpointer import CheckpointerManager
from app.db.session import create_session_factory, create_sqlite_engine
from app.models.entities import AgentEventModel, SessionModel, TripPlanModel, utc_now


class CounterState(TypedDict):
    count: int
    note: str


def _run_alembic_upgrade(db_path: Path) -> None:
    alembic_ini = Path(__file__).resolve().parents[2] / "backend" / "alembic.ini"
    cfg = Config(str(alembic_ini))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(cfg, "head")


def test_alembic_migration_creates_phase3_tables_and_enables_wal(tmp_path: Path) -> None:
    db_path = tmp_path / "tripmate_migration.db"
    _run_alembic_upgrade(db_path)

    engine = create_sqlite_engine(str(db_path))
    try:
        table_names = set(inspect(engine).get_table_names())
        assert {
            "sessions",
            "planning_jobs",
            "agent_events",
            "trip_plans",
            "alembic_version",
        }.issubset(table_names)

        with engine.connect() as conn:
            journal_mode: object = conn.execute(text("PRAGMA journal_mode;")).scalar_one()
            foreign_keys: object = conn.execute(text("PRAGMA foreign_keys;")).scalar_one()
            assert str(journal_mode).lower() == "wal"
            assert foreign_keys == 1

        session_factory = create_session_factory(engine)
        with session_factory() as db:
            sess_id = str(uuid.uuid4())
            now = utc_now()
            db.add(
                SessionModel(
                    id=sess_id,
                    token_hash="a" * 64,
                    csrf_token="csrf-1",
                    created_at=now,
                    updated_at=now,
                    last_seen_at=now,
                    expires_at=now,
                )
            )
            db.add(
                AgentEventModel(
                    id=str(uuid.uuid4()),
                    session_id=sess_id,
                    job_id=None,
                    agent_name="transport",
                    step_status="passed",
                    attempt=1,
                    duration_ms=12,
                    guardrail_violations_json="[]",
                    metadata_json="{}",
                    created_at=now,
                )
            )
            db.add(
                TripPlanModel(
                    id=str(uuid.uuid4()),
                    session_id=sess_id,
                    job_id=None,
                    origin_city_id="delhi",
                    destination_city_id="jaipur",
                    start_date=future_date_strs()[0],
                    end_date=future_date_strs()[1],
                    num_travelers=2,
                    itinerary_json="{}",
                    budget_summary_json='{"currency":"INR"}',
                    provenance="ESTIMATE",
                    created_at=now,
                )
            )
            db.commit()
            assert db.query(TripPlanModel).filter_by(session_id=sess_id).count() == 1
            assert db.query(AgentEventModel).filter_by(session_id=sess_id).count() == 1
    finally:
        engine.dispose()


def test_langgraph_sqlite_checkpointer_persists_state_by_session_id(tmp_path: Path) -> None:
    db_path = tmp_path / "checkpointer.db"

    def increment(state: CounterState) -> CounterState:
        return {"count": state["count"] + 1, "note": state["note"]}

    builder: StateGraph[CounterState, None, CounterState, CounterState] = StateGraph(CounterState)
    builder.add_node("increment", increment)
    builder.add_edge(START, "increment")
    builder.add_edge("increment", END)

    session_a = "session-alpha-111"
    session_b = "session-beta-222"

    mgr1 = CheckpointerManager(str(db_path))
    try:
        graph1 = builder.compile(checkpointer=mgr1.saver)
        res_a = graph1.invoke(
            CounterState(count=1, note="jaipur"),
            config=mgr1.thread_config(session_a),
        )
        res_b = graph1.invoke(
            CounterState(count=10, note="goa"),
            config=mgr1.thread_config(session_b),
        )
        assert res_a["count"] == 2
        assert res_b["count"] == 11
    finally:
        mgr1.close()

    # Re-open a fresh CheckpointerManager simulating server restart
    mgr2 = CheckpointerManager(str(db_path))
    try:
        graph2 = builder.compile(checkpointer=mgr2.saver)
        snap_a = mgr2.get_state_snapshot(graph2, session_a)
        snap_b = mgr2.get_state_snapshot(graph2, session_b)
        assert snap_a.values == {"count": 2, "note": "jaipur"}
        assert snap_b.values == {"count": 11, "note": "goa"}
    finally:
        mgr2.close()

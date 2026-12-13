"""SQLAlchemy 2.x models: sessions, planning_jobs, agent_events, and trip_plans."""

from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def utc_now() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(UTC)


class UserModel(Base):
    """Registered user account backed by Argon2 password hashing."""

    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    sessions: Mapped[list["SessionModel"]] = relationship(back_populates="user")


class SessionModel(Base):
    """Browser cookie-backed session (anonymous or user-linked) mapped to LangGraph thread_id."""

    __tablename__ = "sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), index=True, nullable=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    csrf_token: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True, nullable=False
    )

    user: Mapped["UserModel | None"] = relationship(back_populates="sessions")
    planning_jobs: Mapped[list["PlanningJobModel"]] = relationship(
        back_populates="session", cascade="all, delete-orphan"
    )
    agent_events: Mapped[list["AgentEventModel"]] = relationship(
        back_populates="session", cascade="all, delete-orphan"
    )
    trip_plans: Mapped[list["TripPlanModel"]] = relationship(
        back_populates="session", cascade="all, delete-orphan"
    )


class PlanningJobModel(Base):
    """Background/tracked trip planning job belonging to a session."""

    __tablename__ = "planning_jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("sessions.id", ondelete="CASCADE"), index=True, nullable=False
    )
    status: Mapped[str] = mapped_column(String(32), index=True, nullable=False, default="pending")
    progress_percent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    current_step: Mapped[str | None] = mapped_column(String(64), nullable=True)
    progress_metadata_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    request_payload_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    session: Mapped[SessionModel] = relationship(back_populates="planning_jobs")
    agent_events: Mapped[list["AgentEventModel"]] = relationship(
        back_populates="job", cascade="all, delete-orphan"
    )
    trip_plan: Mapped["TripPlanModel | None"] = relationship(back_populates="job")


class AgentEventModel(Base):
    """Audit log of agent execution steps, latencies, and guardrail violations."""

    __tablename__ = "agent_events"
    __table_args__ = (Index("ix_agent_events_session_job", "session_id", "job_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("sessions.id", ondelete="CASCADE"), index=True, nullable=False
    )
    job_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("planning_jobs.id", ondelete="CASCADE"), index=True, nullable=True
    )
    agent_name: Mapped[str] = mapped_column(String(64), nullable=False)
    step_status: Mapped[str] = mapped_column(String(32), nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    guardrail_violations_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    metadata_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    session: Mapped[SessionModel] = relationship(back_populates="agent_events")
    job: Mapped[PlanningJobModel | None] = relationship(back_populates="agent_events")


class TripPlanModel(Base):
    """Persisted validated itinerary and Decimal-serialized BudgetSummary."""

    __tablename__ = "trip_plans"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("sessions.id", ondelete="CASCADE"), index=True, nullable=False
    )
    job_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("planning_jobs.id", ondelete="SET NULL"),
        unique=True,
        nullable=True,
    )
    origin_city_id: Mapped[str] = mapped_column(String(64), nullable=False)
    destination_city_id: Mapped[str] = mapped_column(String(64), nullable=False)
    start_date: Mapped[str] = mapped_column(String(10), nullable=False)
    end_date: Mapped[str] = mapped_column(String(10), nullable=False)
    num_travelers: Mapped[int] = mapped_column(Integer, nullable=False)
    itinerary_json: Mapped[str] = mapped_column(Text, nullable=False)
    budget_summary_json: Mapped[str] = mapped_column(Text, nullable=False)
    provenance: Mapped[str] = mapped_column(String(16), nullable=False, default="ESTIMATE")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    session: Mapped[SessionModel] = relationship(back_populates="trip_plans")
    job: Mapped[PlanningJobModel | None] = relationship(back_populates="trip_plan")


class DailyTokenUsageModel(Base):
    """Cumulative UTC daily LLM token usage persisted in SQLite for MAX_DAILY_TOKENS."""

    __tablename__ = "daily_token_usage"

    usage_date: Mapped[str] = mapped_column(String(10), primary_key=True)
    prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


class CachedCityCatalog(Base):
    """Persistent 30-day SQLite cache for OpenStreetMap-resolved Indian city catalogs."""

    __tablename__ = "cached_city_catalog"

    city_slug: Mapped[str] = mapped_column(String(120), primary_key=True)
    city_name: Mapped[str] = mapped_column(String(120), nullable=False)
    state: Mapped[str] = mapped_column(String(120), nullable=False, default="India")
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lng: Mapped[float] = mapped_column(Float, nullable=False)
    country_code: Mapped[str] = mapped_column(String(8), nullable=False, default="in")
    is_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    attractions_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    hotels_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class CachedRouteModel(Base):
    """Persistent SQLite cache for OSRM / Haversine inter-city road distances."""

    __tablename__ = "cached_routes"

    route_key: Mapped[str] = mapped_column(String(160), primary_key=True)
    origin_city_id: Mapped[str] = mapped_column(String(120), index=True, nullable=False)
    destination_city_id: Mapped[str] = mapped_column(String(120), index=True, nullable=False)
    distance_km: Mapped[float] = mapped_column(Float, nullable=False)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    distance_source: Mapped[str] = mapped_column(String(32), nullable=False, default="osrm")
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class ProviderCacheEntryModel(Base):
    """Generic SQLite TTL cache for SerpApi (6h) and Geoapify (7d) API payloads."""

    __tablename__ = "provider_cache_entries"

    cache_key: Mapped[str] = mapped_column(String(255), primary_key=True)
    provider: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    retrieved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True, nullable=False
    )


class MonthlyApiQuotaModel(Base):
    """Persistent monthly upstream API request counter (e.g., SerpApi 240/250 guard)."""

    __tablename__ = "monthly_api_quotas"

    quota_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    provider: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    year_month: Mapped[str] = mapped_column(String(7), nullable=False)
    request_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

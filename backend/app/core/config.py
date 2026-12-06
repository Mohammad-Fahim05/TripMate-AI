"""Application settings loaded from environment variables."""

from functools import lru_cache
from typing import Literal

from pydantic import AliasChoices, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_INSECURE_SECRET_KEYS = frozenset(
    {
        "",
        "changeme",
        "change-me",
        "secret",
        "dev-secret",
        "insecure-dev-secret",
        "tripmate-dev-secret",
        "your-secret-key",
        "replace-me",
    }
)


class Settings(BaseSettings):
    """Typed runtime settings for the TripMate AI backend."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    app_name: str = "TripMate AI"
    app_version: str = "0.1.0"
    environment: Literal["development", "staging", "production"] = Field(
        default="development",
        validation_alias=AliasChoices("APP_ENV", "ENVIRONMENT"),
    )
    secret_key: str = Field(
        default="",
        validation_alias=AliasChoices("SECRET_KEY", "secret_key"),
    )
    log_level: str = "INFO"

    cors_origins: str = Field(
        default="http://localhost:5173,http://localhost:3000",
        validation_alias=AliasChoices("CORS_ORIGINS", "ALLOWED_ORIGINS"),
    )

    db_path: str = "./storage/tripmate.db"
    data_dir: str | None = None

    session_cookie_name: str = "tripmate_session"
    csrf_cookie_name: str = "tripmate_csrf"
    csrf_header_name: str = "X-CSRF-Token"
    session_ttl_hours: int = 24
    session_cookie_secure: bool = Field(
        default=False,
        validation_alias=AliasChoices("COOKIE_SECURE", "SESSION_COOKIE_SECURE"),
    )
    max_request_size_bytes: int = 262_144
    rate_limit_requests: int = 60
    ip_rate_limit_requests: int | None = None
    rate_limit_window_seconds: int = 60

    data_mode: Literal["live", "catalog"] = "catalog"
    default_currency: Literal["INR"] = "INR"

    llm_provider: Literal["fake", "gemini"] = "fake"
    llm_model: str = ""
    llm_api_key: str = ""
    railradar_api_key: str | None = None
    max_llm_calls_per_job: int = 12
    max_tokens_per_job: int = 16_000
    max_daily_tokens: int = 500_000
    llm_request_timeout_seconds: float = 30.0
    max_agent_retries: int = 1
    max_itinerary_revisions: int = 2

    @field_validator("data_mode", mode="before")
    @classmethod
    def normalize_data_mode(cls, value: object) -> object:
        """Accept legacy 'offline_json' alias while canonicalizing to 'live' or 'catalog'."""
        if isinstance(value, str):
            cleaned = value.strip().lower()
            if cleaned == "offline_json":
                return "catalog"
            return cleaned
        return value

    @model_validator(mode="after")
    def validate_production_security(self) -> "Settings":
        """Fail fast on startup if production runs without a strong SECRET_KEY."""
        if self.environment == "production":
            cleaned = self.secret_key.strip()
            if not cleaned or cleaned.lower() in _INSECURE_SECRET_KEYS or len(cleaned) < 32:
                raise ValueError(
                    "SECRET_KEY must be set to a strong value (>= 32 characters) "
                    "when APP_ENV=production."
                )
        return self

    @property
    def app_env(self) -> Literal["development", "staging", "production"]:
        """Alias property returning the configured application environment."""
        return self.environment

    @property
    def effective_cookie_secure(self) -> bool:
        """Set Secure cookie flag automatically in production or when COOKIE_SECURE=true."""
        return bool(self.session_cookie_secure or self.environment == "production")

    @property
    def effective_ip_rate_limit(self) -> int:
        """Return per-IP rate limit ceiling for sensitive creation endpoints."""
        if self.ip_rate_limit_requests is not None:
            return self.ip_rate_limit_requests
        return self.rate_limit_requests

    @property
    def cors_origin_list(self) -> list[str]:
        """Parse comma-separated CORS origins into a clean list."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def sqlalchemy_database_url(self) -> str:
        """Build SQLite SQLAlchemy URL from db_path."""
        if self.db_path == ":memory:":
            return "sqlite:///:memory:"
        return f"sqlite:///{self.db_path}"


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()

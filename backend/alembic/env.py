"""Alembic environment configuration for TripMate AI SQLite migrations."""

import os
from logging.config import fileConfig
from pathlib import Path
from typing import Any

from sqlalchemy import pool

import app.models  # noqa: F401
from alembic import context
from app.core.config import get_settings
from app.db.base import Base
from app.db.session import create_sqlite_engine

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata

# Tables managed by langgraph-checkpoint-sqlite, excluded from Alembic autogenerate
LANGGRAPH_TABLES = {"checkpoints", "writes", "checkpoint_writes", "checkpoint_blobs"}


def include_object(
    _obj: Any,
    name: str | None,
    type_: str,
    _reflected: bool,
    _compare_to: Any,
) -> bool:
    return not (type_ == "table" and name in LANGGRAPH_TABLES)


def _resolve_db_path() -> str:
    env_db_path = os.getenv("DB_PATH")
    if env_db_path:
        return env_db_path
    url_option = config.get_main_option("sqlalchemy.url")
    if url_option and url_option.startswith("sqlite:///"):
        return url_option.removeprefix("sqlite:///")
    return get_settings().db_path


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    db_path = _resolve_db_path()
    url = "sqlite:///:memory:" if db_path == ":memory:" else f"sqlite:///{db_path}"
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        include_object=include_object,
        render_as_batch=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    db_path = _resolve_db_path()
    if db_path != ":memory:":
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    connectable = create_sqlite_engine(db_path)

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_object=include_object,
            render_as_batch=True,
            poolclass=pool.NullPool,
        )

        with context.begin_transaction():
            context.run_migrations()

    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

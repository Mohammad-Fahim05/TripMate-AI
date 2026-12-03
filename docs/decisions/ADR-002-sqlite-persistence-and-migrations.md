# ADR-002: SQLite Persistence, Migrations & LangGraph Checkpointer

- **Status:** Accepted
- **Date:** 2026-12-03
- **Impacts:** Phase 3, Phase 5

## Context
SQLite is confirmed as the relational database for TripMate AI. We need structured application persistence, schema migrations, exact `Decimal` preservation, and LangGraph state checkpointing.

## Decision
1. Use **SQLAlchemy 2.x** + **Alembic** with **SQLite** (`WAL` mode and `foreign_keys = ON`).
2. Store monetary `Decimal` values as exact decimal strings / `NUMERIC` without intermediate `float` conversion.
3. Use the **LangGraph SQLite checkpointer** mapped such that **`session_id = thread_id`**, aligning HTTP session records with LangGraph thread state.

## Consequences
- Application tables (`sessions`, `trip_plans`, `agent_runs`) have repeatable versioned migrations via Alembic.
- Multi-turn/resumable graph state is persisted directly in SQLite keyed by `session_id`.

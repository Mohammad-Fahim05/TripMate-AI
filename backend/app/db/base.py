"""SQLAlchemy 2.x declarative base."""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Shared declarative base for all TripMate AI ORM models."""

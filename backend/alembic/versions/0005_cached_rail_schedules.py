"""Add cached_rail_schedules table for 24-hour RailRadar schedule cache.

Revision ID: 0005_cached_rail_schedules
Revises: 0004_cached_routes
Create Date: 2026-12-06 23:45:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0005_cached_rail_schedules"
down_revision: str | Sequence[str] | None = "0004_cached_routes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "cached_rail_schedules",
        sa.Column("route_key", sa.String(length=160), nullable=False),
        sa.Column("origin_city_id", sa.String(length=120), nullable=False),
        sa.Column("destination_city_id", sa.String(length=120), nullable=False),
        sa.Column("train_number", sa.String(length=32), nullable=False),
        sa.Column("train_name", sa.String(length=160), nullable=False),
        sa.Column("duration_minutes", sa.Integer(), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("route_key"),
    )
    op.create_index(
        "ix_cached_rail_schedules_origin", "cached_rail_schedules", ["origin_city_id"]
    )
    op.create_index(
        "ix_cached_rail_schedules_dest", "cached_rail_schedules", ["destination_city_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_cached_rail_schedules_dest", table_name="cached_rail_schedules")
    op.drop_index("ix_cached_rail_schedules_origin", table_name="cached_rail_schedules")
    op.drop_table("cached_rail_schedules")

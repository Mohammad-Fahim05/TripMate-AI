"""Add cached_routes table for persistent OSRM driving distances.

Revision ID: 0004_cached_routes
Revises: 0003_cached_city_catalog
Create Date: 2026-12-04 11:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0004_cached_routes"
down_revision: str | Sequence[str] | None = "0003_cached_city_catalog"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "cached_routes",
        sa.Column("route_key", sa.String(length=160), nullable=False),
        sa.Column("origin_city_id", sa.String(length=120), nullable=False),
        sa.Column("destination_city_id", sa.String(length=120), nullable=False),
        sa.Column("distance_km", sa.Float(), nullable=False),
        sa.Column("duration_minutes", sa.Integer(), nullable=False),
        sa.Column("distance_source", sa.String(length=32), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("route_key"),
    )
    op.create_index("ix_cached_routes_origin", "cached_routes", ["origin_city_id"])
    op.create_index("ix_cached_routes_dest", "cached_routes", ["destination_city_id"])


def downgrade() -> None:
    op.drop_index("ix_cached_routes_dest", table_name="cached_routes")
    op.drop_index("ix_cached_routes_origin", table_name="cached_routes")
    op.drop_table("cached_routes")

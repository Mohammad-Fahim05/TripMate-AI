"""Add cached_city_catalog table for persistent OSM city caching.

Revision ID: 0003_cached_city_catalog
Revises: 0002_daily_token_usage
Create Date: 2026-12-04 10:35:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0003_cached_city_catalog"
down_revision: str | Sequence[str] | None = "0002_daily_token_usage"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "cached_city_catalog",
        sa.Column("city_slug", sa.String(length=120), nullable=False),
        sa.Column("city_name", sa.String(length=120), nullable=False),
        sa.Column("state", sa.String(length=120), nullable=False),
        sa.Column("lat", sa.Float(), nullable=False),
        sa.Column("lng", sa.Float(), nullable=False),
        sa.Column("country_code", sa.String(length=8), nullable=False),
        sa.Column("is_verified", sa.Boolean(), nullable=False),
        sa.Column("attractions_json", sa.Text(), nullable=False),
        sa.Column("hotels_json", sa.Text(), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("city_slug"),
    )


def downgrade() -> None:
    op.drop_table("cached_city_catalog")

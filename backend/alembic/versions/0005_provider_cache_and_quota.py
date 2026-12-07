"""Add provider_cache_entries and monthly_api_quotas tables.

Revision ID: 0005_provider_cache_and_quota
Revises: 0004_cached_routes
Create Date: 2026-12-08 00:20:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0005_provider_cache_and_quota"
down_revision: str | Sequence[str] | None = "0004_cached_routes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "provider_cache_entries",
        sa.Column("cache_key", sa.String(length=255), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("retrieved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("cache_key"),
    )
    op.create_index(
        "ix_provider_cache_entries_provider", "provider_cache_entries", ["provider"]
    )
    op.create_index(
        "ix_provider_cache_entries_expires_at", "provider_cache_entries", ["expires_at"]
    )

    op.create_table(
        "monthly_api_quotas",
        sa.Column("quota_key", sa.String(length=64), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("year_month", sa.String(length=7), nullable=False),
        sa.Column("request_count", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("quota_key"),
    )
    op.create_index("ix_monthly_api_quotas_provider", "monthly_api_quotas", ["provider"])


def downgrade() -> None:
    op.drop_index("ix_monthly_api_quotas_provider", table_name="monthly_api_quotas")
    op.drop_table("monthly_api_quotas")
    op.drop_index("ix_provider_cache_entries_expires_at", table_name="provider_cache_entries")
    op.drop_index("ix_provider_cache_entries_provider", table_name="provider_cache_entries")
    op.drop_table("provider_cache_entries")

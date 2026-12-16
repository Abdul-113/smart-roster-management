"""Add optimistic revision, published_at on rosters, and append-only violation_overrides table.

Revision ID: 0004_edit_overrides_publish
Revises: 0003_leave_approved_and_repair
Create Date: 2026-12-15 22:25:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004_edit_overrides_publish"
down_revision = "0003_leave_approved_and_repair"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "rosters",
        sa.Column("revision", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "rosters",
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "violation_overrides",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("roster_id", sa.Integer(), nullable=False),
        sa.Column("violation_key", sa.String(length=255), nullable=False),
        sa.Column("code", sa.String(length=60), nullable=False),
        sa.Column("on_date", sa.Date(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("override_by", sa.String(length=120), nullable=False),
        sa.Column("override_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["roster_id"], ["rosters.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_violation_overrides_roster_key",
        "violation_overrides",
        ["roster_id", "violation_key"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_violation_overrides_roster_key", table_name="violation_overrides")
    op.drop_table("violation_overrides")
    op.drop_column("rosters", "published_at")
    op.drop_column("rosters", "revision")

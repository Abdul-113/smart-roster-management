"""Add leave_requests.approved_at and repair job metadata columns on generation_jobs.

Revision ID: 0003_leave_approved_and_repair
Revises: 0002_generation_jobs
Create Date: 2026-12-15 19:50:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003_leave_approved_and_repair"
down_revision = "0002_generation_jobs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "leave_requests",
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "generation_jobs",
        sa.Column(
            "job_type",
            sa.String(length=20),
            nullable=False,
            server_default="generate",
        ),
    )
    op.add_column(
        "generation_jobs",
        sa.Column("source_roster_id", sa.Integer(), nullable=True),
    )
    op.add_column(
        "generation_jobs",
        sa.Column("leave_request_id", sa.Integer(), nullable=True),
    )
    op.create_check_constraint(
        "ck_generation_jobs_type",
        "generation_jobs",
        "job_type IN ('generate', 'repair')",
    )
    op.create_foreign_key(
        "fk_generation_jobs_source_roster_id",
        "generation_jobs",
        "rosters",
        ["source_roster_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_generation_jobs_leave_request_id",
        "generation_jobs",
        "leave_requests",
        ["leave_request_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_generation_jobs_leave_request_id", "generation_jobs", type_="foreignkey"
    )
    op.drop_constraint(
        "fk_generation_jobs_source_roster_id", "generation_jobs", type_="foreignkey"
    )
    op.drop_constraint("ck_generation_jobs_type", "generation_jobs", type_="check")
    op.drop_column("generation_jobs", "leave_request_id")
    op.drop_column("generation_jobs", "source_roster_id")
    op.drop_column("generation_jobs", "job_type")
    op.drop_column("leave_requests", "approved_at")

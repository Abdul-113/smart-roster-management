"""Add additive generation_jobs table with atomic single-active index.

Revision ID: 0002_generation_jobs
Revises: 0001_initial_schema
Create Date: 2026-12-15 18:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002_generation_jobs"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "generation_jobs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("month", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("stage", sa.String(length=20), nullable=False),
        sa.Column("workers", sa.Integer(), nullable=False),
        sa.Column("time_limit_seconds", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("elapsed_seconds", sa.Float(), nullable=True),
        sa.Column("result_roster_id", sa.Integer(), nullable=True),
        sa.Column("solver_status", sa.String(length=30), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "status IN ('PENDING', 'RUNNING', 'COMPLETED', 'FAILED')",
            name="ck_generation_jobs_status",
        ),
        sa.CheckConstraint(
            "stage IN ('generate', 'optimise', 'validate', 'completed', 'failed')",
            name="ck_generation_jobs_stage",
        ),
        sa.ForeignKeyConstraint(["result_roster_id"], ["rosters.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_generation_jobs_single_active",
        "generation_jobs",
        [sa.text("(1)")],
        unique=True,
        postgresql_where=sa.text("status IN ('PENDING', 'RUNNING')"),
    )


def downgrade() -> None:
    op.drop_index("uq_generation_jobs_single_active", table_name="generation_jobs")
    op.drop_table("generation_jobs")

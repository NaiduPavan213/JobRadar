"""add scheduler and source health tracking

Revision ID: d4c208e619a7
Revises: c183a732fd10
Create Date: 2026-12-30 15:48:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "d4c208e619a7"
down_revision: Union[str, None] = "c183a732fd10"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "job_sources",
        sa.Column("last_successful_collection_at", sa.DateTime(timezone=True)),
    )
    op.add_column(
        "job_sources",
        sa.Column("last_failed_collection_at", sa.DateTime(timezone=True)),
    )
    op.add_column(
        "job_sources",
        sa.Column(
            "consecutive_failures",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )
    op.add_column("job_sources", sa.Column("last_error", sa.Text()))
    op.add_column(
        "job_sources", sa.Column("last_execution_status", sa.String(length=30))
    )
    op.create_check_constraint(
        "ck_job_sources_consecutive_failures",
        "job_sources",
        "consecutive_failures >= 0",
    )
    op.add_column(
        "collection_runs",
        sa.Column(
            "retry_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_collection_runs_retry_count", "collection_runs", "retry_count >= 0"
    )
    op.add_column(
        "processing_runs",
        sa.Column(
            "retry_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_processing_runs_retry_count", "processing_runs", "retry_count >= 0"
    )
    op.create_table(
        "automation_executions",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("execution_type", sa.String(length=40), nullable=False),
        sa.Column("source_id", sa.UUID(), nullable=True),
        sa.Column(
            "status",
            sa.String(length=30),
            server_default=sa.text("'RUNNING'"),
            nullable=False,
        ),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "fetched_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "accepted_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "duplicate_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "processed_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "failed_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "retry_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("error_details", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "execution_type IN ('COLLECTION', 'PROCESSING', 'SOURCE_HEALTH', 'CLEANUP')",
            name="ck_automation_executions_type",
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'RUNNING', 'COMPLETED', "
            "'PARTIALLY_COMPLETED', 'FAILED')",
            name="ck_automation_executions_status",
        ),
        sa.CheckConstraint(
            "fetched_count >= 0", name="ck_automation_executions_fetched_count"
        ),
        sa.CheckConstraint(
            "accepted_count >= 0", name="ck_automation_executions_accepted_count"
        ),
        sa.CheckConstraint(
            "duplicate_count >= 0", name="ck_automation_executions_duplicate_count"
        ),
        sa.CheckConstraint(
            "processed_count >= 0", name="ck_automation_executions_processed_count"
        ),
        sa.CheckConstraint(
            "failed_count >= 0", name="ck_automation_executions_failed_count"
        ),
        sa.CheckConstraint(
            "retry_count >= 0", name="ck_automation_executions_retry_count"
        ),
        sa.ForeignKeyConstraint(["source_id"], ["job_sources.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_automation_executions_type_started",
        "automation_executions",
        ["execution_type", "started_at"],
    )
    op.create_index(
        "ix_automation_executions_status_started",
        "automation_executions",
        ["status", "started_at"],
    )
    op.create_index(
        "uq_automation_executions_active_type",
        "automation_executions",
        ["execution_type"],
        unique=True,
        postgresql_where=sa.text("status = 'RUNNING'"),
    )
    op.create_table(
        "automation_state",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "paused", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("id = 1", name="ck_automation_state_singleton"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.execute("INSERT INTO automation_state (id, paused) VALUES (1, false)")


def downgrade() -> None:
    op.drop_table("automation_state")
    op.drop_index(
        "uq_automation_executions_active_type",
        table_name="automation_executions",
    )
    op.drop_index(
        "ix_automation_executions_status_started",
        table_name="automation_executions",
    )
    op.drop_index(
        "ix_automation_executions_type_started",
        table_name="automation_executions",
    )
    op.drop_table("automation_executions")
    op.drop_constraint(
        "ck_processing_runs_retry_count", "processing_runs", type_="check"
    )
    op.drop_column("processing_runs", "retry_count")
    op.drop_constraint(
        "ck_collection_runs_retry_count", "collection_runs", type_="check"
    )
    op.drop_column("collection_runs", "retry_count")
    op.drop_constraint(
        "ck_job_sources_consecutive_failures", "job_sources", type_="check"
    )
    for column in (
        "last_execution_status",
        "last_error",
        "consecutive_failures",
        "last_failed_collection_at",
        "last_successful_collection_at",
    ):
        op.drop_column("job_sources", column)

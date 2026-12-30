"""reconcile processing schema for already-stamped installations

Revision ID: f6a9c1b3d842
Revises: eb3c92d5a1f4
Create Date: 2026-12-30 14:55:00.000000

"""
from typing import Sequence, Union

from alembic import context, op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "f6a9c1b3d842"
down_revision: Union[str, None] = "eb3c92d5a1f4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, None] = None


def upgrade() -> None:
    if context.is_offline_mode():
        # The base migration already creates this schema; reconciliation needs inspection.
        return

    connection = op.get_bind()
    inspector = sa.inspect(connection)
    tables = set(inspector.get_table_names())

    job_columns = {
        column["name"] for column in inspector.get_columns("jobs")
    }
    missing_job_columns = (
        ("normalized_title", sa.String(length=300), None),
        ("normalized_company", sa.String(length=300), None),
        ("normalized_location", sa.String(length=300), None),
        ("primary_category", sa.String(length=50), None),
        (
            "secondary_tags",
            postgresql.JSONB(astext_type=sa.Text()),
            sa.text("'[]'::jsonb"),
        ),
        ("experience_category", sa.String(length=30), None),
        (
            "score_breakdown",
            postgresql.JSONB(astext_type=sa.Text()),
            sa.text("'{}'::jsonb"),
        ),
        (
            "score_reasons",
            postgresql.JSONB(astext_type=sa.Text()),
            sa.text("'[]'::jsonb"),
        ),
        ("processed_at", sa.DateTime(timezone=True), None),
    )
    for name, column_type, server_default in missing_job_columns:
        if name not in job_columns:
            op.add_column(
                "jobs",
                sa.Column(
                    name,
                    column_type,
                    server_default=server_default,
                    nullable=server_default is None,
                ),
            )
    job_indexes = {index["name"] for index in inspector.get_indexes("jobs")}
    if "ix_jobs_normalized_company_title_location" not in job_indexes:
        op.create_index(
            "ix_jobs_normalized_company_title_location",
            "jobs",
            ["normalized_company", "normalized_title", "normalized_location"],
        )
    for name, column in (
        ("ix_jobs_primary_category", "primary_category"),
        ("ix_jobs_experience_category", "experience_category"),
    ):
        if name not in job_indexes:
            op.create_index(name, "jobs", [column])

    raw_columns = {column["name"] for column in inspector.get_columns("raw_jobs")}
    if "processing_attempts" not in raw_columns:
        op.add_column(
            "raw_jobs",
            sa.Column(
                "processing_attempts",
                sa.Integer(),
                server_default=sa.text("0"),
                nullable=False,
            ),
        )
        op.create_check_constraint(
            "ck_raw_jobs_processing_attempts",
            "raw_jobs",
            "processing_attempts >= 0",
        )
    if "processed_at" not in raw_columns:
        op.add_column(
            "raw_jobs",
            sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        )
    raw_indexes = {index["name"] for index in inspector.get_indexes("raw_jobs")}
    if "ix_raw_jobs_processing_status_discovered_at" not in raw_indexes:
        op.create_index(
            "ix_raw_jobs_processing_status_discovered_at",
            "raw_jobs",
            ["processing_status", "discovered_at"],
        )

    run_columns = {
        column["name"] for column in inspector.get_columns("processing_runs")
    }
    if "batch_size" not in run_columns:
        op.add_column(
            "processing_runs",
            sa.Column(
                "batch_size",
                sa.Integer(),
                server_default=sa.text("100"),
                nullable=False,
            ),
        )
    run_checks = {
        constraint["name"]
        for constraint in inspector.get_check_constraints("processing_runs")
    }
    if "ck_processing_runs_batch_size" not in run_checks:
        op.create_check_constraint(
            "ck_processing_runs_batch_size",
            "processing_runs",
            "batch_size >= 1 AND batch_size <= 500",
        )
    if "ck_processing_runs_handled_le_fetched" not in run_checks:
        op.create_check_constraint(
            "ck_processing_runs_handled_le_fetched",
            "processing_runs",
            "processed_count + duplicate_count <= fetched_count",
        )

    mapping_columns = {
        column["name"]: column
        for column in inspector.get_columns("job_source_mappings")
    }
    for name, column_type in (
        ("external_id", sa.String(length=255)),
        ("source_url", sa.String(length=2048)),
    ):
        if not mapping_columns[name]["nullable"]:
            op.alter_column(
                "job_source_mappings",
                name,
                existing_type=column_type,
                nullable=True,
            )

    if "job_duplicate_candidates" not in tables:
        op.create_table(
            "job_duplicate_candidates",
            sa.Column("id", sa.UUID(), nullable=False),
            sa.Column("job_id", sa.UUID(), nullable=False),
            sa.Column("candidate_job_id", sa.UUID(), nullable=False),
            sa.Column("similarity_score", sa.Float(), nullable=False),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("now()"),
                nullable=False,
            ),
            sa.CheckConstraint(
                "job_id <> candidate_job_id",
                name="ck_job_duplicate_candidate_distinct",
            ),
            sa.CheckConstraint(
                "similarity_score >= 0 AND similarity_score <= 1",
                name="ck_job_duplicate_candidate_similarity",
            ),
            sa.ForeignKeyConstraint(["candidate_job_id"], ["jobs.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["job_id"], ["jobs.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "job_id", "candidate_job_id", name="uq_job_duplicate_candidate_pair"
            ),
        )
        op.create_index(
            "ix_job_duplicate_candidates_candidate_job_id",
            "job_duplicate_candidates",
            ["candidate_job_id"],
        )


def downgrade() -> None:
    pass

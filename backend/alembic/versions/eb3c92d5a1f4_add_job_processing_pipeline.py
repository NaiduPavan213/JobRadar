"""add job processing pipeline metadata

Revision ID: eb3c92d5a1f4
Revises: bd4e2f817c0a
Create Date: 2026-12-30 14:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "eb3c92d5a1f4"
down_revision: Union[str, None] = "bd4e2f817c0a"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "jobs",
        sa.Column("normalized_title", sa.String(length=300), nullable=True),
    )
    op.add_column(
        "jobs",
        sa.Column("normalized_company", sa.String(length=300), nullable=True),
    )
    op.add_column(
        "jobs",
        sa.Column("normalized_location", sa.String(length=300), nullable=True),
    )
    op.add_column("jobs", sa.Column("primary_category", sa.String(length=50), nullable=True))
    op.add_column(
        "jobs",
        sa.Column(
            "secondary_tags",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "jobs", sa.Column("experience_category", sa.String(length=30), nullable=True)
    )
    op.add_column(
        "jobs",
        sa.Column(
            "score_breakdown",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "jobs",
        sa.Column(
            "score_reasons",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "jobs", sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_index(
        "ix_jobs_normalized_company_title_location",
        "jobs",
        ["normalized_company", "normalized_title", "normalized_location"],
    )
    op.create_index("ix_jobs_primary_category", "jobs", ["primary_category"])
    op.create_index("ix_jobs_experience_category", "jobs", ["experience_category"])

    op.add_column(
        "raw_jobs",
        sa.Column(
            "processing_attempts",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )
    op.add_column(
        "raw_jobs", sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_check_constraint(
        "ck_raw_jobs_processing_attempts", "raw_jobs", "processing_attempts >= 0"
    )
    op.create_index(
        "ix_raw_jobs_processing_status_discovered_at",
        "raw_jobs",
        ["processing_status", "discovered_at"],
    )

    op.alter_column(
        "job_source_mappings",
        "external_id",
        existing_type=sa.String(length=255),
        nullable=True,
    )
    op.alter_column(
        "job_source_mappings",
        "source_url",
        existing_type=sa.String(length=2048),
        nullable=True,
    )

    op.create_table(
        "processing_runs",
        sa.Column("id", sa.UUID(), nullable=False),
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
        sa.Column("batch_size", sa.Integer(), server_default=sa.text("100"), nullable=False),
        sa.Column("fetched_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("processed_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("duplicate_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("failed_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("skipped_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.CheckConstraint("fetched_count >= 0", name="ck_processing_runs_fetched_count"),
        sa.CheckConstraint(
            "batch_size >= 1 AND batch_size <= 500",
            name="ck_processing_runs_batch_size",
        ),
        sa.CheckConstraint("processed_count >= 0", name="ck_processing_runs_processed_count"),
        sa.CheckConstraint("duplicate_count >= 0", name="ck_processing_runs_duplicate_count"),
        sa.CheckConstraint("failed_count >= 0", name="ck_processing_runs_failed_count"),
        sa.CheckConstraint("skipped_count >= 0", name="ck_processing_runs_skipped_count"),
        sa.CheckConstraint(
            "processed_count + duplicate_count <= fetched_count",
            name="ck_processing_runs_handled_le_fetched",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_processing_runs_started_at", "processing_runs", ["started_at"])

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
    connection = op.get_bind()
    null_mappings = connection.scalar(
        sa.text(
            "SELECT count(*) FROM job_source_mappings "
            "WHERE external_id IS NULL OR source_url IS NULL"
        )
    )
    if null_mappings:
        raise RuntimeError(
            "Cannot downgrade Phase 4: source mappings contain null IDs or URLs"
        )

    op.drop_index(
        "ix_job_duplicate_candidates_candidate_job_id",
        table_name="job_duplicate_candidates",
    )
    op.drop_table("job_duplicate_candidates")
    op.drop_index("ix_processing_runs_started_at", table_name="processing_runs")
    op.drop_table("processing_runs")

    op.alter_column(
        "job_source_mappings",
        "source_url",
        existing_type=sa.String(length=2048),
        nullable=False,
    )
    op.alter_column(
        "job_source_mappings",
        "external_id",
        existing_type=sa.String(length=255),
        nullable=False,
    )

    op.drop_index("ix_raw_jobs_processing_status_discovered_at", table_name="raw_jobs")
    op.drop_constraint(
        "ck_raw_jobs_processing_attempts", "raw_jobs", type_="check"
    )
    op.drop_column("raw_jobs", "processed_at")
    op.drop_column("raw_jobs", "processing_attempts")

    op.drop_index("ix_jobs_experience_category", table_name="jobs")
    op.drop_index("ix_jobs_primary_category", table_name="jobs")
    op.drop_index(
        "ix_jobs_normalized_company_title_location", table_name="jobs"
    )
    op.drop_column("jobs", "processed_at")
    op.drop_column("jobs", "score_reasons")
    op.drop_column("jobs", "score_breakdown")
    op.drop_column("jobs", "experience_category")
    op.drop_column("jobs", "secondary_tags")
    op.drop_column("jobs", "primary_category")
    op.drop_column("jobs", "normalized_location")
    op.drop_column("jobs", "normalized_company")
    op.drop_column("jobs", "normalized_title")
"""add indexes for automation history and recovery queries

Revision ID: e5a19c7d248b
Revises: d4c208e619a7
Create Date: 2026-12-30 15:54:00.000000

"""
from typing import Sequence, Union

from alembic import op

revision: str = "e5a19c7d248b"
down_revision: Union[str, None] = "d4c208e619a7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(
        "ix_collection_runs_status_started",
        "collection_runs",
        ["status", "started_at"],
    )
    op.create_index(
        "ix_processing_runs_status_started",
        "processing_runs",
        ["status", "started_at"],
    )
    op.create_index(
        "ix_automation_executions_source_id",
        "automation_executions",
        ["source_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_automation_executions_source_id",
        table_name="automation_executions",
    )
    op.drop_index(
        "ix_processing_runs_status_started",
        table_name="processing_runs",
    )
    op.drop_index(
        "ix_collection_runs_status_started",
        table_name="collection_runs",
    )

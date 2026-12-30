"""add collection source configuration and active run guard

Revision ID: bd4e2f817c0a
Revises: 2708a259a052
Create Date: 2026-12-31 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "bd4e2f817c0a"
down_revision: Union[str, None] = "2708a259a052"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "job_sources",
        sa.Column(
            "configuration",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.create_index(
        "uq_collection_runs_active_source",
        "collection_runs",
        ["source_id"],
        unique=True,
        postgresql_where=sa.text("status = 'RUNNING'"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_collection_runs_active_source",
        table_name="collection_runs",
    )
    op.drop_column("job_sources", "configuration")

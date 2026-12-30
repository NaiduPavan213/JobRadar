"""align nullable processing columns from a previously stamped schema

Revision ID: c183a732fd10
Revises: f6a9c1b3d842
Create Date: 2026-12-30 14:57:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "c183a732fd10"
down_revision: Union[str, None] = "f6a9c1b3d842"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, None] = None


def upgrade() -> None:
    op.alter_column(
        "jobs",
        "primary_category",
        existing_type=sa.String(length=50),
        nullable=True,
    )
    op.alter_column(
        "jobs",
        "experience_category",
        existing_type=sa.String(length=30),
        nullable=True,
    )
    op.alter_column(
        "processing_runs",
        "batch_size",
        existing_type=sa.Integer(),
        existing_nullable=False,
        server_default=sa.text("100"),
    )


def downgrade() -> None:
    pass

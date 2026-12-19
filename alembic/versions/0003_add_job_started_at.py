"""add started_at column to jobs

Revision ID: 0003_add_job_started_at
Revises: 0002_seed_sample_data
Create Date: 2026-12-19 22:30:00

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003_add_job_started_at"
down_revision: Union[str, Sequence[str], None] = "0002_seed_sample_data"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "jobs",
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("jobs", "started_at")

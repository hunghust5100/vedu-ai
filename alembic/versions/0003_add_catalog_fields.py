"""add catalog fields to service_configs

Revision ID: 0003_add_catalog_fields
Revises: 0002_add_outbox_events
Create Date: 2026-12-19 23:32:00

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003_add_catalog_fields"
down_revision: Union[str, Sequence[str], None] = "0002_add_outbox_events"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("service_configs", sa.Column("public_name", sa.String(length=120), nullable=True))
    op.add_column("service_configs", sa.Column("description", sa.String(length=300), nullable=True))
    op.add_column("service_configs", sa.Column("tier", sa.String(length=32), nullable=True))
    op.add_column(
        "service_configs",
        sa.Column(
            "expose_to_client",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
    )
    op.add_column(
        "service_configs",
        sa.Column(
            "display_order",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_service_configs_catalog",
        "service_configs",
        ["service_code", "is_active", "expose_to_client", "display_order"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_service_configs_catalog", table_name="service_configs")
    op.drop_column("service_configs", "display_order")
    op.drop_column("service_configs", "expose_to_client")
    op.drop_column("service_configs", "tier")
    op.drop_column("service_configs", "description")
    op.drop_column("service_configs", "public_name")

"""add boq monthly allocations json column

Revision ID: b9d3e5f2a1c4
Revises: a8c2f4d1e7b9
Create Date: 2026-12-29 16:00:00.000000+00:00
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "b9d3e5f2a1c4"
down_revision: str | None = "a8c2f4d1e7b9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("boq_items", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("monthly_allocations_json", sa.Text(), nullable=False, server_default="{}")
        )


def downgrade() -> None:
    with op.batch_alter_table("boq_items", schema=None) as batch_op:
        batch_op.drop_column("monthly_allocations_json")

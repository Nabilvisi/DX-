"""add preliminaries params and multicurrency boq columns

Revision ID: f6a1d8e3b9c5
Revises: e5b9c3d2a8f4
Create Date: 2026-12-29 14:00:00.000000+00:00
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "f6a1d8e3b9c5"
down_revision: str | None = "e5b9c3d2a8f4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("project_runs", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("boq_params_json", sa.Text(), nullable=False, server_default="{}")
        )

    with op.batch_alter_table("boq_items", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("section_code", sa.String(length=24), nullable=False, server_default="")
        )
        batch_op.add_column(
            sa.Column("currency", sa.String(length=8), nullable=False, server_default="USD")
        )
        batch_op.add_column(
            sa.Column("unit_rate_native", sa.Float(), nullable=False, server_default="0")
        )
        batch_op.add_column(
            sa.Column("total_cost_idr", sa.Float(), nullable=False, server_default="0")
        )
        batch_op.add_column(sa.Column("opt_quantity", sa.Float(), nullable=True))
        batch_op.add_column(
            sa.Column("total_cost_opt_usd", sa.Float(), nullable=False, server_default="0")
        )
        batch_op.add_column(
            sa.Column("total_cost_opt_idr", sa.Float(), nullable=False, server_default="0")
        )
        batch_op.add_column(sa.Column("schedule_start_month", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("schedule_end_month", sa.Float(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("boq_items", schema=None) as batch_op:
        batch_op.drop_column("schedule_end_month")
        batch_op.drop_column("schedule_start_month")
        batch_op.drop_column("total_cost_opt_idr")
        batch_op.drop_column("total_cost_opt_usd")
        batch_op.drop_column("opt_quantity")
        batch_op.drop_column("total_cost_idr")
        batch_op.drop_column("unit_rate_native")
        batch_op.drop_column("currency")
        batch_op.drop_column("section_code")

    with op.batch_alter_table("project_runs", schema=None) as batch_op:
        batch_op.drop_column("boq_params_json")

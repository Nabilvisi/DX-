"""add task links milestone calendar

Revision ID: a7c4e9b2d1f0
Revises: 6813d1f86ba5
Create Date: 2026-12-18 14:55:00.000000+00:00

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "a7c4e9b2d1f0"
down_revision: Union[str, Sequence[str], None] = "6813d1f86ba5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("project_tasks", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("predecessors_json", sa.Text(), nullable=False, server_default="[]")
        )
        batch_op.add_column(
            sa.Column("is_milestone", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch_op.add_column(
            sa.Column("calendar_name", sa.String(length=120), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table("project_tasks", schema=None) as batch_op:
        batch_op.drop_column("calendar_name")
        batch_op.drop_column("is_milestone")
        batch_op.drop_column("predecessors_json")

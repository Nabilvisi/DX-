"""add project archived fields

Revision ID: c9f2a4b7e1d0
Revises: b8e5f1a3c2d9
Create Date: 2026-12-21 03:00:00.000000+00:00

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "c9f2a4b7e1d0"
down_revision: Union[str, Sequence[str], None] = "b8e5f1a3c2d9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("project_runs", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("is_archived", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch_op.add_column(
            sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table("project_runs", schema=None) as batch_op:
        batch_op.drop_column("archived_at")
        batch_op.drop_column("is_archived")

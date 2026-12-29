"""add private rate library table

Revision ID: a8c2f4d1e7b9
Revises: f6a1d8e3b9c5
Create Date: 2026-12-29 15:00:00.000000+00:00
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "a8c2f4d1e7b9"
down_revision: str | None = "f6a1d8e3b9c5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "private_rate_items",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("rate_code", sa.String(length=64), nullable=False),
        sa.Column("section_code", sa.String(length=24), nullable=False, server_default=""),
        sa.Column("category", sa.String(length=40), nullable=False, server_default="Prelim: Temp. Works"),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("unit", sa.String(length=24), nullable=False, server_default="unit"),
        sa.Column("currency", sa.String(length=8), nullable=False, server_default="IDR"),
        sa.Column("unit_rate_native", sa.Float(), nullable=False, server_default="0"),
        sa.Column("tier_rules_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("source_tag", sa.String(length=80), nullable=False, server_default="manual"),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("updated_by_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["updated_by_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("private_rate_items", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_private_rate_items_id"), ["id"], unique=False)
        batch_op.create_index(batch_op.f("ix_private_rate_items_rate_code"), ["rate_code"], unique=True)


def downgrade() -> None:
    with op.batch_alter_table("private_rate_items", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_private_rate_items_rate_code"))
        batch_op.drop_index(batch_op.f("ix_private_rate_items_id"))
    op.drop_table("private_rate_items")

"""add formula_templates and boq_items tables

Revision ID: e5b9c3d2a8f4
Revises: d4a8e2c1f7b3
Create Date: 2026-12-29 02:50:00.000000+00:00

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "e5b9c3d2a8f4"
down_revision: Union[str, Sequence[str], None] = "d4a8e2c1f7b3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("project_runs", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("boq_version", sa.Integer(), nullable=False, server_default="0")
        )

    op.create_table(
        "formula_templates",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("category", sa.String(length=40), nullable=False),
        sa.Column("calc_type", sa.String(length=24), nullable=False),
        sa.Column("expression", sa.Text(), nullable=False),
        sa.Column("variables_schema_json", sa.Text(), nullable=False),
        sa.Column("output_unit", sa.String(length=24), nullable=False),
        sa.Column("rounding_mode", sa.String(length=24), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_by_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("formula_templates", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_formula_templates_code"), ["code"], unique=True)
        batch_op.create_index(batch_op.f("ix_formula_templates_id"), ["id"], unique=False)

    op.create_table(
        "boq_items",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("item_code", sa.String(length=40), nullable=False),
        sa.Column("wbs_code", sa.String(length=40), nullable=False),
        sa.Column("work_package", sa.String(length=32), nullable=False),
        sa.Column("description", sa.String(length=240), nullable=False),
        sa.Column("formula_template_id", sa.Integer(), nullable=True),
        sa.Column("formula_code", sa.String(length=64), nullable=True),
        sa.Column("formula_version", sa.Integer(), nullable=True),
        sa.Column("formula_expression_snapshot", sa.Text(), nullable=True),
        sa.Column("inputs_json", sa.Text(), nullable=False),
        sa.Column("computed_quantity", sa.Float(), nullable=False),
        sa.Column("unit", sa.String(length=24), nullable=False),
        sa.Column("unit_rate_usd", sa.Float(), nullable=False),
        sa.Column("total_cost_usd", sa.Float(), nullable=False),
        sa.Column("depends_on_codes_json", sa.Text(), nullable=False),
        sa.Column("eval_status", sa.String(length=24), nullable=False),
        sa.Column("eval_error", sa.Text(), nullable=True),
        sa.Column("eval_trace_json", sa.Text(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("updated_by_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["formula_template_id"], ["formula_templates.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["project_id"], ["project_runs.id"]),
        sa.ForeignKeyConstraint(["updated_by_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "item_code", name="uq_boq_items_project_item_code"),
    )
    with op.batch_alter_table("boq_items", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_boq_items_id"), ["id"], unique=False)
        batch_op.create_index(batch_op.f("ix_boq_items_project_id"), ["project_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("boq_items", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_boq_items_project_id"))
        batch_op.drop_index(batch_op.f("ix_boq_items_id"))
    op.drop_table("boq_items")

    with op.batch_alter_table("formula_templates", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_formula_templates_id"))
        batch_op.drop_index(batch_op.f("ix_formula_templates_code"))
    op.drop_table("formula_templates")

    with op.batch_alter_table("project_runs", schema=None) as batch_op:
        batch_op.drop_column("boq_version")

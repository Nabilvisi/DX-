"""add estimate_versions, outbox_jobs, and chat telemetry columns

Revision ID: d4a8e2c1f7b3
Revises: c9f2a4b7e1d0
Create Date: 2026-12-25 09:00:00.000000+00:00

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "d4a8e2c1f7b3"
down_revision: Union[str, Sequence[str], None] = "c9f2a4b7e1d0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "estimate_versions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("assumptions_json", sa.Text(), nullable=False),
        sa.Column("data_bank_version", sa.String(length=120), nullable=False),
        sa.Column("created_by_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["project_id"], ["project_runs.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "version_number", name="uq_estimate_versions_project_version"),
    )
    with op.batch_alter_table("estimate_versions", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_estimate_versions_id"), ["id"], unique=False)
        batch_op.create_index(batch_op.f("ix_estimate_versions_project_id"), ["project_id"], unique=False)

    op.create_table(
        "outbox_jobs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=160), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("job_type", sa.String(length=64), nullable=False),
        sa.Column("estimate_version_id", sa.Integer(), nullable=True),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["estimate_version_id"], ["estimate_versions.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["project_id"], ["project_runs.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("outbox_jobs", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_outbox_jobs_id"), ["id"], unique=False)
        batch_op.create_index(batch_op.f("ix_outbox_jobs_idempotency_key"), ["idempotency_key"], unique=True)
        batch_op.create_index(batch_op.f("ix_outbox_jobs_project_id"), ["project_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_outbox_jobs_status"), ["status"], unique=False)

    with op.batch_alter_table("chat_messages", schema=None) as batch_op:
        batch_op.add_column(sa.Column("model_name", sa.String(length=120), nullable=True))
        batch_op.add_column(sa.Column("tool_invoked", sa.String(length=80), nullable=True))
        batch_op.add_column(
            sa.Column("token_usage_json", sa.Text(), nullable=False, server_default="{}")
        )


def downgrade() -> None:
    with op.batch_alter_table("chat_messages", schema=None) as batch_op:
        batch_op.drop_column("token_usage_json")
        batch_op.drop_column("tool_invoked")
        batch_op.drop_column("model_name")

    with op.batch_alter_table("outbox_jobs", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_outbox_jobs_status"))
        batch_op.drop_index(batch_op.f("ix_outbox_jobs_project_id"))
        batch_op.drop_index(batch_op.f("ix_outbox_jobs_idempotency_key"))
        batch_op.drop_index(batch_op.f("ix_outbox_jobs_id"))
    op.drop_table("outbox_jobs")

    with op.batch_alter_table("estimate_versions", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_estimate_versions_project_id"))
        batch_op.drop_index(batch_op.f("ix_estimate_versions_id"))
    op.drop_table("estimate_versions")

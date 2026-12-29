from __future__ import annotations

from datetime import datetime, timezone
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    email: Mapped[str] = mapped_column(String(160), unique=True, index=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(160), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    role: Mapped[str] = mapped_column(String(40), nullable=False)  # pm | cm | procurement
    department: Mapped[str] = mapped_column(String(160), default="Engineering Dept – Jakarta HQ")
    title_badge: Mapped[str] = mapped_column(String(120), default="Project Manager")
    auth_provider: Mapped[str] = mapped_column(String(20), default="local")  # local | entra
    entra_oid: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ProjectRun(Base):
    __tablename__ = "project_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, index=True)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    client_name: Mapped[str] = mapped_column(String(240), nullable=False)
    project_type: Mapped[str] = mapped_column(String(80), nullable=False)
    gfa_sqm: Mapped[float] = mapped_column(Float, nullable=False)
    target_duration_months: Mapped[int] = mapped_column(Integer, nullable=False)
    selected_mode: Mapped[str] = mapped_column(String(40), default="pm")

    pipeline_stage: Mapped[str] = mapped_column(String(32), default="PLAN")
    pipeline_progress: Mapped[int] = mapped_column(Integer, default=10)
    pipeline_message: Mapped[str] = mapped_column(String(280), default="Queued for estimation")
    pipeline_milestones_json: Mapped[str] = mapped_column(Text, default="[]")

    uploaded_files_json: Mapped[str] = mapped_column(Text, default="[]")
    parsed_inputs_json: Mapped[str] = mapped_column(Text, default="{}")
    parsed_tasks_json: Mapped[str] = mapped_column(Text, default="[]")
    assumptions_json: Mapped[str] = mapped_column(Text, default="{}")
    estimation_json: Mapped[str] = mapped_column(Text, default="{}")
    matched_benchmarks_json: Mapped[str] = mapped_column(Text, default="[]")

    schedule_source: Mapped[str] = mapped_column(String(32), default="benchmark_template")
    task_version: Mapped[int] = mapped_column(Integer, default=0)
    boq_version: Mapped[int] = mapped_column(Integer, default=0)
    boq_params_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)

    ai_generation_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    human_review_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    dashboard_first_opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    review_status: Mapped[str] = mapped_column(String(32), default="draft")  # draft | approved
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    reviews: Mapped[list["ReviewRecord"]] = relationship(
        "ReviewRecord", back_populates="project", cascade="all, delete-orphan"
    )
    messages: Mapped[list["ChatMessage"]] = relationship(
        "ChatMessage", back_populates="project", cascade="all, delete-orphan"
    )
    audit_logs: Mapped[list["AuditLog"]] = relationship(
        "AuditLog", back_populates="project", cascade="all, delete-orphan"
    )
    tasks: Mapped[list["ProjectTask"]] = relationship(
        "ProjectTask", back_populates="project", cascade="all, delete-orphan"
    )
    boq_items: Mapped[list["BOQItem"]] = relationship(
        "BOQItem", back_populates="project", cascade="all, delete-orphan"
    )
    pilot_feedbacks: Mapped[list["PilotFeedback"]] = relationship(
        "PilotFeedback", back_populates="project", cascade="all, delete-orphan"
    )
    members: Mapped[list["ProjectMember"]] = relationship(
        "ProjectMember", back_populates="project", cascade="all, delete-orphan"
    )
    estimate_versions: Mapped[list["EstimateVersion"]] = relationship(
        "EstimateVersion", back_populates="project", cascade="all, delete-orphan"
    )
    outbox_jobs: Mapped[list["OutboxJob"]] = relationship(
        "OutboxJob", back_populates="project", cascade="all, delete-orphan"
    )


class ProjectMember(Base):
    __tablename__ = "project_members"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("project_runs.id"), index=True, nullable=False)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), index=True, nullable=False)
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    project: Mapped["ProjectRun"] = relationship("ProjectRun", back_populates="members")


class EstimateVersion(Base):
    __tablename__ = "estimate_versions"
    __table_args__ = (
        UniqueConstraint("project_id", "version_number", name="uq_estimate_versions_project_version"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("project_runs.id"), index=True, nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    assumptions_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    data_bank_version: Mapped[str] = mapped_column(String(120), default="local_json_mirror", nullable=False)
    created_by_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    project: Mapped["ProjectRun"] = relationship("ProjectRun", back_populates="estimate_versions")


class OutboxJob(Base):
    __tablename__ = "outbox_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    idempotency_key: Mapped[str] = mapped_column(String(160), unique=True, index=True, nullable=False)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("project_runs.id"), index=True, nullable=False)
    job_type: Mapped[str] = mapped_column(String(64), default="estimation_pipeline", nullable=False)
    estimate_version_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("estimate_versions.id", ondelete="SET NULL"), nullable=True
    )
    payload_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="QUEUED", index=True, nullable=False)  # QUEUED|RUNNING|RETRY_WAIT|SUCCEEDED|DEAD
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    project: Mapped["ProjectRun"] = relationship("ProjectRun", back_populates="outbox_jobs")
    estimate_version: Mapped["EstimateVersion | None"] = relationship("EstimateVersion")


class ProjectTask(Base):
    __tablename__ = "project_tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("project_runs.id"), index=True, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    wbs_code: Mapped[str] = mapped_column(String(40), default="1", nullable=False)
    task_name: Mapped[str] = mapped_column(String(240), nullable=False)
    work_package: Mapped[str] = mapped_column(String(32), nullable=False)  # Substructure|Superstructure|Façade|Finishing|MEP
    start_week: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    duration_weeks: Mapped[float] = mapped_column(Float, default=4.0, nullable=False)
    weight_pct: Mapped[float] = mapped_column(Float, default=10.0, nullable=False)
    percent_complete: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    predecessors_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    is_milestone: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    calendar_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    updated_by_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    project: Mapped["ProjectRun"] = relationship("ProjectRun", back_populates="tasks")


class PilotFeedback(Base):
    __tablename__ = "pilot_feedback"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("project_runs.id"), index=True, nullable=False)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    reviewer_name: Mapped[str] = mapped_column(String(160), nullable=False)
    reviewer_role: Mapped[str] = mapped_column(String(20), nullable=False)  # pm|tender_pm|dept_head|management|ied
    ai_run_seconds: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    human_review_minutes: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    baseline_manual_hours: Mapped[float] = mapped_column(Float, default=56.0, nullable=False)
    accuracy_score_1_to_5: Mapped[int] = mapped_column(Integer, nullable=False)
    usability_score_1_to_5: Mapped[int] = mapped_column(Integer, nullable=False)
    estimated_cost_variance_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    comments: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    project: Mapped["ProjectRun"] = relationship("ProjectRun", back_populates="pilot_feedbacks")


class ReviewRecord(Base):
    __tablename__ = "review_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("project_runs.id"), index=True)
    reviewer_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"))
    reviewer_name: Mapped[str] = mapped_column(String(160), nullable=False)
    checklist_json: Mapped[str] = mapped_column(Text, nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="")
    approved: Mapped[bool] = mapped_column(Boolean, default=True)
    signed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    project: Mapped["ProjectRun"] = relationship("ProjectRun", back_populates="reviews")


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("project_runs.id"), index=True)
    sender: Mapped[str] = mapped_column(String(24), nullable=False)  # user | assistant
    content: Mapped[str] = mapped_column(Text, nullable=False)
    provider_used: Mapped[str] = mapped_column(String(40), default="rule_engine")
    model_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    tool_invoked: Mapped[str | None] = mapped_column(String(80), nullable=True)
    token_usage_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    citations_json: Mapped[str] = mapped_column(Text, default="[]")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    project: Mapped["ProjectRun"] = relationship("ProjectRun", back_populates="messages")


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    project_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("project_runs.id"), index=True, nullable=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"))
    user_name: Mapped[str] = mapped_column(String(160), nullable=False)
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    details_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    project: Mapped["ProjectRun | None"] = relationship("ProjectRun", back_populates="audit_logs")


class FormulaTemplate(Base):
    __tablename__ = "formula_templates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    category: Mapped[str] = mapped_column(String(40), default="General", nullable=False)
    calc_type: Mapped[str] = mapped_column(String(24), default="quantity", nullable=False)  # quantity | cost
    expression: Mapped[str] = mapped_column(Text, nullable=False)
    variables_schema_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    output_unit: Mapped[str] = mapped_column(String(24), default="unit", nullable=False)
    rounding_mode: Mapped[str] = mapped_column(String(24), default="round_2", nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    boq_items: Mapped[list["BOQItem"]] = relationship("BOQItem", back_populates="formula_template")


class BOQItem(Base):
    __tablename__ = "boq_items"
    __table_args__ = (
        UniqueConstraint("project_id", "item_code", name="uq_boq_items_project_item_code"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("project_runs.id"), index=True, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    item_code: Mapped[str] = mapped_column(String(40), nullable=False)
    wbs_code: Mapped[str] = mapped_column(String(40), default="1", nullable=False)
    work_package: Mapped[str] = mapped_column(String(32), default="Superstructure", nullable=False)
    section_code: Mapped[str] = mapped_column(String(24), default="", nullable=False)
    description: Mapped[str] = mapped_column(String(240), nullable=False)
    formula_template_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("formula_templates.id", ondelete="SET NULL"), nullable=True
    )
    formula_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    formula_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    formula_expression_snapshot: Mapped[str | None] = mapped_column(Text, nullable=True)
    inputs_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    computed_quantity: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    unit: Mapped[str] = mapped_column(String(24), default="unit", nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="USD", nullable=False)
    unit_rate_native: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    unit_rate_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    total_cost_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    total_cost_idr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    opt_quantity: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_cost_opt_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    total_cost_opt_idr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    schedule_start_month: Mapped[float | None] = mapped_column(Float, nullable=True)
    schedule_end_month: Mapped[float | None] = mapped_column(Float, nullable=True)
    monthly_allocations_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    depends_on_codes_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    eval_status: Mapped[str] = mapped_column(String(24), default="OK", nullable=False)  # OK | ERROR | MANUAL
    eval_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    eval_trace_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    updated_by_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    project: Mapped["ProjectRun"] = relationship("ProjectRun", back_populates="boq_items")
    formula_template: Mapped["FormulaTemplate | None"] = relationship("FormulaTemplate", back_populates="boq_items")


class PrivateRateItem(Base):
    __tablename__ = "private_rate_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    rate_code: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    section_code: Mapped[str] = mapped_column(String(24), default="", nullable=False)
    category: Mapped[str] = mapped_column(String(40), default="Prelim: Temp. Works", nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    unit: Mapped[str] = mapped_column(String(24), default="unit", nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="IDR", nullable=False)
    unit_rate_native: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    tier_rules_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    source_tag: Mapped[str] = mapped_column(String(80), default="manual", nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    updated_by_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


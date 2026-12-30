from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from pydantic import AliasChoices, BaseModel, Field, model_validator

RoleType = Literal["pm", "cm", "procurement"]
ViewModeType = Literal["pm", "construction", "procurement"]
ProjectCategoryType = Literal[
    "high_rise_commercial",
    "industrial_factory",
    "residential",
    "infrastructure",
    "mixed_use",
]
WorkPackageTaskType = Literal[
    "Substructure",
    "Superstructure",
    "Façade",
    "Finishing",
    "MEP",
]
PilotRoleType = Literal["pm", "tender_pm", "dept_head", "management", "ied", "cm", "procurement"]
ReadinessStatusType = Literal["LIVE", "LOCAL_FALLBACK", "MISSING_CONFIG"]


class DemoAccountInfo(BaseModel):
    email: str
    password_hint: str
    full_name: str
    role: RoleType
    title_badge: str
    department: str
    allowed_modes: list[ViewModeType]
    default_mode: ViewModeType
    description: str


class LoginRequest(BaseModel):
    email: str
    password: str


class AuthConfigResponse(BaseModel):
    auth_mode: Literal["local", "entra", "hybrid"]
    local_login_enabled: bool
    demo_accounts_enabled: bool
    auto_local_session: bool = False
    entra_enabled: bool
    entra_tenant_id: str | None = None
    entra_client_id: str | None = None
    entra_api_scope: str | None = None


class UserResponse(BaseModel):
    id: int
    email: str
    full_name: str
    role: RoleType
    title_badge: str
    department: str
    allowed_modes: list[ViewModeType]
    default_mode: ViewModeType
    auth_provider: str = "local"


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=10, max_length=128)


class ChangePasswordResponse(BaseModel):
    status: str = "ok"
    message: str
    access_token: str
    token_type: str = "bearer"
    user: UserResponse


class AssumptionsModel(BaseModel):
    tower_cranes_override: int | None = Field(default=None, ge=1, le=10)
    duration_buffer_pct: float = Field(default=0.0, ge=-25.0, le=40.0)
    cost_contingency_pct: float | None = Field(default=10.0, ge=0.0, le=30.0)
    manpower_productivity_factor: float = Field(default=1.0, ge=0.70, le=1.35)


class ReviewChecklistModel(BaseModel):
    substructure_duration_verified: bool = False
    equipment_quantities_confirmed: bool = False
    manpower_histogram_checked: bool = False
    cost_contingency_reviewed: bool = False


class ReviewSignOffRequest(BaseModel):
    reviewer_name: str = Field(..., min_length=2, max_length=160)
    checklist: ReviewChecklistModel
    notes: str = Field(default="", max_length=2000)
    approved: bool = True


class ReviewRecordResponse(BaseModel):
    id: int
    reviewer_name: str
    checklist: ReviewChecklistModel
    notes: str
    approved: bool
    signed_at: datetime


class PipelineMilestone(BaseModel):
    stage: str
    title: str
    detail: str
    data: dict[str, Any] = {}
    elapsed_seconds: float = 0.0


class PipelineStatusResponse(BaseModel):
    id: str
    title: str
    stage: Literal["PLAN", "GENERATE", "REVIEW", "LAUNCH", "FAILED"]
    stage_index: int  # 1..4
    progress_pct: int
    status_message: str
    steps_completed: list[str]
    is_ready: bool
    milestones: list[PipelineMilestone] = []
    ai_generation_seconds: float | None = None
    sla_seconds: int = 300
    sla_met: bool | None = None
    parsing_telemetry: list[dict[str, Any]] = []


class ProjectSummaryItem(BaseModel):
    id: str
    title: str
    client_name: str
    project_type: str
    gfa_sqm: float
    target_duration_months: int
    selected_mode: ViewModeType
    review_status: Literal["draft", "approved"]
    is_archived: bool = False
    archived_at: datetime | None = None
    created_at: datetime


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    active_mode: ViewModeType | None = None


class ChatMessageItem(BaseModel):
    id: int
    sender: Literal["user", "assistant"]
    content: str
    provider_used: str
    latency_ms: int | None = None
    citations: list[dict[str, Any]] = []
    created_at: datetime


class ChatHistoryResponse(BaseModel):
    messages: list[ChatMessageItem]
    suggested_prompts: list[str]
    active_provider: str


class ExportPptxRequest(BaseModel):
    draft_preview: bool = False
    active_mode: ViewModeType = "pm"
    as_of_month: int | None = None
    include_wbs: bool = False


class ExportOnePagerPdfRequest(BaseModel):
    draft_preview: bool = False
    active_mode: ViewModeType = "pm"
    as_of_month: int | None = None


class SystemComponentStatus(BaseModel):
    status: ReadinessStatusType
    active_provider: str
    configured: bool
    detail: str
    connected: bool | None = None


class SystemReadinessResponse(BaseModel):
    app_env: str
    overall_mode: Literal["production", "demo"]
    checked_at: datetime
    components: dict[str, SystemComponentStatus]
    security: dict[str, Any] = {}


class SystemMetricsResponse(BaseModel):
    window_hours: int
    checked_at: datetime
    projects_total: int
    projects_window: int
    failed_projects_window: int
    avg_pipeline_seconds: float | None = None
    chat_turns_window: int
    chat_by_provider: dict[str, int]
    fallback_rate_pct: float
    avg_chat_latency_ms: float | None = None
    p95_chat_latency_ms: int | None = None
    wbs_tool_invocations_window: int
    outbox_counts: dict[str, int]
    active_users_total: int
    pilot_feedback_count: int


class LlmTestResponse(BaseModel):
    provider_used: str
    success: bool
    latency_ms: int
    error_class: str | None = None
    detail: str = ""


class BenchmarkSyncResponse(BaseModel):
    status: str
    source: str
    record_count: int
    synced_at: datetime
    error_class: str | None = None
    detail: str = ""


class BenchmarkExcelUploadResponse(BaseModel):
    status: str
    source: str
    record_count: int
    total_benchmarks: int
    rows_validated: int
    inserted: int
    updated: int
    batch_deduplicated: int = 0
    synced_at: datetime
    detail: str = ""


class TaskPredecessorLink(BaseModel):
    predecessor_wbs: str = Field(..., min_length=1, max_length=64)
    link_type: Literal["FS", "SS", "FF", "SF"] = "FS"
    lag_days: float = 0.0
    raw: str | None = None


class ProjectTaskInput(BaseModel):
    wbs_code: str = Field(..., min_length=1, max_length=40)
    task_name: str = Field(..., min_length=1, max_length=240)
    work_package: WorkPackageTaskType
    start_week: int = Field(..., ge=1, le=500)
    duration_weeks: float = Field(..., ge=0.0, le=300.0)
    weight_pct: float = Field(..., ge=0.0, le=100.0)
    percent_complete: float = Field(..., ge=0.0, le=100.0)
    is_milestone: bool = False
    calendar_name: str | None = None
    predecessors: list[TaskPredecessorLink] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_milestone_duration(self) -> "ProjectTaskInput":
        if not self.is_milestone and self.duration_weeks <= 0.0:
            raise ValueError("Non-milestone tasks must have duration_weeks > 0.")
        return self


class ProjectTaskResponse(ProjectTaskInput):
    id: int
    sort_order: int


class ProjectTasksResponse(BaseModel):
    project_id: str
    version: int
    schedule_source: str
    project_start_date: str
    tasks: list[ProjectTaskResponse]
    calendars: list[dict[str, Any]] = Field(default_factory=list)


class UpdateProjectTasksRequest(BaseModel):
    tasks: list[ProjectTaskInput] = Field(..., min_length=1, max_length=500)
    expected_task_version: int | None = Field(
        default=None,
        ge=0,
        validation_alias=AliasChoices("expected_task_version", "expected_version"),
    )

    @property
    def expected_version(self) -> int | None:
        return self.expected_task_version

    @model_validator(mode="after")
    def _check_total_weight(self) -> "UpdateProjectTasksRequest":
        total_w = sum(t.weight_pct for t in self.tasks)
        if total_w <= 0.0:
            raise ValueError("Total task weight_pct must be greater than 0.")
        return self


class PilotFeedbackCreate(BaseModel):
    reviewer_name: str = Field(..., min_length=2, max_length=160)
    reviewer_role: PilotRoleType
    accuracy_score_1_to_5: int = Field(..., ge=1, le=5)
    usability_score_1_to_5: int = Field(..., ge=1, le=5)
    human_review_minutes: float | None = Field(default=None, ge=0.1, le=10000.0)
    baseline_manual_hours: float = Field(default=56.0, ge=1.0, le=1000.0)
    estimated_cost_variance_pct: float | None = Field(default=None, ge=-100.0, le=100.0)
    comments: str = Field(default="", max_length=2000)
    is_uat_draft: bool = False


class PilotFeedbackResponse(BaseModel):
    id: int
    project_id: str
    reviewer_name: str
    reviewer_role: PilotRoleType
    ai_run_seconds: float
    human_review_minutes: float
    baseline_manual_hours: float
    accuracy_score_1_to_5: int
    usability_score_1_to_5: int
    estimated_cost_variance_pct: float | None = None
    comments: str
    created_at: datetime


class PilotSummaryResponse(BaseModel):
    total_pilot_projects: int
    feedback_count: int
    distinct_pm_reviewers: int
    distinct_tender_pm_reviewers: int
    pm_target_met: bool
    tender_pm_target_met: bool
    avg_ai_run_seconds: float
    avg_time_to_first_output_seconds: float = 0.0
    avg_time_to_review_ready_minutes: float = 0.0
    ai_sla_met: bool
    avg_time_saved_pct: float
    avg_ai_share_pct: float
    avg_accuracy: float
    avg_usability: float
    avg_cost_variance_pct: float | None = None
    ied_usability_status: Literal["APPROVED", "PENDING", "NOT_APPROVED"]


class ProjectDashboardResponse(BaseModel):
    id: str
    title: str
    client_name: str
    project_type: str
    project_type_label: str
    gfa_sqm: float
    target_duration_months: int
    effective_duration_months: int
    active_mode: ViewModeType
    allowed_modes: list[ViewModeType]
    review_status: Literal["draft", "approved"]
    latest_review: ReviewRecordResponse | None = None
    can_edit_assumptions: bool
    can_approve_review: bool
    can_publish_final_deck: bool
    cost_restricted: bool

    as_of_month: int
    available_months: list[dict[str, Any]]
    uploaded_files: list[dict[str, Any]]
    parsed_highlights: dict[str, Any]
    assumptions: AssumptionsModel
    matched_benchmarks: list[dict[str, Any]]
    sharepoint_source: dict[str, Any]

    ai_generation_seconds: float | None = None
    human_review_seconds: float | None = None
    schedule_source: str = "benchmark_template"
    task_version: int = 0

    kpis: dict[str, Any]
    schedule_module: dict[str, Any]
    equipment_module: dict[str, Any]
    manpower_module: dict[str, Any]
    cost_module: dict[str, Any] | None = None
    procurement_module: dict[str, Any] | None = None
    construction_ops_module: dict[str, Any] | None = None
    audit_trail: list[dict[str, Any]] = []


FormulaCalcType = Literal["quantity", "cost"]
FormulaRoundingMode = Literal[
    "none",
    "round_0",
    "round_2",
    "round_3",
    "ceil",
    "floor",
    "roundup_0",
    "roundup_neg1",
    "roundup_neg2",
    "roundup_neg5",
]
BOQWorkPackageType = Literal[
    "Substructure",
    "Superstructure",
    "Façade",
    "Finishing",
    "MEP",
    "Prelim: Temp. Works",
    "Prelim: Worker's Facility",
    "Prelim: Site Expenses",
]
BOQCurrencyType = Literal["USD", "IDR", "JPY", "SGD", "EUR"]


class FormulaVariableOption(BaseModel):
    label: str = Field(..., min_length=1, max_length=120)
    value: float


class FormulaVariableSchema(BaseModel):
    name: str = Field(..., min_length=1, max_length=64, pattern=r"^[a-zA-Z_][a-zA-Z0-9_]*$")
    label: str = Field(..., min_length=1, max_length=120)
    unit: str = Field(default="", max_length=24)
    default: float | None = None
    min: float | None = None
    max: float | None = None
    required: bool = True
    options: list[FormulaVariableOption] | None = None


class BOQOutlineParams(BaseModel):
    reporting_currency: Literal["USD", "IDR"] = "USD"
    tender_type: Literal["build_only", "design_and_build", "other"] = "build_only"
    budget_category: Literal["minimum", "maximum", "average"] = "minimum"
    power_supply_option: Literal["pln", "genset"] = "pln"
    gfa_sqm: float = Field(default=25000.0, ge=0.0)
    site_area_sqm: float = Field(default=8000.0, ge=0.0)
    footprint_sqm: float = Field(default=5000.0, ge=0.0)
    floors: int = Field(default=12, ge=1)
    duration_months: float = Field(default=18.0, ge=1.0)
    precon_months: float = Field(default=3.0, ge=0.0)
    excavation_start_month: float = Field(default=1.0, ge=0.0)
    excavation_end_month: float = Field(default=3.0, ge=0.0)
    substructure_start_month: float = Field(default=2.5, ge=0.0)
    substructure_end_month: float = Field(default=5.5, ge=0.0)
    superstructure_start_month: float = Field(default=5.0, ge=0.0)
    superstructure_end_month: float = Field(default=12.0, ge=0.0)
    mep_start_month: float = Field(default=8.0, ge=0.0)
    mep_end_month: float = Field(default=17.0, ge=0.0)
    finishing_start_month: float = Field(default=9.0, ge=0.0)
    finishing_end_month: float = Field(default=18.0, ge=0.0)
    workers_avg: float = Field(default=150.0, ge=0.0)
    workers_peak: float = Field(default=350.0, ge=0.0)
    facility_capacity_workers: float = Field(default=250.0, ge=0.0)
    concrete_index_m3_per_m2: float = Field(default=0.25, ge=0.0, le=2.0)
    rebar_kg_per_m3: float = Field(default=160.0, ge=0.0, le=500.0)
    facility_tfa_sqm_per_worker: float = Field(default=2.0, ge=0.0, le=20.0)
    facility_lt_offset_sqm: float = Field(default=100.0, ge=0.0, le=5000.0)
    target_prelim_pct: float = Field(default=12.0, ge=0.0, le=100.0)
    project_value_idr: float = Field(default=0.0, ge=0.0)
    budget_factor: float = Field(default=1.0, ge=0.1, le=3.0)
    fx_usd_idr: float = Field(default=16000.0, gt=0.0)
    fx_jpy_idr: float = Field(default=105.0, gt=0.0)
    fx_sgd_idr: float = Field(default=11900.0, gt=0.0)
    fx_eur_idr: float = Field(default=17500.0, gt=0.0)


class FormulaTemplateCreate(BaseModel):
    code: str = Field(..., min_length=2, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    name: str = Field(..., min_length=2, max_length=160)
    description: str = Field(default="", max_length=1000)
    category: str = Field(default="General", max_length=40)
    calc_type: FormulaCalcType = "quantity"
    expression: str = Field(..., min_length=1, max_length=1000)
    variables_schema: list[FormulaVariableSchema] = Field(default_factory=list)
    output_unit: str = Field(default="unit", min_length=1, max_length=24)
    rounding_mode: FormulaRoundingMode = "round_2"


class FormulaTemplateUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    description: str | None = Field(default=None, max_length=1000)
    category: str | None = Field(default=None, max_length=40)
    calc_type: FormulaCalcType | None = None
    expression: str | None = Field(default=None, min_length=1, max_length=1000)
    variables_schema: list[FormulaVariableSchema] | None = None
    output_unit: str | None = Field(default=None, min_length=1, max_length=24)
    rounding_mode: FormulaRoundingMode | None = None
    is_active: bool | None = None


class FormulaTemplateResponse(BaseModel):
    id: int
    code: str
    name: str
    description: str
    category: str
    calc_type: FormulaCalcType
    expression: str
    variables_schema: list[FormulaVariableSchema] = Field(default_factory=list)
    referenced_items: list[str] = Field(default_factory=list)
    parameters_used: list[str] = Field(default_factory=list)
    output_unit: str
    rounding_mode: FormulaRoundingMode
    version: int
    is_active: bool
    created_at: datetime
    updated_at: datetime


class FormulaPreviewRequest(BaseModel):
    expression: str = Field(..., min_length=1, max_length=1000)
    inputs: dict[str, float] = Field(default_factory=dict)
    rounding_mode: FormulaRoundingMode = "round_2"
    ref_values: dict[str, float] = Field(default_factory=dict)
    params: dict[str, float] = Field(default_factory=dict)


class FormulaPreviewResponse(BaseModel):
    valid: bool
    raw_value: float | None = None
    value: float | None = None
    rounding_mode: str
    substituted_expression: str = ""
    variables_used: list[str] = Field(default_factory=list)
    referenced_items: list[str] = Field(default_factory=list)
    parameters_used: list[str] = Field(default_factory=list)
    error: str | None = None


class BOQItemInput(BaseModel):
    item_code: str = Field(..., min_length=1, max_length=40, pattern=r"^[A-Za-z0-9_.-]+$")
    wbs_code: str = Field(default="1", min_length=1, max_length=40)
    work_package: BOQWorkPackageType = "Superstructure"
    section_code: str = Field(default="", max_length=24)
    description: str = Field(..., min_length=1, max_length=240)
    formula_code: str | None = Field(default=None, max_length=64)
    expression_override: str | None = Field(default=None, max_length=1000)
    inputs: dict[str, float] = Field(default_factory=dict)
    manual_quantity: float | None = Field(default=None, ge=0.0)
    unit: str | None = Field(default=None, max_length=24)
    rounding_mode: FormulaRoundingMode | None = None
    currency: BOQCurrencyType = "USD"
    unit_rate_native: float | None = Field(default=None, ge=0.0)
    unit_rate_usd: float = Field(default=0.0, ge=0.0)
    opt_quantity: float | None = Field(default=None, ge=0.0)
    schedule_start_month: float | None = Field(default=None, ge=-6.0)
    schedule_end_month: float | None = Field(default=None, ge=-6.0)
    monthly_allocations: dict[str, float] = Field(default_factory=dict)
    notes: str = Field(default="", max_length=1000)


class BOQItemResponse(BaseModel):
    id: int
    sort_order: int
    item_code: str
    wbs_code: str
    work_package: str
    section_code: str = ""
    description: str
    formula_template_id: int | None = None
    formula_code: str | None = None
    formula_version: int | None = None
    formula_expression: str | None = None
    inputs: dict[str, float] = Field(default_factory=dict)
    computed_quantity: float
    unit: str
    currency: BOQCurrencyType = "USD"
    unit_rate_native: float | None = None
    unit_rate_usd: float | None = None
    total_cost_usd: float | None = None
    total_cost_idr: float | None = None
    opt_quantity: float | None = None
    total_cost_opt_usd: float | None = None
    total_cost_opt_idr: float | None = None
    schedule_start_month: float | None = None
    schedule_end_month: float | None = None
    monthly_allocations: dict[str, float] = Field(default_factory=dict)
    monthly_peak: float = 0.0
    monthly_total: float = 0.0
    depends_on_codes: list[str] = Field(default_factory=list)
    parameters_used: list[str] = Field(default_factory=list)
    eval_status: Literal["OK", "ERROR", "MANUAL"]
    eval_error: str | None = None
    eval_trace: dict[str, Any] = Field(default_factory=dict)
    notes: str = ""


class BOQWorkPackageSummary(BaseModel):
    work_package: str
    item_count: int
    total_cost_usd: float | None = None
    total_cost_idr: float | None = None
    optimized_cost_usd: float | None = None
    optimized_cost_idr: float | None = None
    cost_share_pct: float | None = None
    parametric_cost_usd: float | None = None
    variance_pct: float | None = None


class BOQSummaryResponse(BaseModel):
    project_id: str
    boq_version: int
    cost_restricted: bool
    item_count: int
    error_count: int
    outline_params: BOQOutlineParams = Field(default_factory=BOQOutlineParams)
    total_boq_cost_usd: float | None = None
    total_boq_cost_idr: float | None = None
    total_optimized_cost_usd: float | None = None
    total_optimized_cost_idr: float | None = None
    prelim_cost_usd: float | None = None
    prelim_cost_idr: float | None = None
    target_prelim_usd: float | None = None
    target_prelim_idr: float | None = None
    cost_down_target_usd: float | None = None
    cost_down_target_idr: float | None = None
    parametric_cost_usd: float | None = None
    variance_usd: float | None = None
    variance_pct: float | None = None
    work_package_breakdown: list[BOQWorkPackageSummary] = Field(default_factory=list)
    items: list[BOQItemResponse] = Field(default_factory=list)


class UpdateProjectBOQRequest(BaseModel):
    items: list[BOQItemInput] = Field(..., max_length=1000)
    outline_params: BOQOutlineParams | None = None
    expected_boq_version: int | None = Field(default=None, ge=0)


class EvaluateBOQPreviewRequest(BaseModel):
    items: list[BOQItemInput] = Field(..., max_length=1000)
    outline_params: BOQOutlineParams | None = None


class TECalculatorsPreviewRequest(BaseModel):
    outline_params: BOQOutlineParams | None = None
    bundle: dict[str, Any] = Field(default_factory=dict)


class TECalculatorsPreviewResponse(BaseModel):
    outline_params: BOQOutlineParams
    cost_restricted: bool
    scaffold: dict[str, Any] | None = None
    power: dict[str, Any] | None = None
    water: dict[str, Any] | None = None
    machinery: dict[str, Any] | None = None
    staff: dict[str, Any] | None = None
    it_expense: dict[str, Any] | None = None
    emitted_items: list[BOQItemInput] = Field(default_factory=list)


class PrivateRateTierRule(BaseModel):
    max_value: float
    rate: float = Field(..., ge=0.0)
    label: str = Field(default="", max_length=80)


class PrivateRateCreate(BaseModel):
    rate_code: str = Field(..., min_length=2, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    section_code: str = Field(default="", max_length=24)
    category: str = Field(default="Prelim: Temp. Works", max_length=40)
    name: str = Field(..., min_length=1, max_length=160)
    unit: str = Field(default="unit", min_length=1, max_length=24)
    currency: BOQCurrencyType = "IDR"
    unit_rate_native: float = Field(default=0.0, ge=0.0)
    tier_rules: list[PrivateRateTierRule] = Field(default_factory=list)
    source_tag: str = Field(default="manual", max_length=80)
    notes: str = Field(default="", max_length=1000)


class PrivateRateUpdate(BaseModel):
    section_code: str | None = Field(default=None, max_length=24)
    category: str | None = Field(default=None, max_length=40)
    name: str | None = Field(default=None, min_length=1, max_length=160)
    unit: str | None = Field(default=None, min_length=1, max_length=24)
    currency: BOQCurrencyType | None = None
    unit_rate_native: float | None = Field(default=None, ge=0.0)
    tier_rules: list[PrivateRateTierRule] | None = None
    source_tag: str | None = Field(default=None, max_length=80)
    notes: str | None = Field(default=None, max_length=1000)
    is_active: bool | None = None


class PrivateRateResponse(BaseModel):
    id: int
    rate_code: str
    section_code: str
    category: str
    name: str
    unit: str
    currency: BOQCurrencyType
    unit_rate_native: float
    tier_rules: list[PrivateRateTierRule] = Field(default_factory=list)
    source_tag: str
    notes: str
    is_active: bool
    created_at: datetime
    updated_at: datetime


class PrivateRateImportResponse(BaseModel):
    filename: str
    source_tag: str
    created: int
    updated: int
    total: int
    items: list[PrivateRateResponse] = Field(default_factory=list)


class PrivateRateTierResolveRequest(BaseModel):
    lookup_value: float


class PrivateRateTierResolveResponse(BaseModel):
    rate_code: str
    lookup_value: float
    resolved_rate: float
    currency: BOQCurrencyType
    matched_tier_label: str


export type RoleType = "pm" | "cm" | "procurement";
export type ViewModeType = "pm" | "construction" | "procurement";
export type WorkPackageTaskType = "Substructure" | "Superstructure" | "Façade" | "Finishing" | "MEP";
export type PilotRoleType =
  | "pm"
  | "tender_pm"
  | "dept_head"
  | "management"
  | "ied"
  | "cm"
  | "procurement";
export type ReadinessStatusType = "LIVE" | "LOCAL_FALLBACK" | "MISSING_CONFIG";

export interface DemoAccountInfo {
  email: string;
  password_hint: string;
  full_name: string;
  role: RoleType;
  title_badge: string;
  department: string;
  allowed_modes: ViewModeType[];
  default_mode: ViewModeType;
  description: string;
}

export interface AuthConfigResponse {
  auth_mode: "local" | "entra" | "hybrid";
  local_login_enabled: boolean;
  demo_accounts_enabled: boolean;
  auto_local_session?: boolean;
  entra_enabled: boolean;
  entra_tenant_id: string | null;
  entra_client_id: string | null;
  entra_api_scope: string | null;
}

export interface UserInfo {
  id: number;
  email: string;
  full_name: string;
  role: RoleType;
  title_badge: string;
  department: string;
  allowed_modes: ViewModeType[];
  default_mode: ViewModeType;
  auth_provider?: string;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  user: UserInfo;
}

export interface ProjectSummaryItem {
  id: string;
  title: string;
  client_name: string;
  project_type: string;
  gfa_sqm: number;
  target_duration_months: number;
  selected_mode: ViewModeType;
  review_status: "draft" | "approved";
  is_archived?: boolean;
  archived_at?: string | null;
  created_at: string;
}

export interface PipelineMilestone {
  stage: string;
  title: string;
  detail: string;
  data: Record<string, unknown>;
  elapsed_seconds: number;
}

export interface ParsingTelemetryItem {
  filename: string;
  file_type: string;
  extraction_method: string;
  pages_processed: number;
  ocr_confidence: number | null;
  detected_entities: Record<string, unknown>;
  notice: string | null;
}

export interface PipelineStatusResponse {
  id: string;
  title: string;
  stage: "PLAN" | "GENERATE" | "REVIEW" | "LAUNCH" | "FAILED";
  stage_index: number;
  progress_pct: number;
  status_message: string;
  steps_completed: string[];
  is_ready: boolean;
  milestones: PipelineMilestone[];
  ai_generation_seconds: number | null;
  sla_seconds: number;
  sla_met: boolean | null;
  parsing_telemetry: ParsingTelemetryItem[];
}

export interface AssumptionsModel {
  tower_cranes_override: number | null;
  duration_buffer_pct: number;
  cost_contingency_pct: number | null;
  manpower_productivity_factor: number;
}

export interface ReviewChecklistModel {
  substructure_duration_verified: boolean;
  equipment_quantities_confirmed: boolean;
  manpower_histogram_checked: boolean;
  cost_contingency_reviewed: boolean;
}

export interface ReviewRecord {
  id: number;
  reviewer_name: string;
  checklist: ReviewChecklistModel;
  notes: string;
  approved: boolean;
  signed_at: string;
}

export interface SCurvePoint {
  month_index: number;
  month: string;
  month_only: string;
  full_label: string;
  planned_pct: number;
  projected_pct: number;
  actual_pct: number | null;
  monthly_planned_pct: number;
  monthly_projected_pct: number;
}

export interface WorkPackageItem {
  name: string;
  phase: string;
  completion_pct: number;
  window_label: string;
  color: string;
}

export interface EquipmentItem {
  code: string;
  name: string;
  spec: string;
  quantity: number;
  recommended_quantity: number;
  start_week: number;
  end_week: number;
  utilization_pct: number;
  color: string;
}

export interface ManpowerMonthPoint {
  month_index: number;
  month: string;
  month_only: string;
  csa_team: number;
  mep_team: number;
  total: number;
  formwork: number;
  rebar: number;
  concrete: number;
  mep: number;
  steel: number;
}

export interface CostCategoryItem {
  key: string;
  name: string;
  share_pct: number;
  amount_usd: number;
  amount_millions: number;
  color: string;
}

export interface CashFlowMonthPoint {
  month_index: number;
  month: string;
  full_label: string;
  monthly_outflow_millions: number;
  cumulative_cash_millions: number;
  progress_claim_millions: number;
  cumulative_claim_millions: number;
}

export interface ProcurementLeadItem {
  item: string;
  category: string;
  lead_weeks: number;
  order_by_month_index: number;
  order_by_label: string;
  on_site_month_index: number;
  on_site_label: string;
  status: string;
}

export interface ProjectDashboardResponse {
  id: string;
  title: string;
  client_name: string;
  project_type: string;
  project_type_label: string;
  gfa_sqm: number;
  target_duration_months: number;
  effective_duration_months: number;
  active_mode: ViewModeType;
  allowed_modes: ViewModeType[];
  review_status: "draft" | "approved";
  latest_review: ReviewRecord | null;
  can_edit_assumptions: boolean;
  can_approve_review: boolean;
  can_publish_final_deck: boolean;
  cost_restricted: boolean;
  as_of_month: number;
  available_months: {
    month_index: number;
    short_label: string;
    month_only: string;
    full_label: string;
    iso_month: string;
  }[];
  uploaded_files: {
    filename: string;
    size_bytes: number;
    source: string;
    file_type: string;
    extraction_method?: string;
  }[];
  parsed_highlights: {
    schedule_files_count: number;
    pdf_files_count: number;
    total_tasks_parsed: number;
    total_pdf_pages_parsed: number;
    detected_gfa_sqm: number | null;
    detected_duration_months: number | null;
    detected_systems: string[];
    spec_excerpt: string;
    parsing_telemetry?: ParsingTelemetryItem[];
    document_snippets?: { filename: string; extraction_method: string; snippet: string }[];
  };
  assumptions: AssumptionsModel;
  matched_benchmarks: {
    project_code: string;
    name: string;
    location: string;
    project_type: string;
    gfa_sqm: number;
    actual_duration_months: number;
    similarity_pct: number;
    unit_cost_usd_per_sqm?: number;
    match_quality?: "strong" | "moderate" | "weak";
    is_weak_match?: boolean;
    defaulted_fields?: string[];
    has_defaulted_fields?: boolean;
    provenance_status?: string;
  }[];
  sharepoint_source: {
    source: string;
    sharepoint_site_url: string;
    connector_mode: string;
    last_synced_utc: string;
    sync_status?: string;
  };
  ai_generation_seconds?: number | null;
  human_review_seconds?: number | null;
  schedule_source?: string;
  task_version?: number;
  kpis: {
    overall_progress_pct: number;
    planned_progress_pct: number;
    schedule_variance_days: number;
    equipment_utilization_pct: number;
    peak_workers: number;
    preliminary_cost_millions: number | null;
    preliminary_cost_usd: number | null;
    confidence_band_pct: number | null;
    unit_cost_usd_per_sqm: number | null;
  };
  schedule_module: {
    today_month_index: number;
    today_month_label: string;
    today_full_label: string;
    scurve: SCurvePoint[];
    phases: {
      key: string;
      name: string;
      start_month: number;
      end_month: number;
      start_label: string;
      end_label: string;
      duration_months: number;
      color: string;
    }[];
    work_packages: WorkPackageItem[];
  };
  equipment_module: {
    total_weeks: number;
    average_utilization_pct: number;
    items: EquipmentItem[];
    site_logistics: {
      recommended_site_office_sqm: number;
      supervision_staff_capacity: number;
      worker_welfare_canteen_sqm: number;
      rebar_laydown_yard_sqm: number;
    };
  };
  manpower_module: {
    peak_workers: number;
    peak_month_label: string;
    average_workers: number;
    total_man_months: number;
    csa_share_pct: number;
    mep_share_pct: number;
    monthly: ManpowerMonthPoint[];
    trade_summary: {
      trade: string;
      key: string;
      man_months: number;
      color: string;
    }[];
  };
  cost_module: {
    total_preliminary_cost_usd: number;
    total_cost_millions: number;
    unit_cost_usd_per_sqm: number;
    confidence_band_pct: number;
    low_estimate_millions: number;
    high_estimate_millions: number;
    contingency_pct: number;
    categories: CostCategoryItem[];
    cash_flow_monthly: CashFlowMonthPoint[];
  } | null;
  procurement_module: {
    lead_time_schedule: ProcurementLeadItem[];
    progress_claims_monthly: CashFlowMonthPoint[];
    retention_pct: number;
  } | null;
  construction_ops_module: {
    typical_slab_cycle_days: number;
    monthly_concrete_target_m3: number;
    crane_hook_hours_per_month: number;
    safe_manhours_target: number;
    field_priorities: string[];
  } | null;
  audit_trail: {
    id: number;
    user_name: string;
    action: string;
    details: Record<string, unknown>;
    created_at: string;
  }[];
}

export interface ChatCitation {
  id: string;
  category: string;
  label: string;
  detail: string;
}

export interface ChatMessageItem {
  id: number;
  sender: "user" | "assistant";
  content: string;
  provider_used: string;
  latency_ms?: number | null;
  citations?: ChatCitation[];
  created_at: string;
}

export interface ChatHistoryResponse {
  messages: ChatMessageItem[];
  suggested_prompts: string[];
  active_provider: string;
}

export interface SystemComponentStatus {
  status: ReadinessStatusType;
  active_provider: string;
  configured: boolean;
  detail: string;
  connected?: boolean | null;
}

export interface SystemReadinessResponse {
  app_env: string;
  overall_mode: "production" | "demo";
  checked_at: string;
  components: Record<string, SystemComponentStatus>;
  security: {
    jwt_secret_is_default: boolean;
    cors_origins_count: number;
  };
}

export interface LlmTestResponse {
  provider_used: string;
  success: boolean;
  latency_ms: number;
  error_class: string | null;
  detail: string;
}

export interface BenchmarkSyncResponse {
  status: string;
  source: string;
  record_count: number;
  synced_at: string;
  error_class: string | null;
}

export interface BenchmarkExcelUploadResponse {
  status: string;
  source: string;
  record_count: number;
  total_benchmarks: number;
  rows_validated: number;
  inserted: number;
  updated: number;
  batch_deduplicated: number;
  synced_at: string;
  detail: string;
}

export interface TaskPredecessorLink {
  predecessor_wbs: string;
  link_type: "FS" | "SS" | "FF" | "SF";
  lag_days: number;
  raw?: string | null;
}

export interface ProjectTaskRow {
  id?: number;
  sort_order?: number;
  wbs_code: string;
  task_name: string;
  work_package: WorkPackageTaskType;
  start_week: number;
  duration_weeks: number;
  weight_pct: number;
  percent_complete: number;
  is_milestone?: boolean;
  calendar_name?: string | null;
  predecessors?: TaskPredecessorLink[];
}

export interface ProjectTasksResponse {
  project_id: string;
  version: number;
  schedule_source: string;
  project_start_date: string;
  tasks: ProjectTaskRow[];
  calendars?: Record<string, unknown>[];
}

export interface PilotFeedbackPayload {
  reviewer_name: string;
  reviewer_role: PilotRoleType;
  accuracy_score_1_to_5: number;
  usability_score_1_to_5: number;
  human_review_minutes?: number;
  baseline_manual_hours: number;
  estimated_cost_variance_pct?: number | null;
  comments: string;
  is_uat_draft?: boolean;
}

export interface ChangePasswordResponse {
  status: string;
  message: string;
  access_token: string;
  token_type: string;
  user: UserInfo;
}

export interface SystemMetricsResponse {
  window_hours: number;
  checked_at: string;
  projects_total: number;
  projects_window: number;
  failed_projects_window: number;
  avg_pipeline_seconds: number | null;
  chat_turns_window: number;
  chat_by_provider: Record<string, number>;
  fallback_rate_pct: number;
  avg_chat_latency_ms: number | null;
  p95_chat_latency_ms: number | null;
  wbs_tool_invocations_window: number;
  outbox_counts: Record<string, number>;
  active_users_total: number;
  pilot_feedback_count: number;
}

export interface PilotFeedbackItem extends PilotFeedbackPayload {
  id: number;
  project_id: string;
  ai_run_seconds: number;
  human_review_minutes: number;
  created_at: string;
}

export interface PilotSummaryResponse {
  total_pilot_projects: number;
  feedback_count: number;
  distinct_pm_reviewers: number;
  distinct_tender_pm_reviewers: number;
  pm_target_met: boolean;
  tender_pm_target_met: boolean;
  avg_ai_run_seconds: number;
  avg_time_to_first_output_seconds: number;
  avg_time_to_review_ready_minutes: number;
  ai_sla_met: boolean;
  avg_time_saved_pct: number;
  avg_ai_share_pct: number;
  avg_accuracy: number;
  avg_usability: number;
  avg_cost_variance_pct: number | null;
  ied_usability_status: "APPROVED" | "PENDING" | "NOT_APPROVED";
}

export type FormulaCalcType = "quantity" | "cost";
export type FormulaRoundingMode =
  | "none"
  | "round_0"
  | "round_2"
  | "round_3"
  | "ceil"
  | "floor"
  | "roundup_0"
  | "roundup_neg1"
  | "roundup_neg2"
  | "roundup_neg5";

export type BOQWorkPackageType =
  | "Substructure"
  | "Superstructure"
  | "Façade"
  | "Finishing"
  | "MEP"
  | "Prelim: Temp. Works"
  | "Prelim: Worker's Facility"
  | "Prelim: Site Expenses";

export type BOQCurrencyType = "USD" | "IDR" | "JPY" | "SGD" | "EUR";

export interface FormulaVariableOption {
  label: string;
  value: number;
}

export interface FormulaVariableSchema {
  name: string;
  label: string;
  unit: string;
  default: number | null;
  min?: number | null;
  max?: number | null;
  required?: boolean;
  options?: FormulaVariableOption[] | null;
}

export interface BOQOutlineParams {
  reporting_currency: "USD" | "IDR";
  tender_type?: "build_only" | "design_and_build" | "other";
  budget_category?: "minimum" | "maximum" | "average";
  power_supply_option?: "pln" | "genset";
  gfa_sqm: number;
  site_area_sqm: number;
  footprint_sqm: number;
  floors: number;
  duration_months: number;
  precon_months: number;
  excavation_start_month: number;
  excavation_end_month: number;
  substructure_start_month: number;
  substructure_end_month: number;
  superstructure_start_month: number;
  superstructure_end_month: number;
  mep_start_month: number;
  mep_end_month: number;
  finishing_start_month: number;
  finishing_end_month: number;
  workers_avg: number;
  workers_peak: number;
  facility_capacity_workers: number;
  concrete_index_m3_per_m2?: number;
  rebar_kg_per_m3?: number;
  facility_tfa_sqm_per_worker?: number;
  facility_lt_offset_sqm?: number;
  target_prelim_pct: number;
  project_value_idr: number;
  budget_factor: number;
  fx_usd_idr: number;
  fx_jpy_idr: number;
  fx_sgd_idr: number;
  fx_eur_idr: number;
}

export interface FormulaTemplate {
  id: number;
  code: string;
  name: string;
  description: string;
  category: string;
  calc_type: FormulaCalcType;
  expression: string;
  variables_schema: FormulaVariableSchema[];
  referenced_items: string[];
  parameters_used: string[];
  output_unit: string;
  rounding_mode: FormulaRoundingMode;
  version: number;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface FormulaTemplateCreatePayload {
  code: string;
  name: string;
  description: string;
  category: string;
  calc_type: FormulaCalcType;
  expression: string;
  variables_schema: FormulaVariableSchema[];
  output_unit: string;
  rounding_mode: FormulaRoundingMode;
}

export interface FormulaPreviewResponse {
  valid: boolean;
  raw_value: number | null;
  value: number | null;
  rounding_mode: string;
  substituted_expression: string;
  variables_used: string[];
  referenced_items: string[];
  parameters_used: string[];
  error: string | null;
}

export interface BOQItemInput {
  item_code: string;
  wbs_code: string;
  work_package: BOQWorkPackageType;
  section_code?: string;
  description: string;
  formula_code: string | null;
  expression_override: string | null;
  inputs: Record<string, number>;
  manual_quantity: number | null;
  unit: string | null;
  rounding_mode: FormulaRoundingMode | null;
  currency?: BOQCurrencyType;
  unit_rate_native?: number | null;
  unit_rate_usd: number;
  opt_quantity?: number | null;
  schedule_start_month?: number | null;
  schedule_end_month?: number | null;
  monthly_allocations?: Record<string, number>;
  notes: string;
}

export interface BOQItemRow {
  id: number;
  sort_order: number;
  item_code: string;
  wbs_code: string;
  work_package: BOQWorkPackageType | string;
  section_code: string;
  description: string;
  formula_template_id: number | null;
  formula_code: string | null;
  formula_version: number | null;
  formula_expression: string | null;
  inputs: Record<string, number>;
  computed_quantity: number;
  unit: string;
  currency: BOQCurrencyType;
  unit_rate_native: number | null;
  unit_rate_usd: number | null;
  total_cost_usd: number | null;
  total_cost_idr: number | null;
  opt_quantity: number | null;
  total_cost_opt_usd: number | null;
  total_cost_opt_idr: number | null;
  schedule_start_month: number | null;
  schedule_end_month: number | null;
  monthly_allocations?: Record<string, number>;
  monthly_peak?: number;
  monthly_total?: number;
  depends_on_codes: string[];
  parameters_used: string[];
  eval_status: "OK" | "ERROR" | "MANUAL";
  eval_error: string | null;
  eval_trace: Record<string, unknown>;
  notes: string;
}

export interface BOQWorkPackageSummary {
  work_package: string;
  item_count: number;
  total_cost_usd: number | null;
  total_cost_idr: number | null;
  optimized_cost_usd: number | null;
  optimized_cost_idr: number | null;
  cost_share_pct: number | null;
  parametric_cost_usd: number | null;
  variance_pct: number | null;
}

export interface BOQSummaryResponse {
  project_id: string;
  boq_version: number;
  cost_restricted: boolean;
  item_count: number;
  error_count: number;
  outline_params: BOQOutlineParams;
  total_boq_cost_usd: number | null;
  total_boq_cost_idr: number | null;
  total_optimized_cost_usd: number | null;
  total_optimized_cost_idr: number | null;
  prelim_cost_usd: number | null;
  prelim_cost_idr: number | null;
  target_prelim_usd: number | null;
  target_prelim_idr: number | null;
  cost_down_target_usd: number | null;
  cost_down_target_idr: number | null;
  parametric_cost_usd: number | null;
  variance_usd: number | null;
  variance_pct: number | null;
  work_package_breakdown: BOQWorkPackageSummary[];
  items: BOQItemRow[];
}

export interface PrivateRateTierRule {
  max_value: number;
  rate: number;
  label: string;
}

export interface PrivateRateItem {
  id: number;
  rate_code: string;
  section_code: string;
  category: string;
  name: string;
  unit: string;
  currency: BOQCurrencyType;
  unit_rate_native: number;
  tier_rules: PrivateRateTierRule[];
  source_tag: string;
  notes: string;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface PrivateRateCreatePayload {
  rate_code: string;
  section_code: string;
  category: string;
  name: string;
  unit: string;
  currency: BOQCurrencyType;
  unit_rate_native: number;
  tier_rules: PrivateRateTierRule[];
  source_tag?: string;
  notes: string;
}

export interface PrivateRateImportResponse {
  filename: string;
  source_tag: string;
  created: number;
  updated: number;
  total: number;
  items: PrivateRateItem[];
}

export interface PrivateRateTierResolveResponse {
  rate_code: string;
  lookup_value: number;
  resolved_rate: number;
  currency: BOQCurrencyType;
  matched_tier_label: string;
}


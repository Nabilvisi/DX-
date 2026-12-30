from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
import re
import time
from typing import Annotated, Any
import uuid

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from sqlalchemy import update
from sqlalchemy.orm import Session, sessionmaker

from backend.auth import (
    DEMO_USERS_SEED,
    ROLE_ALLOWED_MODES,
    ROLE_DEFAULT_MODE,
    get_current_user,
    require_pm_user,
)
from backend.config import SAMPLE_DATA_DIR, UPLOADS_DIR, settings
from backend.database import get_db
from backend.models import (
    AuditLog,
    BOQItem,
    ChatMessage,
    EstimateVersion,
    OutboxJob,
    PilotFeedback,
    ProjectMember,
    ProjectRun,
    ProjectTask,
    ReviewRecord,
    User,
)
from backend.schemas import (
    AssumptionsModel,
    BOQOutlineParams,
    BOQSummaryResponse,
    EvaluateBOQPreviewRequest,
    ExportOnePagerPdfRequest,
    ExportPptxRequest,
    PilotFeedbackCreate,
    PilotFeedbackResponse,
    PipelineMilestone,
    PipelineStatusResponse,
    ProjectDashboardResponse,
    ProjectSummaryItem,
    ProjectTaskResponse,
    ProjectTasksResponse,
    ReviewChecklistModel,
    ReviewRecordResponse,
    ReviewSignOffRequest,
    RoleType,
    TECalculatorsPreviewRequest,
    TECalculatorsPreviewResponse,
    UpdateProjectBOQRequest,
    UpdateProjectTasksRequest,
    ViewModeType,
)
from backend.services.te_calculators import evaluate_te_calculator_bundle
from backend.security import validate_upload
from backend.services.ai_engine import _strip_sensitive_recursive
from backend.services.boq_engine import (
    boq_row_to_dict,
    build_boq_summary,
    evaluate_boq_batch,
    export_boq_excel,
    resolve_project_outline_params,
    seed_default_formulas,
    sync_project_boq_from_tasks,
)
from backend.services.estimation_engine import (
    evaluate_estimation_snapshot,
    generate_project_estimation,
    seed_tasks_from_parsed,
)
from backend.services.file_parser import ensure_sample_spec_pdf, parse_uploaded_file
from backend.services.formula_evaluator import FormulaEvaluationError, FormulaSyntaxError
from backend.services.onepager_pdf_generator import build_onepager_pdf
from backend.services.pptx_generator import build_project_pptx
from backend.services.rbac_sanitizer import (
    is_cost_restricted,
    redact_commercial_text,
    sanitize_audit_entry,
    sanitize_boq_payload,
    sanitize_dashboard_payload,
    sanitize_status_payload,
)
from backend.services.sample_presets import get_sample_preset_payloads
from backend.services.schedule_exporter import export_mspdi_xml, export_schedule_excel
from backend.services.sharepoint_provider import SIMILARITY_WEIGHTS, get_sharepoint_provider
from backend.services.wbs_checker import check_wbs_draft
from backend.workers.runner import enqueue_outbox_job, process_outbox_job_by_id, record_estimate_version

logger = logging.getLogger("planie.projects")
router = APIRouter(prefix="/api/projects", tags=["projects"])

_CURRENCY_REDACT_RE = re.compile(
    r"(?:USD|\$)\s?[\d.,]+(?:\s?(?:M|B|K|million|billion|/\s?(?:m2|m²|sqm)))?",
    re.IGNORECASE,
)


def _redact_commercial_text(text: str) -> str:
    if not text:
        return text
    return _CURRENCY_REDACT_RE.sub("[COMMERCIAL REDACTED]", text)


def ensure_project_access(db: Session, proj: ProjectRun, current_user: User) -> None:
    if proj.created_by_id == current_user.id:
        return
    member = (
        db.query(ProjectMember)
        .filter(ProjectMember.project_id == proj.id, ProjectMember.user_id == current_user.id)
        .first()
    )
    if member is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not authorized to access this project.",
        )


def _grant_initial_project_members(db: Session, project_id: str, creator: User) -> None:
    member_ids: list[int] = [creator.id]
    demo_emails = {d["email"] for d in DEMO_USERS_SEED}
    if settings.effective_auth_mode != "entra" and creator.email in demo_emails:
        demo_users = (
            db.query(User)
            .filter(User.email.in_(demo_emails), User.auth_provider == "local")
            .all()
        )
        for du in demo_users:
            if du.id not in member_ids:
                member_ids.append(du.id)
    for uid in member_ids:
        db.add(ProjectMember(project_id=project_id, user_id=uid))

PIPELINE_STAGES: list[tuple[str, int, str]] = [
    ("PLAN", 25, "Parsing uploaded PDF specifications, drawings & MS Project schedules..."),
    ("GENERATE", 55, "Matching project scope against historical SharePoint project benchmarks..."),
    ("REVIEW", 82, "Calculating Schedule S-Curve, Equipment Gantt, Manpower & Cash Flow models..."),
    ("LAUNCH", 100, "Dashboard, WBS Task Editor & Context-Aware AI Review Assistant ready."),
]


def _normalize_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _record_audit(
    db: Session,
    project_id: str | None,
    user: User,
    action: str,
    details: dict[str, Any],
) -> None:
    db.add(
        AuditLog(
            project_id=project_id,
            user_id=user.id,
            user_name=user.full_name,
            action=action,
            details_json=json.dumps(details, default=str),
        )
    )


def _summarize_parsed_files(parsed_files: list[dict[str, Any]]) -> dict[str, Any]:
    sched_files = [f for f in parsed_files if f.get("file_type") == "schedule"]
    doc_priority = {"specification_pdf": 0, "quantity_survey": 1, "drawing": 2, "schedule": 3}
    doc_files = sorted(
        [
            f
            for f in parsed_files
            if f.get("file_type") in ("specification_pdf", "quantity_survey", "drawing")
            or f.get("detected_gfa_sqm")
            or f.get("detected_systems")
        ],
        key=lambda item: doc_priority.get(str(item.get("file_type")), 9),
    )

    detected_systems: list[str] = []
    pdf_pages = 0
    detected_gfa: float | None = None
    detected_floors: int | None = None
    detected_basements: int | None = None
    detected_structural: str | None = None
    detected_location: str | None = None

    for pf in doc_files:
        if pf.get("file_type") != "schedule":
            pdf_pages += int(pf.get("page_count", pf.get("pages_processed", 0)))
        if pf.get("detected_gfa_sqm") and detected_gfa is None:
            detected_gfa = float(pf["detected_gfa_sqm"])
        if pf.get("detected_floors") is not None and detected_floors is None:
            detected_floors = int(pf["detected_floors"])
        if pf.get("detected_basements") is not None and detected_basements is None:
            detected_basements = int(pf["detected_basements"])
        if pf.get("detected_structural_system") and not detected_structural:
            detected_structural = str(pf["detected_structural_system"])
        if pf.get("detected_location") and not detected_location:
            detected_location = str(pf["detected_location"])
        for sys_kw in pf.get("detected_systems", []):
            if sys_kw not in detected_systems:
                detected_systems.append(sys_kw)

    total_tasks = sum(int(sf.get("task_count", 0)) for sf in sched_files)
    detected_dur = next(
        (sf.get("detected_duration_months") for sf in sched_files if sf.get("detected_duration_months")),
        None,
    )
    excerpts = [pf.get("excerpt", "")[:900] for pf in doc_files if pf.get("excerpt")]

    parsing_telemetry: list[dict[str, Any]] = []
    document_snippets: list[dict[str, Any]] = []
    for f in parsed_files:
        parsing_telemetry.append(
            {
                "filename": f.get("filename"),
                "file_type": f.get("file_type"),
                "extraction_method": f.get("extraction_method", "native_text"),
                "pages_processed": int(f.get("pages_processed", f.get("page_count", 1))),
                "ocr_confidence": f.get("ocr_confidence"),
                "detected_entities": f.get("detected_entities", {}),
                "notice": f.get("notice"),
            }
        )
        if f.get("excerpt"):
            document_snippets.append(
                {
                    "filename": f.get("filename"),
                    "extraction_method": f.get("extraction_method", "native_text"),
                    "snippet": str(f.get("excerpt", ""))[:300],
                }
            )

    return {
        "schedule_files_count": len(sched_files),
        "pdf_files_count": len([f for f in parsed_files if f.get("file_type") in ("specification_pdf", "drawing", "quantity_survey")]),
        "total_tasks_parsed": total_tasks,
        "total_pdf_pages_parsed": pdf_pages,
        "detected_gfa_sqm": detected_gfa,
        "detected_floors": detected_floors,
        "detected_basements": detected_basements,
        "detected_structural_system": detected_structural,
        "detected_location": detected_location,
        "detected_duration_months": detected_dur,
        "detected_systems": detected_systems,
        "spec_excerpt": "\n---\n".join(excerpts)[:1800] if excerpts else "",
        "parsing_telemetry": parsing_telemetry,
        "document_snippets": document_snippets,
    }


def _load_latest_task_dicts(db: Session, proj: ProjectRun) -> list[dict[str, Any]]:
    rows = (
        db.query(ProjectTask)
        .filter(ProjectTask.project_id == proj.id, ProjectTask.version == proj.task_version)
        .order_by(ProjectTask.sort_order.asc(), ProjectTask.id.asc())
        .all()
    )
    out: list[dict[str, Any]] = []
    for r in rows:
        try:
            preds = json.loads(r.predecessors_json) if r.predecessors_json else []
            if not isinstance(preds, list):
                preds = []
        except Exception:
            preds = []
        out.append(
            {
                "id": r.id,
                "sort_order": r.sort_order,
                "wbs_code": r.wbs_code,
                "task_name": r.task_name,
                "work_package": r.work_package,
                "start_week": r.start_week,
                "duration_weeks": r.duration_weeks,
                "weight_pct": r.weight_pct,
                "percent_complete": r.percent_complete,
                "is_milestone": bool(r.is_milestone),
                "calendar_name": r.calendar_name,
                "predecessors": preds,
            }
        )
    return out


def _extract_parsed_calendars(proj: ProjectRun) -> list[dict[str, Any]]:
    try:
        parsed_files = json.loads(proj.parsed_inputs_json or "[]")
    except Exception:
        return []
    calendars: list[dict[str, Any]] = []
    if isinstance(parsed_files, list):
        for pf in parsed_files:
            if isinstance(pf, dict) and isinstance(pf.get("calendars"), list):
                calendars.extend(c for c in pf["calendars"] if isinstance(c, dict))
    return calendars


def run_estimation_pipeline(
    bind: Any,
    project_id: str,
    uploaded_payloads: list[tuple[str, bytes]],
    use_sample: bool,
    pacing: float = 0.0,
    sample_preset: str = "commercial_tower",
) -> None:
    """Executes the 4 real estimation stages (PLAN -> GENERATE -> REVIEW -> LAUNCH) and persists telemetry."""
    LocalSession = sessionmaker(bind=bind, autoflush=False, autocommit=False, expire_on_commit=False)
    db = LocalSession()
    compute_seconds = 0.0
    milestones: list[dict[str, Any]] = []

    try:
        proj = db.query(ProjectRun).filter(ProjectRun.id == project_id).first()
        if not proj:
            return

        # -------- STAGE 1: PLAN (Parse uploaded & sample documents) --------
        t_start = time.perf_counter()
        parsed_files: list[dict[str, Any]] = []
        uploaded_meta: list[dict[str, Any]] = []

        if use_sample:
            _preset_meta, sample_files = get_sample_preset_payloads(sample_preset)
            for fname, raw in sample_files:
                parsed = parse_uploaded_file(raw, fname)
                parsed_files.append(parsed)
                uploaded_meta.append(
                    {
                        "filename": fname,
                        "size_bytes": len(raw),
                        "source": f"sample_preset:{_preset_meta['preset_key']}",
                        "file_type": parsed["file_type"],
                        "extraction_method": parsed.get("extraction_method"),
                    }
                )

        for fname, raw in uploaded_payloads:
            parsed = parse_uploaded_file(raw, fname)
            parsed_files.append(parsed)
            uploaded_meta.append(
                {
                    "filename": fname,
                    "size_bytes": len(raw),
                    "source": "user_upload",
                    "file_type": parsed["file_type"],
                    "extraction_method": parsed.get("extraction_method"),
                }
            )

        summary_info = _summarize_parsed_files(parsed_files)
        compute_seconds += time.perf_counter() - t_start

        file_desc = ", ".join(
            f"{t['filename']} ({t['extraction_method']})"
            for t in summary_info["parsing_telemetry"]
        ) or "Parametric metadata baseline"
        milestones.append(
            {
                "stage": "PLAN",
                "title": "Document & Schedule Ingestion",
                "detail": f"Parsed {len(parsed_files)} file(s): {file_desc} — {summary_info['total_tasks_parsed']} tasks, {summary_info['total_pdf_pages_parsed']} spec/drawing pages.",
                "data": {
                    "files_count": len(parsed_files),
                    "tasks_parsed": summary_info["total_tasks_parsed"],
                    "pages_parsed": summary_info["total_pdf_pages_parsed"],
                    "telemetry": summary_info["parsing_telemetry"],
                },
                "elapsed_seconds": round(compute_seconds, 3),
            }
        )
        proj.uploaded_files_json = json.dumps(uploaded_meta)
        proj.parsed_inputs_json = json.dumps(parsed_files)
        proj.pipeline_stage = "PLAN"
        proj.pipeline_progress = 25
        proj.pipeline_message = PIPELINE_STAGES[0][2]
        proj.pipeline_milestones_json = json.dumps(milestones)
        db.commit()
        if pacing > 0:
            time.sleep(pacing)

        # -------- STAGE 2: GENERATE (SharePoint Historical Benchmark Matching) --------
        t_start = time.perf_counter()
        provider = get_sharepoint_provider()
        matched_benchmarks = provider.match_benchmarks(
            project_type=proj.project_type,
            gfa_sqm=proj.gfa_sqm,
            target_duration_months=proj.target_duration_months,
            top_k=3,
        )
        compute_seconds += time.perf_counter() - t_start

        top_desc = ", ".join(
            f"{b.get('project_code')} ({b.get('similarity_pct')}%)"
            for b in matched_benchmarks
        )
        milestones.append(
            {
                "stage": "GENERATE",
                "title": "SharePoint Benchmark Calibration",
                "detail": f"Matched top-3 historical Shimizu projects ({provider.source}): {top_desc}.",
                "data": {
                    "provider": provider.source,
                    "top_benchmarks": [
                        {
                            "project_code": b.get("project_code"),
                            "name": b.get("name"),
                            "similarity_pct": b.get("similarity_pct"),
                        }
                        for b in matched_benchmarks
                    ],
                    "weights": SIMILARITY_WEIGHTS,
                },
                "elapsed_seconds": round(compute_seconds, 3),
            }
        )
        proj.matched_benchmarks_json = json.dumps(matched_benchmarks)
        proj.pipeline_stage = "GENERATE"
        proj.pipeline_progress = 55
        proj.pipeline_message = PIPELINE_STAGES[1][2]
        proj.pipeline_milestones_json = json.dumps(milestones)
        db.commit()
        if pacing > 0:
            time.sleep(pacing)

        # -------- STAGE 3: REVIEW (Parametric Estimation Modeling) --------
        t_start = time.perf_counter()
        assumptions = AssumptionsModel(**json.loads(proj.assumptions_json or "{}"))
        estimation = generate_project_estimation(
            title=proj.title,
            client_name=proj.client_name,
            project_type=proj.project_type,
            gfa_sqm=proj.gfa_sqm,
            target_duration_months=proj.target_duration_months,
            matched_benchmarks=matched_benchmarks,
            parsed_files=parsed_files,
            assumptions=assumptions,
        )
        compute_seconds += time.perf_counter() - t_start

        tc_qty = estimation["equipment_module"]["items"][0]["quantity"]
        peak_w = estimation["manpower_module"]["peak_workers"]
        cost_m = estimation["cost_module"]["total_cost_millions"]
        eff_m = estimation["effective_duration_months"]

        milestones.append(
            {
                "stage": "REVIEW",
                "title": "Schedule, Plant, Manpower & Cost Modeling",
                "detail": f"Computed {eff_m}-month S-Curve, {tc_qty}x Tower Cranes, {peak_w} peak workers, and ${cost_m:.1f}M preliminary estimate.",
                "data": {
                    "effective_duration_months": eff_m,
                    "peak_workers": peak_w,
                    "tower_cranes": tc_qty,
                    "total_cost_millions": cost_m,
                },
                "elapsed_seconds": round(compute_seconds, 3),
            }
        )
        proj.estimation_json = json.dumps(estimation)
        proj.pipeline_stage = "REVIEW"
        proj.pipeline_progress = 82
        proj.pipeline_message = PIPELINE_STAGES[2][2]
        proj.pipeline_milestones_json = json.dumps(milestones)
        db.commit()
        if pacing > 0:
            time.sleep(pacing)

        # -------- STAGE 4: LAUNCH (Seed WBS Tasks & Initialize Dashboard/AI) --------
        t_start = time.perf_counter()
        seeded_tasks, sched_source = seed_tasks_from_parsed(parsed_files, estimation)
        db.query(ProjectTask).filter(ProjectTask.project_id == proj.id).delete()
        for row in seeded_tasks:
            db.add(
                ProjectTask(
                    project_id=proj.id,
                    version=1,
                    sort_order=int(row["sort_order"]),
                    wbs_code=str(row["wbs_code"]),
                    task_name=str(row["task_name"]),
                    work_package=str(row["work_package"]),
                    start_week=int(row["start_week"]),
                    duration_weeks=float(row["duration_weeks"]),
                    weight_pct=float(row["weight_pct"]),
                    percent_complete=float(row["percent_complete"]),
                    predecessors_json=json.dumps(row.get("predecessors") or []),
                    is_milestone=bool(row.get("is_milestone", False)),
                    calendar_name=row.get("calendar_name"),
                    updated_by_id=proj.created_by_id,
                )
            )
        proj.parsed_tasks_json = json.dumps(seeded_tasks)
        proj.task_version = 1
        proj.schedule_source = sched_source

        # Refresh welcome message with matched top benchmark
        top_bench = matched_benchmarks[0] if matched_benchmarks else {}
        existing_welcome = (
            db.query(ChatMessage)
            .filter(ChatMessage.project_id == proj.id, ChatMessage.sender == "assistant")
            .order_by(ChatMessage.id.asc())
            .first()
        )
        if existing_welcome:
            existing_welcome.content = (
                f"Welcome! I have indexed **{proj.title}** (`{proj.gfa_sqm:,.0f} m²`, `{eff_m} months`) "
                f"against Shimizu's Historical SharePoint Data Bank (top match: **{top_bench.get('project_code', 'SHZ-JKT-2023-01')} — "
                f"{top_bench.get('name', 'Sudirman Grade-A Tower')}**, `{top_bench.get('similarity_pct', 96)}%` similarity).\n\n"
                f"Ask me to justify equipment quantities, simulate schedule compression, or draft executive risk notes."
            )

        compute_seconds += time.perf_counter() - t_start
        ai_seconds = round(compute_seconds, 3)

        milestones.append(
            {
                "stage": "LAUNCH",
                "title": "Dashboard & AI Genie Ready",
                "detail": f"Seeded {len(seeded_tasks)} editable WBS tasks ({sched_source}) and initialized PLANIE Genie in {ai_seconds:.2f}s (SLA < {settings.PIPELINE_SLA_SECONDS}s).",
                "data": {
                    "tasks_seeded": len(seeded_tasks),
                    "schedule_source": sched_source,
                    "ai_generation_seconds": ai_seconds,
                },
                "elapsed_seconds": ai_seconds,
            }
        )
        proj.ai_generation_seconds = ai_seconds
        proj.pipeline_stage = "LAUNCH"
        proj.pipeline_progress = 100
        proj.pipeline_message = PIPELINE_STAGES[3][2]
        proj.pipeline_milestones_json = json.dumps(milestones)
        record_estimate_version(
            db,
            proj,
            data_bank_version=str(provider.source or "local_json_mirror"),
            created_by_id=proj.created_by_id,
        )
        db.commit()

    except Exception as exc:
        logger.exception("estimation_pipeline_failed", extra={"project_id": project_id, "error_class": type(exc).__name__})
        db.rollback()
        proj = db.query(ProjectRun).filter(ProjectRun.id == project_id).first()
        if proj:
            proj.pipeline_stage = "FAILED"
            proj.pipeline_message = f"Pipeline failed: {type(exc).__name__}"
            db.commit()
    finally:
        db.close()


def build_dashboard_response(
    proj: ProjectRun,
    current_user: User,
    requested_mode: ViewModeType | None = None,
    as_of_month: int | None = None,
) -> ProjectDashboardResponse:
    if not proj.estimation_json or proj.estimation_json.strip() in ("", "{}"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Estimation still processing. Please wait for the pipeline to reach LAUNCH.",
        )

    role: RoleType = current_user.role  # type: ignore[assignment]
    allowed_modes = ROLE_ALLOWED_MODES.get(role, ["construction"])

    if requested_mode is not None:
        if requested_mode not in allowed_modes:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{role}' is not authorized to view '{requested_mode}' mode.",
            )
        active_mode = requested_mode
    else:
        saved_mode: ViewModeType = proj.selected_mode  # type: ignore[assignment]
        active_mode = saved_mode if saved_mode in allowed_modes else ROLE_DEFAULT_MODE[role]

    base_estimation = json.loads(proj.estimation_json)
    snapshot = evaluate_estimation_snapshot(
        base_estimation,
        as_of_month=as_of_month,
        gfa_sqm=proj.gfa_sqm,
    )

    uploaded_files = json.loads(proj.uploaded_files_json)
    parsed_inputs = json.loads(proj.parsed_inputs_json)
    assumptions = AssumptionsModel(**json.loads(proj.assumptions_json))
    matched_benchmarks = json.loads(proj.matched_benchmarks_json)
    sp_meta = get_sharepoint_provider().get_repository_metadata()

    cost_restricted = (role == "cm") or (active_mode == "construction")
    kpis = dict(snapshot["kpis"])
    cost_module = snapshot["cost_module"]
    procurement_module = snapshot["procurement_module"]
    construction_ops_module = snapshot["construction_ops_module"]

    if cost_restricted:
        cost_module = None
        procurement_module = None
        kpis["preliminary_cost_millions"] = None
        kpis["preliminary_cost_usd"] = None
        kpis["confidence_band_pct"] = None
        kpis["unit_cost_usd_per_sqm"] = None
        sanitized_bench: list[dict[str, Any]] = []
        for b in matched_benchmarks:
            cb = dict(b)
            cb.pop("unit_cost_usd_per_sqm", None)
            cb.pop("cost_distribution_pct", None)
            sanitized_bench.append(cb)
        matched_benchmarks = sanitized_bench

    latest_review_resp: ReviewRecordResponse | None = None
    if proj.reviews:
        latest_rev = sorted(proj.reviews, key=lambda r: _normalize_utc(r.signed_at), reverse=True)[0]
        latest_review_resp = ReviewRecordResponse(
            id=latest_rev.id,
            reviewer_name=latest_rev.reviewer_name,
            checklist=ReviewChecklistModel(**json.loads(latest_rev.checklist_json)),
            notes=latest_rev.notes,
            approved=latest_rev.approved,
            signed_at=latest_rev.signed_at,
        )

    audit_items = []
    for a in sorted(proj.audit_logs, key=lambda item: _normalize_utc(item.created_at), reverse=True)[:12]:
        details_obj = json.loads(a.details_json)
        if cost_restricted:
            details_obj = sanitize_audit_entry(details_obj, role=role, active_mode=active_mode)
        audit_items.append(
            {
                "id": a.id,
                "user_name": a.user_name,
                "action": a.action,
                "details": details_obj,
                "created_at": a.created_at.isoformat(),
            }
        )

    parsed_highlights = _summarize_parsed_files(parsed_inputs if isinstance(parsed_inputs, list) else [])

    raw_dashboard = {
        "id": proj.id,
        "title": proj.title,
        "client_name": proj.client_name,
        "project_type": proj.project_type,
        "project_type_label": base_estimation.get("project_type_label", proj.project_type),
        "gfa_sqm": proj.gfa_sqm,
        "target_duration_months": proj.target_duration_months,
        "effective_duration_months": int(base_estimation["effective_duration_months"]),
        "active_mode": active_mode,
        "allowed_modes": allowed_modes,
        "review_status": proj.review_status,
        "latest_review": latest_review_resp.model_dump() if latest_review_resp else None,
        "can_edit_assumptions": (role == "pm"),
        "can_approve_review": (role == "pm"),
        "can_publish_final_deck": (role == "pm" and proj.review_status == "approved"),
        "cost_restricted": cost_restricted,
        "as_of_month": int(snapshot["as_of_month"]),
        "available_months": base_estimation["available_months"],
        "uploaded_files": uploaded_files,
        "parsed_highlights": parsed_highlights,
        "assumptions": assumptions.model_dump(),
        "matched_benchmarks": matched_benchmarks,
        "sharepoint_source": sp_meta,
        "ai_generation_seconds": proj.ai_generation_seconds,
        "human_review_seconds": proj.human_review_seconds,
        "schedule_source": proj.schedule_source,
        "task_version": proj.task_version,
        "kpis": kpis,
        "schedule_module": snapshot["schedule_module"],
        "equipment_module": snapshot["equipment_module"],
        "manpower_module": snapshot["manpower_module"],
        "cost_module": cost_module,
        "procurement_module": procurement_module,
        "construction_ops_module": construction_ops_module,
        "audit_trail": audit_items,
    }
    if cost_restricted:
        raw_dashboard = sanitize_dashboard_payload(raw_dashboard, role=role, active_mode=active_mode)
    return ProjectDashboardResponse(**raw_dashboard)


@router.get("", response_model=list[ProjectSummaryItem])
def list_projects(
    response: Response,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    q: Annotated[str | None, Query(max_length=120)] = None,
    project_type: Annotated[str | None, Query(max_length=80)] = None,
    review_status: Annotated[str | None, Query(pattern="^(draft|approved)$")] = None,
    include_archived: Annotated[bool, Query()] = False,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[ProjectSummaryItem]:
    role: RoleType = current_user.role  # type: ignore[assignment]
    allowed_modes = ROLE_ALLOWED_MODES[role]
    member_proj_ids = db.query(ProjectMember.project_id).filter(ProjectMember.user_id == current_user.id)
    query = db.query(ProjectRun).filter(
        (ProjectRun.created_by_id == current_user.id) | (ProjectRun.id.in_(member_proj_ids))
    )
    if not include_archived:
        query = query.filter(ProjectRun.is_archived.is_(False))
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        query = query.filter((ProjectRun.title.ilike(pattern)) | (ProjectRun.client_name.ilike(pattern)))
    if project_type and project_type.strip():
        query = query.filter(ProjectRun.project_type == project_type.strip())
    if review_status:
        query = query.filter(ProjectRun.review_status == review_status)

    total_count = query.count()
    response.headers["X-Total-Count"] = str(total_count)

    rows = query.order_by(ProjectRun.created_at.desc()).offset(offset).limit(limit).all()
    results: list[ProjectSummaryItem] = []
    for r in rows:
        mode_val: ViewModeType = (
            r.selected_mode if r.selected_mode in allowed_modes else ROLE_DEFAULT_MODE[role]  # type: ignore[assignment]
        )
        results.append(
            ProjectSummaryItem(
                id=r.id,
                title=r.title,
                client_name=r.client_name,
                project_type=r.project_type,
                gfa_sqm=r.gfa_sqm,
                target_duration_months=r.target_duration_months,
                selected_mode=mode_val,
                review_status=r.review_status,  # type: ignore[arg-type]
                is_archived=bool(r.is_archived),
                archived_at=r.archived_at,
                created_at=r.created_at,
            )
        )
    return results


@router.post("/{project_id}/archive", response_model=ProjectSummaryItem)
def archive_project(
    project_id: str,
    pm_user: Annotated[User, Depends(require_pm_user)],
    db: Annotated[Session, Depends(get_db)],
) -> ProjectSummaryItem:
    proj = db.query(ProjectRun).filter(ProjectRun.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project estimation run not found.")
    ensure_project_access(db, proj, pm_user)

    proj.is_archived = True
    proj.archived_at = datetime.now(timezone.utc)
    _record_audit(db, proj.id, pm_user, "PROJECT_ARCHIVED", {"title": proj.title})
    db.commit()
    db.refresh(proj)

    role: RoleType = pm_user.role  # type: ignore[assignment]
    allowed_modes = ROLE_ALLOWED_MODES[role]
    mode_val: ViewModeType = (
        proj.selected_mode if proj.selected_mode in allowed_modes else ROLE_DEFAULT_MODE[role]  # type: ignore[assignment]
    )
    return ProjectSummaryItem(
        id=proj.id,
        title=proj.title,
        client_name=proj.client_name,
        project_type=proj.project_type,
        gfa_sqm=proj.gfa_sqm,
        target_duration_months=proj.target_duration_months,
        selected_mode=mode_val,
        review_status=proj.review_status,  # type: ignore[arg-type]
        is_archived=bool(proj.is_archived),
        archived_at=proj.archived_at,
        created_at=proj.created_at,
    )


@router.post("/{project_id}/unarchive", response_model=ProjectSummaryItem)
def unarchive_project(
    project_id: str,
    pm_user: Annotated[User, Depends(require_pm_user)],
    db: Annotated[Session, Depends(get_db)],
) -> ProjectSummaryItem:
    proj = db.query(ProjectRun).filter(ProjectRun.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project estimation run not found.")
    ensure_project_access(db, proj, pm_user)

    proj.is_archived = False
    proj.archived_at = None
    _record_audit(db, proj.id, pm_user, "PROJECT_UNARCHIVED", {"title": proj.title})
    db.commit()
    db.refresh(proj)

    role: RoleType = pm_user.role  # type: ignore[assignment]
    allowed_modes = ROLE_ALLOWED_MODES[role]
    mode_val: ViewModeType = (
        proj.selected_mode if proj.selected_mode in allowed_modes else ROLE_DEFAULT_MODE[role]  # type: ignore[assignment]
    )
    return ProjectSummaryItem(
        id=proj.id,
        title=proj.title,
        client_name=proj.client_name,
        project_type=proj.project_type,
        gfa_sqm=proj.gfa_sqm,
        target_duration_months=proj.target_duration_months,
        selected_mode=mode_val,
        review_status=proj.review_status,  # type: ignore[arg-type]
        is_archived=bool(proj.is_archived),
        archived_at=proj.archived_at,
        created_at=proj.created_at,
    )


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(
    project_id: str,
    pm_user: Annotated[User, Depends(require_pm_user)],
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    proj = db.query(ProjectRun).filter(ProjectRun.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project estimation run not found.")
    ensure_project_access(db, proj, pm_user)

    deleted_title = proj.title
    db.delete(proj)
    db.flush()
    _record_audit(
        db,
        None,
        pm_user,
        "PROJECT_DELETED",
        {"deleted_project_id": project_id, "title": deleted_title},
    )
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _persist_staged_uploads(project_id: str, staged_uploads: list[tuple[str, bytes]]) -> list[dict[str, str]]:
    if not staged_uploads:
        return []
    proj_dir = UPLOADS_DIR / project_id
    proj_dir.mkdir(parents=True, exist_ok=True)
    refs: list[dict[str, str]] = []
    for idx, (fname, raw) in enumerate(staged_uploads, start=1):
        safe_name = re.sub(r"[^a-zA-Z0-9._-]+", "_", fname).strip("_") or f"upload_{idx}"
        rel = f"{project_id}/{idx}_{safe_name}"
        target = UPLOADS_DIR / rel
        target.write_bytes(raw)
        refs.append({"filename": fname, "path": rel})
    return refs


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_project_estimation(
    background_tasks: BackgroundTasks,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    title: Annotated[str, Form()] = "Commercial Tower Development",
    client_name: Annotated[str, Form()] = "Client Executive Board",
    project_type: Annotated[str, Form()] = "high_rise_commercial",
    gfa_sqm: Annotated[float, Form()] = 62000.0,
    target_duration_months: Annotated[int, Form()] = 24,
    selected_mode: Annotated[str | None, Form()] = None,
    use_sample: Annotated[bool, Form()] = False,
    sample_preset: Annotated[str | None, Form()] = None,
    sync_pipeline: Annotated[bool, Form()] = False,
    idempotency_key: Annotated[str | None, Form()] = None,
    idempotency_key_header: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    files: Annotated[list[UploadFile] | None, File()] = None,
) -> dict[str, Any]:
    idem_key = (idempotency_key_header or idempotency_key or "").strip() or None
    if idem_key:
        existing_job = db.query(OutboxJob).filter(OutboxJob.idempotency_key == idem_key).first()
        if existing_job is not None:
            existing_proj = db.query(ProjectRun).filter(ProjectRun.id == existing_job.project_id).first()
            if existing_proj is not None:
                try:
                    ensure_project_access(db, existing_proj, current_user)
                except HTTPException as exc:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Idempotency-Key is already bound to another project.",
                    ) from exc
                existing_summary = _summarize_parsed_files(json.loads(existing_proj.parsed_inputs_json or "[]"))
                return {
                    "id": existing_proj.id,
                    "title": existing_proj.title,
                    "pipeline_stage": existing_proj.pipeline_stage,
                    "pipeline_progress": existing_proj.pipeline_progress,
                    "pipeline_message": existing_proj.pipeline_message,
                    "files_accepted": json.loads(existing_proj.uploaded_files_json or "[]"),
                    "parsing_telemetry": existing_summary["parsing_telemetry"],
                    "job_id": existing_job.id,
                    "job_status": existing_job.status,
                    "estimate_version_id": existing_job.estimate_version_id,
                    "idempotent_replay": True,
                }

    resolved_preset = (sample_preset or "commercial_tower").strip().lower()
    if use_sample or sample_preset is not None:
        try:
            preset_meta, _ = get_sample_preset_payloads(resolved_preset)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        if title == "Commercial Tower Development":
            title = preset_meta["title"]
        if client_name == "Client Executive Board":
            client_name = preset_meta["client_name"]
        if project_type == "high_rise_commercial":
            project_type = preset_meta["project_type"]
        if float(gfa_sqm) == 62000.0:
            gfa_sqm = float(preset_meta["gfa_sqm"])
        if int(target_duration_months) == 24:
            target_duration_months = int(preset_meta["target_duration_months"])

    role: RoleType = current_user.role  # type: ignore[assignment]
    allowed_modes = ROLE_ALLOWED_MODES[role]
    if selected_mode:
        if selected_mode not in allowed_modes:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{role}' cannot initialize project in '{selected_mode}' mode.",
            )
        mode_to_save = selected_mode
    else:
        mode_to_save = ROLE_DEFAULT_MODE[role]

    staged_uploads: list[tuple[str, bytes]] = []
    files_accepted: list[dict[str, Any]] = []

    if files:
        non_empty = [uf for uf in files if uf.filename]
        if len(non_empty) > settings.MAX_UPLOAD_FILES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Too many files uploaded (max {settings.MAX_UPLOAD_FILES}).",
            )
        for uf in non_empty:
            raw = await uf.read()
            if not raw:
                continue
            validate_upload(uf.filename or "upload", raw)
            staged_uploads.append((uf.filename or "upload", raw))
            files_accepted.append({"filename": uf.filename, "size_bytes": len(raw)})

    project_id = str(uuid.uuid4())
    staged_refs = _persist_staged_uploads(project_id, staged_uploads)
    assumptions = AssumptionsModel()
    proj = ProjectRun(
        id=project_id,
        title=title.strip(),
        client_name=client_name.strip(),
        project_type=project_type,
        gfa_sqm=gfa_sqm,
        target_duration_months=target_duration_months,
        selected_mode=mode_to_save,
        pipeline_stage="PLAN",
        pipeline_progress=5,
        pipeline_message=PIPELINE_STAGES[0][2],
        pipeline_milestones_json="[]",
        uploaded_files_json=json.dumps(files_accepted),
        parsed_inputs_json="[]",
        parsed_tasks_json="[]",
        assumptions_json=assumptions.model_dump_json(),
        estimation_json="{}",
        matched_benchmarks_json="[]",
        review_status="draft",
        created_by_id=current_user.id,
    )
    db.add(proj)
    db.flush()
    _grant_initial_project_members(db, project_id, current_user)

    welcome_msg = (
        f"Initializing **{title}** (`{gfa_sqm:,.0f} m²`, `{target_duration_months} months`). "
        f"Ask me to justify equipment quantities, simulate schedule compression, or draft executive risk notes."
    )
    db.add(
        ChatMessage(
            project_id=project_id,
            sender="assistant",
            content=welcome_msg,
            provider_used="rule_engine",
        )
    )
    job, _ = enqueue_outbox_job(
        db,
        project_id=project_id,
        job_type="estimation_pipeline",
        idempotency_key=idem_key or f"proj:{project_id}:v1",
        payload={
            "staged_files": staged_refs,
            "use_sample": use_sample,
            "sample_preset": resolved_preset,
            "pacing": 0.0 if sync_pipeline else float(settings.PIPELINE_STAGE_PACING_SECONDS),
        },
    )
    _record_audit(
        db,
        project_id,
        current_user,
        "PROJECT_CREATED",
        {
            "title": title,
            "gfa_sqm": gfa_sqm,
            "target_duration_months": target_duration_months,
            "files_staged": [f["filename"] for f in files_accepted],
            "use_sample": use_sample,
            "job_id": job.id,
        },
    )
    db.commit()

    bind = db.get_bind()
    if sync_pipeline:
        done_job = process_outbox_job_by_id(bind, job.id)
        db.expire_all()
        proj = db.query(ProjectRun).filter(ProjectRun.id == project_id).first() or proj
        job = done_job or job
    elif settings.OUTBOX_SYNC_FALLBACK:
        background_tasks.add_task(process_outbox_job_by_id, bind, job.id)

    parsed_summary = _summarize_parsed_files(json.loads(proj.parsed_inputs_json or "[]"))

    return {
        "id": project_id,
        "title": proj.title,
        "pipeline_stage": proj.pipeline_stage,
        "pipeline_progress": proj.pipeline_progress,
        "pipeline_message": proj.pipeline_message,
        "files_accepted": files_accepted,
        "parsing_telemetry": parsed_summary["parsing_telemetry"] if sync_pipeline else [],
        "job_id": job.id,
        "job_status": job.status,
        "estimate_version_id": job.estimate_version_id,
        "idempotent_replay": False,
    }


@router.post("/{project_id}/retry")
def retry_project_pipeline(
    project_id: str,
    background_tasks: BackgroundTasks,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    sync_pipeline: Annotated[bool, Query()] = False,
) -> dict[str, Any]:
    proj = db.query(ProjectRun).filter(ProjectRun.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project estimation run not found.")
    ensure_project_access(db, proj, current_user)

    proj_dir = UPLOADS_DIR / project_id
    staged_refs: list[dict[str, str]] = []
    if proj_dir.is_dir():
        for fp in sorted(proj_dir.iterdir()):
            if fp.is_file():
                orig_name = re.sub(r"^\d+_", "", fp.name) or fp.name
                staged_refs.append({"filename": orig_name, "path": f"{project_id}/{fp.name}"})

    prior_job = (
        db.query(OutboxJob)
        .filter(OutboxJob.project_id == project_id, OutboxJob.job_type == "estimation_pipeline")
        .order_by(OutboxJob.id.desc())
        .first()
    )
    use_sample = False
    sample_preset = "commercial_tower"
    if prior_job is not None:
        try:
            prior_payload = json.loads(prior_job.payload_json or "{}")
            use_sample = bool(prior_payload.get("use_sample", False))
            sample_preset = str(prior_payload.get("sample_preset") or "commercial_tower")
            if not staged_refs and isinstance(prior_payload.get("staged_files"), list):
                staged_refs = prior_payload["staged_files"]
        except Exception:
            pass
    if not staged_refs and not use_sample:
        use_sample = True

    proj.pipeline_stage = "PLAN"
    proj.pipeline_progress = 5
    proj.pipeline_message = PIPELINE_STAGES[0][2]
    proj.pipeline_milestones_json = "[]"

    retry_job, _ = enqueue_outbox_job(
        db,
        project_id=project_id,
        job_type="estimation_pipeline",
        idempotency_key=f"proj:{project_id}:retry:{uuid.uuid4().hex[:10]}",
        payload={
            "staged_files": staged_refs,
            "use_sample": use_sample,
            "sample_preset": sample_preset,
            "pacing": 0.0 if sync_pipeline else float(settings.PIPELINE_STAGE_PACING_SECONDS),
        },
    )
    _record_audit(
        db,
        project_id,
        current_user,
        "PIPELINE_RETRIED",
        {"job_id": retry_job.id},
    )
    db.commit()

    bind = db.get_bind()
    if sync_pipeline:
        done_job = process_outbox_job_by_id(bind, retry_job.id)
        db.expire_all()
        proj = db.query(ProjectRun).filter(ProjectRun.id == project_id).first() or proj
        retry_job = done_job or retry_job
    elif settings.OUTBOX_SYNC_FALLBACK:
        background_tasks.add_task(process_outbox_job_by_id, bind, retry_job.id)

    return {
        "id": proj.id,
        "pipeline_stage": proj.pipeline_stage,
        "pipeline_progress": proj.pipeline_progress,
        "pipeline_message": proj.pipeline_message,
        "job_id": retry_job.id,
        "job_status": retry_job.status,
    }


@router.get("/{project_id}/status", response_model=PipelineStatusResponse)
def get_pipeline_status(
    project_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> PipelineStatusResponse:
    proj = db.query(ProjectRun).filter(ProjectRun.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project estimation run not found.")
    ensure_project_access(db, proj, current_user)

    stage_order = ["PLAN", "GENERATE", "REVIEW", "LAUNCH"]
    idx = stage_order.index(proj.pipeline_stage) + 1 if proj.pipeline_stage in stage_order else 1

    raw_milestones = json.loads(proj.pipeline_milestones_json or "[]")
    parsed_inputs = json.loads(proj.parsed_inputs_json or "[]")
    summary_info = _summarize_parsed_files(parsed_inputs if isinstance(parsed_inputs, list) else [])
    raw_milestones, parsing_telemetry = sanitize_status_payload(
        raw_milestones if isinstance(raw_milestones, list) else [],
        summary_info["parsing_telemetry"],
        role=current_user.role,
    )
    milestones = [PipelineMilestone(**m) for m in raw_milestones]

    sla_s = int(settings.PIPELINE_SLA_SECONDS)
    sla_met = (proj.ai_generation_seconds < sla_s) if proj.ai_generation_seconds is not None else None

    return PipelineStatusResponse(
        id=proj.id,
        title=proj.title,
        stage=proj.pipeline_stage,  # type: ignore[arg-type]
        stage_index=idx,
        progress_pct=proj.pipeline_progress,
        status_message=redact_commercial_text(proj.pipeline_message) if current_user.role == "cm" else proj.pipeline_message,
        steps_completed=[m.title for m in milestones],
        is_ready=(proj.pipeline_stage == "LAUNCH"),
        milestones=milestones,
        ai_generation_seconds=proj.ai_generation_seconds,
        sla_seconds=sla_s,
        sla_met=sla_met,
        parsing_telemetry=parsing_telemetry,
    )


@router.get("/{project_id}", response_model=ProjectDashboardResponse)
def get_project_dashboard(
    project_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    mode: Annotated[ViewModeType | None, Query()] = None,
    as_of_month: Annotated[int | None, Query(ge=1, le=120)] = None,
) -> ProjectDashboardResponse:
    proj = db.query(ProjectRun).filter(ProjectRun.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project estimation run not found.")
    ensure_project_access(db, proj, current_user)

    if current_user.role == "pm" and proj.dashboard_first_opened_at is None and proj.pipeline_stage == "LAUNCH":
        proj.dashboard_first_opened_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(proj)

    return build_dashboard_response(proj, current_user, requested_mode=mode, as_of_month=as_of_month)


@router.get("/{project_id}/tasks", response_model=ProjectTasksResponse)
def get_project_tasks(
    project_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> ProjectTasksResponse:
    proj = db.query(ProjectRun).filter(ProjectRun.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project estimation run not found.")
    ensure_project_access(db, proj, current_user)

    task_dicts = _load_latest_task_dicts(db, proj)
    est = json.loads(proj.estimation_json or "{}")
    start_date = str(est.get("project_start_date") or "2026-06-01")
    return ProjectTasksResponse(
        project_id=proj.id,
        version=proj.task_version,
        schedule_source=proj.schedule_source,
        project_start_date=start_date,
        tasks=[ProjectTaskResponse(**t) for t in task_dicts],
        calendars=_extract_parsed_calendars(proj),
    )


@router.get("/{project_id}/wbs-check")
def get_project_wbs_check(
    project_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    from backend.services.wbs_checker import check_wbs_draft

    return check_wbs_draft(db=db, project_id=project_id, current_user=current_user).model_dump()


@router.patch("/{project_id}/tasks", response_model=ProjectDashboardResponse)
def update_project_tasks(
    project_id: str,
    payload: UpdateProjectTasksRequest,
    pm_user: Annotated[User, Depends(require_pm_user)],
    db: Annotated[Session, Depends(get_db)],
    mode: Annotated[ViewModeType | None, Query()] = None,
    as_of_month: Annotated[int | None, Query(ge=1, le=120)] = None,
) -> ProjectDashboardResponse:
    proj = db.query(ProjectRun).filter(ProjectRun.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project estimation run not found.")
    ensure_project_access(db, proj, pm_user)

    current_version = proj.task_version or 0
    if payload.expected_task_version is not None and payload.expected_task_version != current_version:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Task schedule version conflict: expected v{payload.expected_task_version}, "
                f"current is v{current_version}. Refresh tasks before saving."
            ),
        )

    next_version = current_version + 1
    if payload.expected_task_version is not None:
        res = db.execute(
            update(ProjectRun)
            .where(ProjectRun.id == proj.id, ProjectRun.task_version == current_version)
            .values(task_version=next_version)
        )
        if res.rowcount != 1:
            db.rollback()
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Task schedule version conflict: expected v{payload.expected_task_version}, "
                    "another edit committed concurrently. Refresh tasks before saving."
                ),
            )
    total_w = sum(t.weight_pct for t in payload.tasks) or 1.0

    normalized_rows: list[dict[str, Any]] = []
    for idx, t in enumerate(payload.tasks, start=1):
        norm_w = round((t.weight_pct / total_w) * 100.0, 2) if not t.is_milestone else 0.0
        normalized_rows.append(
            {
                "sort_order": idx,
                "wbs_code": t.wbs_code.strip(),
                "task_name": t.task_name.strip(),
                "work_package": t.work_package,
                "start_week": t.start_week,
                "duration_weeks": t.duration_weeks,
                "weight_pct": norm_w,
                "percent_complete": t.percent_complete,
                "is_milestone": bool(t.is_milestone),
                "calendar_name": t.calendar_name,
                "predecessors": [p.model_dump() for p in t.predecessors],
            }
        )
    non_ms = [r for r in normalized_rows if not r["is_milestone"]]
    if non_ms:
        diff = round(100.0 - sum(r["weight_pct"] for r in normalized_rows), 2)
        non_ms[-1]["weight_pct"] = round(max(0.0, non_ms[-1]["weight_pct"] + diff), 2)
    elif normalized_rows:
        diff = round(100.0 - sum(r["weight_pct"] for r in normalized_rows), 2)
        normalized_rows[-1]["weight_pct"] = round(max(0.0, normalized_rows[-1]["weight_pct"] + diff), 2)

    for row in normalized_rows:
        db.add(
            ProjectTask(
                project_id=proj.id,
                version=next_version,
                sort_order=row["sort_order"],
                wbs_code=row["wbs_code"],
                task_name=row["task_name"],
                work_package=row["work_package"],
                start_week=row["start_week"],
                duration_weeks=row["duration_weeks"],
                weight_pct=row["weight_pct"],
                percent_complete=row["percent_complete"],
                predecessors_json=json.dumps(row["predecessors"]),
                is_milestone=row["is_milestone"],
                calendar_name=row["calendar_name"],
                updated_by_id=pm_user.id,
            )
        )

    matched_benchmarks = json.loads(proj.matched_benchmarks_json)
    parsed_files = json.loads(proj.parsed_inputs_json)
    assumptions = AssumptionsModel(**json.loads(proj.assumptions_json))

    new_estimation = generate_project_estimation(
        title=proj.title,
        client_name=proj.client_name,
        project_type=proj.project_type,
        gfa_sqm=proj.gfa_sqm,
        target_duration_months=proj.target_duration_months,
        matched_benchmarks=matched_benchmarks,
        parsed_files=parsed_files,
        assumptions=assumptions,
        schedule_tasks=normalized_rows,
    )

    was_approved = proj.review_status == "approved"
    proj.task_version = next_version
    proj.schedule_source = "task_editor"
    proj.parsed_tasks_json = json.dumps(normalized_rows)
    proj.estimation_json = json.dumps(new_estimation)
    if was_approved:
        proj.review_status = "draft"

    record_estimate_version(
        db,
        proj,
        data_bank_version=str(get_sharepoint_provider().source or "local_json_mirror"),
        created_by_id=pm_user.id,
    )
    _record_audit(
        db,
        proj.id,
        pm_user,
        "TASKS_UPDATED",
        {
            "version": next_version,
            "task_count": len(normalized_rows),
            "reset_review_to_draft": was_approved,
        },
    )
    try:
        seed_default_formulas(db)
        sync_project_boq_from_tasks(db, proj, normalized_rows, updated_by_id=pm_user.id)
    except (FormulaEvaluationError, FormulaSyntaxError):
        pass
    db.commit()
    db.refresh(proj)
    return build_dashboard_response(proj, pm_user, requested_mode=mode, as_of_month=as_of_month)


@router.patch("/{project_id}/assumptions", response_model=ProjectDashboardResponse)
def update_project_assumptions(
    project_id: str,
    payload: AssumptionsModel,
    pm_user: Annotated[User, Depends(require_pm_user)],
    db: Annotated[Session, Depends(get_db)],
    mode: Annotated[ViewModeType | None, Query()] = None,
    as_of_month: Annotated[int | None, Query(ge=1, le=120)] = None,
) -> ProjectDashboardResponse:
    proj = db.query(ProjectRun).filter(ProjectRun.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project estimation run not found.")
    ensure_project_access(db, proj, pm_user)

    matched_benchmarks = json.loads(proj.matched_benchmarks_json)
    parsed_files = json.loads(proj.parsed_inputs_json)
    sched_tasks = _load_latest_task_dicts(db, proj) if proj.schedule_source == "task_editor" else None

    new_estimation = generate_project_estimation(
        title=proj.title,
        client_name=proj.client_name,
        project_type=proj.project_type,
        gfa_sqm=proj.gfa_sqm,
        target_duration_months=proj.target_duration_months,
        matched_benchmarks=matched_benchmarks,
        parsed_files=parsed_files,
        assumptions=payload,
        schedule_tasks=sched_tasks,
    )
    was_approved = proj.review_status == "approved"
    proj.assumptions_json = payload.model_dump_json()
    proj.estimation_json = json.dumps(new_estimation)
    if was_approved:
        proj.review_status = "draft"

    record_estimate_version(
        db,
        proj,
        data_bank_version=str(get_sharepoint_provider().source or "local_json_mirror"),
        created_by_id=pm_user.id,
    )
    _record_audit(
        db,
        proj.id,
        pm_user,
        "ASSUMPTIONS_UPDATED",
        {
            "assumptions": payload.model_dump(),
            "reset_review_to_draft": was_approved,
        },
    )
    db.commit()
    db.refresh(proj)
    return build_dashboard_response(proj, pm_user, requested_mode=mode, as_of_month=as_of_month)


@router.post("/{project_id}/review", response_model=ProjectDashboardResponse)
def submit_human_review_signoff(
    project_id: str,
    payload: ReviewSignOffRequest,
    pm_user: Annotated[User, Depends(require_pm_user)],
    db: Annotated[Session, Depends(get_db)],
) -> ProjectDashboardResponse:
    proj = db.query(ProjectRun).filter(ProjectRun.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project estimation run not found.")
    ensure_project_access(db, proj, pm_user)

    if payload.approved:
        chk = payload.checklist
        if not (
            chk.substructure_duration_verified
            and chk.equipment_quantities_confirmed
            and chk.manpower_histogram_checked
            and chk.cost_contingency_reviewed
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="All 4 mandatory engineering checklist items must be verified before approving for publication.",
            )

        if proj.dashboard_first_opened_at is not None:
            opened_utc = _normalize_utc(proj.dashboard_first_opened_at)
            elapsed_s = max(0.0, (datetime.now(timezone.utc) - opened_utc).total_seconds())
            proj.human_review_seconds = round(elapsed_s, 2)
        else:
            proj.human_review_seconds = 0.0

    record = ReviewRecord(
        project_id=proj.id,
        reviewer_id=pm_user.id,
        reviewer_name=payload.reviewer_name.strip(),
        checklist_json=payload.checklist.model_dump_json(),
        notes=payload.notes.strip(),
        approved=payload.approved,
    )
    db.add(record)
    proj.review_status = "approved" if payload.approved else "draft"

    _record_audit(
        db,
        proj.id,
        pm_user,
        "REVIEW_APPROVED" if payload.approved else "REVIEW_RETURNED_TO_DRAFT",
        {
            "reviewer_name": payload.reviewer_name.strip(),
            "notes": payload.notes.strip(),
            "human_review_seconds": proj.human_review_seconds,
        },
    )
    db.commit()
    db.refresh(proj)
    return build_dashboard_response(proj, pm_user)


@router.post("/{project_id}/pilot-feedback", response_model=PilotFeedbackResponse, status_code=status.HTTP_201_CREATED)
def submit_pilot_feedback(
    project_id: str,
    payload: PilotFeedbackCreate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> PilotFeedbackResponse:
    proj = db.query(ProjectRun).filter(ProjectRun.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project estimation run not found.")
    ensure_project_access(db, proj, current_user)
    allowed_roles_by_user: dict[str, set[str]] = {
        "pm": {"pm", "tender_pm", "dept_head", "management", "ied"},
        "cm": {"cm"},
        "procurement": {"procurement"},
    }
    allowed_reviewer_roles = allowed_roles_by_user.get(current_user.role, set())
    if payload.reviewer_role not in allowed_reviewer_roles:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Reviewer role is not permitted for your account role.",
        )
    if proj.review_status != "approved" and not payload.is_uat_draft:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Mandatory PM Human Review Sign-Off must be approved before submitting pilot evaluation feedback.",
        )

    ai_s = float(proj.ai_generation_seconds or 1.0)
    review_min = (
        float(payload.human_review_minutes)
        if payload.human_review_minutes is not None
        else round(max(1.0, float(proj.human_review_seconds or 60.0) / 60.0), 2)
    )
    cost_var = None if current_user.role == "cm" else payload.estimated_cost_variance_pct
    raw_comments = payload.comments.strip()
    is_draft_uat = bool(payload.is_uat_draft and proj.review_status != "approved")
    if is_draft_uat and not raw_comments.startswith("[UAT-DRAFT]"):
        raw_comments = f"[UAT-DRAFT] {raw_comments}".strip()

    fb = PilotFeedback(
        project_id=proj.id,
        user_id=current_user.id,
        reviewer_name=payload.reviewer_name.strip(),
        reviewer_role=payload.reviewer_role,
        ai_run_seconds=ai_s,
        human_review_minutes=review_min,
        baseline_manual_hours=float(payload.baseline_manual_hours),
        accuracy_score_1_to_5=int(payload.accuracy_score_1_to_5),
        usability_score_1_to_5=int(payload.usability_score_1_to_5),
        estimated_cost_variance_pct=cost_var,
        comments=raw_comments,
    )
    db.add(fb)
    _record_audit(
        db,
        proj.id,
        current_user,
        "UAT_DRAFT_FEEDBACK_SUBMITTED" if is_draft_uat else "PILOT_FEEDBACK_SUBMITTED",
        {
            "reviewer_name": fb.reviewer_name,
            "reviewer_role": fb.reviewer_role,
            "accuracy_score_1_to_5": fb.accuracy_score_1_to_5,
            "usability_score_1_to_5": fb.usability_score_1_to_5,
            "is_uat_draft": is_draft_uat,
        },
    )
    db.commit()
    db.refresh(fb)
    return PilotFeedbackResponse(
        id=fb.id,
        project_id=fb.project_id,
        reviewer_name=fb.reviewer_name,
        reviewer_role=fb.reviewer_role,  # type: ignore[arg-type]
        ai_run_seconds=fb.ai_run_seconds,
        human_review_minutes=fb.human_review_minutes,
        baseline_manual_hours=fb.baseline_manual_hours,
        accuracy_score_1_to_5=fb.accuracy_score_1_to_5,
        usability_score_1_to_5=fb.usability_score_1_to_5,
        estimated_cost_variance_pct=None if current_user.role == "cm" else fb.estimated_cost_variance_pct,
        comments=fb.comments,
        created_at=fb.created_at,
    )


@router.post("/{project_id}/export-pptx")
def export_project_powerpoint(
    project_id: str,
    payload: ExportPptxRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    proj = db.query(ProjectRun).filter(ProjectRun.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project estimation run not found.")
    ensure_project_access(db, proj, current_user)

    if not payload.draft_preview:
        if current_user.role != "pm":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only Project Managers can publish finalized client presentations.",
            )
        if proj.review_status != "approved":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Mandatory Human Review Sign-Off must be completed before exporting the finalized deck. Export a Draft Preview instead.",
            )

    role: RoleType = current_user.role  # type: ignore[assignment]
    allowed_modes = ROLE_ALLOWED_MODES[role]
    export_mode = payload.active_mode if payload.active_mode in allowed_modes else ROLE_DEFAULT_MODE[role]

    dash = build_dashboard_response(
        proj,
        current_user,
        requested_mode=export_mode,
        as_of_month=payload.as_of_month,
    )
    wbs_tasks = _load_latest_task_dicts(db, proj) if payload.include_wbs else None
    export_payload = sanitize_dashboard_payload(
        dash.model_dump(), role=current_user.role, active_mode=dash.active_mode
    )
    pptx_bytes = build_project_pptx(
        export_payload,
        force_draft_watermark=payload.draft_preview or (proj.review_status != "approved"),
        wbs_tasks=wbs_tasks,
    )

    _record_audit(
        db,
        proj.id,
        current_user,
        "PPTX_EXPORTED",
        {
            "draft_preview": payload.draft_preview or (proj.review_status != "approved"),
            "mode": export_mode,
            "bytes": len(pptx_bytes),
        },
    )
    db.commit()

    slug = re.sub(r"[^a-zA-Z0-9]+", "_", proj.title).strip("_") or "PLANIE_Deck"
    suffix = "DRAFT_PREVIEW" if (payload.draft_preview or proj.review_status != "approved") else "APPROVED_FINAL"
    filename = f"PLANIE_{slug}_{suffix}.pptx"

    return Response(
        content=pptx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Access-Control-Expose-Headers": "Content-Disposition",
        },
    )


@router.get("/{project_id}/export/mspdi-xml")
def export_project_mspdi_xml(
    project_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    mode: Annotated[ViewModeType | None, Query()] = None,
) -> Response:
    proj = db.query(ProjectRun).filter(ProjectRun.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project estimation run not found.")
    ensure_project_access(db, proj, current_user)

    dash = build_dashboard_response(proj, current_user, requested_mode=mode)
    task_dicts = _load_latest_task_dicts(db, proj)
    est = json.loads(proj.estimation_json or "{}")
    start_date = str(est.get("project_start_date") or "2026-06-01")
    export_payload = sanitize_dashboard_payload(
        dash.model_dump(), role=current_user.role, active_mode=dash.active_mode
    )

    xml_bytes = export_mspdi_xml(
        export_payload,
        task_dicts,
        project_start_date=start_date,
        calendars=_extract_parsed_calendars(proj),
    )
    _record_audit(
        db,
        proj.id,
        current_user,
        "SCHEDULE_EXPORTED",
        {"format": "mspdi_xml", "mode": dash.active_mode, "task_count": len(task_dicts)},
    )
    db.commit()

    slug = re.sub(r"[^a-zA-Z0-9]+", "_", proj.title).strip("_") or "PLANIE_Schedule"
    filename = f"PLANIE_{slug}_WBS.xml"
    return Response(
        content=xml_bytes,
        media_type="application/xml",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Access-Control-Expose-Headers": "Content-Disposition",
        },
    )


@router.get("/{project_id}/export/excel")
def export_project_excel(
    project_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    mode: Annotated[ViewModeType | None, Query()] = None,
    as_of_month: Annotated[int | None, Query(ge=1, le=120)] = None,
) -> Response:
    proj = db.query(ProjectRun).filter(ProjectRun.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project estimation run not found.")
    ensure_project_access(db, proj, current_user)

    dash = build_dashboard_response(
        proj,
        current_user,
        requested_mode=mode,
        as_of_month=as_of_month,
    )
    task_dicts = _load_latest_task_dicts(db, proj)
    est = json.loads(proj.estimation_json or "{}")
    start_date = str(est.get("project_start_date") or "2026-06-01")
    export_payload = sanitize_dashboard_payload(
        dash.model_dump(), role=current_user.role, active_mode=dash.active_mode
    )

    xlsx_bytes = export_schedule_excel(export_payload, task_dicts, project_start_date=start_date)
    _record_audit(
        db,
        proj.id,
        current_user,
        "SCHEDULE_EXPORTED",
        {
            "format": "excel",
            "mode": dash.active_mode,
            "cost_restricted": dash.cost_restricted,
            "task_count": len(task_dicts),
        },
    )
    db.commit()

    slug = re.sub(r"[^a-zA-Z0-9]+", "_", proj.title).strip("_") or "PLANIE_Schedule"
    filename = f"PLANIE_{slug}_{dash.active_mode.upper()}.xlsx"
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Access-Control-Expose-Headers": "Content-Disposition",
        },
    )


@router.post("/{project_id}/export/onepager-pdf")
def export_project_onepager_pdf(
    project_id: str,
    payload: ExportOnePagerPdfRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    proj = db.query(ProjectRun).filter(ProjectRun.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project estimation run not found.")
    ensure_project_access(db, proj, current_user)

    if not payload.draft_preview:
        if current_user.role != "pm":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only Project Managers can publish finalized executive one-pager PDFs.",
            )
        if proj.review_status != "approved":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Mandatory Human Review Sign-Off must be completed before exporting the finalized One-Pager PDF. Export a Draft Preview instead.",
            )

    role: RoleType = current_user.role  # type: ignore[assignment]
    allowed_modes = ROLE_ALLOWED_MODES[role]
    export_mode = payload.active_mode if payload.active_mode in allowed_modes else ROLE_DEFAULT_MODE[role]

    dash = build_dashboard_response(
        proj,
        current_user,
        requested_mode=export_mode,
        as_of_month=payload.as_of_month,
    )
    export_payload = sanitize_dashboard_payload(
        dash.model_dump(), role=current_user.role, active_mode=dash.active_mode
    )

    latest_ev = (
        db.query(EstimateVersion)
        .filter(EstimateVersion.project_id == proj.id)
        .order_by(EstimateVersion.version_number.desc(), EstimateVersion.id.desc())
        .first()
    )
    est_version_id = (
        f"v{latest_ev.version_number} (#{latest_ev.id})"
        if latest_ev is not None
        else f"v{proj.task_version}"
    )

    wbs_summary: dict[str, Any] | None = None
    try:
        wbs_summary = check_wbs_draft(
            db=db,
            project_id=proj.id,
            current_user=current_user,
            mode=export_mode,
        ).model_dump()
    except Exception:
        wbs_summary = None

    is_draft_pdf = payload.draft_preview or (proj.review_status != "approved")
    pdf_bytes = build_onepager_pdf(
        export_payload,
        force_draft_watermark=is_draft_pdf,
        wbs_report=wbs_summary,
        estimate_version_id=est_version_id,
    )

    _record_audit(
        db,
        proj.id,
        current_user,
        "ONEPAGER_PDF_EXPORTED",
        {
            "draft_preview": is_draft_pdf,
            "mode": export_mode,
            "cost_restricted": bool(dash.cost_restricted),
            "estimate_version_id": est_version_id,
            "bytes": len(pdf_bytes),
        },
    )
    db.commit()

    slug = re.sub(r"[^a-zA-Z0-9]+", "_", proj.title).strip("_") or "PLANIE_OnePager"
    suffix = "DRAFT_PREVIEW" if is_draft_pdf else "APPROVED_FINAL"
    filename = f"PLANIE_{slug}_ONEPAGER_{suffix}.pdf"

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Access-Control-Expose-Headers": "Content-Disposition",
        },
    )


def _resolve_boq_mode(
    proj: ProjectRun,
    current_user: User,
    requested_mode: ViewModeType | None,
) -> tuple[ViewModeType, bool]:
    role: RoleType = current_user.role  # type: ignore[assignment]
    allowed_modes = ROLE_ALLOWED_MODES.get(role, ["construction"])
    if requested_mode is not None:
        if requested_mode not in allowed_modes:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{role}' is not authorized to view '{requested_mode}' mode.",
            )
        active_mode = requested_mode
    else:
        saved_mode: ViewModeType = proj.selected_mode  # type: ignore[assignment]
        active_mode = saved_mode if saved_mode in allowed_modes else ROLE_DEFAULT_MODE[role]
    return active_mode, is_cost_restricted(role, active_mode)


def _load_latest_boq_dicts(db: Session, proj: ProjectRun) -> list[dict[str, Any]]:
    rows = (
        db.query(BOQItem)
        .filter(BOQItem.project_id == proj.id)
        .order_by(BOQItem.sort_order.asc(), BOQItem.id.asc())
        .all()
    )
    return [boq_row_to_dict(r) for r in rows]


@router.get("/{project_id}/boq", response_model=BOQSummaryResponse)
def get_project_boq(
    project_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    mode: Annotated[ViewModeType | None, Query()] = None,
) -> BOQSummaryResponse:
    proj = db.query(ProjectRun).filter(ProjectRun.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project estimation run not found.")
    ensure_project_access(db, proj, current_user)

    active_mode, cost_restricted = _resolve_boq_mode(proj, current_user, mode)
    outline_params = resolve_project_outline_params(proj)
    item_dicts = _load_latest_boq_dicts(db, proj)
    summary = build_boq_summary(
        proj,
        item_dicts,
        cost_restricted=cost_restricted,
        outline_params=outline_params,
    )
    sanitized = sanitize_boq_payload(summary, role=current_user.role, active_mode=active_mode)
    return BOQSummaryResponse(**sanitized)


@router.post("/{project_id}/boq/evaluate", response_model=BOQSummaryResponse)
def evaluate_project_boq_preview(
    project_id: str,
    payload: EvaluateBOQPreviewRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    mode: Annotated[ViewModeType | None, Query()] = None,
) -> BOQSummaryResponse:
    proj = db.query(ProjectRun).filter(ProjectRun.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project estimation run not found.")
    ensure_project_access(db, proj, current_user)
    seed_default_formulas(db)

    active_mode, cost_restricted = _resolve_boq_mode(proj, current_user, mode)
    outline_params = resolve_project_outline_params(proj, payload.outline_params)
    try:
        evaluated_items = evaluate_boq_batch(db, payload.items, outline_params=outline_params)
    except (FormulaEvaluationError, FormulaSyntaxError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    summary = build_boq_summary(
        proj,
        evaluated_items,
        cost_restricted=cost_restricted,
        outline_params=outline_params,
    )
    sanitized = sanitize_boq_payload(summary, role=current_user.role, active_mode=active_mode)
    return BOQSummaryResponse(**sanitized)


@router.put("/{project_id}/boq", response_model=BOQSummaryResponse)
def update_project_boq(
    project_id: str,
    payload: UpdateProjectBOQRequest,
    pm_user: Annotated[User, Depends(require_pm_user)],
    db: Annotated[Session, Depends(get_db)],
    mode: Annotated[ViewModeType | None, Query()] = None,
) -> BOQSummaryResponse:
    proj = db.query(ProjectRun).filter(ProjectRun.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project estimation run not found.")
    ensure_project_access(db, proj, pm_user)
    seed_default_formulas(db)

    current_version = int(proj.boq_version or 0)
    if payload.expected_boq_version is not None and payload.expected_boq_version != current_version:
        raise HTTPException(
            status_code=409,
            detail=(
                f"BOQ version conflict: expected v{payload.expected_boq_version}, "
                f"current is v{current_version}. Refresh BOQ before saving."
            ),
        )

    outline_params = resolve_project_outline_params(proj, payload.outline_params)
    try:
        evaluated_items = evaluate_boq_batch(db, payload.items, outline_params=outline_params)
    except (FormulaEvaluationError, FormulaSyntaxError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    next_version = current_version + 1
    outline_json = json.dumps(outline_params)
    if payload.expected_boq_version is not None:
        res = db.execute(
            update(ProjectRun)
            .where(ProjectRun.id == proj.id, ProjectRun.boq_version == current_version)
            .values(boq_version=next_version, boq_params_json=outline_json)
        )
        if res.rowcount != 1:
            db.rollback()
            raise HTTPException(
                status_code=409,
                detail=(
                    f"BOQ version conflict: expected v{payload.expected_boq_version}, "
                    "another edit committed concurrently. Refresh BOQ before saving."
                ),
            )
    else:
        proj.boq_version = next_version
        proj.boq_params_json = outline_json

    db.query(BOQItem).filter(BOQItem.project_id == proj.id).delete(synchronize_session=False)
    db.flush()

    for row in evaluated_items:
        db.add(
            BOQItem(
                project_id=proj.id,
                version=next_version,
                sort_order=row["sort_order"],
                item_code=row["item_code"],
                wbs_code=row["wbs_code"],
                work_package=row["work_package"],
                section_code=row["section_code"],
                description=row["description"],
                formula_template_id=row["formula_template_id"],
                formula_code=row["formula_code"],
                formula_version=row["formula_version"],
                formula_expression_snapshot=row["formula_expression"],
                inputs_json=json.dumps(row["inputs"]),
                computed_quantity=row["computed_quantity"],
                unit=row["unit"],
                currency=row["currency"],
                unit_rate_native=row["unit_rate_native"],
                unit_rate_usd=row["unit_rate_usd"],
                total_cost_usd=row["total_cost_usd"],
                total_cost_idr=row["total_cost_idr"],
                opt_quantity=row["opt_quantity"],
                total_cost_opt_usd=row["total_cost_opt_usd"],
                total_cost_opt_idr=row["total_cost_opt_idr"],
                schedule_start_month=row["schedule_start_month"],
                schedule_end_month=row["schedule_end_month"],
                monthly_allocations_json=json.dumps(row.get("monthly_allocations") or {}),
                depends_on_codes_json=json.dumps(row["depends_on_codes"]),
                eval_status=row["eval_status"],
                eval_error=row["eval_error"],
                eval_trace_json=json.dumps(row["eval_trace"]),
                notes=row["notes"],
                updated_by_id=pm_user.id,
            )
        )

    _record_audit(
        db,
        proj.id,
        pm_user,
        "BOQ_UPDATED",
        {
            "boq_version": next_version,
            "item_count": len(evaluated_items),
            "error_count": sum(1 for r in evaluated_items if r["eval_status"] == "ERROR"),
        },
    )
    db.commit()
    db.refresh(proj)

    active_mode, cost_restricted = _resolve_boq_mode(proj, pm_user, mode)
    persisted = _load_latest_boq_dicts(db, proj)
    summary = build_boq_summary(
        proj,
        persisted,
        cost_restricted=cost_restricted,
        outline_params=resolve_project_outline_params(proj),
    )
    sanitized = sanitize_boq_payload(summary, role=pm_user.role, active_mode=active_mode)
    return BOQSummaryResponse(**sanitized)


def _strip_cost_fields(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {
            k: None
            if (k.endswith("_idr") or k.endswith("_usd") or k == "unit_rate_native")
            else _strip_cost_fields(v)
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [_strip_cost_fields(v) for v in obj]
    return obj


@router.post("/{project_id}/boq/te-calculators/preview", response_model=TECalculatorsPreviewResponse)
def preview_project_te_calculators(
    project_id: str,
    payload: TECalculatorsPreviewRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    mode: Annotated[ViewModeType | None, Query()] = None,
) -> TECalculatorsPreviewResponse:
    proj = db.query(ProjectRun).filter(ProjectRun.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project estimation run not found.")
    ensure_project_access(db, proj, current_user)

    _, cost_restricted = _resolve_boq_mode(proj, current_user, mode)
    outline_params = resolve_project_outline_params(proj, payload.outline_params)
    res = evaluate_te_calculator_bundle(payload.bundle, outline_params)

    emitted = res["emitted_items"]
    if cost_restricted:
        for key in ("scaffold", "power", "water", "machinery", "staff", "it_expense"):
            if res.get(key) is not None:
                res[key] = _strip_cost_fields(res[key])
        emitted = [
            {**it, "unit_rate_native": None, "unit_rate_usd": 0.0}
            for it in emitted
        ]

    return TECalculatorsPreviewResponse(
        outline_params=BOQOutlineParams(**outline_params),
        cost_restricted=cost_restricted,
        scaffold=res["scaffold"],
        power=res["power"],
        water=res["water"],
        machinery=res["machinery"],
        staff=res["staff"],
        it_expense=res["it_expense"],
        emitted_items=emitted,
    )


@router.get("/{project_id}/boq/export/excel")
def export_project_boq_excel(
    project_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    mode: Annotated[ViewModeType | None, Query()] = None,
) -> Response:
    proj = db.query(ProjectRun).filter(ProjectRun.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project estimation run not found.")
    ensure_project_access(db, proj, current_user)

    active_mode, cost_restricted = _resolve_boq_mode(proj, current_user, mode)
    item_dicts = _load_latest_boq_dicts(db, proj)
    outline_params = resolve_project_outline_params(proj)
    summary = build_boq_summary(
        proj,
        item_dicts,
        cost_restricted=cost_restricted,
        outline_params=outline_params,
    )
    sanitized = sanitize_boq_payload(summary, role=current_user.role, active_mode=active_mode)
    xlsx_bytes = export_boq_excel(proj.title, sanitized)

    _record_audit(
        db,
        proj.id,
        current_user,
        "BOQ_EXPORTED",
        {
            "format": "excel",
            "mode": active_mode,
            "cost_restricted": cost_restricted,
            "boq_version": int(proj.boq_version or 0),
            "item_count": len(item_dicts),
        },
    )
    db.commit()

    slug = re.sub(r"[^a-zA-Z0-9]+", "_", proj.title).strip("_") or "PLANIE_BOQ"
    filename = f"PLANIE_{slug}_BOQ_{active_mode.upper()}.xlsx"
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Access-Control-Expose-Headers": "Content-Disposition",
        },
    )


@router.post("/{project_id}/boq/sync-schedule", response_model=BOQSummaryResponse)
def sync_project_boq_schedule(
    project_id: str,
    pm_user: Annotated[User, Depends(require_pm_user)],
    db: Annotated[Session, Depends(get_db)],
    mode: Annotated[ViewModeType | None, Query()] = None,
) -> BOQSummaryResponse:
    proj = db.query(ProjectRun).filter(ProjectRun.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project estimation run not found.")
    ensure_project_access(db, proj, pm_user)
    seed_default_formulas(db)

    tasks = _load_latest_task_dicts(db, proj)
    if not tasks:
        try:
            tasks = json.loads(proj.parsed_tasks_json or "[]")
        except ValueError:
            tasks = []

    try:
        new_outline, recalculated_count = sync_project_boq_from_tasks(
            db, proj, tasks, updated_by_id=pm_user.id
        )
    except (FormulaEvaluationError, FormulaSyntaxError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    _record_audit(
        db,
        proj.id,
        pm_user,
        "BOQ_SCHEDULE_SYNCED",
        {
            "task_count": len(tasks),
            "recalculated_items": recalculated_count,
            "duration_months": new_outline.get("duration_months"),
            "boq_version": int(proj.boq_version or 0),
        },
    )
    db.commit()
    db.refresh(proj)

    active_mode, cost_restricted = _resolve_boq_mode(proj, pm_user, mode)
    persisted = _load_latest_boq_dicts(db, proj)
    summary = build_boq_summary(
        proj,
        persisted,
        cost_restricted=cost_restricted,
        outline_params=resolve_project_outline_params(proj),
    )
    sanitized = sanitize_boq_payload(summary, role=pm_user.role, active_mode=active_mode)
    return BOQSummaryResponse(**sanitized)


def _strip_cost_fields(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {
            k: None
            if (k.endswith("_idr") or k.endswith("_usd") or k == "unit_rate_native")
            else _strip_cost_fields(v)
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [_strip_cost_fields(v) for v in obj]
    return obj


@router.post("/{project_id}/boq/te-calculators/preview", response_model=TECalculatorsPreviewResponse)
def preview_project_te_calculators(
    project_id: str,
    payload: TECalculatorsPreviewRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    mode: Annotated[ViewModeType | None, Query()] = None,
) -> TECalculatorsPreviewResponse:
    proj = db.query(ProjectRun).filter(ProjectRun.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project estimation run not found.")
    ensure_project_access(db, proj, current_user)

    _, cost_restricted = _resolve_boq_mode(proj, current_user, mode)
    outline_params = resolve_project_outline_params(proj, payload.outline_params)
    res = evaluate_te_calculator_bundle(payload.bundle, outline_params)

    emitted = res["emitted_items"]
    if cost_restricted:
        for key in ("scaffold", "power", "water", "machinery", "staff", "it_expense"):
            if res.get(key) is not None:
                res[key] = _strip_cost_fields(res[key])
        emitted = [
            {**it, "unit_rate_native": None, "unit_rate_usd": 0.0}
            for it in emitted
        ]

    return TECalculatorsPreviewResponse(
        outline_params=BOQOutlineParams(**outline_params),
        cost_restricted=cost_restricted,
        scaffold=res["scaffold"],
        power=res["power"],
        water=res["water"],
        machinery=res["machinery"],
        staff=res["staff"],
        it_expense=res["it_expense"],
        emitted_items=emitted,
    )



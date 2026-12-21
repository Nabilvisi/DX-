from __future__ import annotations

import csv
import io
from typing import Annotated

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from backend.auth import require_pm_user
from backend.config import settings
from backend.database import get_db
from backend.models import PilotFeedback, ProjectRun, User
from backend.schemas import PilotSummaryResponse
from backend.security import sanitize_spreadsheet_cell

router = APIRouter(prefix="/api/pilot", tags=["pilot"])


@router.get("/summary", response_model=PilotSummaryResponse)
def get_pilot_summary(
    pm_user: Annotated[User, Depends(require_pm_user)],
    db: Annotated[Session, Depends(get_db)],
) -> PilotSummaryResponse:
    rows = db.query(PilotFeedback).order_by(PilotFeedback.created_at.desc()).all()
    if not rows:
        return PilotSummaryResponse(
            total_pilot_projects=0,
            feedback_count=0,
            distinct_pm_reviewers=0,
            distinct_tender_pm_reviewers=0,
            pm_target_met=False,
            tender_pm_target_met=False,
            avg_ai_run_seconds=0.0,
            avg_time_to_first_output_seconds=0.0,
            avg_time_to_review_ready_minutes=0.0,
            ai_sla_met=False,
            avg_time_saved_pct=0.0,
            avg_ai_share_pct=0.0,
            avg_accuracy=0.0,
            avg_usability=0.0,
            avg_cost_variance_pct=None,
            ied_usability_status="PENDING",
        )

    distinct_projects = {r.project_id for r in rows}
    pm_names = {r.reviewer_name.strip().lower() for r in rows if r.reviewer_role == "pm"}
    tender_pm_names = {r.reviewer_name.strip().lower() for r in rows if r.reviewer_role == "tender_pm"}

    avg_ai_s = sum(r.ai_run_seconds for r in rows) / len(rows)
    avg_review_ready_min = sum((r.ai_run_seconds / 60.0) + r.human_review_minutes for r in rows) / len(rows)

    saved_pcts: list[float] = []
    ai_shares: list[float] = []
    for r in rows:
        total_hours = (r.ai_run_seconds / 3600.0) + (r.human_review_minutes / 60.0)
        base_h = max(0.5, float(r.baseline_manual_hours))
        saved_pcts.append(max(0.0, (1.0 - (total_hours / base_h)) * 100.0))

        total_active_s = r.ai_run_seconds + (r.human_review_minutes * 60.0)
        ai_shares.append((r.ai_run_seconds / total_active_s) * 100.0 if total_active_s > 0 else 0.0)

    var_vals = [r.estimated_cost_variance_pct for r in rows if r.estimated_cost_variance_pct is not None]
    avg_var = round(sum(var_vals) / len(var_vals), 2) if var_vals else None

    ied_rows = [r for r in rows if r.reviewer_role == "ied"]
    if not ied_rows:
        ied_status = "PENDING"
    else:
        ied_avg = sum(r.usability_score_1_to_5 for r in ied_rows) / len(ied_rows)
        ied_status = "APPROVED" if ied_avg >= 4.0 else "NOT_APPROVED"

    return PilotSummaryResponse(
        total_pilot_projects=len(distinct_projects),
        feedback_count=len(rows),
        distinct_pm_reviewers=len(pm_names),
        distinct_tender_pm_reviewers=len(tender_pm_names),
        pm_target_met=(len(pm_names) >= 3),
        tender_pm_target_met=(len(tender_pm_names) >= 3),
        avg_ai_run_seconds=round(avg_ai_s, 2),
        avg_time_to_first_output_seconds=round(avg_ai_s, 2),
        avg_time_to_review_ready_minutes=round(avg_review_ready_min, 2),
        ai_sla_met=(avg_ai_s < float(settings.PIPELINE_SLA_SECONDS)),
        avg_time_saved_pct=round(sum(saved_pcts) / len(saved_pcts), 1),
        avg_ai_share_pct=round(sum(ai_shares) / len(ai_shares), 1),
        avg_accuracy=round(sum(r.accuracy_score_1_to_5 for r in rows) / len(rows), 2),
        avg_usability=round(sum(r.usability_score_1_to_5 for r in rows) / len(rows), 2),
        avg_cost_variance_pct=avg_var,
        ied_usability_status=ied_status,  # type: ignore[arg-type]
    )


@router.get("/export-csv")
def export_pilot_csv(
    pm_user: Annotated[User, Depends(require_pm_user)],
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    rows = (
        db.query(PilotFeedback, ProjectRun.title)
        .join(ProjectRun, PilotFeedback.project_id == ProjectRun.id)
        .order_by(PilotFeedback.created_at.desc())
        .all()
    )

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "feedback_id",
            "project_id",
            "project_title",
            "reviewer_name",
            "reviewer_role",
            "ai_run_seconds",
            "time_to_first_output_seconds",
            "human_review_minutes",
            "time_to_review_ready_minutes",
            "baseline_manual_hours",
            "time_saved_pct",
            "accuracy_score_1_to_5",
            "usability_score_1_to_5",
            "estimated_cost_variance_pct",
            "comments",
            "created_at",
        ]
    )
    for fb, proj_title in rows:
        review_ready_min = round((fb.ai_run_seconds / 60.0) + fb.human_review_minutes, 2)
        total_h = (fb.ai_run_seconds / 3600.0) + (fb.human_review_minutes / 60.0)
        saved_pct = round(max(0.0, (1.0 - total_h / max(0.5, fb.baseline_manual_hours)) * 100.0), 1)
        writer.writerow(
            [
                fb.id,
                sanitize_spreadsheet_cell(fb.project_id),
                sanitize_spreadsheet_cell(proj_title),
                sanitize_spreadsheet_cell(fb.reviewer_name),
                sanitize_spreadsheet_cell(fb.reviewer_role),
                fb.ai_run_seconds,
                fb.ai_run_seconds,
                fb.human_review_minutes,
                review_ready_min,
                fb.baseline_manual_hours,
                saved_pct,
                fb.accuracy_score_1_to_5,
                fb.usability_score_1_to_5,
                fb.estimated_cost_variance_pct if fb.estimated_cost_variance_pct is not None else "",
                sanitize_spreadsheet_cell(fb.comments),
                fb.created_at.isoformat() if fb.created_at else "",
            ]
        )

    return Response(
        content=buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="PLANIE_Pilot_KPI_Feedback.csv"',
            "Access-Control-Expose-Headers": "Content-Disposition",
        },
    )

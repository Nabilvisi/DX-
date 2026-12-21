from __future__ import annotations

import json
from typing import Any

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.models import ProjectRun, ProjectTask, User
from backend.routers.projects_router import _extract_parsed_calendars, ensure_project_access

RULE_MISSING_PREDECESSOR = "WBS-R01"
RULE_REQUIRED_MILESTONE = "WBS-R02"
RULE_CALENDAR_ASSUMPTION = "WBS-R03"

_START_ACTIVITY_KEYWORDS: tuple[str, ...] = (
    "mobilization",
    "site setup",
    "enabling",
    "notice to proceed",
    "ntp",
    "kickoff",
    "kick-off",
)

_MILESTONE_KEYWORDS: tuple[str, ...] = (
    "milestone",
    "top",
    "handover",
    "practical completion",
    "commissioning",
    "t&c",
    "notice to proceed",
    "ntp",
)

WBS_CHECK_TOOL_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "check_wbs_draft",
        "description": (
            "Read-only check of the selected WBS draft for proposed Rules WBS-R01 "
            "(missing predecessor), WBS-R02 (required milestone & zero-duration consistency), "
            "and WBS-R03 (calendar assumption integrity). Never mutates drafts or baselines."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "project_id": {
                    "type": "string",
                    "description": "UUID of the Planie project run to inspect.",
                }
            },
            "required": ["project_id"],
            "additionalProperties": False,
        },
    },
}


class WbsCheckToolArgs(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=64)


def _is_intentional_start_exception(task: dict[str, Any], min_start_week: int) -> bool:
    if int(task.get("sort_order", 0)) == 1:
        return True
    if int(task.get("start_week", 1)) == min_start_week:
        return True
    name_l = str(task.get("task_name") or "").lower()
    return any(kw in name_l for kw in _START_ACTIVITY_KEYWORDS)


def _is_milestone_activity(task: dict[str, Any]) -> bool:
    if bool(task.get("is_milestone")) or float(task.get("duration_weeks", 1.0)) == 0.0:
        return True
    name_l = str(task.get("task_name") or "").lower()
    return any(kw in name_l for kw in _MILESTONE_KEYWORDS)


def check_wbs_draft(db: Session, project_id: str, current_user: User) -> dict[str, Any]:
    """
    Read-only WBS checker (AI01/AI02 Rules WBS-R01, WBS-R02, WBS-R03).
    Does NOT write to the database or mutate draft_version / baselines.
    """
    proj = db.query(ProjectRun).filter(ProjectRun.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project estimation run not found.")
    ensure_project_access(db, proj, current_user)

    rows = (
        db.query(ProjectTask)
        .filter(ProjectTask.project_id == proj.id, ProjectTask.version == proj.task_version)
        .order_by(ProjectTask.sort_order.asc(), ProjectTask.id.asc())
        .all()
    )

    base_payload: dict[str, Any] = {
        "project_id": proj.id,
        "draft_version": int(proj.task_version or 0),
        "review_status": proj.review_status,
        "schedule_source": proj.schedule_source,
        "rule_catalog_status": "proposed_pending_engineering_signoff",
        "rules_evaluated": [
            RULE_MISSING_PREDECESSOR,
            RULE_REQUIRED_MILESTONE,
            RULE_CALENDAR_ASSUMPTION,
        ],
        "backlog_rules": [],
        "calendar_assessment": "not_evaluated",
        "rule_notes": [],
        "findings": [],
        "unable_to_assess_reasons": [],
        "read_only": True,
    }

    if not rows:
        base_payload["assessment_status"] = "unable_to_assess"
        base_payload["unable_to_assess_reasons"].append(
            "No WBS tasks exist for the current draft version."
        )
        return base_payload

    if proj.schedule_source == "benchmark_template":
        base_payload["assessment_status"] = "unable_to_assess"
        base_payload["unable_to_assess_reasons"].append(
            "Draft was generated from benchmark_template without uploaded schedule predecessor metadata."
        )
        return base_payload

    parsed_tasks: list[dict[str, Any]] = []
    any_links_present = False
    for r in rows:
        try:
            preds = json.loads(r.predecessors_json) if r.predecessors_json else []
            if not isinstance(preds, list):
                preds = []
        except Exception:
            preds = []
        if preds:
            any_links_present = True
        parsed_tasks.append(
            {
                "sort_order": r.sort_order,
                "wbs_code": r.wbs_code,
                "task_name": r.task_name,
                "start_week": r.start_week,
                "duration_weeks": float(r.duration_weeks),
                "weight_pct": float(r.weight_pct),
                "is_milestone": bool(r.is_milestone),
                "calendar_name": (r.calendar_name or "").strip() or None,
                "predecessors": preds,
            }
        )

    if len(parsed_tasks) > 1 and not any_links_present:
        base_payload["assessment_status"] = "unable_to_assess"
        base_payload["unable_to_assess_reasons"].append(
            "No predecessor links exist in this multi-task draft (incomplete schedule dependency data)."
        )
        return base_payload

    known_wbs = {t["wbs_code"] for t in parsed_tasks}
    min_start_week = min(int(t["start_week"]) for t in parsed_tasks)

    findings: list[dict[str, Any]] = []
    dangling_reasons: list[str] = []

    # WBS-R01: Missing predecessor check (with intentional start/mobilization exceptions)
    for t in parsed_tasks:
        preds = t["predecessors"]
        for p in preds:
            pwbs = str(p.get("predecessor_wbs") or "").strip()
            if pwbs and pwbs not in known_wbs:
                dangling_reasons.append(
                    f"Activity '{t['wbs_code']}' references missing predecessor WBS '{pwbs}'."
                )

        if not preds and not _is_intentional_start_exception(t, min_start_week):
            findings.append(
                {
                    "rule_id": RULE_MISSING_PREDECESSOR,
                    "activity_id": t["wbs_code"],
                    "task_name": t["task_name"],
                    "severity": "warning",
                    "explanation": (
                        f"Activity '{t['wbs_code']}' ({t['task_name']}) starts in Week {t['start_week']} "
                        f"after project start (Week {min_start_week}) without a predecessor link."
                    ),
                }
            )

    # WBS-R02: Required milestone & zero-duration consistency check
    has_any_milestone = any(_is_milestone_activity(t) for t in parsed_tasks)
    if len(parsed_tasks) >= 5 and not has_any_milestone:
        findings.append(
            {
                "rule_id": RULE_REQUIRED_MILESTONE,
                "activity_id": "PROJECT",
                "task_name": proj.title,
                "severity": "warning",
                "explanation": (
                    f"Schedule contains {len(parsed_tasks)} activities without a completion/handover "
                    "milestone (e.g. TOP Handover or Practical Completion)."
                ),
            }
        )
    for t in parsed_tasks:
        if t["is_milestone"] and (t["duration_weeks"] > 0.0 or t["weight_pct"] > 0.0):
            findings.append(
                {
                    "rule_id": RULE_REQUIRED_MILESTONE,
                    "activity_id": t["wbs_code"],
                    "task_name": t["task_name"],
                    "severity": "warning",
                    "explanation": (
                        f"Milestone '{t['wbs_code']}' ({t['task_name']}) has non-zero duration "
                        f"({t['duration_weeks']}w) or weight ({t['weight_pct']}%); milestones should be 0w / 0%."
                    ),
                }
            )

    # WBS-R03: Calendar assumption & consistency check
    parsed_calendars = _extract_parsed_calendars(proj)
    known_calendars = {
        str(c.get("name") or "").strip().lower(): str(c.get("name") or "").strip()
        for c in parsed_calendars
        if str(c.get("name") or "").strip()
    }
    tasks_with_cal = [t for t in parsed_tasks if t["calendar_name"]]
    if tasks_with_cal or known_calendars:
        base_payload["calendar_assessment"] = "evaluated"
        for cal in parsed_calendars:
            cal_name = str(cal.get("name") or "").strip() or "Unnamed Calendar"
            wk_days = cal.get("working_days")
            if isinstance(wk_days, list) and len(wk_days) == 0:
                findings.append(
                    {
                        "rule_id": RULE_CALENDAR_ASSUMPTION,
                        "activity_id": "CALENDAR",
                        "task_name": cal_name,
                        "severity": "warning",
                        "explanation": f"Project calendar '{cal_name}' defines 0 working days per week.",
                    }
                )
        for t in parsed_tasks:
            cname = t["calendar_name"]
            if cname and known_calendars and cname.lower() not in known_calendars:
                findings.append(
                    {
                        "rule_id": RULE_CALENDAR_ASSUMPTION,
                        "activity_id": t["wbs_code"],
                        "task_name": t["task_name"],
                        "severity": "warning",
                        "explanation": (
                            f"Activity '{t['wbs_code']}' ({t['task_name']}) references unknown calendar "
                            f"'{cname}' not present in parsed project calendars."
                        ),
                    }
                )
            elif not cname and tasks_with_cal:
                findings.append(
                    {
                        "rule_id": RULE_CALENDAR_ASSUMPTION,
                        "activity_id": t["wbs_code"],
                        "task_name": t["task_name"],
                        "severity": "warning",
                        "explanation": (
                            f"Activity '{t['wbs_code']}' ({t['task_name']}) has no calendar assignment "
                            "while other tasks specify explicit project calendars."
                        ),
                    }
                )
    else:
        base_payload["calendar_assessment"] = "skipped_no_calendar_metadata"
        base_payload["rule_notes"].append(
            "WBS-R03 skipped: uploaded schedule does not carry calendar metadata."
        )

    base_payload["findings"] = findings
    if dangling_reasons:
        base_payload["assessment_status"] = "unable_to_assess"
        base_payload["unable_to_assess_reasons"] = dangling_reasons
    elif findings:
        base_payload["assessment_status"] = "findings_detected"
    else:
        base_payload["assessment_status"] = "pass"

    return base_payload


def dispatch_wbs_tool_call(
    tool_name: str,
    raw_arguments: str | dict[str, Any],
    db: Session,
    current_user: User,
    expected_project_id: str | None = None,
) -> dict[str, Any]:
    """Validate structured tool call and execute read-only check_wbs_draft."""
    if tool_name != "check_wbs_draft":
        raise HTTPException(status_code=400, detail=f"Unsupported tool call '{tool_name}'.")

    if isinstance(raw_arguments, str):
        try:
            arg_obj = json.loads(raw_arguments)
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail="Malformed tool arguments JSON.") from exc
    else:
        arg_obj = raw_arguments

    validated = WbsCheckToolArgs.model_validate(arg_obj)
    if expected_project_id is not None and validated.project_id != expected_project_id:
        raise HTTPException(
            status_code=403,
            detail="Tool call project_id does not match the active authorized project scope.",
        )

    result = check_wbs_draft(db=db, project_id=validated.project_id, current_user=current_user)

    if result["assessment_status"] == "unable_to_assess":
        summary = "unable to assess: " + "; ".join(result["unable_to_assess_reasons"])
    elif result["findings"]:
        lines = [
            f"- [{f['rule_id']}] {f['activity_id']}: {f['explanation']}"
            for f in result["findings"]
        ]
        summary = "\n".join(lines)
    else:
        summary = "No findings under WBS-R01, WBS-R02, or WBS-R03."

    display_text = (
        f"[Mocked, local only] Read-only WBS check (draft v{result['draft_version']}, "
        f"status={result['assessment_status']}):\n{summary}"
    )
    return {
        "mode": "mocked, local only",
        "tool_name": tool_name,
        "tool_result": result,
        "display_text": display_text,
    }

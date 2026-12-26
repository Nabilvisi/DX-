from __future__ import annotations

import json
from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from backend.models import ProjectRun, ProjectTask, User
from backend.services.rbac_sanitizer import is_cost_restricted, redact_commercial_text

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

_MANDATORY_MASTER_GATES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Substructure TOP", ("substructure top", "substructure completion", "top of foundation", "sub-structure top")),
    ("Superstructure Topping Out", ("topping out", "superstructure top", "roof slab top")),
    ("Testing & Commissioning", ("testing & commissioning", "testing and commissioning", "t&c", "commissioning")),
)

_SEVERITY_RANK: dict[str, int] = {
    "none": 0,
    "info": 1,
    "warning": 2,
    "high": 3,
    "error": 3,
}

WBS_CHECK_TOOL_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "check_wbs_draft",
        "description": (
            "Read-only check of the selected WBS draft for Rules WBS-R01 "
            "(missing predecessor / cycle), WBS-R02 (required milestones & zero-duration consistency), "
            "and WBS-R03 (duration & calendar assumption integrity). Never mutates drafts or baselines."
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
    model_config = ConfigDict(extra="forbid")

    project_id: str = Field(..., min_length=1, max_length=64)
    mode: Literal["pm", "cm", "construction", "procurement"] | None = None


class WbsFinding(BaseModel):
    rule_id: str
    activity_id: str
    task_name: str
    severity: Literal["info", "warning", "error"] = "warning"
    explanation: str

    def __getitem__(self, key: str) -> Any:
        return getattr(self, key)

    def get(self, key: str, default: Any = None) -> Any:
        return getattr(self, key, default)

    def __contains__(self, key: object) -> bool:
        return isinstance(key, str) and hasattr(self, key)


class WbsCheckReport(BaseModel):
    project_id: str
    mode: str = "pm"
    draft_version: int = 0
    review_status: str = "draft"
    schedule_source: str = "uploaded_schedule"
    rule_catalog_status: str = "proposed_pending_engineering_signoff"
    rules_evaluated: list[str] = Field(
        default_factory=lambda: [
            RULE_MISSING_PREDECESSOR,
            RULE_REQUIRED_MILESTONE,
            RULE_CALENDAR_ASSUMPTION,
        ]
    )
    rule_ids: list[str] = Field(default_factory=list)
    affected_activity_ids: list[str] = Field(default_factory=list)
    severity: Literal["none", "info", "warning", "error"] = "none"
    backlog_rules: list[str] = Field(default_factory=list)
    calendar_assessment: str = "not_evaluated"
    rule_notes: list[str] = Field(default_factory=list)
    findings: list[WbsFinding] = Field(default_factory=list)
    missing_data_warnings: list[str] = Field(default_factory=list)
    unable_to_assess_reasons: list[str] = Field(default_factory=list)
    assessment_status: Literal["pass", "findings_detected", "unable_to_assess"] = "unable_to_assess"
    read_only: bool = True

    def __getitem__(self, key: str) -> Any:
        return self.model_dump()[key]

    def get(self, key: str, default: Any = None) -> Any:
        return self.model_dump().get(key, default)

    def __contains__(self, key: object) -> bool:
        return isinstance(key, str) and key in type(self).model_fields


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


def _normalize_task_dict(raw: Any, fallback_order: int) -> dict[str, Any]:
    if isinstance(raw, dict):
        preds_raw = raw.get("predecessors")
        if preds_raw is None and raw.get("predecessors_json"):
            try:
                preds_raw = json.loads(raw["predecessors_json"])
            except Exception:
                preds_raw = []
        preds = preds_raw if isinstance(preds_raw, list) else []
        cal_raw = raw.get("calendar_name")
        return {
            "sort_order": int(raw.get("sort_order") if raw.get("sort_order") is not None else fallback_order),
            "wbs_code": str(raw.get("wbs_code") or raw.get("wbs") or "").strip(),
            "task_name": str(raw.get("task_name") or raw.get("name") or "").strip(),
            "work_package": str(raw.get("work_package") or "").strip(),
            "start_week": int(raw.get("start_week") if raw.get("start_week") is not None else 1),
            "duration_weeks": float(raw.get("duration_weeks") if raw.get("duration_weeks") is not None else 0.0),
            "weight_pct": float(raw.get("weight_pct") if raw.get("weight_pct") is not None else 0.0),
            "is_milestone": bool(raw.get("is_milestone", False)),
            "calendar_name": str(cal_raw).strip() if cal_raw is not None and str(cal_raw).strip() else None,
            "predecessors": preds,
        }
    try:
        preds = json.loads(raw.predecessors_json) if raw.predecessors_json else []
        if not isinstance(preds, list):
            preds = []
    except Exception:
        preds = []
    return {
        "sort_order": int(raw.sort_order),
        "wbs_code": str(raw.wbs_code or "").strip(),
        "task_name": str(raw.task_name or "").strip(),
        "work_package": str(raw.work_package or "").strip(),
        "start_week": int(raw.start_week),
        "duration_weeks": float(raw.duration_weeks),
        "weight_pct": float(raw.weight_pct),
        "is_milestone": bool(raw.is_milestone),
        "calendar_name": (raw.calendar_name or "").strip() or None,
        "predecessors": preds,
    }


def _evaluate_wbs_tasks(
    project_id: str,
    tasks: list[Any],
    mode: str = "pm",
    *,
    draft_version: int = 1,
    schedule_source: str = "uploaded_schedule",
    calendars: list[dict[str, Any]] | None = None,
    review_status: str = "draft",
    project_title: str = "Project",
) -> WbsCheckReport:
    restrict_text = is_cost_restricted(mode)

    def _safe_text(txt: str) -> str:
        return redact_commercial_text(txt) if restrict_text else txt

    report = WbsCheckReport(
        project_id=project_id,
        mode=mode,
        draft_version=int(draft_version or 0),
        review_status=review_status,
        schedule_source=schedule_source,
        rules_evaluated=[
            RULE_MISSING_PREDECESSOR,
            RULE_REQUIRED_MILESTONE,
            RULE_CALENDAR_ASSUMPTION,
        ],
        read_only=True,
    )

    if not tasks:
        reason = "No WBS tasks exist for the current draft version."
        report.assessment_status = "unable_to_assess"
        report.unable_to_assess_reasons = [reason]
        report.missing_data_warnings = [reason]
        return report

    if schedule_source == "benchmark_template":
        reason = "Draft was generated from benchmark_template without uploaded schedule predecessor metadata."
        report.assessment_status = "unable_to_assess"
        report.unable_to_assess_reasons = [reason]
        report.missing_data_warnings = [reason]
        return report

    parsed_tasks = [_normalize_task_dict(t, idx) for idx, t in enumerate(tasks, start=1)]
    missing_warnings: list[str] = []
    any_links_present = False
    for idx, t in enumerate(parsed_tasks, start=1):
        if t["predecessors"]:
            any_links_present = True
        if not t["wbs_code"]:
            missing_warnings.append(f"Task row #{idx} is missing a WBS code.")
        if not t["task_name"]:
            missing_warnings.append(f"Task '{t['wbs_code'] or f'row-{idx}'}' is missing a task name.")

    if len(parsed_tasks) > 1 and not any_links_present:
        reason = "No predecessor links exist in this multi-task draft (incomplete schedule dependency data)."
        report.assessment_status = "unable_to_assess"
        report.unable_to_assess_reasons = [reason]
        report.missing_data_warnings = missing_warnings + [reason]
        return report

    known_wbs = {t["wbs_code"] for t in parsed_tasks if t["wbs_code"]}
    min_start_week = min(int(t["start_week"]) for t in parsed_tasks)

    findings: list[WbsFinding] = []
    dangling_reasons: list[str] = []

    # WBS-R01: Missing predecessor check & self-dependency check
    for t in parsed_tasks:
        preds = t["predecessors"]
        for p in preds:
            pwbs = str((p or {}).get("predecessor_wbs") or "").strip() if isinstance(p, dict) else ""
            if pwbs and pwbs == t["wbs_code"]:
                findings.append(
                    WbsFinding(
                        rule_id=RULE_MISSING_PREDECESSOR,
                        activity_id=t["wbs_code"] or "UNKNOWN",
                        task_name=_safe_text(t["task_name"]),
                        severity="error",
                        explanation=_safe_text(
                            f"Activity '{t['wbs_code']}' references itself as a predecessor (circular dependency)."
                        ),
                    )
                )
            elif pwbs and pwbs not in known_wbs:
                msg = f"Activity '{t['wbs_code']}' references missing predecessor WBS '{pwbs}'."
                dangling_reasons.append(_safe_text(msg))
                missing_warnings.append(_safe_text(msg))

        if not preds and not _is_intentional_start_exception(t, min_start_week):
            findings.append(
                WbsFinding(
                    rule_id=RULE_MISSING_PREDECESSOR,
                    activity_id=t["wbs_code"] or "UNKNOWN",
                    task_name=_safe_text(t["task_name"]),
                    severity="warning",
                    explanation=_safe_text(
                        f"Activity '{t['wbs_code']}' ({t['task_name']}) starts in Week {t['start_week']} "
                        f"after project start (Week {min_start_week}) without a predecessor link."
                    ),
                )
            )

    # WBS-R02: Required milestones & zero-duration consistency check
    has_any_milestone = any(_is_milestone_activity(t) for t in parsed_tasks)
    if len(parsed_tasks) >= 5 and not has_any_milestone:
        findings.append(
            WbsFinding(
                rule_id=RULE_REQUIRED_MILESTONE,
                activity_id="PROJECT",
                task_name=_safe_text(project_title),
                severity="warning",
                explanation=_safe_text(
                    f"Schedule contains {len(parsed_tasks)} activities without a completion/handover "
                    "milestone (e.g. TOP Handover or Practical Completion)."
                ),
            )
        )

    # Check the 3 mandatory master-schedule gates when a full multi-phase schedule is supplied.
    distinct_packages = {t["work_package"].lower() for t in parsed_tasks if t["work_package"]}
    if len(parsed_tasks) >= 12 and {"substructure", "superstructure"}.issubset(distinct_packages):
        all_names_lower = [t["task_name"].lower() for t in parsed_tasks]
        for gate_label, keywords in _MANDATORY_MASTER_GATES:
            if not any(any(kw in nm for kw in keywords) for nm in all_names_lower):
                findings.append(
                    WbsFinding(
                        rule_id=RULE_REQUIRED_MILESTONE,
                        activity_id="PROJECT",
                        task_name=_safe_text(project_title),
                        severity="warning",
                        explanation=_safe_text(
                            f"Master schedule is missing mandatory milestone gate: {gate_label}."
                        ),
                    )
                )

    for t in parsed_tasks:
        if t["is_milestone"] and (t["duration_weeks"] > 0.0 or t["weight_pct"] > 0.0):
            findings.append(
                WbsFinding(
                    rule_id=RULE_REQUIRED_MILESTONE,
                    activity_id=t["wbs_code"] or "UNKNOWN",
                    task_name=_safe_text(t["task_name"]),
                    severity="warning",
                    explanation=_safe_text(
                        f"Milestone '{t['wbs_code']}' ({t['task_name']}) has non-zero duration "
                        f"({t['duration_weeks']}w) or weight ({t['weight_pct']}%); milestones should be 0w / 0%."
                    ),
                )
            )

    # WBS-R03: Duration & calendar anomalies
    for t in parsed_tasks:
        if t["start_week"] < 1:
            findings.append(
                WbsFinding(
                    rule_id=RULE_CALENDAR_ASSUMPTION,
                    activity_id=t["wbs_code"] or "UNKNOWN",
                    task_name=_safe_text(t["task_name"]),
                    severity="warning",
                    explanation=_safe_text(
                        f"Activity '{t['wbs_code']}' has invalid start_week ({t['start_week']}); must be >= 1."
                    ),
                )
            )
        if not t["is_milestone"] and (t["duration_weeks"] <= 0.0 or t["duration_weeks"] > 156.0):
            findings.append(
                WbsFinding(
                    rule_id=RULE_CALENDAR_ASSUMPTION,
                    activity_id=t["wbs_code"] or "UNKNOWN",
                    task_name=_safe_text(t["task_name"]),
                    severity="warning",
                    explanation=_safe_text(
                        f"Activity '{t['wbs_code']}' ({t['task_name']}) has anomalous duration "
                        f"({t['duration_weeks']}w); verify calendar & work-package breakdown."
                    ),
                )
            )

    parsed_calendars = calendars or []
    known_calendars = {
        str(c.get("name") or "").strip().lower(): str(c.get("name") or "").strip()
        for c in parsed_calendars
        if str(c.get("name") or "").strip()
    }
    tasks_with_cal = [t for t in parsed_tasks if t["calendar_name"]]
    if tasks_with_cal or known_calendars:
        report.calendar_assessment = "evaluated"
        for cal in parsed_calendars:
            cal_name = str(cal.get("name") or "").strip() or "Unnamed Calendar"
            wk_days = cal.get("working_days")
            if isinstance(wk_days, list) and len(wk_days) == 0:
                findings.append(
                    WbsFinding(
                        rule_id=RULE_CALENDAR_ASSUMPTION,
                        activity_id="CALENDAR",
                        task_name=_safe_text(cal_name),
                        severity="warning",
                        explanation=_safe_text(
                            f"Project calendar '{cal_name}' defines 0 working days per week."
                        ),
                    )
                )
        for t in parsed_tasks:
            cname = t["calendar_name"]
            if cname and known_calendars and cname.lower() not in known_calendars:
                findings.append(
                    WbsFinding(
                        rule_id=RULE_CALENDAR_ASSUMPTION,
                        activity_id=t["wbs_code"] or "UNKNOWN",
                        task_name=_safe_text(t["task_name"]),
                        severity="warning",
                        explanation=_safe_text(
                            f"Activity '{t['wbs_code']}' ({t['task_name']}) references unknown calendar "
                            f"'{cname}' not present in parsed project calendars."
                        ),
                    )
                )
            elif not cname and tasks_with_cal:
                findings.append(
                    WbsFinding(
                        rule_id=RULE_CALENDAR_ASSUMPTION,
                        activity_id=t["wbs_code"] or "UNKNOWN",
                        task_name=_safe_text(t["task_name"]),
                        severity="warning",
                        explanation=_safe_text(
                            f"Activity '{t['wbs_code']}' ({t['task_name']}) has no calendar assignment "
                            "while other tasks specify explicit project calendars."
                        ),
                    )
                )
    else:
        report.calendar_assessment = "skipped_no_calendar_metadata"
        report.rule_notes.append(
            "WBS-R03 skipped: uploaded schedule does not carry calendar metadata."
        )

    report.findings = findings
    report.missing_data_warnings = missing_warnings
    report.rule_ids = sorted({f.rule_id for f in findings})
    report.affected_activity_ids = sorted({f.activity_id for f in findings})
    max_sev = "none"
    for f in findings:
        if _SEVERITY_RANK.get(f.severity, 0) > _SEVERITY_RANK.get(max_sev, 0):
            max_sev = f.severity
    report.severity = max_sev  # type: ignore[assignment]

    if dangling_reasons:
        report.assessment_status = "unable_to_assess"
        report.unable_to_assess_reasons = dangling_reasons
    elif findings:
        report.assessment_status = "findings_detected"
    else:
        report.assessment_status = "pass"

    return report


def check_wbs_draft(
    project_id: str,
    tasks: list[Any] | None = None,
    mode: str = "pm",
    *,
    db: Session | None = None,
    current_user: User | None = None,
    draft_version: int = 1,
    schedule_source: str = "uploaded_schedule",
    calendars: list[dict[str, Any]] | None = None,
    review_status: str = "draft",
    project_title: str = "Project",
) -> WbsCheckReport:
    """
    Read-only deterministic WBS checker (AI01/AI02/AI04 Rules WBS-R01, WBS-R02, WBS-R03).
    Accepts either pure (project_id, tasks, mode) OR DB-backed (db=..., project_id=..., current_user=...).
    Never writes to the database.
    """
    if db is not None and current_user is not None:
        from backend.routers.projects_router import _extract_parsed_calendars, ensure_project_access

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
        return _evaluate_wbs_tasks(
            project_id=proj.id,
            tasks=rows,
            mode=current_user.role,
            draft_version=int(proj.task_version or 0),
            schedule_source=proj.schedule_source,
            calendars=_extract_parsed_calendars(proj),
            review_status=proj.review_status,
            project_title=proj.title,
        )

    return _evaluate_wbs_tasks(
        project_id=project_id,
        tasks=tasks or [],
        mode=mode,
        draft_version=draft_version,
        schedule_source=schedule_source,
        calendars=calendars,
        review_status=review_status,
        project_title=project_title,
    )


def dispatch_wbs_tool_call(
    tool_name: str,
    raw_arguments: str | dict[str, Any],
    db: Session,
    current_user: User,
    expected_project_id: str | None = None,
) -> dict[str, Any]:
    """Fail-closed validation of structured tool call and execution of read-only check_wbs_draft."""
    if tool_name != "check_wbs_draft":
        raise HTTPException(status_code=400, detail=f"Unsupported tool call '{tool_name}'.")

    if isinstance(raw_arguments, str):
        try:
            arg_obj = json.loads(raw_arguments)
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail="Malformed tool arguments JSON.") from exc
    elif isinstance(raw_arguments, dict):
        arg_obj = raw_arguments
    else:
        raise HTTPException(status_code=400, detail="Tool arguments must be a JSON object.")

    try:
        validated = WbsCheckToolArgs.model_validate(arg_obj)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid tool arguments schema: {type(exc).__name__}.") from exc

    if expected_project_id is not None and validated.project_id != expected_project_id:
        raise HTTPException(
            status_code=403,
            detail="Tool call project_id does not match the active authorized project scope.",
        )

    report = check_wbs_draft(db=db, project_id=validated.project_id, current_user=current_user)
    result = report.model_dump()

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

from __future__ import annotations

from copy import deepcopy
import re
from typing import Any

# Detect commercial / cost / margin / contingency leakage in free text or LLM output.
_COMMERCIAL_TERMS_RE = re.compile(
    r"(?:\$|\bUSD\b|/\s?(?:m2|m²|sqm)\b|"
    r"unit\s*cost|preliminary\s*cost|total_cost_millions|unit_cost_usd_per_sqm|"
    r"cost_module|cost_contingency|contingency|gross\s*margin|profit\s*margin|"
    r"\bmargin\b|cash\s*flow|cash_flow|progress\s*claim|\bbudget\b|cost_distribution)",
    re.IGNORECASE,
)

_CURRENCY_AMOUNT_RE = re.compile(
    r"(?:USD|\$)\s?[\d.,]+(?:\s?(?:M|B|K|million|billion|/\s?(?:m2|m²|sqm)))?",
    re.IGNORECASE,
)

_MILESTONE_COST_SUFFIX_RE = re.compile(
    r",?\s*and\s+(?:\$|USD\s?)?[\d.,]+\s*M?\s*preliminary\s+estimate\.?",
    re.IGNORECASE,
)

_COMMERCIAL_PHRASE_RE = re.compile(
    r"(?:(?:target\s+)?preliminary\s+(?:budget|cost)(?:\s*:\s*\[COMMERCIAL REDACTED\])?|"
    r"unit\s+cost\s+baseline|"
    r"cost_contingency_pct|contingency_pct|"
    r"\b\d+(?:\.\d+)?%\s*(?:cost\s+)?contingency\b|"
    r"\bcontingency\b|"
    r"\bgross\s+margin\b|\bprofit\s+margin\b|\bmargin\b|"
    r"\bcash\s*flow\b|\bprogress\s+claim[s]?\b)",
    re.IGNORECASE,
)

# ==============================================================================
# Deny-by-Default Allowlists for Construction Manager (cm) / construction mode
# Any key NOT explicitly listed below is automatically stripped.
# ==============================================================================

CM_DASHBOARD_ALLOWLIST: frozenset[str] = frozenset(
    {
        "id",
        "title",
        "client_name",
        "project_type",
        "project_type_label",
        "gfa_sqm",
        "target_duration_months",
        "effective_duration_months",
        "active_mode",
        "allowed_modes",
        "review_status",
        "latest_review",
        "can_edit_assumptions",
        "can_approve_review",
        "can_publish_final_deck",
        "cost_restricted",
        "as_of_month",
        "available_months",
        "uploaded_files",
        "parsed_highlights",
        "assumptions",
        "matched_benchmarks",
        "sharepoint_source",
        "ai_generation_seconds",
        "human_review_seconds",
        "schedule_source",
        "task_version",
        "kpis",
        "schedule_module",
        "equipment_module",
        "manpower_module",
        "construction_ops_module",
        "audit_trail",
    }
)

# Operational KPI keys retained for CM.
CM_KPI_ALLOWLIST: frozenset[str] = frozenset(
    {
        "overall_progress_pct",
        "planned_progress_pct",
        "schedule_variance_days",
        "schedule_variance_label",
        "equipment_utilization_pct",
        "peak_workers",
        "peak_manpower",
        "peak_manpower_month",
        "active_tower_cranes",
        "total_equipment_units",
        "site_office_sqm",
        "typical_slab_cycle_days",
        "monthly_concrete_target_m3",
        "milestone_count",
        "completed_milestones",
        "critical_path_months",
        "effective_duration_months",
    }
)

# Commercial KPI keys explicitly nulled (not populated) for ProjectDashboardResponse compatibility.
CM_KPI_NULLED_KEYS: frozenset[str] = frozenset(
    {
        "preliminary_cost_millions",
        "preliminary_cost_usd",
        "confidence_band_pct",
        "unit_cost_usd_per_sqm",
    }
)

CM_BENCHMARK_ALLOWLIST: frozenset[str] = frozenset(
    {
        "project_code",
        "name",
        "project_type",
        "location",
        "year_completed",
        "completion_year",
        "gfa_sqm",
        "floors_above",
        "basements",
        "actual_duration_months",
        "structural_system",
        "facade_system",
        "tower_cranes",
        "passenger_hoists",
        "peak_manpower",
        "site_office_sqm",
        "equipment_ratios",
        "manpower_benchmarks",
        "phase_windows_norm",
        "procurement_lead_times_weeks",
        "similarity_pct",
        "similarity_score",
        "similarity_breakdown",
        "weight",
        "weight_coverage",
        "missing_similarity_attributes",
        "match_quality",
        "is_weak_match",
        "low_similarity_flag",
        "match_flag",
        "match_confidence",
        "defaulted_fields",
        "has_defaulted_fields",
        "provenance_status",
        "source",
        "highlights",
    }
)

CM_ASSUMPTIONS_ALLOWLIST: frozenset[str] = frozenset(
    {
        "tower_cranes_override",
        "duration_buffer_pct",
        "manpower_productivity_factor",
    }
)

CM_PARSED_HIGHLIGHTS_ALLOWLIST: frozenset[str] = frozenset(
    {
        "schedule_files_count",
        "pdf_files_count",
        "total_tasks_parsed",
        "total_pdf_pages_parsed",
        "detected_gfa_sqm",
        "detected_floors",
        "detected_basements",
        "detected_structural_system",
        "detected_location",
        "detected_duration_months",
        "detected_systems",
        "spec_excerpt",
        "parsing_telemetry",
        "document_snippets",
    }
)

CM_TELEMETRY_ITEM_ALLOWLIST: frozenset[str] = frozenset(
    {
        "filename",
        "file_type",
        "extraction_method",
        "pages_processed",
        "ocr_confidence",
        "detected_entities",
        "notice",
    }
)

CM_DETECTED_ENTITY_ALLOWLIST: frozenset[str] = frozenset(
    {
        "gfa_sqm",
        "floors_above",
        "basements",
        "structural_system",
        "location",
        "duration_months",
        "systems",
        "key_milestones",
        "equipment_hints",
        "long_lead_items",
        "schedule_notes",
        "project_title",
        "confidence_0_to_100",
    }
)

CM_SNIPPET_ITEM_ALLOWLIST: frozenset[str] = frozenset(
    {
        "filename",
        "extraction_method",
        "snippet",
    }
)

CM_AUDIT_ENTRY_ALLOWLIST: frozenset[str] = frozenset(
    {
        "id",
        "user_name",
        "action",
        "details",
        "created_at",
    }
)

CM_AUDIT_DETAIL_ALLOWLIST: frozenset[str] = frozenset(
    {
        "title",
        "gfa_sqm",
        "target_duration_months",
        "files_staged",
        "use_sample",
        "tower_cranes_override",
        "duration_buffer_pct",
        "manpower_productivity_factor",
        "reviewer_name",
        "reviewer_role",
        "approved",
        "accuracy_score_1_to_5",
        "usability_score_1_to_5",
        "draft_preview",
        "mode",
        "bytes",
        "format",
        "task_count",
        "task_version",
        "boq_version",
        "item_count",
        "updated_count",
        "cost_restricted",
        "provider_used",
        "reason",
        "archived",
        "unarchived",
    }
)

CM_MILESTONE_DATA_ALLOWLIST: frozenset[str] = frozenset(
    {
        "files_count",
        "tasks_parsed",
        "pages_parsed",
        "telemetry",
        "provider",
        "top_benchmarks",
        "weights",
        "effective_duration_months",
        "peak_workers",
        "tower_cranes",
        "tasks_seeded",
        "schedule_source",
        "ai_generation_seconds",
    }
)

_SENSITIVE_FALLBACK_TOKENS: tuple[str, ...] = (
    "cost",
    "usd",
    "margin",
    "price",
    "cash",
    "claim",
    "budget",
    "contingency",
    "markup",
    "rebate",
    "profit",
)


def is_cost_restricted(
    role: str,
    active_mode: str | None = None,
    payload: dict[str, Any] | None = None,
) -> bool:
    if (role or "").lower() == "cm":
        return True
    if (active_mode or "").lower() == "construction":
        return True
    if isinstance(payload, dict) and bool(payload.get("cost_restricted")):
        return True
    return False


def contains_commercial_content(text: str) -> bool:
    if not text:
        return False
    return bool(_COMMERCIAL_TERMS_RE.search(text))


def redact_commercial_text(text: str) -> str:
    if not text:
        return text
    cleaned = _MILESTONE_COST_SUFFIX_RE.sub("", text)
    cleaned = _CURRENCY_AMOUNT_RE.sub("[COMMERCIAL REDACTED]", cleaned)
    cleaned = _COMMERCIAL_PHRASE_RE.sub("[COMMERCIAL REDACTED]", cleaned)
    # Collapse repeated adjacent placeholders cleanly.
    cleaned = re.sub(
        r"(\[COMMERCIAL REDACTED\])(?:\s*\(?\[COMMERCIAL REDACTED\]\)?)+",
        "[COMMERCIAL REDACTED]",
        cleaned,
    )
    return cleaned.strip()


def _redact_strings_recursive(value: Any) -> Any:
    if isinstance(value, str):
        return redact_commercial_text(value)
    if isinstance(value, list):
        return [_redact_strings_recursive(item) for item in value]
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            kl = str(k).lower()
            if any(tok in kl for tok in _SENSITIVE_FALLBACK_TOKENS):
                continue
            out[k] = _redact_strings_recursive(v)
        return out
    return value


def _sanitize_telemetry_list(telemetry: Any) -> list[dict[str, Any]]:
    if not isinstance(telemetry, list):
        return []
    out: list[dict[str, Any]] = []
    for item in telemetry:
        if not isinstance(item, dict):
            continue
        cleaned: dict[str, Any] = {}
        for k in CM_TELEMETRY_ITEM_ALLOWLIST:
            if k not in item:
                continue
            val = item[k]
            if k == "notice" and isinstance(val, str):
                cleaned[k] = redact_commercial_text(val)
            elif k == "detected_entities" and isinstance(val, dict):
                cleaned[k] = {
                    ek: _redact_strings_recursive(ev)
                    for ek, ev in val.items()
                    if ek in CM_DETECTED_ENTITY_ALLOWLIST
                }
            elif isinstance(val, str):
                cleaned[k] = redact_commercial_text(val)
            else:
                cleaned[k] = deepcopy(val)
        out.append(cleaned)
    return out


def sanitize_audit_entry(
    details: dict[str, Any],
    role: str,
    active_mode: str | None = None,
) -> dict[str, Any]:
    if not isinstance(details, dict):
        return {}
    if not is_cost_restricted(role, active_mode):
        return deepcopy(details)
    cleaned: dict[str, Any] = {}
    for k in CM_AUDIT_DETAIL_ALLOWLIST:
        if k in details:
            cleaned[k] = _redact_strings_recursive(details[k])
    return cleaned


def _sanitize_kpis(kpis: Any) -> dict[str, Any]:
    if not isinstance(kpis, dict):
        return {}
    cleaned: dict[str, Any] = {}
    for k, v in kpis.items():
        if k in CM_KPI_ALLOWLIST:
            cleaned[k] = _redact_strings_recursive(v)
        elif k in CM_KPI_NULLED_KEYS:
            cleaned[k] = None
        # Any other key is dropped (deny-by-default).
    return cleaned


def _sanitize_benchmarks(benchmarks: Any) -> list[dict[str, Any]]:
    if not isinstance(benchmarks, list):
        return []
    out: list[dict[str, Any]] = []
    for item in benchmarks:
        if not isinstance(item, dict):
            continue
        cleaned: dict[str, Any] = {}
        for k, v in item.items():
            if k not in CM_BENCHMARK_ALLOWLIST:
                continue
            if k == "defaulted_fields" and isinstance(v, list):
                cleaned[k] = [
                    f for f in v if not any(tok in str(f).lower() for tok in _SENSITIVE_FALLBACK_TOKENS)
                ]
            else:
                cleaned[k] = _redact_strings_recursive(v)
        out.append(cleaned)
    return out


def _sanitize_assumptions(assumptions: Any) -> dict[str, Any]:
    if not isinstance(assumptions, dict):
        return {"tower_cranes_override": None, "duration_buffer_pct": 0.0, "cost_contingency_pct": None, "manpower_productivity_factor": 1.0}
    cleaned: dict[str, Any] = {
        k: deepcopy(assumptions[k])
        for k in CM_ASSUMPTIONS_ALLOWLIST
        if k in assumptions
    }
    cleaned["cost_contingency_pct"] = None
    return cleaned


def _sanitize_parsed_highlights(highlights: Any) -> dict[str, Any]:
    if not isinstance(highlights, dict):
        return {}
    cleaned: dict[str, Any] = {}
    for k, v in highlights.items():
        if k not in CM_PARSED_HIGHLIGHTS_ALLOWLIST:
            continue
        if k == "spec_excerpt" and isinstance(v, str):
            cleaned[k] = redact_commercial_text(v)
        elif k == "parsing_telemetry":
            cleaned[k] = _sanitize_telemetry_list(v)
        elif k == "document_snippets" and isinstance(v, list):
            snips: list[dict[str, Any]] = []
            for s in v:
                if not isinstance(s, dict):
                    continue
                sc: dict[str, Any] = {}
                for sk in CM_SNIPPET_ITEM_ALLOWLIST:
                    if sk in s:
                        sc[sk] = redact_commercial_text(str(s[sk])) if isinstance(s[sk], str) else deepcopy(s[sk])
                snips.append(sc)
            cleaned[k] = snips
        else:
            cleaned[k] = _redact_strings_recursive(v)
    return cleaned


def sanitize_dashboard_payload(
    payload: dict[str, Any],
    role: str,
    active_mode: str | None = None,
) -> dict[str, Any]:
    """Deny-by-default dashboard sanitizer for CM / construction mode."""
    if not isinstance(payload, dict):
        return {}
    if not is_cost_restricted(role, active_mode, payload):
        return deepcopy(payload)

    cleaned: dict[str, Any] = {}
    for key in CM_DASHBOARD_ALLOWLIST:
        if key not in payload:
            continue
        val = payload[key]
        if key == "kpis":
            cleaned[key] = _sanitize_kpis(val)
        elif key == "matched_benchmarks":
            cleaned[key] = _sanitize_benchmarks(val)
        elif key == "assumptions":
            cleaned[key] = _sanitize_assumptions(val)
        elif key == "parsed_highlights":
            cleaned[key] = _sanitize_parsed_highlights(val)
        elif key == "audit_trail" and isinstance(val, list):
            entries: list[dict[str, Any]] = []
            for entry in val:
                if not isinstance(entry, dict):
                    continue
                ec = {ek: deepcopy(entry[ek]) for ek in CM_AUDIT_ENTRY_ALLOWLIST if ek in entry}
                if "details" in ec and isinstance(ec["details"], dict):
                    ec["details"] = sanitize_audit_entry(ec["details"], role=role, active_mode=active_mode)
                entries.append(ec)
            cleaned[key] = entries
        elif key == "latest_review" and isinstance(val, dict):
            rev = deepcopy(val)
            if isinstance(rev.get("notes"), str):
                rev["notes"] = redact_commercial_text(rev["notes"])
            cleaned[key] = rev
        elif key in ("schedule_module", "equipment_module", "manpower_module", "construction_ops_module"):
            cleaned[key] = _redact_strings_recursive(val)
        elif key == "cost_restricted":
            cleaned[key] = True
        else:
            cleaned[key] = _redact_strings_recursive(val)

    # Explicitly keep cost_module & procurement_module absent (None for typed schema callers).
    return cleaned


def sanitize_status_payload(
    milestones: list[dict[str, Any]],
    parsing_telemetry: list[dict[str, Any]],
    role: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if not is_cost_restricted(role):
        return deepcopy(milestones), deepcopy(parsing_telemetry)

    sanitized_milestones: list[dict[str, Any]] = []
    for m in milestones:
        if not isinstance(m, dict):
            continue
        mc: dict[str, Any] = {
            "stage": str(m.get("stage") or ""),
            "title": redact_commercial_text(str(m.get("title") or "")),
            "detail": redact_commercial_text(str(m.get("detail") or "")),
            "elapsed_seconds": float(m.get("elapsed_seconds") or 0.0),
            "data": {},
        }
        raw_data = m.get("data")
        if isinstance(raw_data, dict):
            filtered_data: dict[str, Any] = {}
            for dk in CM_MILESTONE_DATA_ALLOWLIST:
                if dk not in raw_data:
                    continue
                if dk == "telemetry":
                    filtered_data[dk] = _sanitize_telemetry_list(raw_data[dk])
                else:
                    filtered_data[dk] = _redact_strings_recursive(raw_data[dk])
            mc["data"] = filtered_data
        sanitized_milestones.append(mc)

    return sanitized_milestones, _sanitize_telemetry_list(parsing_telemetry)


def sanitize_citations(citations: list[Any], role: str) -> list[dict[str, Any]]:
    if not isinstance(citations, list):
        return []
    if not is_cost_restricted(role):
        return [deepcopy(c) for c in citations if isinstance(c, dict)]
    out: list[dict[str, Any]] = []
    for c in citations:
        if not isinstance(c, dict):
            continue
        if c.get("id") == "P3":
            continue
        label = str(c.get("label", ""))
        detail = str(c.get("detail", ""))
        if contains_commercial_content(label) or contains_commercial_content(detail):
            continue
        out.append(deepcopy(c))
    return out


def sanitize_chat_messages(messages: list[dict[str, Any]], role: str) -> list[dict[str, Any]]:
    if not isinstance(messages, list):
        return []
    if not is_cost_restricted(role):
        return deepcopy(messages)
    out: list[dict[str, Any]] = []
    for msg in messages:
        if not isinstance(msg, dict):
            continue
        content = str(msg.get("content") or "")
        if contains_commercial_content(content):
            continue
        mc = deepcopy(msg)
        mc["citations"] = sanitize_citations(mc.get("citations") or [], role=role)
        out.append(mc)
    return out


def sanitize_boq_payload(
    payload: dict[str, Any],
    role: str,
    active_mode: str | None = None,
) -> dict[str, Any]:
    """Strip commercial unit rates and cost totals from BOQ payloads for cost-restricted roles (CM)."""
    if not isinstance(payload, dict):
        return {}
    if not is_cost_restricted(role, active_mode, payload):
        return deepcopy(payload)

    cleaned = deepcopy(payload)
    cleaned["cost_restricted"] = True
    cleaned["total_boq_cost_usd"] = None
    cleaned["total_boq_cost_idr"] = None
    cleaned["total_optimized_cost_usd"] = None
    cleaned["total_optimized_cost_idr"] = None
    cleaned["prelim_cost_usd"] = None
    cleaned["prelim_cost_idr"] = None
    cleaned["target_prelim_usd"] = None
    cleaned["target_prelim_idr"] = None
    cleaned["cost_down_target_usd"] = None
    cleaned["cost_down_target_idr"] = None
    cleaned["parametric_cost_usd"] = None
    cleaned["variance_usd"] = None
    cleaned["variance_pct"] = None

    if isinstance(cleaned.get("outline_params"), dict):
        cleaned["outline_params"]["project_value_idr"] = 0.0

    for wp in cleaned.get("work_package_breakdown") or []:
        if isinstance(wp, dict):
            wp["total_cost_usd"] = None
            wp["total_cost_idr"] = None
            wp["optimized_cost_usd"] = None
            wp["optimized_cost_idr"] = None
            wp["cost_share_pct"] = None
            wp["parametric_cost_usd"] = None
            wp["variance_pct"] = None

    for item in cleaned.get("items") or []:
        if not isinstance(item, dict):
            continue
        item["unit_rate_native"] = None
        item["unit_rate_usd"] = None
        item["total_cost_usd"] = None
        item["total_cost_idr"] = None
        item["total_cost_opt_usd"] = None
        item["total_cost_opt_idr"] = None
        if isinstance(item.get("description"), str):
            item["description"] = redact_commercial_text(item["description"])
        if isinstance(item.get("notes"), str):
            item["notes"] = redact_commercial_text(item["notes"])

    return cleaned


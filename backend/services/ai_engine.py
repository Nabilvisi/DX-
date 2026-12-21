from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import dataclass
import json
import logging
import re
import time
from typing import Any

import httpx

from backend.config import settings
from backend.services.sharepoint_provider import SIMILARITY_WEIGHTS

logger = logging.getLogger("planie.ai")

SENSITIVE_KEY_TOKENS: tuple[str, ...] = (
    "cost",
    "usd",
    "margin",
    "price",
    "cash",
    "claim",
    "budget",
)


@dataclass
class AiChatResult:
    text: str
    provider_used: str
    latency_ms: int
    citations: list[dict[str, Any]]
    fallback_used: bool = False
    fallback_notice: str | None = None


def _azure_openai_configured() -> bool:
    return bool(
        (settings.AZURE_OPENAI_ENDPOINT or "").strip()
        and (settings.AZURE_OPENAI_API_KEY or "").strip()
        and (settings.AZURE_OPENAI_DEPLOYMENT or "").strip()
    )


def _local_llm_configured() -> bool:
    return bool((settings.LOCAL_LLM_BASE_URL or "").strip())


def resolve_llm_provider() -> str:
    pref = settings.LLM_PROVIDER
    if pref == "rule_engine":
        return "rule_engine"
    if pref == "azure_openai":
        return "azure_openai" if _azure_openai_configured() else "rule_engine"
    if pref == "local_llm":
        return "local_llm" if _local_llm_configured() else "rule_engine"
    if pref in ("gemini", "openai"):
        logger.warning("public_llm_provider_blocked", extra={"requested_provider": pref})
        return "rule_engine"
    # auto priority (SEC05): azure_openai -> local_llm -> rule_engine (public cloud AI blocked)
    if _azure_openai_configured():
        return "azure_openai"
    if _local_llm_configured():
        return "local_llm"
    return "rule_engine"


def get_active_ai_provider() -> str:
    return resolve_llm_provider()


def _strip_sensitive_recursive(obj: Any) -> Any:
    if isinstance(obj, dict):
        cleaned: dict[str, Any] = {}
        for k, v in obj.items():
            kl = str(k).lower()
            if any(tok in kl for tok in SENSITIVE_KEY_TOKENS):
                continue
            cleaned[k] = _strip_sensitive_recursive(v)
        return cleaned
    if isinstance(obj, list):
        return [_strip_sensitive_recursive(item) for item in obj]
    return obj


def sanitize_context_for_role(
    project_ctx: dict[str, Any],
    user_role: str,
    active_mode: str | None = None,
) -> dict[str, Any]:
    sanitized = deepcopy(project_ctx)
    restricted = (user_role == "cm") or (active_mode == "construction") or bool(sanitized.get("cost_restricted"))
    if restricted:
        sanitized.pop("cost_module", None)
        sanitized.pop("procurement_module", None)
        sanitized = _strip_sensitive_recursive(sanitized)
    return sanitized


def build_citations(sanitized_ctx: dict[str, Any], user_role: str) -> list[dict[str, Any]]:
    citations: list[dict[str, Any]] = []
    kpis = sanitized_ctx.get("kpis", {})
    equip = sanitized_ctx.get("equipment_module", {})
    equip_items = equip.get("items", [])
    tc = equip_items[0] if equip_items else {}
    logistics = equip.get("site_logistics", {})
    manpower = sanitized_ctx.get("manpower_module", {})
    cost = sanitized_ctx.get("cost_module") or {}

    citations.append(
        {
            "id": "P1",
            "category": "project_metric",
            "label": f"Progress {kpis.get('overall_progress_pct', 0)}% ({int(kpis.get('schedule_variance_days') or 0):+d}d variance)",
            "detail": f"GFA {float(sanitized_ctx.get('gfa_sqm') or 0):,.0f} m² over {int(sanitized_ctx.get('effective_duration_months') or 24)} months.",
        }
    )
    if tc:
        citations.append(
            {
                "id": "P2",
                "category": "project_metric",
                "label": f"{int(tc.get('quantity') or 2)}x Tower Cranes ({tc.get('utilization_pct', 88)}% util)",
                "detail": f"Peak workforce {manpower.get('peak_workers', 0)} workers; Site Office {logistics.get('recommended_site_office_sqm', 0)} m².",
            }
        )
    if user_role != "cm" and cost:
        citations.append(
            {
                "id": "P3",
                "category": "project_metric",
                "label": f"Preliminary Cost ${float(cost.get('total_cost_millions') or 0):.1f}M (±{cost.get('confidence_band_pct', 12)}%)",
                "detail": f"Unit benchmark ${float(cost.get('unit_cost_usd_per_sqm') or 0):,.1f}/m².",
            }
        )

    for idx, bench in enumerate(sanitized_ctx.get("matched_benchmarks", [])[:3], start=1):
        citations.append(
            {
                "id": f"B{idx}",
                "category": "sharepoint_benchmark",
                "label": f"{bench.get('project_code')} ({bench.get('similarity_pct')}% match)",
                "detail": (
                    f"{bench.get('name')} — {float(bench.get('gfa_sqm') or 0):,.0f} m², "
                    f"{bench.get('actual_duration_months')} mos "
                    f"[Weights: type {round(SIMILARITY_WEIGHTS['building_type']*100)}%, "
                    f"log-GFA {round(SIMILARITY_WEIGHTS['log_gfa']*100)}%, "
                    f"duration {round(SIMILARITY_WEIGHTS['duration']*100)}%]"
                ),
            }
        )

    snippets = sanitized_ctx.get("parsed_highlights", {}).get("document_snippets", [])
    for idx, snip in enumerate(snippets[:2], start=1):
        citations.append(
            {
                "id": f"D{idx}",
                "category": "document_snippet",
                "label": f"{snip.get('filename')} ({snip.get('extraction_method')})",
                "detail": str(snip.get("snippet", ""))[:220],
            }
        )

    return citations


def build_suggested_prompts(project_ctx: dict[str, Any], user_role: str) -> list[str]:
    equip_items = project_ctx.get("equipment_module", {}).get("items", [])
    tc_qty = equip_items[0]["quantity"] if equip_items else 2
    tc_noun = "Tower Crane is" if tc_qty == 1 else f"{tc_qty} Tower Cranes are"
    client_name = project_ctx.get("client_name", "the Client Executive Board")

    prompts = [
        f"Why are {tc_qty} Tower Cranes recommended for this GFA?" if tc_qty > 1 else f"Why is {tc_noun} recommended for this GFA?",
        "What happens to peak manpower if we compress Superstructure by 4 weeks?",
        f"Draft an executive summary of schedule risks for {client_name}.",
    ]
    if user_role == "cm":
        prompts.append("Summarize site office logistics and monthly concrete pour targets.")
    elif user_role == "procurement":
        prompts.append("Which long-lead MEP and façade packages require earliest PO release?")
    else:
        prompts.append("Compare our preliminary $/m² cost breakdown against SharePoint benchmarks.")
    return prompts


def _build_system_instruction(
    sanitized_ctx: dict[str, Any],
    user_role: str,
    citations: list[dict[str, Any]],
) -> str:
    # Prioritize key engineering & cost blocks before large monthly time-series arrays
    prioritized: dict[str, Any] = {}
    priority_keys = (
        "id",
        "title",
        "client_name",
        "project_type_label",
        "gfa_sqm",
        "effective_duration_months",
        "review_status",
        "cost_restricted",
        "kpis",
        "assumptions",
        "cost_module",
        "equipment_module",
        "manpower_module",
        "matched_benchmarks",
        "parsed_highlights",
        "schedule_module",
    )
    for k in priority_keys:
        if k in sanitized_ctx:
            prioritized[k] = sanitized_ctx[k]
    # Trim bulky monthly arrays inside compact prompt context
    if isinstance(prioritized.get("cost_module"), dict):
        cm = dict(prioritized["cost_module"])
        cm.pop("cash_flow_monthly", None)
        prioritized["cost_module"] = cm
    if isinstance(prioritized.get("manpower_module"), dict):
        mm = dict(prioritized["manpower_module"])
        mm.pop("monthly", None)
        prioritized["manpower_module"] = mm

    compact_json = json.dumps(prioritized, indent=2, default=str)[:12000]
    sources_text = "\n".join(f"[{c['id']}] {c['label']} — {c['detail']}" for c in citations)
    role_rule = (
        "IMPORTANT: The current user is a Construction Manager (Construction Mode). Do NOT disclose commercial dollar margins or cost figures."
        if user_role == "cm" or sanitized_ctx.get("cost_restricted")
        else "Provide clear quantitative construction engineering justifications citing GFA ratios, manpower peaks, cash flow, and matched historical SharePoint benchmarks."
    )
    return (
        "You are PLANIE Genie, an expert Construction Engineering & Tender Estimation AI Assistant "
        "built for Shimizu Corporation's Engineering Department.\n"
        f"{role_rule}\n"
        "Cite your evidence inline using the bracketed IDs (e.g., [P1], [B1], [D1]) from the Reference Sources below.\n\n"
        "Reference Sources:\n"
        f"{sources_text}\n\n"
        "Project Context JSON:\n"
        f"```json\n{compact_json}\n```"
    )


def _build_local_llm_system_instruction(
    sanitized_ctx: dict[str, Any],
    user_role: str,
    citations: list[dict[str, Any]],
) -> str:
    """Compact prompt tailored for small local CPU/ONNX SLMs, preserving strict CM RBAC redaction."""
    restricted = (user_role == "cm") or bool(sanitized_ctx.get("cost_restricted"))
    role_rule = (
        "STRICT RULE: Construction Mode active. NEVER output dollar amounts, budgets, margins, or cost figures."
        if restricted
        else "Give a concise quantitative engineering answer citing bracketed IDs like [P1], [P2], [B1]."
    )
    sources_text = "\n".join(f"[{c['id']}] {c['label']}" for c in citations[:6])
    return (
        "You are PLANIE Genie, Shimizu Corporation's Construction Estimation Assistant.\n"
        f"Project: {sanitized_ctx.get('title', 'Project')} | Type: {sanitized_ctx.get('project_type_label', 'Building')} | "
        f"GFA: {float(sanitized_ctx.get('gfa_sqm') or 0):,.0f} m2 | Duration: {int(sanitized_ctx.get('effective_duration_months') or 24)} mos.\n"
        f"{role_rule}\n"
        f"Reference Sources:\n{sources_text}"
    )


def _extract_openai_chat_text(data: Any, provider_label: str) -> str:
    if not isinstance(data, dict):
        raise ValueError(f"Malformed {provider_label} response: expected JSON object.")
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        raise ValueError(f"Malformed {provider_label} response: missing choices.")
    first = choices[0]
    if not isinstance(first, dict):
        raise ValueError(f"Malformed {provider_label} response: invalid choice entry.")
    msg = first.get("message")
    if not isinstance(msg, dict):
        raise ValueError(f"Malformed {provider_label} response: missing message object.")
    text = msg.get("content")
    if not isinstance(text, str) or not text.strip():
        raise ValueError(f"Empty {provider_label} response.")
    return text.strip()


def _post_azure_openai_raw(
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    endpoint = (settings.AZURE_OPENAI_ENDPOINT or "").strip().rstrip("/")
    deployment = (settings.AZURE_OPENAI_DEPLOYMENT or "").strip()
    api_version = (settings.AZURE_OPENAI_API_VERSION or "2024-10-21").strip()
    if not endpoint or not deployment or not settings.AZURE_OPENAI_API_KEY:
        raise ValueError("Azure OpenAI settings are incomplete.")
    url = f"{endpoint}/openai/deployments/{deployment}/chat/completions?api-version={api_version}"
    body: dict[str, Any] = {
        "messages": messages,
        "temperature": 0.25,
    }
    if tools:
        body["tools"] = tools
        body["tool_choice"] = "auto"
    resp = httpx.post(
        url,
        headers={"api-key": str(settings.AZURE_OPENAI_API_KEY)},
        json=body,
        timeout=float(settings.LLM_TIMEOUT_SECONDS),
    )
    resp.raise_for_status()
    data = resp.json()
    if not isinstance(data, dict):
        raise ValueError("Malformed Azure OpenAI response: expected JSON object.")
    return data


def _call_azure_openai(system_prompt: str, message: str) -> str:
    data = _post_azure_openai_raw(
        [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": message},
        ]
    )
    return _extract_openai_chat_text(data, "Azure OpenAI")


_DEFAULT_CALL_AZURE_OPENAI = _call_azure_openai


def _call_local_llm(system_prompt: str, message: str) -> str:
    base = (settings.LOCAL_LLM_BASE_URL or "").strip().rstrip("/")
    if not base:
        raise ValueError("LOCAL_LLM_BASE_URL is not configured.")
    url = base if base.endswith("/chat/completions") else f"{base}/chat/completions"
    headers: dict[str, str] = {"Content-Type": "application/json"}
    api_key = (settings.LOCAL_LLM_API_KEY or "").strip()
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    resp = httpx.post(
        url,
        headers=headers,
        json={
            "model": (settings.LOCAL_LLM_MODEL or "phi-4-mini").strip(),
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": message},
            ],
            "temperature": 0.25,
            "max_tokens": 220,
        },
        timeout=float(settings.LLM_TIMEOUT_SECONDS),
    )
    resp.raise_for_status()
    return _extract_openai_chat_text(resp.json(), "Local LLM")


def _call_gemini(system_prompt: str, message: str) -> str:
    from google import genai
    from google.genai import types

    timeout_s = max(2.0, float(settings.LLM_TIMEOUT_SECONDS))
    client = genai.Client(
        api_key=settings.GEMINI_API_KEY,
        http_options=types.HttpOptions(
            timeout=int(timeout_s * 1000),
            retry_options=types.HttpRetryOptions(attempts=1),
        ),
    )
    interaction = client.interactions.create(
        model=settings.GEMINI_MODEL,
        system_instruction=system_prompt,
        input=message,
        store=False,
        timeout=timeout_s,
    )
    output_text = getattr(interaction, "output_text", None)
    if not isinstance(output_text, str) or not output_text.strip():
        raise ValueError("Empty Gemini response.")
    return output_text.strip()


def _call_openai(system_prompt: str, message: str) -> str:
    resp = httpx.post(
        "https://api.openai.com/v1/chat/completions",
        headers={"Authorization": f"Bearer {settings.OPENAI_API_KEY}"},
        json={
            "model": settings.OPENAI_MODEL,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": message},
            ],
            "temperature": 0.25,
        },
        timeout=float(settings.LLM_TIMEOUT_SECONDS),
    )
    resp.raise_for_status()
    return _extract_openai_chat_text(resp.json(), "OpenAI")


def _deterministic_engineering_reply(message: str, ctx: dict[str, Any], user_role: str) -> str:
    q = message.lower()
    title = ctx.get("title", "Project")
    client = ctx.get("client_name", "Client Executive Board")
    gfa = float(ctx.get("gfa_sqm") or 62000)
    eff_dur = int(ctx.get("effective_duration_months") or 24)
    kpis = ctx.get("kpis") or {}
    equip = ctx.get("equipment_module") or {}
    equip_items = equip.get("items") or []
    logistics = equip.get("site_logistics") or {}
    manpower = ctx.get("manpower_module") or {}
    cost = ctx.get("cost_module") or {}
    benchmarks = ctx.get("matched_benchmarks") or []
    assumptions = ctx.get("assumptions") or {}
    procurement = ctx.get("procurement_module") or {}

    top_b = benchmarks[0] if benchmarks else {
        "project_code": "SHZ-JKT-2023-01",
        "name": "Sudirman Central Grade-A Office Tower",
        "similarity_pct": 96.5,
        "gfa_sqm": 64500,
    }
    tc = equip_items[0] if equip_items else {
        "quantity": 2,
        "recommended_quantity": 2,
        "utilization_pct": 88,
        "start_week": 13,
        "end_week": 81,
    }
    ph = equip_items[1] if len(equip_items) > 1 else {"quantity": 2, "utilization_pct": 84}

    if user_role == "cm" and any(w in q for w in ("cost", "dollar", "budget", "margin", "cash flow", "price", "$")):
        return (
            f"### Commercial Data Restricted (Construction Mode)\n"
            f"In **Construction Mode**, commercial cost margins and cash-flow figures are restricted to **Project Management** and **Procurement** roles.\n\n"
            f"**Operational Resource Summary for {title}:**\n"
            f"- **Gross Floor Area:** `{gfa:,.0f} m²` over `{eff_dur} months` [P1]\n"
            f"- **Heavy Plant Allocation:** `{tc['quantity']}x Tower Cranes` (`{tc['utilization_pct']}%` utilization) & `{ph['quantity']}x Passenger Hoists` [P2]\n"
            f"- **Peak Site Workforce:** `{manpower.get('peak_workers', 246)} workers` (`{manpower.get('csa_share_pct', 66)}%` CSA / `{manpower.get('mep_share_pct', 34)}%` MEP)\n"
            f"- **Site Office & Welfare:** `{logistics.get('recommended_site_office_sqm', 420)} m²` engineering site office + `{logistics.get('worker_welfare_canteen_sqm', 340)} m²` worker welfare facility."
        )

    if any(w in q for w in ("crane", "equipment", "hoist", "machinery", "site office", "pump", "excavator")):
        sqm_per_tc = gfa / max(1, int(tc["quantity"]))
        override_note = (
            f"*(Note: PM manual override is active at `{tc['quantity']}` units vs. benchmark baseline `{tc['recommended_quantity']}` units.)*"
            if tc.get("quantity") != tc.get("recommended_quantity")
            else "*(Aligned with Shimizu historical high-rise hook-coverage benchmark of `28,000–33,000 m²/TC`.)*"
        )
        return (
            f"### Equipment & Tower Crane Justification — {title}\n"
            f"For a **{gfa:,.0f} m²** `{ctx.get('project_type_label', 'construction')}` scope over **{eff_dur} months**, PLANIE recommends **{tc['quantity']} Tower Crane(s)** based on hook-time demand and historical SharePoint benchmarks [P2]:\n\n"
            f"1. **GFA-per-Hook Coverage:** `{gfa:,.0f} m² ÷ {tc['quantity']} TC = {sqm_per_tc:,.0f} m²/TC` {override_note}\n"
            f"2. **Projected Hook Utilization:** **{tc['utilization_pct']}%** across Weeks `W{tc['start_week']}–W{tc['end_week']}`, balancing hydraulic core wall jumpform lifts, rebar cages, table formwork, and unitized curtain wall panels without single-crane bottlenecking.\n"
            f"3. **Historical Benchmark Match:** Validated against **{top_b.get('project_code')} ({top_b.get('name')}, {top_b.get('gfa_sqm', 64500):,.0f} m², {top_b.get('similarity_pct', 95)}% match)** [B1].\n"
            f"4. **Supporting Vertical & Site Logistics:**\n"
            f"   - **Passenger Hoists:** `{ph['quantity']} twin-cage units` (`{ph['utilization_pct']}%` utilization) sized for `{manpower.get('peak_workers', 246)}` peak workers during Finishing/MEP overlap.\n"
            f"   - **Recommended Site Office:** **{logistics.get('recommended_site_office_sqm', 420)} m²** (`~{logistics.get('supervision_staff_capacity', 36)}` engineering/HSE staff desks + BIM coordination room) plus `{logistics.get('rebar_laydown_yard_sqm', 930)} m²` laydown yard."
        )

    if any(w in q for w in ("compress", "shorten", "accelerate", "what happens", "manpower", "peak", "week", "worker")):
        m_weeks = re.search(r"(\d+)\s*week", q)
        m_months = re.search(r"(\d+)\s*month", q)
        comp_weeks = int(m_weeks.group(1)) if m_weeks else (int(m_months.group(1)) * 4 if m_months else 4)
        super_months = max(6.0, eff_dur * 0.52)
        super_weeks = super_months * 4.33
        effective_comp = min(comp_weeks, int(super_weeks * 0.35))
        ratio = super_weeks / max(4.0, super_weeks - effective_comp)
        cur_peak = int(manpower.get("peak_workers", 246))
        new_peak = round(cur_peak * (ratio ** 0.78))
        delta_workers = new_peak - cur_peak
        delta_pct = ((new_peak / max(1, cur_peak)) - 1.0) * 100.0
        new_office = int(round(((new_peak * 0.145) * 9.5 + 80.0) / 10.0) * 10)

        cost_line = ""
        if user_role != "cm" and cost:
            ot_premium_m = round(float(cost.get("total_cost_millions", 48.6)) * (delta_pct / 100.0) * 0.24, 2)
            cost_line = f"- **Estimated Acceleration Cost Impact:** `+${ot_premium_m:.2f}M` (shift overtime premium + 1 additional slab formwork set) [P3]\n"

        return (
            f"### Schedule Compression Impact Analysis ({effective_comp}-Week Superstructure Acceleration)\n"
            f"Compressing the **Superstructure** phase by **{effective_comp} weeks** (`~{effective_comp / 4.33:.1f} months`) shifts the floor cycle from `5.0 days` toward `~{max(3.8, 5.0 / ratio):.1f} days/level` and produces the following modeled impacts [P1][P2]:\n\n"
            f"- **Peak Manpower Surge:** Increases from **`{cur_peak}` → `{new_peak}` workers** (**`+{delta_workers} workers` / `+{delta_pct:.1f}%`**) during the Superstructure + Curtain Wall + Lower-Zone MEP overlap.\n"
            f"- **Trade Breakdown Shift:** Additional crew demand concentrates in **Formwork (`+{round(delta_workers * 0.34)}`)**, **Rebar (`+{round(delta_workers * 0.28)}`)**, and **Night-Shift Concrete/PT (`+{round(delta_workers * 0.18)}`)**.\n"
            f"- **Crane Hook Saturation Warning:** Tower Crane utilization rises from `{tc['utilization_pct']}%` to **`{min(98, tc['utilization_pct'] + round(delta_pct * 0.6))}%`** — above `90%`, night-shift rebar hoisting or a `{tc['quantity'] + 1}th` crane/placing boom should be evaluated in *Edit & Review Assumptions*.\n"
            f"{cost_line}"
            f"- **Site Logistics Adjustment:** Recommended welfare/office capacity increases from `{logistics.get('recommended_site_office_sqm', 420)} m²` to `{new_office} m²`."
        )

    if any(w in q for w in ("executive summary", "risk", "board", "client", "draft", "mitigat")):
        variance_days = kpis.get("schedule_variance_days", -3)
        review_badge = "Approved for Publication" if ctx.get("review_status") == "approved" else "Draft — Pending PM Review"
        cost_bullet = (
            f"- **Preliminary Cost Envelope:** **${cost.get('total_cost_millions', 48.6):.1f}M (±{cost.get('confidence_band_pct', 12)}%)** (`${cost.get('unit_cost_usd_per_sqm', 784):,.0f}/m²`), including `{assumptions.get('cost_contingency_pct', 10)}%` contingency [P3].\n"
            if user_role != "cm" and cost
            else ""
        )
        return (
            f"### Executive Summary & Key Schedule Risks — Prepared for {client}\n"
            f"**Project:** {title} (`{gfa:,.0f} m²` | `{eff_dur} Months` | Status: *{review_badge}*)\n\n"
            f"#### 1. Baseline Snapshot\n"
            f"- **Schedule & Progress:** As of `{ctx.get('schedule_module', {}).get('today_full_label', 'Current Period')}`, cumulative progress stands at **`{kpis.get('overall_progress_pct', 47)}%`** (`{variance_days:+d} days` variance vs. baseline S-curve) [P1].\n"
            f"- **Resource Deployment:** `{tc['quantity']}x Tower Cranes` (`{kpis.get('equipment_utilization_pct', 82)}%` fleet utilization) and `{manpower.get('peak_workers', 246)}` peak site workers [P2].\n"
            f"{cost_bullet}\n"
            f"#### 2. Top 3 Critical Path Risks & Shimizu Mitigations\n"
            f"1. **Substructure Excavation & Mat Pour Weather Exposure:** Monsoon groundwater ingress during deep excavation. *Mitigation:* Perimeter diaphragm wall instrumentation + dual standby dewatering pumps.\n"
            f"2. **Superstructure Core-to-Slab & Façade Handover Lag:** Delay in curtain wall bracket embedment affects watertightness for lower-zone MEP rough-in. *Mitigation:* Lock unitized façade visual mockup & aluminum extrusion PO `20–22 weeks` ahead of Month 10 erection.\n"
            f"3. **Long-Lead MEP Plant Energization (20kV Switchgear & Chillers):** `24–26 week` manufacturing lead times can compress T&C buffer. *Mitigation:* Track vendor factory acceptance tests (FAT) via Procurement Mode milestones [B1]."
        )

    if any(w in q for w in ("procure", "lead", "claim", "cash", "cost", "benchmark", "sharepoint", "compare")):
        lead_items = procurement.get("lead_time_schedule", [])[:4]
        lead_bullets = "\n".join(
            f"- **{it['item']}** ({it['category']}): `{it['lead_weeks']} wks` lead → Release PO by **{it['order_by_label']}** (`{it['status']}`)"
            for it in lead_items
        )
        bench_bullets = "\n".join(
            f"- **[B{i}] {b.get('project_code', 'BENCH')} — {b.get('name', 'Benchmark')}**: `{float(b.get('gfa_sqm') or 0):,.0f} m²`, `{b.get('actual_duration_months', 24)} mos`"
            + (f", `${float(b['unit_cost_usd_per_sqm']):,.0f}/m²`" if user_role != "cm" and b.get("unit_cost_usd_per_sqm") else "")
            + f" (**{b.get('similarity_pct', 0)}% match**)"
            for i, b in enumerate(benchmarks[:3], start=1)
        )
        cost_header = ""
        if user_role != "cm" and cost:
            cats = ", ".join(f"{c['name']} `{c['share_pct']}%` (`${c['amount_millions']}M`)" for c in cost.get("categories", []))
            cost_header = (
                f"**Preliminary Estimate:** **${cost.get('total_cost_millions', 48.6):.1f}M** (`${cost.get('unit_cost_usd_per_sqm', 784):,.0f}/m²`, `±{cost.get('confidence_band_pct', 12)}%` confidence) [P3]\n"
                f"- **Category Split:** {cats}\n\n"
            )
        return (
            f"### Benchmark & Procurement Intelligence — {title}\n"
            f"{cost_header}"
            f"#### Matched Historical SharePoint Projects\n"
            f"{bench_bullets}\n\n"
            f"#### Critical Long-Lead Procurement Windows\n"
            f"{lead_bullets}"
        )

    return (
        f"### PLANIE Engineering Brief — {title}\n"
        f"Here is the live technical summary calibrated from Shimizu's historical project data bank:\n\n"
        f"- **Scope & Duration:** `{gfa:,.0f} m²` ({ctx.get('project_type_label')}) over **{eff_dur} months** (Duration buffer: `{assumptions.get('duration_buffer_pct', 0):+.1f}%`) [P1]\n"
        f"- **Current Progress ({ctx.get('schedule_module', {}).get('today_full_label')}):** `{kpis.get('overall_progress_pct', 47)}%` complete (`{kpis.get('schedule_variance_days', -3):+d} days` schedule variance)\n"
        f"- **Plant & Logistics:** `{tc['quantity']} Tower Cranes`, `{ph['quantity']} Passenger Hoists`, `{logistics.get('recommended_site_office_sqm', 420)} m²` Site Office (`{kpis.get('equipment_utilization_pct', 82)}%` overall fleet utilization) [P2]\n"
        f"- **Workforce:** `{manpower.get('peak_workers', 246)} peak workers` in `{manpower.get('peak_month_label')}` (`{manpower.get('csa_share_pct', 66)}%` CSA / `{manpower.get('mep_share_pct', 34)}%` MEP)\n"
        f"- **Top Historical Reference:** `{top_b.get('project_code')} — {top_b.get('name')}` (`{top_b.get('similarity_pct')}%` similarity) [B1]\n\n"
        f"You can ask me about **Tower Crane sizing**, **Superstructure schedule compression**, **Executive risk summaries**, or **Procurement lead times**."
    )


def _provider_candidate_order() -> list[str]:
    pref = settings.LLM_PROVIDER
    if pref == "rule_engine":
        return ["rule_engine"]
    if pref == "azure_openai":
        return (["azure_openai"] if _azure_openai_configured() else []) + ["rule_engine"]
    if pref == "local_llm":
        return (["local_llm"] if _local_llm_configured() else []) + ["rule_engine"]
    if pref in ("gemini", "openai"):
        return ["rule_engine"]

    order: list[str] = []
    if _azure_openai_configured():
        order.append("azure_openai")
    if _local_llm_configured():
        order.append("local_llm")
    order.append("rule_engine")
    return order


def _run_with_timeout(fn: Any, timeout_s: float, *args: Any) -> Any:
    pool = ThreadPoolExecutor(max_workers=1)
    fut = pool.submit(fn, *args)
    try:
        return fut.result(timeout=timeout_s)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def _run_azure_openai_tool_loop(
    system_prompt: str,
    message: str,
    timeout_s: float,
    *,
    db: Any,
    current_user: Any,
    project_id: str,
) -> str:
    from backend.services.wbs_checker import WBS_CHECK_TOOL_SCHEMA, dispatch_wbs_tool_call

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": message},
    ]
    data = _run_with_timeout(_post_azure_openai_raw, timeout_s, messages, [WBS_CHECK_TOOL_SCHEMA])
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise ValueError("Malformed Azure OpenAI response: missing choices.")
    msg = choices[0].get("message")
    if not isinstance(msg, dict):
        raise ValueError("Malformed Azure OpenAI response: missing message object.")

    tool_calls = msg.get("tool_calls")
    if isinstance(tool_calls, list) and tool_calls:
        messages.append(msg)
        for tc in tool_calls[:3]:
            if not isinstance(tc, dict):
                continue
            fn_obj = tc.get("function") or {}
            fn_name = str(fn_obj.get("name") or "")
            raw_args = fn_obj.get("arguments") or "{}"
            dispatched = dispatch_wbs_tool_call(
                fn_name,
                raw_args,
                db=db,
                current_user=current_user,
                expected_project_id=project_id,
            )
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": str(tc.get("id") or "call_wbs_check"),
                    "content": json.dumps(dispatched["tool_result"], default=str),
                }
            )
        data2 = _run_with_timeout(_post_azure_openai_raw, timeout_s, messages, None)
        return _extract_openai_chat_text(data2, "Azure OpenAI")

    return _extract_openai_chat_text(data, "Azure OpenAI")


def run_ai_chat(
    message: str,
    project_context: dict[str, Any],
    user_role: str = "pm",
    active_mode: str | None = None,
    *,
    db: Any | None = None,
    current_user: Any | None = None,
    project_id: str | None = None,
) -> AiChatResult:
    t0 = time.perf_counter()
    sanitized_ctx = sanitize_context_for_role(project_context, user_role=user_role, active_mode=active_mode)
    citations = build_citations(sanitized_ctx, user_role=user_role)
    try:
        system_prompt = _build_system_instruction(sanitized_ctx, user_role=user_role, citations=citations)
        local_system_prompt = _build_local_llm_system_instruction(sanitized_ctx, user_role=user_role, citations=citations)
        timeout_s = max(2.0, float(settings.LLM_TIMEOUT_SECONDS))

        provider_calls = {
            "azure_openai": _call_azure_openai,
            "local_llm": _call_local_llm,
        }
        attempted_llm: list[str] = []
        last_error_class: str | None = None

        for candidate in _provider_candidate_order():
            fn = provider_calls.get(candidate)
            if fn is not None:
                attempted_llm.append(candidate)
                prompt_for_candidate = local_system_prompt if candidate == "local_llm" else system_prompt
                try:
                    if (
                        candidate == "azure_openai"
                        and _call_azure_openai is _DEFAULT_CALL_AZURE_OPENAI
                        and db is not None
                        and current_user is not None
                        and project_id
                    ):
                        reply = _run_azure_openai_tool_loop(
                            prompt_for_candidate,
                            message,
                            timeout_s,
                            db=db,
                            current_user=current_user,
                            project_id=project_id,
                        )
                    else:
                        reply = _run_with_timeout(fn, timeout_s, prompt_for_candidate, message)
                    if not isinstance(reply, str) or not reply.strip():
                        raise ValueError(f"Empty response from {candidate}.")
                    cleaned_reply = reply.strip()
                    if (
                        user_role == "cm" or bool(sanitized_ctx.get("cost_restricted"))
                    ) and "$" in cleaned_reply:
                        cleaned_reply = _deterministic_engineering_reply(message, sanitized_ctx, user_role)
                    latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
                    return AiChatResult(
                        text=cleaned_reply,
                        provider_used=candidate,
                        latency_ms=latency_ms,
                        citations=citations,
                        fallback_used=False,
                        fallback_notice=None,
                    )
                except Exception as exc:
                    last_error_class = type(exc).__name__
                    logger.warning(
                        "llm_chat_fallback",
                        extra={"provider": candidate, "error_class": last_error_class},
                    )
            else:
                reply = _deterministic_engineering_reply(message, sanitized_ctx, user_role)
                latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
                notice = (
                    f"Switched to Local Rule Engine because {', '.join(attempted_llm)} was unavailable ({last_error_class or 'Error'})."
                    if attempted_llm
                    else None
                )
                return AiChatResult(
                    text=reply,
                    provider_used="rule_engine",
                    latency_ms=latency_ms,
                    citations=citations,
                    fallback_used=bool(attempted_llm),
                    fallback_notice=notice,
                )

        reply = _deterministic_engineering_reply(message, sanitized_ctx, user_role)
        latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
        notice = (
            f"Switched to Local Rule Engine because {', '.join(attempted_llm)} was unavailable ({last_error_class or 'Error'})."
            if attempted_llm
            else None
        )
        return AiChatResult(
            text=reply,
            provider_used="rule_engine",
            latency_ms=latency_ms,
            citations=citations,
            fallback_used=bool(attempted_llm),
            fallback_notice=notice,
        )
    except Exception as exc:
        err_cls = type(exc).__name__
        logger.warning("run_ai_chat_emergency_fallback", extra={"error_class": err_cls})
        reply = _deterministic_engineering_reply(message, sanitized_ctx, user_role)
        latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
        return AiChatResult(
            text=reply,
            provider_used="rule_engine",
            latency_ms=latency_ms,
            citations=citations,
            fallback_used=True,
            fallback_notice=f"Switched to Local Rule Engine due to internal AI error ({err_cls}).",
        )


def generate_ai_chat_response(
    message: str,
    project_context: dict[str, Any],
    user_role: str = "pm",
) -> tuple[str, str]:
    res = run_ai_chat(message=message, project_context=project_context, user_role=user_role)
    return res.text, res.provider_used


def test_live_llm_connection() -> dict[str, Any]:
    provider = resolve_llm_provider()
    t0 = time.perf_counter()
    if provider == "rule_engine":
        return {
            "provider_used": "rule_engine",
            "success": False,
            "latency_ms": max(1, int((time.perf_counter() - t0) * 1000)),
            "error_class": None,
            "detail": "No live LLM key or local SLM configured (running deterministic engineering rule engine).",
        }
    probe_timeout = min(15.0, max(2.0, float(settings.LLM_TIMEOUT_SECONDS)))
    try:
        if provider == "azure_openai":
            reply = _run_with_timeout(_call_azure_openai, probe_timeout, "Respond concisely.", "Reply with the single word OK")
        elif provider == "local_llm":
            reply = _run_with_timeout(_call_local_llm, probe_timeout, "Respond concisely.", "Reply with the single word OK")
        else:
            raise ValueError(f"Unsupported LLM provider '{provider}'.")
        return {
            "provider_used": provider,
            "success": bool(reply),
            "latency_ms": max(1, int((time.perf_counter() - t0) * 1000)),
            "error_class": None,
            "detail": f"Connected to {provider} ({reply[:32]}).",
        }
    except Exception as exc:
        return {
            "provider_used": provider,
            "success": False,
            "latency_ms": max(1, int((time.perf_counter() - t0) * 1000)),
            "error_class": type(exc).__name__,
            "detail": f"Live LLM probe failed ({type(exc).__name__}).",
        }

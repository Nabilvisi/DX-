from __future__ import annotations

from datetime import datetime, timedelta, timezone
import importlib.util
import math
import shutil
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.auth import get_current_user, require_pm_user
from backend.config import settings
from backend.database import engine_kind, get_db
from backend.models import ChatMessage, OutboxJob, PilotFeedback, ProjectRun, User
from backend.schemas import (
    LlmTestResponse,
    SystemComponentStatus,
    SystemMetricsResponse,
    SystemReadinessResponse,
)
from backend.services.ai_engine import (
    is_ai_kill_switch_active,
    resolve_llm_provider,
    set_ai_kill_switch,
    test_live_llm_connection,
)
from backend.services.sharepoint_provider import get_sharepoint_provider

router = APIRouter(prefix="/api/system", tags=["system"])


def _tesseract_binary_available() -> bool:
    if importlib.util.find_spec("pytesseract") is None:
        return False
    if settings.TESSERACT_CMD and shutil.which(settings.TESSERACT_CMD):
        return True
    return shutil.which("tesseract") is not None


@router.get("/readiness", response_model=SystemReadinessResponse)
def get_system_readiness(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> SystemReadinessResponse:
    # 1. SharePoint / Graph
    sp_provider = get_sharepoint_provider()
    if settings.sharepoint_configured:
        if sp_provider.last_sync_status == "LIVE" or sp_provider.last_sync_at is None:
            sp_status = SystemComponentStatus(
                status="LIVE",
                active_provider="microsoft_graph",
                configured=True,
                detail=f"Microsoft Graph SharePoint configured ({sp_provider.record_count or 'pending'} records).",
            )
        else:
            sp_status = SystemComponentStatus(
                status="LOCAL_FALLBACK",
                active_provider="local_json_mirror",
                configured=True,
                detail=f"Graph sync fell back to local mirror ({sp_provider.last_error or 'SyncError'}).",
            )
    elif settings.sharepoint_partially_configured:
        sp_status = SystemComponentStatus(
            status="MISSING_CONFIG",
            active_provider="local_json_mirror",
            configured=False,
            detail="Incomplete SharePoint Graph env vars (requires Tenant, Client, Secret, Site, and List IDs).",
        )
    else:
        sp_detail = getattr(sp_provider, "sync_detail", "") or f"Using local historical_projects.json mirror ({sp_provider.record_count or 6} regional Shimizu benchmarks)."
        sp_status = SystemComponentStatus(
            status="LOCAL_FALLBACK",
            active_provider=sp_provider.source,
            configured=bool((settings.LOCAL_BENCHMARK_XLSX_PATH or "").strip()),
            detail=sp_detail,
        )

    # 2. LLM Provider (SEC05: only azure_openai, local_llm, or rule_engine)
    resolved_llm = resolve_llm_provider()
    if resolved_llm in ("azure_openai", "local_llm"):
        if resolved_llm == "azure_openai":
            llm_detail = (
                f"Live Azure OpenAI configured (deployment: {settings.AZURE_OPENAI_DEPLOYMENT}, "
                f"api-version: {settings.AZURE_OPENAI_API_VERSION})."
            )
        else:
            llm_detail = f"Local SLM configured ({settings.LOCAL_LLM_MODEL} @ {settings.LOCAL_LLM_BASE_URL})."
        llm_status = SystemComponentStatus(
            status="LIVE",
            active_provider=resolved_llm,
            configured=True,
            detail=llm_detail,
        )
    elif settings.LLM_PROVIDER in ("gemini", "openai"):
        llm_status = SystemComponentStatus(
            status="MISSING_CONFIG",
            active_provider="rule_engine",
            configured=False,
            detail=f"Public provider LLM_PROVIDER={settings.LLM_PROVIDER} is blocked by enterprise policy; using deterministic rule engine.",
        )
    elif settings.LLM_PROVIDER in ("azure_openai", "local_llm"):
        missing_hint = (
            "complete Azure OpenAI Endpoint/Key/Deployment"
            if settings.LLM_PROVIDER == "azure_openai"
            else "LOCAL_LLM_BASE_URL"
        )
        llm_status = SystemComponentStatus(
            status="MISSING_CONFIG",
            active_provider="rule_engine",
            configured=False,
            detail=f"LLM_PROVIDER={settings.LLM_PROVIDER} requested without {missing_hint}; using deterministic rule engine.",
        )
    else:
        llm_status = SystemComponentStatus(
            status="LOCAL_FALLBACK",
            active_provider="rule_engine",
            configured=False,
            detail="Deterministic construction engineering rule engine active (no external LLM key required).",
        )

    # 3. OCR / Vision (SEC05: Azure OpenAI Vision or Local Tesseract only; public Gemini/OpenAI blocked)
    if settings.azure_openai_configured:
        ocr_status = SystemComponentStatus(
            status="LIVE",
            active_provider="azure_openai_vision",
            configured=True,
            detail=f"Multimodal Vision AI active via Azure OpenAI ({settings.AZURE_OPENAI_DEPLOYMENT}) for scanned PDFs & CAD drawings.",
        )
    elif _tesseract_binary_available():
        ocr_status = SystemComponentStatus(
            status="LOCAL_FALLBACK",
            active_provider="local_tesseract",
            configured=False,
            detail="Local Tesseract OCR engine available for scanned PDFs.",
        )
    else:
        ocr_status = SystemComponentStatus(
            status="MISSING_CONFIG",
            active_provider="ocr_unavailable_fallback",
            configured=False,
            detail="Selectable text PDFs & DXF supported; scanned PDF OCR requires Azure OpenAI Vision or Tesseract.",
        )

    # 4. Auth Mode (SEC05: fail-closed when AUTH_MODE=entra)
    eff_auth = settings.effective_auth_mode
    if settings.entra_configured and eff_auth in ("entra", "hybrid"):
        auth_status = SystemComponentStatus(
            status="LIVE",
            active_provider="entra_oidc" if eff_auth == "entra" else "hybrid_entra_and_local",
            configured=True,
            detail=f"Microsoft Entra ID OIDC enabled (mode: {eff_auth}).",
        )
    elif settings.AUTH_MODE == "entra" and not settings.entra_configured:
        auth_status = SystemComponentStatus(
            status="MISSING_CONFIG",
            active_provider="entra_oidc",
            configured=False,
            detail="AUTH_MODE=entra requested without Entra Tenant/Client ID (fail-closed; local login disabled).",
        )
    else:
        auth_status = SystemComponentStatus(
            status="LOCAL_FALLBACK",
            active_provider="local_jwt_demo",
            configured=False,
            detail=f"Local JWT & demo persona switcher active (mode: {eff_auth}).",
        )

    # 5. Database Engine
    db_connected = False
    try:
        db.execute(text("SELECT 1"))
        db_connected = True
    except Exception:
        db_connected = False

    db_kind = engine_kind()
    if db_kind == "postgresql":
        db_status = SystemComponentStatus(
            status="LIVE" if db_connected else "MISSING_CONFIG",
            active_provider="postgresql",
            configured=True,
            connected=db_connected,
            detail="PostgreSQL connection pool active." if db_connected else "PostgreSQL connection check failed.",
        )
    else:
        db_status = SystemComponentStatus(
            status="LOCAL_FALLBACK",
            active_provider="sqlite",
            configured=True,
            connected=db_connected,
            detail="Local SQLite database active.",
        )

    components = {
        "sharepoint_graph": sp_status,
        "llm_provider": llm_status,
        "ocr_vision": ocr_status,
        "auth_mode": auth_status,
        "database_engine": db_status,
    }
    overall_mode = (
        "production"
        if all(c.status == "LIVE" for c in components.values())
        else "demo"
    )

    return SystemReadinessResponse(
        app_env=settings.APP_ENV,
        overall_mode=overall_mode,
        checked_at=datetime.now(timezone.utc),
        components=components,
        security={
            "jwt_secret_is_default": settings.jwt_secret_is_default,
            "cors_origins_count": len(settings.cors_origins),
            "ai_kill_switch_active": is_ai_kill_switch_active(),
            "ai_policy_mode": settings.AI_POLICY_MODE,
        },
    )


class AiKillSwitchRequest(BaseModel):
    enabled: bool


@router.post("/ai-kill-switch")
def toggle_ai_kill_switch(
    payload: AiKillSwitchRequest,
    pm_user: Annotated[User, Depends(require_pm_user)],
) -> dict[str, object]:
    active = set_ai_kill_switch(payload.enabled)
    return {
        "ai_kill_switch_active": active,
        "active_provider": resolve_llm_provider(),
    }


@router.post("/test-llm", response_model=LlmTestResponse)
def test_llm_endpoint(
    pm_user: Annotated[User, Depends(require_pm_user)],
) -> LlmTestResponse:
    return LlmTestResponse(**test_live_llm_connection())


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


@router.get("/metrics", response_model=SystemMetricsResponse)
def get_system_metrics(
    pm_user: Annotated[User, Depends(require_pm_user)],
    db: Annotated[Session, Depends(get_db)],
    window_hours: int = Query(default=24, ge=1, le=168),
) -> SystemMetricsResponse:
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=window_hours)

    projects = db.query(
        ProjectRun.created_at,
        ProjectRun.pipeline_stage,
        ProjectRun.ai_generation_seconds,
    ).all()
    projects_total = len(projects)
    projects_window = 0
    failed_projects_window = 0
    pipeline_secs: list[float] = []
    for created_at, stage, gen_s in projects:
        ts = _as_utc(created_at)
        if ts is not None and ts >= cutoff:
            projects_window += 1
            if stage == "FAILED":
                failed_projects_window += 1
            if gen_s is not None:
                pipeline_secs.append(float(gen_s))
    avg_pipeline_seconds = (
        round(sum(pipeline_secs) / len(pipeline_secs), 2) if pipeline_secs else None
    )

    chat_rows = (
        db.query(
            ChatMessage.created_at,
            ChatMessage.provider_used,
            ChatMessage.latency_ms,
            ChatMessage.tool_invoked,
        )
        .filter(ChatMessage.sender == "assistant")
        .all()
    )
    chat_turns_window = 0
    chat_by_provider: dict[str, int] = {}
    latencies: list[int] = []
    wbs_tool_invocations_window = 0
    for created_at, provider_used, latency_ms, tool_invoked in chat_rows:
        ts = _as_utc(created_at)
        if ts is None or ts < cutoff:
            continue
        chat_turns_window += 1
        prov = str(provider_used or "rule_engine")
        chat_by_provider[prov] = chat_by_provider.get(prov, 0) + 1
        if latency_ms is not None:
            latencies.append(int(latency_ms))
        if tool_invoked:
            wbs_tool_invocations_window += 1

    rule_hits = chat_by_provider.get("rule_engine", 0)
    fallback_rate_pct = (
        round((rule_hits / chat_turns_window) * 100.0, 1) if chat_turns_window > 0 else 0.0
    )
    avg_chat_latency_ms = (
        round(sum(latencies) / len(latencies), 1) if latencies else None
    )
    if latencies:
        lat_sorted = sorted(latencies)
        rank_idx = max(0, math.ceil(0.95 * len(lat_sorted)) - 1)
        p95_chat_latency_ms: int | None = int(lat_sorted[rank_idx])
    else:
        p95_chat_latency_ms = None

    outbox_counts: dict[str, int] = {
        "QUEUED": 0,
        "RUNNING": 0,
        "RETRY_WAIT": 0,
        "SUCCEEDED": 0,
        "DEAD": 0,
    }
    for (job_status,) in db.query(OutboxJob.status).all():
        key = str(job_status or "").upper()
        outbox_counts[key] = outbox_counts.get(key, 0) + 1

    return SystemMetricsResponse(
        window_hours=window_hours,
        checked_at=now,
        projects_total=projects_total,
        projects_window=projects_window,
        failed_projects_window=failed_projects_window,
        avg_pipeline_seconds=avg_pipeline_seconds,
        chat_turns_window=chat_turns_window,
        chat_by_provider=chat_by_provider,
        fallback_rate_pct=fallback_rate_pct,
        avg_chat_latency_ms=avg_chat_latency_ms,
        p95_chat_latency_ms=p95_chat_latency_ms,
        wbs_tool_invocations_window=wbs_tool_invocations_window,
        outbox_counts=outbox_counts,
        active_users_total=db.query(User).count(),
        pilot_feedback_count=db.query(PilotFeedback).count(),
    )

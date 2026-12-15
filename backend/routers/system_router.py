from __future__ import annotations

from datetime import datetime, timezone
import importlib.util
import shutil
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.auth import get_current_user, require_pm_user
from backend.config import settings
from backend.database import engine_kind, get_db
from backend.models import User
from backend.schemas import LlmTestResponse, SystemComponentStatus, SystemReadinessResponse
from backend.services.ai_engine import resolve_llm_provider, test_live_llm_connection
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

    # 2. LLM Provider
    resolved_llm = resolve_llm_provider()
    if resolved_llm in ("azure_openai", "local_llm", "gemini", "openai"):
        if resolved_llm == "azure_openai":
            llm_detail = (
                f"Live Azure OpenAI configured (deployment: {settings.AZURE_OPENAI_DEPLOYMENT}, "
                f"api-version: {settings.AZURE_OPENAI_API_VERSION})."
            )
        elif resolved_llm == "local_llm":
            llm_detail = f"Local SLM configured ({settings.LOCAL_LLM_MODEL} @ {settings.LOCAL_LLM_BASE_URL})."
        elif resolved_llm == "gemini":
            llm_detail = f"Live Gemini API configured ({settings.GEMINI_MODEL})."
        else:
            llm_detail = f"Live OpenAI API configured ({settings.OPENAI_MODEL})."
        llm_status = SystemComponentStatus(
            status="LIVE",
            active_provider=resolved_llm,
            configured=True,
            detail=llm_detail,
        )
    elif settings.LLM_PROVIDER in ("azure_openai", "local_llm", "gemini", "openai"):
        if settings.LLM_PROVIDER == "azure_openai":
            missing_hint = "complete Azure OpenAI Endpoint/Key/Deployment"
        elif settings.LLM_PROVIDER == "local_llm":
            missing_hint = "LOCAL_LLM_BASE_URL"
        else:
            missing_hint = "API key"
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

    # 3. OCR / Vision
    if settings.azure_openai_configured:
        ocr_status = SystemComponentStatus(
            status="LIVE",
            active_provider="azure_openai_vision",
            configured=True,
            detail=f"Multimodal Vision AI active via Azure OpenAI ({settings.AZURE_OPENAI_DEPLOYMENT}) for scanned PDFs & CAD drawings.",
        )
    elif settings.GEMINI_API_KEY:
        ocr_status = SystemComponentStatus(
            status="LIVE",
            active_provider="gemini_vision",
            configured=True,
            detail=f"Multimodal Vision AI active via {settings.GEMINI_MODEL} for scanned PDFs & CAD drawings.",
        )
    elif settings.OPENAI_API_KEY:
        ocr_status = SystemComponentStatus(
            status="LIVE",
            active_provider="openai_vision",
            configured=True,
            detail=f"Multimodal Vision AI active via {settings.OPENAI_MODEL} for scanned PDFs & CAD drawings.",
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
            detail="Selectable text PDFs & DXF supported; scanned PDF OCR requires Vision API key or Tesseract.",
        )

    # 4. Auth Mode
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
            active_provider="local_jwt_demo",
            configured=False,
            detail="AUTH_MODE=entra requested but Entra Tenant/Client ID missing; running in hybrid fallback.",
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
        },
    )


@router.post("/test-llm", response_model=LlmTestResponse)
def test_llm_endpoint(
    pm_user: Annotated[User, Depends(require_pm_user)],
) -> LlmTestResponse:
    return LlmTestResponse(**test_live_llm_connection())

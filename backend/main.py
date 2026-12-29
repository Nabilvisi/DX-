from __future__ import annotations

from contextlib import asynccontextmanager
import logging
from pathlib import Path
import threading

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.auth import seed_demo_users
from backend.config import PLANIE_ROOT, SAMPLE_DATA_DIR, settings
from backend.database import Base, SessionLocal, engine
from backend.routers import auth_router, benchmarks_router, chat_router, formulas_router, pilot_router, projects_router, rates_router, system_router
from backend.security import MaxBodySizeMiddleware, SecurityHeadersMiddleware
from sqlalchemy import inspect as sa_inspect, text
from backend.services.ai_engine import get_active_ai_provider
from backend.services.boq_engine import seed_default_formulas
from backend.services.file_parser import ensure_sample_spec_pdf
from backend.services.sharepoint_provider import get_sharepoint_provider

logger = logging.getLogger("planie.main")


def _ensure_boq_columns(target_engine) -> None:
    """Idempotently add newly introduced BOQ/Preliminaries columns on existing dev SQLite DBs."""
    inspector = sa_inspect(target_engine)
    table_names = set(inspector.get_table_names())
    alter_stmts: list[str] = []

    if "project_runs" in table_names:
        pr_cols = {c["name"] for c in inspector.get_columns("project_runs")}
        if "boq_version" not in pr_cols:
            alter_stmts.append(
                "ALTER TABLE project_runs ADD COLUMN boq_version INTEGER NOT NULL DEFAULT 0"
            )
        if "boq_params_json" not in pr_cols:
            alter_stmts.append(
                "ALTER TABLE project_runs ADD COLUMN boq_params_json TEXT NOT NULL DEFAULT '{}'"
            )

    if "boq_items" in table_names:
        bi_cols = {c["name"] for c in inspector.get_columns("boq_items")}
        required_cols = [
            ("section_code", "VARCHAR(24) NOT NULL DEFAULT ''"),
            ("currency", "VARCHAR(8) NOT NULL DEFAULT 'USD'"),
            ("unit_rate_native", "FLOAT NOT NULL DEFAULT 0"),
            ("total_cost_idr", "FLOAT NOT NULL DEFAULT 0"),
            ("opt_quantity", "FLOAT"),
            ("total_cost_opt_usd", "FLOAT NOT NULL DEFAULT 0"),
            ("total_cost_opt_idr", "FLOAT NOT NULL DEFAULT 0"),
            ("schedule_start_month", "FLOAT"),
            ("schedule_end_month", "FLOAT"),
            ("monthly_allocations_json", "TEXT NOT NULL DEFAULT '{}'"),
        ]
        for col_name, col_ddl in required_cols:
            if col_name not in bi_cols:
                alter_stmts.append(
                    f"ALTER TABLE boq_items ADD COLUMN {col_name} {col_ddl}"
                )

    if "chat_messages" in table_names:
        cm_cols = {c["name"] for c in inspector.get_columns("chat_messages")}
        for col_name, col_ddl in [
            ("model_name", "VARCHAR(120)"),
            ("tool_invoked", "VARCHAR(80)"),
            ("token_usage_json", "TEXT NOT NULL DEFAULT '{}'"),
        ]:
            if col_name not in cm_cols:
                alter_stmts.append(
                    f"ALTER TABLE chat_messages ADD COLUMN {col_name} {col_ddl}"
                )

    if alter_stmts:
        with target_engine.begin() as conn:
            for stmt in alter_stmts:
                conn.execute(text(stmt))


@asynccontextmanager
async def lifespan(app: FastAPI):
    if (settings.APP_ENV.lower() == "production" or settings.AUTH_MODE == "entra") and (
        settings.jwt_secret_is_default or len(settings.JWT_SECRET) < 32
    ):
        raise RuntimeError(
            "Refusing startup: JWT_SECRET must be non-default and at least 32 characters when APP_ENV=production or AUTH_MODE=entra."
        )
    if settings.AUTH_MODE == "entra" and not settings.entra_configured:
        raise RuntimeError(
            "Refusing startup: AUTH_MODE=entra requires ENTRA_TENANT_ID and ENTRA_CLIENT_ID."
        )
    if (
        settings.APP_ENV.lower() == "production"
        and settings.WEB_CONCURRENCY > 1
        and not (settings.REDIS_URL or "").strip()
    ):
        raise RuntimeError(
            "Refusing startup: APP_ENV=production with WEB_CONCURRENCY > 1 requires REDIS_URL."
        )

    if settings.DB_AUTO_CREATE:
        Base.metadata.create_all(bind=engine)
        try:
            _ensure_boq_columns(engine)
        except Exception as exc:
            logger.warning("boq_schema_upgrade_skipped", extra={"error_class": type(exc).__name__})

    db = SessionLocal()
    try:
        seed_demo_users(db)
        seed_default_formulas(db)
    except Exception as exc:
        logger.warning("seed_startup_skipped", extra={"error_class": type(exc).__name__})
    finally:
        db.close()

    try:
        ensure_sample_spec_pdf(SAMPLE_DATA_DIR / "commercial_tower_specs.pdf")
    except Exception:
        pass

    try:
        provider = get_sharepoint_provider()
        threading.Thread(target=provider.warm_up, daemon=True).start()
    except Exception:
        pass

    yield

    await chat_router.aclose_chat_http_client()


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    lifespan=lifespan,
)

app.add_middleware(MaxBodySizeMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition", "X-Total-Count"],
)
app.add_middleware(SecurityHeadersMiddleware)

app.include_router(auth_router.router)
app.include_router(benchmarks_router.router)
app.include_router(formulas_router.router)
app.include_router(rates_router.router)
app.include_router(projects_router.router)
app.include_router(chat_router.router)
app.include_router(system_router.router)
app.include_router(pilot_router.router)


@app.get("/api/health")
def health_check() -> dict[str, object]:
    return {
        "status": "ok",
        "app": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "env": settings.APP_ENV,
        "ai_provider": get_active_ai_provider(),
        "sharepoint_connector": get_sharepoint_provider().get_repository_metadata().get("connector_mode"),
    }


def mount_frontend_dist(target_app: FastAPI, dist_dir: Path | None = None) -> bool:
    """Mount built React SPA assets & fallback when SERVE_FRONTEND_DIST=true and frontend/dist exists."""
    if not settings.SERVE_FRONTEND_DIST:
        return False
    resolved_dir = (dist_dir or (PLANIE_ROOT / "frontend" / "dist")).resolve()
    index_file = resolved_dir / "index.html"
    if not index_file.is_file():
        logger.warning("serve_frontend_dist_missing_index", extra={"dist_dir": str(resolved_dir)})
        return False

    assets_dir = resolved_dir / "assets"
    if assets_dir.is_dir() and not any(
        getattr(r, "path", None) == "/assets" for r in target_app.routes
    ):
        target_app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")

    if not any(getattr(r, "path", None) == "/{full_path:path}" for r in target_app.routes):
        @target_app.get("/{full_path:path}", include_in_schema=False)
        def serve_spa(full_path: str) -> FileResponse:
            clean = (full_path or "").lstrip("/")
            if clean == "api" or clean.startswith("api/"):
                raise HTTPException(status_code=404, detail="Not Found")
            if clean:
                candidate = (resolved_dir / clean).resolve()
                try:
                    candidate.relative_to(resolved_dir)
                except ValueError as exc:
                    raise HTTPException(status_code=404, detail="Not Found") from exc
                if candidate.is_file():
                    return FileResponse(str(candidate))
            return FileResponse(str(index_file))

    return True


mount_frontend_dist(app)


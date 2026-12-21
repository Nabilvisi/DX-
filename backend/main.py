from __future__ import annotations

from contextlib import asynccontextmanager
import logging
import threading

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.auth import seed_demo_users
from backend.config import SAMPLE_DATA_DIR, settings
from backend.database import Base, SessionLocal, engine
from backend.routers import auth_router, benchmarks_router, chat_router, pilot_router, projects_router, system_router
from backend.security import MaxBodySizeMiddleware, SecurityHeadersMiddleware
from backend.services.ai_engine import get_active_ai_provider
from backend.services.file_parser import ensure_sample_spec_pdf
from backend.services.sharepoint_provider import get_sharepoint_provider

logger = logging.getLogger("planie.main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    if (settings.APP_ENV.lower() == "production" or settings.AUTH_MODE == "entra") and settings.jwt_secret_is_default:
        raise RuntimeError(
            "Refusing startup: default JWT_SECRET is not permitted when APP_ENV=production or AUTH_MODE=entra."
        )
    if settings.AUTH_MODE == "entra" and not settings.entra_configured:
        raise RuntimeError(
            "Refusing startup: AUTH_MODE=entra requires ENTRA_TENANT_ID and ENTRA_CLIENT_ID."
        )

    if settings.DB_AUTO_CREATE:
        Base.metadata.create_all(bind=engine)

    db = SessionLocal()
    try:
        seed_demo_users(db)
    except Exception as exc:
        logger.warning("seed_demo_users_skipped", extra={"error_class": type(exc).__name__})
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

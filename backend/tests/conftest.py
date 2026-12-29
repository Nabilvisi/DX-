from __future__ import annotations

from collections.abc import Generator
import os
from pathlib import Path
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker

import backend.config as config_mod
import backend.database as database_mod
from backend.auth import reset_entra_cache, seed_demo_users
from backend.config import settings
from backend.database import Base, build_engine, get_db
import backend.main as main_mod
from backend.main import app
import backend.routers.projects_router as projects_router_mod
from backend.security import rate_limiter, shared_cache
from backend.services.ai_engine import set_ai_kill_switch
from backend.services.sharepoint_provider import reset_sharepoint_provider
import backend.workers.runner as worker_runner_mod


@pytest.fixture(autouse=True)
def _reset_v2_caches(monkeypatch: pytest.MonkeyPatch) -> Generator[None, None, None]:
    monkeypatch.setattr(settings, "LLM_PROVIDER", "auto")
    monkeypatch.setattr(settings, "AI_POLICY_MODE", "local_only")
    monkeypatch.setattr(settings, "AI_KILL_SWITCH", False)
    monkeypatch.setattr(settings, "AZURE_OPENAI_ENDPOINT", None)
    monkeypatch.setattr(settings, "AZURE_OPENAI_API_KEY", None)
    monkeypatch.setattr(settings, "AZURE_OPENAI_DEPLOYMENT", None)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", None)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", None)
    monkeypatch.setattr(settings, "LOCAL_LLM_BASE_URL", "")
    monkeypatch.setattr(settings, "AUTO_LOCAL_SESSION", True)
    monkeypatch.setattr(settings, "AUTH_MODE", "hybrid")
    monkeypatch.setattr(settings, "REDIS_URL", "")
    monkeypatch.setattr(settings, "WEB_CONCURRENCY", 1)
    monkeypatch.setattr(settings, "OUTBOX_SYNC_FALLBACK", True)
    monkeypatch.setattr(settings, "AI_CHAT_CACHE_TTL_SECONDS", 0)
    monkeypatch.setattr(settings, "LLM_SMART_TOOL_GATING", False)
    monkeypatch.setattr(settings, "LOCAL_BENCHMARK_XLSX_PATH", "")
    from backend.routers.chat_router import reset_chat_http_client

    reset_chat_http_client()
    set_ai_kill_switch(False)
    rate_limiter.set_redis_client(None)
    shared_cache.set_redis_client(None)
    rate_limiter.reset()
    shared_cache.reset()
    reset_sharepoint_provider()
    reset_entra_cache()
    yield
    reset_chat_http_client()
    set_ai_kill_switch(False)
    rate_limiter.set_redis_client(None)
    shared_cache.set_redis_client(None)
    rate_limiter.reset()
    shared_cache.reset()
    reset_sharepoint_provider()
    reset_entra_cache()


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[TestClient, None, None]:
    test_db_url = (os.getenv("TEST_DATABASE_URL") or "").strip()
    is_postgres = test_db_url.lower().startswith("postgresql")

    if is_postgres:
        test_engine = build_engine(test_db_url)
        Base.metadata.create_all(bind=test_engine)
        table_names = ", ".join(f'"{t.name}"' for t in reversed(Base.metadata.sorted_tables))
        if table_names:
            with test_engine.begin() as conn:
                conn.execute(text(f"TRUNCATE TABLE {table_names} RESTART IDENTITY CASCADE"))
    else:
        test_db_path = tmp_path / "test_planie.db"
        test_engine = create_engine(
            f"sqlite:///{test_db_path.as_posix()}",
            connect_args={"check_same_thread": False},
            future=True,
        )

        @event.listens_for(test_engine, "connect")
        def _set_sqlite_pragma(dbapi_connection, _connection_record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        Base.metadata.create_all(bind=test_engine)

    TestingSessionLocal = sessionmaker(bind=test_engine, autoflush=False, autocommit=False, expire_on_commit=False)

    db = TestingSessionLocal()
    try:
        seed_demo_users(db)
    finally:
        db.close()

    test_uploads = tmp_path / "uploads"
    test_uploads.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(config_mod, "UPLOADS_DIR", test_uploads)
    monkeypatch.setattr(projects_router_mod, "UPLOADS_DIR", test_uploads)
    monkeypatch.setattr(worker_runner_mod, "UPLOADS_DIR", test_uploads)
    monkeypatch.setattr(settings, "DB_AUTO_CREATE", False)
    monkeypatch.setattr(main_mod, "engine", test_engine)
    monkeypatch.setattr(main_mod, "SessionLocal", TestingSessionLocal)
    monkeypatch.setattr(database_mod, "engine", test_engine)
    monkeypatch.setattr(database_mod, "SessionLocal", TestingSessionLocal)

    def override_get_db():
        s = TestingSessionLocal()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as tc:
        yield tc
    app.dependency_overrides.clear()
    test_engine.dispose()


def _login_headers(client: TestClient, email: str) -> dict[str, str]:
    resp = client.post("/api/auth/login", json={"email": email, "password": "planie2026"})
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def pm_headers(client: TestClient) -> dict[str, str]:
    return _login_headers(client, "pm@shimizu-dx.com")


@pytest.fixture()
def cm_headers(client: TestClient) -> dict[str, str]:
    return _login_headers(client, "cm@shimizu-dx.com")


@pytest.fixture()
def proc_headers(client: TestClient) -> dict[str, str]:
    return _login_headers(client, "procurement@shimizu-dx.com")

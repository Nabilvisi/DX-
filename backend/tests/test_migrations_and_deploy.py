from __future__ import annotations

import os
from pathlib import Path
import re
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
import pytest
from sqlalchemy import create_engine, text
import yaml

from backend.config import BACKEND_DIR, PLANIE_ROOT, Settings
from backend.database import Base
import backend.models  # noqa: F401


def test_alembic_upgrade_matches_sqlalchemy_metadata(tmp_path: Path) -> None:
    db_file = tmp_path / "alembic_clean.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")

    eng = create_engine(db_url)
    try:
        with eng.connect() as conn:
            mc = MigrationContext.configure(conn, opts={"compare_type": False})
            diffs = compare_metadata(mc, Base.metadata)
            assert diffs == [], f"Unexpected Alembic schema drift: {diffs}"
    finally:
        eng.dispose()


def _with_pg_search_path(db_url: str, schema: str) -> str:
    parsed = urlparse(db_url)
    query_items = [(k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True) if k != "options"]
    query_items.append(("options", f"-csearch_path={schema}"))
    return urlunparse(parsed._replace(query=urlencode(query_items)))


def test_alembic_upgrade_matches_sqlalchemy_metadata_postgres() -> None:
    pg_url = (os.getenv("TEST_DATABASE_URL") or "").strip()
    if not pg_url.lower().startswith("postgresql"):
        pytest.skip("TEST_DATABASE_URL not set to a PostgreSQL DSN")

    schema_name = "alembic_parity_check"
    admin_eng = create_engine(pg_url)
    try:
        with admin_eng.begin() as conn:
            conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
            conn.execute(text(f'CREATE SCHEMA "{schema_name}"'))
    finally:
        admin_eng.dispose()

    scoped_url = _with_pg_search_path(pg_url, schema_name)
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", scoped_url.replace("%", "%%"))
    command.upgrade(cfg, "head")

    scoped_eng = create_engine(scoped_url)
    try:
        with scoped_eng.connect() as conn:
            mc = MigrationContext.configure(
                conn,
                opts={"compare_type": False, "include_schemas": False},
            )
            diffs = compare_metadata(mc, Base.metadata)
            assert diffs == [], f"Unexpected PostgreSQL Alembic schema drift: {diffs}"

        # Verify clean downgrade -> re-upgrade cycle on PostgreSQL 16
        command.downgrade(cfg, "base")
        command.upgrade(cfg, "head")
    finally:
        scoped_eng.dispose()
        cleanup_eng = create_engine(pg_url)
        try:
            with cleanup_eng.begin() as conn:
                conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
        finally:
            cleanup_eng.dispose()


def test_docker_compose_and_env_examples_complete() -> None:
    compose_path = PLANIE_ROOT / "docker-compose.yml"
    compose_data = yaml.safe_load(compose_path.read_text(encoding="utf-8"))
    services = compose_data["services"]
    assert {"db", "backend", "frontend"}.issubset(services.keys())
    assert "healthcheck" in services["backend"]

    root_env_text = (PLANIE_ROOT / ".env.example").read_text(encoding="utf-8")
    compose_raw = compose_path.read_text(encoding="utf-8")
    for var_name in set(re.findall(r"\$\{([A-Z0-9_]+)\}", compose_raw)):
        assert f"{var_name}=" in root_env_text, f"Missing {var_name} in root .env.example"

    blocked_legacy_ai_fields = {"GEMINI_API_KEY", "GEMINI_MODEL", "OPENAI_API_KEY", "OPENAI_MODEL"}
    backend_env_text = (BACKEND_DIR / ".env.example").read_text(encoding="utf-8")
    backend_env_keys = {
        line.split("=", 1)[0].strip()
        for line in backend_env_text.splitlines()
        if "=" in line and not line.lstrip().startswith("#")
    }
    for field_name in Settings.model_fields:
        if field_name in blocked_legacy_ai_fields:
            assert field_name not in backend_env_keys, f"Blocked public AI key {field_name} must not appear in backend/.env.example"
            continue
        assert field_name in backend_env_keys, f"Missing {field_name} in backend/.env.example"

    gitignore_text = (PLANIE_ROOT / ".gitignore").read_text(encoding="utf-8")
    assert ".env" in gitignore_text

    # Validate isolated 6-service production Compose topology and Nginx SSE config
    prod_path = PLANIE_ROOT / "docker-compose.prod.yml"
    assert prod_path.exists()
    prod_raw = prod_path.read_text(encoding="utf-8")
    prod_data = yaml.safe_load(prod_raw)
    prod_services = prod_data["services"]
    expected_services = {"db", "redis", "ai_engine", "backend", "worker", "frontend"}
    assert expected_services.issubset(prod_services.keys())
    assert prod_services["db"]["image"] == "pgvector/pgvector:pg16"
    assert prod_services["redis"]["image"] == "redis:7-alpine"
    assert prod_services["ai_engine"]["image"] == "ollama/ollama:latest"
    assert "backend.workers.runner" in " ".join(prod_services["worker"]["entrypoint"])
    assert prod_data["networks"]["planie_internal"]["internal"] is True
    for svc_name in ("db", "redis", "ai_engine", "backend", "worker"):
        assert not prod_services[svc_name].get("ports"), f"{svc_name} must not expose host ports"
        assert not services[svc_name].get("ports"), f"dev {svc_name} must not expose host ports"
    for var_name in set(re.findall(r"\$\{([A-Z0-9_]+)\}", prod_raw)):
        assert f"{var_name}=" in root_env_text, f"Missing {var_name} in root .env.example"
    assert "POSTGRES_PASSWORD: ${POSTGRES_PASSWORD}" in prod_raw

    nginx_conf = (PLANIE_ROOT / "frontend" / "nginx.conf").read_text(encoding="utf-8")
    assert "chat/stream" in nginx_conf
    assert "proxy_buffering off;" in nginx_conf
    assert "proxy_cache off;" in nginx_conf
    assert "proxy_read_timeout 300s;" in nginx_conf


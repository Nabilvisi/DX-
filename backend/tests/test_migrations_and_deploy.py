from __future__ import annotations

from pathlib import Path
import re

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from sqlalchemy import create_engine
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

    backend_env_text = (BACKEND_DIR / ".env.example").read_text(encoding="utf-8")
    for field_name in Settings.model_fields:
        assert f"{field_name}=" in backend_env_text, f"Missing {field_name} in backend/.env.example"

    gitignore_text = (PLANIE_ROOT / ".gitignore").read_text(encoding="utf-8")
    assert ".env" in gitignore_text

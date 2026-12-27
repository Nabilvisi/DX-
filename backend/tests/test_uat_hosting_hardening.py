from __future__ import annotations

import os
from pathlib import Path
import re

from fastapi.testclient import TestClient
import pytest
import yaml

from backend.auth import list_demo_accounts, seed_demo_users, verify_password
from backend.config import PLANIE_ROOT, Settings, settings
from backend.database import get_db
from backend.models import User
from backend.scripts.provision_uat_users import (
    generate_batch_rows,
    load_rows_from_csv,
    provision_users,
)
from backend.security import rate_limiter


def test_cidr_trusted_proxy_and_cf_connecting_ip_rate_limiting(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rate_limiter.reset()
    monkeypatch.setattr(settings, "RATE_LIMIT_LOGIN_PER_MINUTE", 2)

    # 1. Exact non-IP host 'testclient' and CIDR subnet matching
    monkeypatch.setattr(settings, "TRUSTED_PROXY_IPS", "172.16.0.0/12,10.0.0.0/8,127.0.0.1")
    assert settings.is_trusted_proxy("172.18.0.5") is True
    assert settings.is_trusted_proxy("10.2.3.4") is True
    assert settings.is_trusted_proxy("127.0.0.1") is True
    assert settings.is_trusted_proxy("198.51.100.25") is False
    assert settings.is_trusted_proxy("testclient") is False

    # Untrusted host cannot spoof CF-Connecting-IP or X-Forwarded-For
    statuses_untrusted = [
        client.post(
            "/api/auth/login",
            headers={"CF-Connecting-IP": f"203.0.113.{i}", "X-Forwarded-For": f"198.51.100.{i}"},
            json={"email": "nobody@shimizu-dx.com", "password": "wrong"},
        ).status_code
        for i in range(1, 4)
    ]
    assert statuses_untrusted == [401, 401, 429]

    # Trusted proxy separates distinct testers via CF-Connecting-IP (no shared-IP 429 collision)
    rate_limiter.reset()
    monkeypatch.setattr(settings, "TRUSTED_PROXY_IPS", "testclient,172.16.0.0/12")
    r_user_a_1 = client.post(
        "/api/auth/login",
        headers={"CF-Connecting-IP": "203.0.113.10"},
        json={"email": "nobody@shimizu-dx.com", "password": "wrong"},
    )
    r_user_a_2 = client.post(
        "/api/auth/login",
        headers={"CF-Connecting-IP": "203.0.113.10"},
        json={"email": "nobody@shimizu-dx.com", "password": "wrong"},
    )
    r_user_a_3 = client.post(
        "/api/auth/login",
        headers={"CF-Connecting-IP": "203.0.113.10"},
        json={"email": "nobody@shimizu-dx.com", "password": "wrong"},
    )
    r_user_b_1 = client.post(
        "/api/auth/login",
        headers={"CF-Connecting-IP": "203.0.113.20"},
        json={"email": "nobody@shimizu-dx.com", "password": "wrong"},
    )
    assert [r_user_a_1.status_code, r_user_a_2.status_code, r_user_a_3.status_code] == [401, 401, 429]
    assert r_user_b_1.status_code == 401


def test_demo_accounts_disabled_by_default_in_production_and_overridable(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Blank string env var parses cleanly to None
    blank = Settings(DEMO_ACCOUNTS_ENABLED="", APP_ENV="production", AUTH_MODE="local", JWT_SECRET="x" * 40)
    assert blank.DEMO_ACCOUNTS_ENABLED is None
    assert blank.demo_accounts_active is False

    # Production default hides demo accounts
    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "AUTH_MODE", "local")
    monkeypatch.setattr(settings, "DEMO_ACCOUNTS_ENABLED", None)
    assert settings.demo_accounts_active is False
    assert list_demo_accounts() == []
    cfg_prod = client.get("/api/auth/config")
    assert cfg_prod.status_code == 200
    assert cfg_prod.json()["demo_accounts_enabled"] is False
    assert client.get("/api/auth/demo-accounts").json() == []

    # Explicit override re-enables demo accounts when desired for internal dry run
    monkeypatch.setattr(settings, "DEMO_ACCOUNTS_ENABLED", True)
    assert settings.demo_accounts_active is True
    assert client.get("/api/auth/config").json()["demo_accounts_enabled"] is True
    assert len(client.get("/api/auth/demo-accounts").json()) == 3

    # Entra mode ALWAYS disables demo accounts even if override is True
    monkeypatch.setattr(settings, "AUTH_MODE", "entra")
    monkeypatch.setattr(settings, "ENTRA_TENANT_ID", "tenant-id")
    monkeypatch.setattr(settings, "ENTRA_CLIENT_ID", "client-id")
    assert settings.demo_accounts_active is False

    # seed_demo_users is a no-op when demo_accounts_active is False
    db_gen = client.app.dependency_overrides[get_db]()
    db = next(db_gen)
    try:
        before_count = db.query(User).count()
        seed_demo_users(db)
        assert db.query(User).count() == before_count
    finally:
        try:
            next(db_gen)
        except StopIteration:
            pass


def test_provision_uat_users_bulk_idempotent_and_rotation(
    client: TestClient,
    tmp_path: Path,
) -> None:
    db_gen = client.app.dependency_overrides[get_db]()
    db = next(db_gen)
    try:
        batch = generate_batch_rows(6, domain="uat-test.local")
        assert len(batch) == 6
        assert {r["role"] for r in batch} == {"pm", "cm", "procurement"}

        # First run creates all 6 users with strong unique random passwords
        summary1, issued1 = provision_users(db, batch)
        assert summary1 == {"created": 6, "updated": 0, "skipped": 0}
        assert len(issued1) == 6
        assert len({i["password"] for i in issued1}) == 6
        first_pw = {i["email"]: i["password"] for i in issued1}

        for item in issued1:
            u = db.query(User).filter(User.email == item["email"]).first()
            assert u is not None
            assert len(item["password"]) >= 14
            assert verify_password(item["password"], u.password_hash)

        # Re-run without --rotate-passwords is idempotent and issues no passwords
        summary2, issued2 = provision_users(db, batch)
        assert summary2 == {"created": 0, "updated": 0, "skipped": 6}
        assert issued2 == []

        # Re-run with rotate_passwords rotates every password
        summary3, issued3 = provision_users(db, batch, rotate_passwords=True)
        assert summary3 == {"created": 0, "updated": 6, "skipped": 0}
        for item in issued3:
            assert item["password"] != first_pw[item["email"]]
            u = db.query(User).filter(User.email == item["email"]).first()
            assert u is not None and verify_password(item["password"], u.password_hash)

        # Invalid role fails closed
        bad_csv = tmp_path / "bad.csv"
        bad_csv.write_text("email,full_name,role,department\nbad@uat.local,Bad User,superadmin,Eng\n", encoding="utf-8")
        with pytest.raises(ValueError, match="invalid role"):
            load_rows_from_csv(bad_csv)
    finally:
        try:
            next(db_gen)
        except StopIteration:
            pass


def test_uat_compose_overlays_and_nginx_security_contract() -> None:
    uat_raw = (PLANIE_ROOT / "docker-compose.uat.yml").read_text(encoding="utf-8")
    gpu_raw = (PLANIE_ROOT / "docker-compose.uat.gpu.yml").read_text(encoding="utf-8")
    root_env = (PLANIE_ROOT / ".env.example").read_text(encoding="utf-8")
    backend_env = (PLANIE_ROOT / "backend" / ".env.example").read_text(encoding="utf-8")
    nginx_conf = (PLANIE_ROOT / "frontend" / "nginx.conf").read_text(encoding="utf-8")

    # Handle Compose !override YAML tag cleanly during safe parsing
    class _ComposeLoader(yaml.SafeLoader):
        pass

    _ComposeLoader.add_constructor("!override", lambda loader, node: loader.construct_sequence(node))
    uat_data = yaml.load(uat_raw, Loader=_ComposeLoader)
    gpu_data = yaml.safe_load(gpu_raw)

    svcs = uat_data["services"]
    assert svcs["frontend"]["ports"] == ["127.0.0.1:8080:80"]
    assert svcs["cloudflared"]["networks"] == ["planie_ingress"]
    assert "cloudflare" in svcs["cloudflared"]["profiles"]
    assert "http2" in svcs["cloudflared"]["command"]
    assert svcs["backend"]["environment"]["AI_POLICY_MODE"] == "local_only"
    assert svcs["backend"]["environment"]["AUTO_LOCAL_SESSION"] == "false"
    assert "172.16.0.0/12" in svcs["backend"]["environment"]["TRUSTED_PROXY_IPS"]
    assert "gpu" in gpu_data["services"]["ai_engine"]["deploy"]["resources"]["reservations"]["devices"][0]["capabilities"]

    # Every referenced env var in docker-compose.uat.yml exists in both .env.example files
    for var_name in set(re.findall(r"\$\{([A-Z0-9_]+)(?::-[^}]*)?\}", uat_raw)):
        assert f"{var_name}=" in root_env, f"Missing {var_name} in .env.example"
        assert f"{var_name}=" in backend_env, f"Missing {var_name} in backend/.env.example"

    # Nginx forwards CF-Connecting-IP in both SSE and /api/ blocks
    assert nginx_conf.count("proxy_set_header CF-Connecting-IP $http_cf_connecting_ip;") >= 2
    assert os.access(PLANIE_ROOT / "scripts" / "deploy_uat_vm.sh", os.R_OK)
    assert (PLANIE_ROOT / "docs" / "UAT_CLOUDFLARE_VM_GUIDE.md").is_file()

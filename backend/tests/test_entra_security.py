from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
import jwt

from backend.auth import entra_verifier
from backend.config import settings


def _generate_rsa_key_and_jwk(kid: str = "test-kid-1"):
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private_key.public_key()))
    public_jwk["kid"] = kid
    public_jwk["use"] = "sig"
    public_jwk["alg"] = "RS256"
    return private_key, public_jwk


def _sign_entra_token(
    private_key,
    *,
    kid: str = "test-kid-1",
    tenant_id: str = "shimizu-tenant",
    audience: str = "api://planie-client",
    roles: list[str] | None = None,
    email: str = "engineer@shimizu-id.com",
    oid: str = "oid-user-01",
) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "aud": audience,
        "iss": f"https://login.microsoftonline.com/{tenant_id}/v2.0",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=1)).timestamp()),
        "oid": oid,
        "sub": oid,
        "name": "Shimizu SSO Engineer",
        "preferred_username": email,
        "roles": roles or [],
    }
    return jwt.encode(payload, private_key, algorithm="RS256", headers={"kid": kid})


def test_entra_oidc_session_provisioning_and_rbac(
    client: TestClient,
    pm_headers: dict[str, str],
    monkeypatch,
) -> None:
    priv_key, pub_jwk = _generate_rsa_key_and_jwk()
    monkeypatch.setattr(settings, "ENTRA_TENANT_ID", "shimizu-tenant")
    monkeypatch.setattr(settings, "ENTRA_CLIENT_ID", "planie-client")
    monkeypatch.setattr(settings, "ENTRA_AUDIENCE", "api://planie-client")
    monkeypatch.setattr(
        settings,
        "ENTRA_ROLE_MAP_JSON",
        '{"PLANIE.PM":"pm","PLANIE.CM":"cm","PLANIE.Procurement":"procurement"}',
    )
    monkeypatch.setattr(entra_verifier, "_fetch_jwks", lambda: [pub_jwk])

    # Create a project first as local PM
    proj_id = client.post(
        "/api/projects",
        headers=pm_headers,
        data={"title": "SSO Test Tower", "use_sample": "true", "sync_pipeline": "true"},
    ).json()["id"]

    # 1. Exchange Entra RS256 token via /api/auth/entra/session
    pm_rs256 = _sign_entra_token(priv_key, roles=["PLANIE.PM"], email="sso.pm@shimizu.com", oid="oid-pm-1")
    sess_resp = client.post(
        "/api/auth/entra/session",
        headers={"Authorization": f"Bearer {pm_rs256}"},
    )
    assert sess_resp.status_code == 200, sess_resp.text
    sess_body = sess_resp.json()
    assert sess_body["user"]["role"] == "pm"
    assert sess_body["user"]["auth_provider"] == "entra"

    # 2. Direct RS256 Bearer token on /api/auth/me
    me_resp = client.get("/api/auth/me", headers={"Authorization": f"Bearer {pm_rs256}"})
    assert me_resp.status_code == 200
    assert me_resp.json()["email"] == "sso.pm@shimizu.com"

    # 3. Wrong audience -> 401
    bad_aud = _sign_entra_token(priv_key, audience="api://wrong-app", roles=["PLANIE.PM"])
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {bad_aud}"}).status_code == 401

    # 4. No mapped role -> 403
    no_role = _sign_entra_token(priv_key, roles=["Unknown.Role"])
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {no_role}"}).status_code == 403

    # 5. CM Entra token blocked from PATCH /tasks -> 403
    cm_rs256 = _sign_entra_token(priv_key, roles=["PLANIE.CM"], email="sso.cm@shimizu.com", oid="oid-cm-1")
    cm_patch = client.patch(
        f"/api/projects/{proj_id}/tasks",
        headers={"Authorization": f"Bearer {cm_rs256}"},
        json={
            "tasks": [
                {
                    "wbs_code": "1",
                    "task_name": "Piling",
                    "work_package": "Substructure",
                    "start_week": 1,
                    "duration_weeks": 4.0,
                    "weight_pct": 100.0,
                    "percent_complete": 0.0,
                }
            ]
        },
    )
    assert cm_patch.status_code == 403

    # 6. AUTH_MODE=entra disables demo accounts & local login
    monkeypatch.setattr(settings, "AUTH_MODE", "entra")
    assert client.get("/api/auth/demo-accounts").json() == []
    local_attempt = client.post(
        "/api/auth/login",
        json={"email": "pm@shimizu-dx.com", "password": "planie2026"},
    )
    assert local_attempt.status_code == 403


def test_cors_security_headers_and_login_rate_limit(client: TestClient, monkeypatch) -> None:
    # Security headers & strict CORS
    bad_origin = client.options(
        "/api/auth/config",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
    )
    assert "access-control-allow-origin" not in {k.lower() for k in bad_origin.headers.keys()}

    good_origin = client.options(
        "/api/auth/config",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"},
    )
    assert good_origin.headers.get("access-control-allow-origin") == "http://localhost:5173"
    assert good_origin.headers.get("x-content-type-options") == "nosniff"
    assert good_origin.headers.get("x-frame-options") == "DENY"

    # Rate limit on /api/auth/login
    monkeypatch.setattr(settings, "RATE_LIMIT_LOGIN_PER_MINUTE", 3)
    for _ in range(3):
        r = client.post("/api/auth/login", json={"email": "pm@shimizu-dx.com", "password": "wrong"})
        assert r.status_code == 401
    blocked = client.post("/api/auth/login", json={"email": "pm@shimizu-dx.com", "password": "wrong"})
    assert blocked.status_code == 429
    assert "retry-after" in {k.lower() for k in blocked.headers.keys()}

from __future__ import annotations

import json
import httpx
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.config import settings
from backend.database import get_db
from backend.models import AuditLog
from backend.services.sharepoint_provider import (
    LocalJsonSharePointProvider,
    MicrosoftGraphSharePointProvider,
    get_sharepoint_provider,
)


def _configure_sp_env(monkeypatch) -> None:
    monkeypatch.setattr(settings, "SHAREPOINT_TENANT_ID", "tenant-123")
    monkeypatch.setattr(settings, "SHAREPOINT_CLIENT_ID", "client-123")
    monkeypatch.setattr(settings, "SHAREPOINT_CLIENT_SECRET", "secret-123")
    monkeypatch.setattr(settings, "SHAREPOINT_SITE_ID", "site-123")
    monkeypatch.setattr(settings, "SHAREPOINT_LIST_ID", "list-123")
    monkeypatch.setattr(settings, "SHAREPOINT_RETRY_BASE_SECONDS", 0.0)
    monkeypatch.setattr(settings, "SHAREPOINT_MAX_RETRIES", 3)


def test_missing_env_uses_local_json_provider(monkeypatch) -> None:
    monkeypatch.setattr(settings, "SHAREPOINT_TENANT_ID", None)
    provider = get_sharepoint_provider()
    assert isinstance(provider, LocalJsonSharePointProvider)
    assert len(provider.list_projects()) == 6


def test_graph_provider_pagination_retry_mapping_and_token_cache(monkeypatch) -> None:
    _configure_sp_env(monkeypatch)
    calls = {"token": 0, "page1": 0, "page2": 0}

    payload_item = {
        "project_code": "SP-JSON-01",
        "name": "Graph JSON Embedded Tower",
        "project_type": "high_rise_commercial",
        "gfa_sqm": 70000,
        "actual_duration_months": 26,
        "unit_cost_usd_per_sqm": 810.0,
    }

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "oauth2/v2.0/token" in url:
            calls["token"] += 1
            return httpx.Response(200, json={"access_token": "tok-abc", "expires_in": 3600})
        if "page=2" in url:
            calls["page2"] += 1
            return httpx.Response(
                200,
                json={
                    "value": [
                        {"fields": {"BenchmarkPayloadJson": json.dumps(payload_item)}},
                        {"fields": {"Title": "Incomplete Row"}},  # missing gfa/type -> skipped
                    ]
                },
            )
        calls["page1"] += 1
        if calls["page1"] == 1:
            return httpx.Response(429, headers={"Retry-After": "0"}, json={"error": "throttled"})
        return httpx.Response(
            200,
            json={
                "value": [
                    {
                        "fields": {
                            "Title": "Jakarta Flat-Field Office",
                            "ProjectCode": "SP-FLAT-02",
                            "BuildingType": "Commercial High-Rise",
                            "GFA_sqm": 50000,
                            "DurationMonths": 22,
                            "UnitCostUSDPerSqm": 790.0,
                            "PeakWorkers": 200,
                            "TowerCranes": 2,
                            "PassengerHoists": 2,
                            "ConcretePumps": 2,
                        }
                    }
                ],
                "@odata.nextLink": "https://graph.microsoft.com/v1.0/sites/site-123/lists/list-123/items?expand=fields&page=2",
            },
        )

    mock_client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = MicrosoftGraphSharePointProvider(http_client=mock_client)

    res1 = provider.refresh(force=True)
    assert res1["status"] == "LIVE"
    assert res1["record_count"] == 2
    assert calls["token"] == 1
    assert calls["page1"] == 2  # 1st was 429, 2nd succeeded
    assert calls["page2"] == 1

    projects = provider.list_projects()
    flat = next(p for p in projects if p["project_code"] == "SP-FLAT-02")
    assert flat["project_type"] == "high_rise_commercial"
    assert flat["manpower_benchmarks"]["peak_workers_per_10k_sqm"] == 40.0
    assert flat["equipment_ratios"]["sqm_per_tower_crane"] == 25000.0

    # Second forced refresh reuses cached token
    res2 = provider.refresh(force=True)
    assert res2["status"] == "LIVE"
    assert calls["token"] == 1


def test_graph_provider_always_500_falls_back_to_local_json(monkeypatch) -> None:
    _configure_sp_env(monkeypatch)

    def handler(request: httpx.Request) -> httpx.Response:
        if "oauth2/v2.0/token" in str(request.url):
            return httpx.Response(200, json={"access_token": "tok-abc", "expires_in": 3600})
        return httpx.Response(500, json={"error": "graph down"})

    mock_client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = MicrosoftGraphSharePointProvider(http_client=mock_client)
    projects = provider.list_projects()

    assert provider.last_sync_status == "LOCAL_FALLBACK"
    assert provider.last_error == "HTTP_500"
    assert len(projects) == 6


def test_benchmarks_sync_endpoint_rbac_and_audit(
    client: TestClient,
    pm_headers: dict[str, str],
    cm_headers: dict[str, str],
) -> None:
    cm_resp = client.post("/api/benchmarks/sync", headers=cm_headers)
    assert cm_resp.status_code == 403

    pm_resp = client.post("/api/benchmarks/sync", headers=pm_headers)
    assert pm_resp.status_code == 200
    body = pm_resp.json()
    assert body["record_count"] == 6
    assert body["status"] == "LOCAL_FALLBACK"

    # Verify BENCHMARKS_SYNCED audit entry with project_id=None in overridden DB
    db_gen = client.app.dependency_overrides[get_db]()
    db = next(db_gen)
    try:
        row = db.query(AuditLog).filter(AuditLog.action == "BENCHMARKS_SYNCED").first()
        assert row is not None
        assert row.project_id is None
    finally:
        try:
            next(db_gen)
        except StopIteration:
            pass

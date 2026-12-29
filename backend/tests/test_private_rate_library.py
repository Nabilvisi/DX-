from __future__ import annotations

import io
import json

from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

import backend.database as database_mod
from backend.models import AuditLog


def _auth_headers(client: TestClient, email: str, password: str = "planie2026") -> dict[str, str]:
    resp = client.post("/api/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_private_rate_library_crud_tier_resolution_and_rbac(
    client: TestClient,
    pm_headers: dict[str, str],
    cm_headers: dict[str, str],
) -> None:
    proc_headers = _auth_headers(client, "procurement@shimizu-dx.com")

    # Starts empty (no seeded internal rates)
    list0 = client.get("/api/rates", headers=pm_headers)
    assert list0.status_code == 200
    assert list0.json() == []

    # PM creates a tiered rate (synthetic placeholder numbers only)
    create_payload = {
        "rate_code": "SYN-HOIST-01",
        "section_code": "A-7",
        "category": "Prelim: Temp. Works",
        "name": "Synthetic Hoist Tier Test",
        "unit": "unit.month",
        "currency": "IDR",
        "unit_rate_native": 1000000,
        "tier_rules": [
            {"max_value": 100, "rate": 2500000, "label": "High <=100m"},
            {"max_value": 40, "rate": 1000000, "label": "Low <=40m"},
        ],
        "notes": "Synthetic test rate",
    }
    cr = client.post("/api/rates", headers=pm_headers, json=create_payload)
    assert cr.status_code == 201, cr.text
    assert cr.json()["rate_code"] == "SYN-HOIST-01"

    # Duplicate code returns 409
    dup = client.post("/api/rates", headers=pm_headers, json=create_payload)
    assert dup.status_code == 409

    # Tier resolution (verifies ascending sort and top-tier fallback)
    t1 = client.post("/api/rates/SYN-HOIST-01/resolve-tier", headers=pm_headers, json={"lookup_value": 30})
    assert t1.status_code == 200
    assert t1.json()["resolved_rate"] == 1000000.0
    assert t1.json()["matched_tier_label"] == "Low <=40m"

    t2 = client.post("/api/rates/SYN-HOIST-01/resolve-tier", headers=pm_headers, json={"lookup_value": 75})
    assert t2.status_code == 200
    assert t2.json()["resolved_rate"] == 2500000.0
    assert t2.json()["matched_tier_label"] == "High <=100m"

    t3 = client.post("/api/rates/SYN-HOIST-01/resolve-tier", headers=pm_headers, json={"lookup_value": 150})
    assert t3.status_code == 200
    assert t3.json()["resolved_rate"] == 2500000.0

    # Patch rate
    pr = client.patch(
        "/api/rates/SYN-HOIST-01",
        headers=pm_headers,
        json={"unit_rate_native": 1200000, "notes": "Updated synthetic"},
    )
    assert pr.status_code == 200
    assert pr.json()["unit_rate_native"] == 1200000.0

    # Strict RBAC: CM & Procurement blocked (403) on ALL endpoints
    for restricted_headers in (cm_headers, proc_headers):
        assert client.get("/api/rates", headers=restricted_headers).status_code == 403
        assert client.get("/api/rates/template?format=xlsx", headers=restricted_headers).status_code == 403
        assert client.get("/api/rates/template?format=csv", headers=restricted_headers).status_code == 403
        assert client.post("/api/rates", headers=restricted_headers, json=create_payload).status_code == 403
        assert client.patch("/api/rates/SYN-HOIST-01", headers=restricted_headers, json={"name": "X"}).status_code == 403
        assert client.delete("/api/rates/SYN-HOIST-01", headers=restricted_headers).status_code == 403
        assert (
            client.post(
                "/api/rates/SYN-HOIST-01/resolve-tier",
                headers=restricted_headers,
                json={"lookup_value": 50},
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/rates/import",
                headers=restricted_headers,
                files={"file": ("rates.csv", b"rate_code,name\nA,B\n", "text/csv")},
            ).status_code
            == 403
        )

    # Soft delete hides from default list
    dr = client.delete("/api/rates/SYN-HOIST-01", headers=pm_headers)
    assert dr.status_code == 200
    assert dr.json()["is_active"] is False
    assert client.get("/api/rates", headers=pm_headers).json() == []
    assert len(client.get("/api/rates?include_inactive=true", headers=pm_headers).json()) == 1


def test_private_rate_templates_and_csv_xlsx_import_with_audit_redaction(
    client: TestClient,
    pm_headers: dict[str, str],
) -> None:
    # Template downloads are clean & synthetic (rate = 0)
    tpl_xlsx = client.get("/api/rates/template?format=xlsx", headers=pm_headers)
    assert tpl_xlsx.status_code == 200
    wb_tpl = load_workbook(io.BytesIO(tpl_xlsx.content), data_only=True)
    assert "Rates" in wb_tpl.sheetnames
    ws_tpl = wb_tpl["Rates"]
    assert ws_tpl.cell(row=1, column=1).value == "rate_code"
    assert ws_tpl.cell(row=2, column=7).value == 0

    tpl_csv = client.get("/api/rates/template?format=csv", headers=pm_headers)
    assert tpl_csv.status_code == 200
    assert b"rate_code,section_code" in tpl_csv.content

    # CSV import creates new rows with synthetic unique sentinel rate
    sentinel_rate = "9876543"
    csv_body = (
        "rate_code,section_code,category,name,unit,currency,unit_rate_native,tier_rules_json,notes\n"
        f"SYN-CSV-1,A-4,Prelim: Temp. Works,Synthetic Office,unit.month,IDR,{sentinel_rate},,demo\n"
        "SYN-CSV-2,B-3,Prelim: Site Expenses,Synthetic Laptop,unit.month,USD,100,,demo\n"
    ).encode("utf-8")
    imp1 = client.post(
        "/api/rates/import",
        headers=pm_headers,
        data={"source_tag": "test_csv"},
        files={"file": ("rates.csv", csv_body, "text/csv")},
    )
    assert imp1.status_code == 200, imp1.text
    assert imp1.json()["created"] == 2
    assert imp1.json()["updated"] == 0

    # Confirm AuditLog metadata-only rule (sentinel rate MUST NOT appear in audit details_json)
    db = database_mod.SessionLocal()
    try:
        logs = db.query(AuditLog).filter(AuditLog.action == "PRIVATE_RATES_IMPORTED").all()
        assert len(logs) >= 1
        for log in logs:
            assert sentinel_rate not in (log.details_json or "")
            details = json.loads(log.details_json)
            assert details["total"] == 2
    finally:
        db.close()

    # Invalid CSV returns 422
    bad_csv = b"rate_code,name,currency,unit_rate_native\nBAD-1,Bad Cur,EUR,10\n"
    imp_bad = client.post(
        "/api/rates/import",
        headers=pm_headers,
        files={"file": ("bad.csv", bad_csv, "text/csv")},
    )
    assert imp_bad.status_code == 422

    # XLSX import upserts SYN-CSV-1 and creates SYN-XLSX-1
    wb = Workbook()
    ws = wb.active
    ws.title = "Rates"
    ws.append(["rate_code", "section_code", "category", "name", "unit", "currency", "unit_rate_native"])
    ws.append(["SYN-CSV-1", "A-4", "Prelim: Temp. Works", "Synthetic Office v2", "unit.month", "IDR", 2000000])
    ws.append(["SYN-XLSX-1", "A-9", "Prelim: Temp. Works", "Synthetic Fuel", "liter", "IDR", 10000])
    buf = io.BytesIO()
    wb.save(buf)

    imp2 = client.post(
        "/api/rates/import",
        headers=pm_headers,
        data={"source_tag": "test_xlsx"},
        files={
            "file": (
                "rates.xlsx",
                buf.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert imp2.status_code == 200, imp2.text
    assert imp2.json()["created"] == 1
    assert imp2.json()["updated"] == 1

    # Corrupt XLSX rejected with 400
    imp_corrupt = client.post(
        "/api/rates/import",
        headers=pm_headers,
        files={
            "file": (
                "corrupt.xlsx",
                b"not-a-valid-zip-file",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert imp_corrupt.status_code == 400

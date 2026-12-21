from __future__ import annotations

import csv
import io
from fastapi.testclient import TestClient


def test_pilot_telemetry_and_csv_export(
    client: TestClient,
    pm_headers: dict[str, str],
    cm_headers: dict[str, str],
) -> None:
    proj_id = client.post(
        "/api/projects",
        headers=pm_headers,
        data={
            "title": "Pilot Evaluation Tower",
            "client_name": "Board",
            "use_sample": "true",
            "sync_pipeline": "true",
        },
    ).json()["id"]

    # 1. PM opens dashboard -> dashboard_first_opened_at recorded
    dash_open = client.get(f"/api/projects/{proj_id}", headers=pm_headers)
    assert dash_open.status_code == 200

    # 2. Feedback before review approval -> 400
    pre_fb = client.post(
        f"/api/projects/{proj_id}/pilot-feedback",
        headers=pm_headers,
        json={
            "reviewer_name": "PM One",
            "reviewer_role": "pm",
            "accuracy_score_1_to_5": 5,
            "usability_score_1_to_5": 5,
            "comments": "Too early",
        },
    )
    assert pre_fb.status_code == 400

    # 3. Approve review -> human_review_seconds populated
    rev = client.post(
        f"/api/projects/{proj_id}/review",
        headers=pm_headers,
        json={
            "reviewer_name": "Synthetic PM Reviewer",
            "checklist": {
                "substructure_duration_verified": True,
                "equipment_quantities_confirmed": True,
                "manpower_histogram_checked": True,
                "cost_contingency_reviewed": True,
            },
            "notes": "Ready for pilot feedback",
            "approved": True,
        },
    )
    assert rev.status_code == 200
    assert rev.json()["human_review_seconds"] is not None

    # 4. Submit feedback from PM, Tender PM, and IED
    for name, role in [("PM One", "pm"), ("Tender PM One", "tender_pm"), ("IED Reviewer", "ied")]:
        fb_resp = client.post(
            f"/api/projects/{proj_id}/pilot-feedback",
            headers=pm_headers,
            json={
                "reviewer_name": name,
                "reviewer_role": role,
                "accuracy_score_1_to_5": 5,
                "usability_score_1_to_5": 5,
                "human_review_minutes": 30.0,
                "baseline_manual_hours": 56.0,
                "estimated_cost_variance_pct": 4.0,
                "comments": f"Verified by {name}",
            },
        )
        assert fb_resp.status_code == 201, fb_resp.text

    # 5. Summary endpoint (CM forbidden, PM 200)
    assert client.get("/api/pilot/summary", headers=cm_headers).status_code == 403
    sum_resp = client.get("/api/pilot/summary", headers=pm_headers)
    assert sum_resp.status_code == 200
    summary = sum_resp.json()
    assert summary["total_pilot_projects"] == 1
    assert summary["feedback_count"] == 3
    assert summary["distinct_pm_reviewers"] == 1
    assert summary["distinct_tender_pm_reviewers"] == 1
    assert summary["ied_usability_status"] == "APPROVED"
    assert summary["avg_accuracy"] == 5.0
    assert summary["avg_usability"] == 5.0
    assert summary["avg_time_saved_pct"] > 95.0

    # 6. CSV export has header + 3 rows
    csv_resp = client.get("/api/pilot/export-csv", headers=pm_headers)
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.headers["content-type"]
    rows = list(csv.reader(io.StringIO(csv_resp.text)))
    assert len(rows) == 4
    assert rows[0][2] == "project_title"

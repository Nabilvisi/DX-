from __future__ import annotations

from fastapi.testclient import TestClient


def test_pipeline_milestones_and_granular_task_editor_recalculation(
    client: TestClient,
    pm_headers: dict[str, str],
    cm_headers: dict[str, str],
) -> None:
    create_resp = client.post(
        "/api/projects",
        headers=pm_headers,
        data={
            "title": "WBS Task Editor Tower",
            "client_name": "Client Executive Board",
            "project_type": "high_rise_commercial",
            "gfa_sqm": "62000",
            "target_duration_months": "24",
            "use_sample": "true",
            "sync_pipeline": "true",
        },
    )
    assert create_resp.status_code == 201
    project_id = create_resp.json()["id"]

    # 1. Pipeline status has 4 real milestones and ai_generation_seconds > 0
    status_resp = client.get(f"/api/projects/{project_id}/status", headers=pm_headers)
    assert status_resp.status_code == 200
    status_data = status_resp.json()
    assert status_data["is_ready"] is True
    assert len(status_data["milestones"]) == 4
    assert status_data["ai_generation_seconds"] > 0
    assert status_data["sla_met"] is True

    # 2. GET tasks returns 28 rows at version 1
    tasks_resp = client.get(f"/api/projects/{project_id}/tasks", headers=pm_headers)
    assert tasks_resp.status_code == 200
    tasks_payload = tasks_resp.json()
    assert tasks_payload["version"] == 1
    assert len(tasks_payload["tasks"]) == 28

    # 3. Approve review first
    rev_resp = client.post(
        f"/api/projects/{project_id}/review",
        headers=pm_headers,
        json={
            "reviewer_name": "Synthetic PM Reviewer",
            "checklist": {
                "substructure_duration_verified": True,
                "equipment_quantities_confirmed": True,
                "manpower_histogram_checked": True,
                "cost_contingency_reviewed": True,
            },
            "notes": "Initial baseline approved",
            "approved": True,
        },
    )
    assert rev_resp.status_code == 200
    assert rev_resp.json()["review_status"] == "approved"
    baseline_months = rev_resp.json()["effective_duration_months"]
    baseline_scurve = rev_resp.json()["schedule_module"]["scurve"]

    # 4. CM cannot PATCH /tasks (403)
    cm_patch = client.patch(
        f"/api/projects/{project_id}/tasks",
        headers=cm_headers,
        json={"tasks": tasks_payload["tasks"]},
    )
    assert cm_patch.status_code == 403

    # 5. Invalid duration 0 -> 422
    bad_tasks = [dict(t) for t in tasks_payload["tasks"]]
    bad_tasks[0]["duration_weeks"] = 0
    bad_patch = client.patch(
        f"/api/projects/{project_id}/tasks",
        headers=pm_headers,
        json={"tasks": bad_tasks},
    )
    assert bad_patch.status_code == 422

    # 6. PM scales all durations x1.6 -> resets review_status to draft & updates schedule/S-curve
    scaled_tasks = []
    for t in tasks_payload["tasks"]:
        nt = dict(t)
        nt["start_week"] = max(1, round((t["start_week"] - 1) * 1.6) + 1)
        nt["duration_weeks"] = round(t["duration_weeks"] * 1.6, 1)
        scaled_tasks.append(nt)

    upd_resp = client.patch(
        f"/api/projects/{project_id}/tasks",
        headers=pm_headers,
        json={"tasks": scaled_tasks},
    )
    assert upd_resp.status_code == 200
    upd = upd_resp.json()
    assert upd["review_status"] == "draft"
    assert upd["schedule_source"] == "task_editor"
    assert upd["task_version"] == 2
    assert upd["effective_duration_months"] > baseline_months
    assert upd["schedule_module"]["scurve"] != baseline_scurve
    assert any(a["action"] == "TASKS_UPDATED" for a in upd["audit_trail"])

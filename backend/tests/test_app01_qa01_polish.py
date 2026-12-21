from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_task_editor_optimistic_locking_returns_409_on_stale_version(
    client: TestClient,
    pm_headers: dict[str, str],
) -> None:
    create_resp = client.post(
        "/api/projects",
        headers=pm_headers,
        data={
            "title": "Synthetic Optimistic Lock Tower",
            "client_name": "Synthetic QA Board",
            "project_type": "high_rise_commercial",
            "gfa_sqm": "45000",
            "target_duration_months": "24",
            "use_sample": "true",
            "sync_pipeline": "true",
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    project_id = create_resp.json()["id"]

    tasks_resp = client.get(f"/api/projects/{project_id}/tasks", headers=pm_headers)
    assert tasks_resp.status_code == 200
    tasks_data = tasks_resp.json()
    assert tasks_data["version"] == 1
    tasks = tasks_data["tasks"]

    # Matching expected_version succeeds and bumps task_version to 2
    ok_resp = client.patch(
        f"/api/projects/{project_id}/tasks",
        headers=pm_headers,
        json={"tasks": tasks, "expected_version": 1},
    )
    assert ok_resp.status_code == 200, ok_resp.text
    assert ok_resp.json()["task_version"] == 2

    # Stale expected_version returns 409 Conflict
    stale_resp = client.patch(
        f"/api/projects/{project_id}/tasks",
        headers=pm_headers,
        json={"tasks": tasks, "expected_version": 1},
    )
    assert stale_resp.status_code == 409
    assert "conflict" in stale_resp.json()["detail"].lower()

    # Omitting expected_version remains backward-compatible
    compat_resp = client.patch(
        f"/api/projects/{project_id}/tasks",
        headers=pm_headers,
        json={"tasks": tasks},
    )
    assert compat_resp.status_code == 200
    assert compat_resp.json()["task_version"] == 3


def test_pilot_summary_empty_reports_ai_sla_met_false(
    client: TestClient,
    pm_headers: dict[str, str],
) -> None:
    resp = client.get("/api/pilot/summary", headers=pm_headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total_pilot_projects"] == 0
    assert body["feedback_count"] == 0
    assert body["ai_sla_met"] is False


def test_frontend_and_docs_app01_qa01_cleanups() -> None:
    review_modal = (REPO_ROOT / "frontend" / "src" / "components" / "HumanReviewModal.tsx").read_text(
        encoding="utf-8"
    )
    assert "Verify All 4 Items" not in review_modal
    assert "Benchmarked against Shimizu Jakarta" not in review_modal

    drawer = (REPO_ROOT / "frontend" / "src" / "components" / "TaskEditorDrawer.tsx").read_text(
        encoding="utf-8"
    )
    assert "api.updateTasks(projectId, tasks, activeMode, asOfMonth, version)" in drawer

    app_tsx = (REPO_ROOT / "frontend" / "src" / "App.tsx").read_text(encoding="utf-8")
    assert "ErrorBoundary" in app_tsx
    assert (REPO_ROOT / "frontend" / "src" / "components" / "ErrorBoundary.tsx").is_file()

    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    for legacy_name in ("Nabil Visi Samawi", "Astiti Dana Oktaviani", "Shafa Nabiila Putri Melson"):
        assert legacy_name not in readme

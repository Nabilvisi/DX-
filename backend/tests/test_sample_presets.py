from __future__ import annotations

from fastapi.testclient import TestClient
import pytest


@pytest.mark.parametrize(
    ("preset_key", "expected_type", "expected_tasks", "expected_top_code"),
    [
        ("commercial_tower", "high_rise_commercial", 28, "SHZ-JKT-2023-01"),
        ("industrial_plant", "industrial_factory", 17, "SHZ-CKR-2024-02"),
        ("mixed_use_complex", "mixed_use", 20, "SHZ-JKT-2022-04"),
    ],
)
def test_multi_typology_sample_presets_generate_wbs_scurve_and_benchmarks(
    client: TestClient,
    pm_headers: dict[str, str],
    preset_key: str,
    expected_type: str,
    expected_tasks: int,
    expected_top_code: str,
) -> None:
    cr = client.post(
        "/api/projects",
        headers=pm_headers,
        data={
            "use_sample": "true",
            "sample_preset": preset_key,
            "sync_pipeline": "true",
        },
    )
    assert cr.status_code == 201, cr.text
    project_id = cr.json()["id"]

    tasks_resp = client.get(f"/api/projects/{project_id}/tasks", headers=pm_headers)
    assert tasks_resp.status_code == 200
    tasks = tasks_resp.json()["tasks"]
    assert len(tasks) == expected_tasks

    dash = client.get(f"/api/projects/{project_id}", headers=pm_headers).json()
    assert dash["project_type"] == expected_type
    assert len(dash["matched_benchmarks"]) == 3
    assert dash["matched_benchmarks"][0]["project_code"] == expected_top_code

    scurve = dash["schedule_module"]["scurve"]
    assert len(scurve) == dash["effective_duration_months"]
    assert scurve[-1]["planned_pct"] == 100.0
    assert scurve[-1]["projected_pct"] == 100.0


def test_invalid_sample_preset_returns_400(client: TestClient, pm_headers: dict[str, str]) -> None:
    resp = client.post(
        "/api/projects",
        headers=pm_headers,
        data={"use_sample": "true", "sample_preset": "unknown_typology", "sync_pipeline": "true"},
    )
    assert resp.status_code == 400

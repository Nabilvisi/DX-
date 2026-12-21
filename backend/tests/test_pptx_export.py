from __future__ import annotations

import io
from fastapi.testclient import TestClient
from pptx import Presentation


def test_human_review_gate_and_pptx_export(
    client: TestClient,
    pm_headers: dict[str, str],
) -> None:
    create_resp = client.post(
        "/api/projects",
        headers=pm_headers,
        data={
            "title": "Commercial Tower Development",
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

    # 1. Finalized deck export MUST be blocked before Human Review Sign-Off
    blocked = client.post(
        f"/api/projects/{project_id}/export-pptx",
        headers=pm_headers,
        json={"draft_preview": False, "active_mode": "pm"},
    )
    assert blocked.status_code == 403

    # 2. Draft preview export succeeds with DRAFT watermark on slides
    draft_resp = client.post(
        f"/api/projects/{project_id}/export-pptx",
        headers=pm_headers,
        json={"draft_preview": True, "active_mode": "pm"},
    )
    assert draft_resp.status_code == 200
    assert len(draft_resp.content) > 50_000
    prs_draft = Presentation(io.BytesIO(draft_resp.content))
    assert len(prs_draft.slides) == 6
    slide1_text = "\n".join(shape.text for shape in prs_draft.slides[0].shapes if shape.has_text_frame)
    assert "DRAFT" in slide1_text

    # 3. Incomplete checklist is rejected
    bad_review = client.post(
        f"/api/projects/{project_id}/review",
        headers=pm_headers,
        json={
            "reviewer_name": "Synthetic PM Reviewer",
            "checklist": {
                "substructure_duration_verified": True,
                "equipment_quantities_confirmed": True,
                "manpower_histogram_checked": False,
                "cost_contingency_reviewed": True,
            },
            "notes": "Incomplete check",
            "approved": True,
        },
    )
    assert bad_review.status_code == 400

    # 4. Complete 4-point Human Review Sign-Off unlocks finalized client deck
    ok_review = client.post(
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
            "notes": "Verified against Sudirman Grade-A benchmark; approved for Client Executive Board.",
            "approved": True,
        },
    )
    assert ok_review.status_code == 200
    assert ok_review.json()["review_status"] == "approved"

    final_resp = client.post(
        f"/api/projects/{project_id}/export-pptx",
        headers=pm_headers,
        json={"draft_preview": False, "active_mode": "pm"},
    )
    assert final_resp.status_code == 200
    assert len(final_resp.content) > 50_000
    prs_final = Presentation(io.BytesIO(final_resp.content))
    assert len(prs_final.slides) == 6
    final_slide1_text = "\n".join(shape.text for shape in prs_final.slides[0].shapes if shape.has_text_frame)
    assert "APPROVED FOR CLIENT PUBLICATION" in final_slide1_text

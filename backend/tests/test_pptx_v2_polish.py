from __future__ import annotations

import io
import re
from fastapi.testclient import TestClient
from pptx import Presentation


def _extract_all_slide_text(prs: Presentation) -> str:
    chunks: list[str] = []
    for slide in prs.slides:
        for shape in slide.shapes:
            if shape.has_text_frame:
                chunks.append(shape.text)
            if shape.has_table:
                for row in shape.table.rows:
                    for cell in row.cells:
                        chunks.append(cell.text)
    return "\n".join(chunks)


def _assert_all_shapes_within_bounds(prs: Presentation) -> None:
    max_w = int(prs.slide_width)
    max_h = int(prs.slide_height)
    tol = 2000  # ~0.002 in EMU rounding tolerance
    for s_idx, slide in enumerate(prs.slides, start=1):
        for sh in slide.shapes:
            assert sh.left >= -tol, f"Slide {s_idx} shape {sh.name} left < 0: {sh.left}"
            assert sh.top >= -tol, f"Slide {s_idx} shape {sh.name} top < 0: {sh.top}"
            assert sh.left + sh.width <= max_w + tol, (
                f"Slide {s_idx} shape {sh.name} overflows width ({sh.left + sh.width} > {max_w})"
            )
            assert sh.top + sh.height <= max_h + tol, (
                f"Slide {s_idx} shape {sh.name} overflows height ({sh.top + sh.height} > {max_h})"
            )


def test_pptx_wbs_pagination_bounds_and_rbac_omission(
    client: TestClient,
    pm_headers: dict[str, str],
    cm_headers: dict[str, str],
) -> None:
    create_resp = client.post(
        "/api/projects",
        headers=pm_headers,
        data={
            "title": "Executive Polished Tower",
            "client_name": "Shimizu Executive Committee",
            "project_type": "high_rise_commercial",
            "gfa_sqm": "62000",
            "target_duration_months": "24",
            "use_sample": "true",
            "sync_pipeline": "true",
        },
    )
    assert create_resp.status_code == 201
    project_id = create_resp.json()["id"]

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
            "notes": "Verified for executive deck pagination and RBAC export.",
            "approved": True,
        },
    )
    assert rev_resp.status_code == 200

    # 1. PM Export with full paginated 28-task WBS (6 core + 3 WBS slides = 9 slides)
    pm_resp = client.post(
        f"/api/projects/{project_id}/export-pptx",
        headers=pm_headers,
        json={"draft_preview": False, "active_mode": "pm", "include_wbs": True},
    )
    assert pm_resp.status_code == 200
    prs_pm = Presentation(io.BytesIO(pm_resp.content))
    assert len(prs_pm.slides) == 9
    _assert_all_shapes_within_bounds(prs_pm)

    wbs_tables = [
        sh.table
        for slide in list(prs_pm.slides)[6:]
        for sh in slide.shapes
        if sh.has_table
    ]
    assert len(wbs_tables) == 3
    assert [len(tbl.rows) for tbl in wbs_tables] == [11, 11, 9]  # Header + (10, 10, 8) tasks
    for tbl in wbs_tables:
        assert tbl.cell(0, 0).text == "WBS"
        assert "Activity" in tbl.cell(0, 1).text

    pm_text = _extract_all_slide_text(prs_pm)
    assert "Preliminary Cost" in pm_text
    assert "$" in pm_text
    assert "Slide 9 of 9" in pm_text

    # 2. CM Export strictly omits cost slide, cost KPI, contingency & currency figures (5 core + 3 WBS = 8 slides)
    cm_resp = client.post(
        f"/api/projects/{project_id}/export-pptx",
        headers=cm_headers,
        json={"draft_preview": True, "active_mode": "construction", "include_wbs": True},
    )
    assert cm_resp.status_code == 200
    prs_cm = Presentation(io.BytesIO(cm_resp.content))
    assert len(prs_cm.slides) == 8
    _assert_all_shapes_within_bounds(prs_cm)

    cm_text = _extract_all_slide_text(prs_cm)
    cm_lower = cm_text.lower()
    assert "Slide 8 of 8" in cm_text
    assert "SITE LOGISTICS" in cm_text
    assert "$" not in cm_text
    for forbidden in (
        "preliminary cost",
        "preliminary estimate",
        "cash flow",
        "contingency",
        "unit cost",
        "cost distribution",
        "redacted",
    ):
        assert forbidden not in cm_lower, f"Forbidden commercial label '{forbidden}' leaked into CM export"
    assert not re.search(r"\$\s*\d", cm_text)

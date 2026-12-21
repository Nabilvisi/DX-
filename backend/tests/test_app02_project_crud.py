from __future__ import annotations

from fastapi.testclient import TestClient

from backend.tests.test_sec06_acl_and_redaction import _create_unassigned_user


def _create_project(
    client: TestClient,
    headers: dict[str, str],
    *,
    title: str,
    client_name: str,
    project_type: str = "high_rise_commercial",
) -> str:
    resp = client.post(
        "/api/projects",
        headers=headers,
        data={
            "title": title,
            "client_name": client_name,
            "project_type": project_type,
            "gfa_sqm": "30000",
            "target_duration_months": "16",
            "use_sample": "false",
            "sync_pipeline": "true",
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def test_app02_search_pagination_archive_delete_and_rbac(
    client: TestClient,
    pm_headers: dict[str, str],
    cm_headers: dict[str, str],
) -> None:
    p1 = _create_project(client, pm_headers, title="Alpha Office Tower", client_name="ACME Corp", project_type="high_rise_commercial")
    p2 = _create_project(client, pm_headers, title="Beta Precision Plant", client_name="PT Industri", project_type="industrial_factory")
    p3 = _create_project(client, pm_headers, title="Gamma Mixed Complex", client_name="Urban Group", project_type="mixed_use")

    # Pagination & X-Total-Count
    page1 = client.get("/api/projects?limit=2&offset=0", headers=pm_headers)
    assert page1.status_code == 200
    assert page1.headers.get("X-Total-Count") == "3"
    assert len(page1.json()) == 2

    page2 = client.get("/api/projects?limit=2&offset=2", headers=pm_headers)
    assert page2.status_code == 200
    assert page2.headers.get("X-Total-Count") == "3"
    assert len(page2.json()) == 1

    # Search by title & client_name
    s_title = client.get("/api/projects?q=Precision", headers=pm_headers)
    assert s_title.status_code == 200
    assert [x["id"] for x in s_title.json()] == [p2]

    s_client = client.get("/api/projects?q=acme", headers=pm_headers)
    assert s_client.status_code == 200
    assert [x["id"] for x in s_client.json()] == [p1]

    # Filter by project_type & review_status
    f_type = client.get("/api/projects?project_type=mixed_use", headers=pm_headers)
    assert f_type.status_code == 200
    assert [x["id"] for x in f_type.json()] == [p3]

    # CM cannot archive or delete
    assert client.post(f"/api/projects/{p1}/archive", headers=cm_headers).status_code == 403
    assert client.delete(f"/api/projects/{p1}", headers=cm_headers).status_code == 403

    # Unassigned PM cannot archive, unarchive, or delete
    outsider = _create_unassigned_user(client, "app02.outsider@shimizu-dx.com", role="pm")
    assert client.post(f"/api/projects/{p1}/archive", headers=outsider).status_code == 403
    assert client.post(f"/api/projects/{p1}/unarchive", headers=outsider).status_code == 403
    assert client.delete(f"/api/projects/{p1}", headers=outsider).status_code == 403

    # Archive hides from default list, visible with include_archived=true
    arch = client.post(f"/api/projects/{p1}/archive", headers=pm_headers)
    assert arch.status_code == 200
    assert arch.json()["is_archived"] is True
    assert arch.json()["archived_at"] is not None

    active_list = client.get("/api/projects", headers=pm_headers)
    assert active_list.headers.get("X-Total-Count") == "2"
    assert all(x["id"] != p1 for x in active_list.json())

    all_list = client.get("/api/projects?include_archived=true", headers=pm_headers)
    assert all_list.headers.get("X-Total-Count") == "3"
    assert any(x["id"] == p1 and x["is_archived"] is True for x in all_list.json())

    # Unarchive restores visibility
    unarch = client.post(f"/api/projects/{p1}/unarchive", headers=pm_headers)
    assert unarch.status_code == 200
    assert unarch.json()["is_archived"] is False
    assert unarch.json()["archived_at"] is None
    assert client.get("/api/projects", headers=pm_headers).headers.get("X-Total-Count") == "3"

    # Delete cascades cleanly and returns 404 thereafter
    del_resp = client.delete(f"/api/projects/{p1}", headers=pm_headers)
    assert del_resp.status_code == 204
    assert client.get(f"/api/projects/{p1}", headers=pm_headers).status_code == 404
    assert client.get("/api/projects", headers=pm_headers).headers.get("X-Total-Count") == "2"

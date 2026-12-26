from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any

import fakeredis
from fastapi.testclient import TestClient
import pytest

from backend.config import settings
from backend.database import get_db
from backend.main import app, lifespan
from backend.models import EstimateVersion, OutboxJob, ProjectRun
from backend.security import RateLimiter, SharedCache, rate_limiter
from backend.services.sharepoint_provider import SharePointDataProvider
from backend.workers.runner import (
    enqueue_outbox_job,
    process_next_outbox_job,
)


class _PartialBenchmarkProvider(SharePointDataProvider):
    source = "synthetic_partial"

    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    def get_repository_metadata(self) -> dict[str, Any]:
        return {"connector_mode": self.source}

    def list_projects(self) -> list[dict[str, Any]]:
        return self._rows


def test_idempotent_project_creation_and_estimate_versions(
    client: TestClient,
    pm_headers: dict[str, str],
) -> None:
    idem_key = "idem-cp3-tower-001"
    form_data = {
        "title": "Idempotent Outbox Tower",
        "client_name": "Synthetic Client",
        "project_type": "high_rise_commercial",
        "gfa_sqm": "40000",
        "target_duration_months": "20",
        "use_sample": "true",
        "sync_pipeline": "true",
    }

    r1 = client.post(
        "/api/projects",
        headers={**pm_headers, "Idempotency-Key": idem_key},
        data=form_data,
    )
    assert r1.status_code == 201, r1.text
    b1 = r1.json()
    assert b1["idempotent_replay"] is False
    assert b1["job_status"] == "SUCCEEDED"
    assert b1["estimate_version_id"] is not None

    # Duplicate submission with identical Idempotency-Key must replay without ghost rows
    r2 = client.post(
        "/api/projects",
        headers={**pm_headers, "Idempotency-Key": idem_key},
        data=form_data,
    )
    assert r2.status_code == 201, r2.text
    b2 = r2.json()
    assert b2["idempotent_replay"] is True
    assert b2["id"] == b1["id"]
    assert b2["job_id"] == b1["job_id"]
    assert b2["estimate_version_id"] == b1["estimate_version_id"]

    db_gen = client.app.dependency_overrides[get_db]()
    db = next(db_gen)
    try:
        assert db.query(ProjectRun).count() == 1
        assert db.query(OutboxJob).filter(OutboxJob.idempotency_key == idem_key).count() == 1
        assert db.query(EstimateVersion).filter(EstimateVersion.project_id == b1["id"]).count() == 1
    finally:
        try:
            next(db_gen)
        except StopIteration:
            pass


def test_outbox_worker_retry_backoff_dead_and_pipeline_retry(
    client: TestClient,
    pm_headers: dict[str, str],
) -> None:
    r = client.post(
        "/api/projects",
        headers=pm_headers,
        data={
            "title": "Outbox Retry Tower",
            "client_name": "Synthetic Client",
            "project_type": "high_rise_commercial",
            "gfa_sqm": "35000",
            "target_duration_months": "18",
            "use_sample": "true",
            "sync_pipeline": "true",
        },
    )
    assert r.status_code == 201, r.text
    proj_id = r.json()["id"]

    db_gen = client.app.dependency_overrides[get_db]()
    db = next(db_gen)
    try:
        bind = db.get_bind()
        proj = db.query(ProjectRun).filter(ProjectRun.id == proj_id).first()
        assert proj is not None
        proj.pipeline_stage = "PLAN"
        job, created = enqueue_outbox_job(
            db,
            project_id=proj_id,
            job_type="flaky_job",
            idempotency_key="flaky-job-key-1",
            payload={},
            max_attempts=2,
        )
        assert created is True
        db.commit()
        job_id = job.id
    finally:
        try:
            next(db_gen)
        except StopIteration:
            pass

    def always_boom(session, outbox_job):
        raise RuntimeError("transient outage")

    t0 = datetime(2026, 12, 25, 10, 0, 0, tzinfo=timezone.utc)
    after_1 = process_next_outbox_job(
        bind,
        handlers={"flaky_job": always_boom},
        base_backoff_seconds=2.0,
        now=t0,
    )
    assert after_1 is not None and after_1.id == job_id
    assert after_1.status == "RETRY_WAIT"
    assert after_1.attempts == 1
    assert after_1.next_run_at is not None

    # Not due yet -> worker skips
    assert process_next_outbox_job(bind, handlers={"flaky_job": always_boom}, now=t0 + timedelta(seconds=1)) is None

    # Due -> fails again -> transitions to DEAD and marks project FAILED
    after_2 = process_next_outbox_job(
        bind,
        handlers={"flaky_job": always_boom},
        base_backoff_seconds=2.0,
        now=t0 + timedelta(seconds=5),
    )
    assert after_2 is not None and after_2.id == job_id
    assert after_2.status == "DEAD"
    assert after_2.attempts == 2
    assert "RuntimeError" in (after_2.last_error or "")

    # POST /retry recovers the FAILED project to LAUNCH
    retry_resp = client.post(f"/api/projects/{proj_id}/retry?sync_pipeline=true", headers=pm_headers)
    assert retry_resp.status_code == 200, retry_resp.text
    retry_body = retry_resp.json()
    assert retry_body["pipeline_stage"] == "LAUNCH"
    assert retry_body["job_status"] == "SUCCEEDED"


def test_expected_task_version_optimistic_locking_409_and_immutable_versions(
    client: TestClient,
    pm_headers: dict[str, str],
) -> None:
    cr = client.post(
        "/api/projects",
        headers=pm_headers,
        data={
            "title": "Optimistic Locking v2 Tower",
            "client_name": "Synthetic Board",
            "project_type": "high_rise_commercial",
            "gfa_sqm": "48000",
            "target_duration_months": "24",
            "use_sample": "true",
            "sync_pipeline": "true",
        },
    )
    assert cr.status_code == 201
    proj_id = cr.json()["id"]

    tasks_resp = client.get(f"/api/projects/{proj_id}/tasks", headers=pm_headers)
    assert tasks_resp.status_code == 200
    tasks = tasks_resp.json()["tasks"]
    assert tasks_resp.json()["version"] == 1

    # Valid expected_task_version increments version and creates EstimateVersion #2
    ok_resp = client.patch(
        f"/api/projects/{proj_id}/tasks",
        headers=pm_headers,
        json={"tasks": tasks, "expected_task_version": 1},
    )
    assert ok_resp.status_code == 200, ok_resp.text
    assert ok_resp.json()["task_version"] == 2

    # Stale expected_task_version returns 409 Conflict
    conflict_resp = client.patch(
        f"/api/projects/{proj_id}/tasks",
        headers=pm_headers,
        json={"tasks": tasks, "expected_task_version": 1},
    )
    assert conflict_resp.status_code == 409
    assert "conflict" in conflict_resp.json()["detail"].lower()

    db_gen = client.app.dependency_overrides[get_db]()
    db = next(db_gen)
    try:
        versions = (
            db.query(EstimateVersion)
            .filter(EstimateVersion.project_id == proj_id)
            .order_by(EstimateVersion.version_number.asc())
            .all()
        )
        assert [v.version_number for v in versions] == [1, 2]
    finally:
        try:
            next(db_gen)
        except StopIteration:
            pass


def test_redis_rate_limiter_cache_and_prod_multiworker_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = fakeredis.FakeRedis(decode_responses=True)
    rl = RateLimiter()
    rl.set_redis_client(fake)
    rl.reset()

    allowed1, _ = rl.check("chat:10.0.0.1:1", limit=2, window_seconds=60.0)
    allowed2, _ = rl.check("chat:10.0.0.1:1", limit=2, window_seconds=60.0)
    allowed3, retry_after = rl.check("chat:10.0.0.1:1", limit=2, window_seconds=60.0)
    assert allowed1 is True
    assert allowed2 is True
    assert allowed3 is False
    assert retry_after >= 1

    # SharedCache round-trip via fakeredis
    cache = SharedCache()
    cache.set_redis_client(fake)
    cache.reset()
    assert cache.get_json("bench:v1") is None
    cache.set_json("bench:v1", {"records": 12, "source": "local"}, ttl_seconds=60)
    assert cache.get_json("bench:v1") == {"records": 12, "source": "local"}
    cache.delete("bench:v1")
    assert cache.get_json("bench:v1") is None

    # Production with WEB_CONCURRENCY > 1 without REDIS_URL fails closed
    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "JWT_SECRET", "s" * 48)
    monkeypatch.setattr(settings, "AUTH_MODE", "local")
    monkeypatch.setattr(settings, "WEB_CONCURRENCY", 2)
    monkeypatch.setattr(settings, "REDIS_URL", "")
    rate_limiter.set_redis_client(None)

    with pytest.raises(RuntimeError, match="REDIS_URL"):
        rate_limiter.check("login:anon", limit=5, window_seconds=60.0)

    async def _run_lifespan() -> None:
        async with lifespan(app):
            pass

    with pytest.raises(RuntimeError, match="REDIS_URL"):
        asyncio.run(_run_lifespan())


def test_benchmark_weight_coverage_no_silent_renormalization() -> None:
    provider = _PartialBenchmarkProvider(
        [
            {
                "project_code": "SHZ-PARTIAL-01",
                "name": "Missing GFA & Duration",
                "project_type": "high_rise_commercial",
                "gfa_sqm": None,
                "actual_duration_months": None,
                "unit_cost_usd_per_sqm": 800.0,
            },
            {
                "project_code": "SHZ-FULL-01",
                "name": "Complete Match",
                "project_type": "high_rise_commercial",
                "gfa_sqm": 60000.0,
                "actual_duration_months": 24,
                "unit_cost_usd_per_sqm": 800.0,
            },
        ]
    )
    matches = provider.match_benchmarks("high_rise_commercial", 60000.0, 24, top_k=2)
    by_code = {m["project_code"]: m for m in matches}

    full = by_code["SHZ-FULL-01"]
    assert full["weight_coverage"] == 100.0
    assert full["missing_similarity_attributes"] == []
    assert full["low_similarity_flag"] is None
    assert full["match_flag"] == "SIMILAR"

    partial = by_code["SHZ-PARTIAL-01"]
    # Only building_type (56%) is present -> NO silent renormalization to 100%!
    assert partial["weight_coverage"] == 56.0
    assert partial["similarity_pct"] == 56.0
    assert set(partial["missing_similarity_attributes"]) == {"log_gfa", "duration"}
    assert partial["is_weak_match"] is True
    assert partial["low_similarity_flag"] == "LESS SIMILAR - PM Review"
    assert partial["match_flag"] == "LESS SIMILAR - PM Review"

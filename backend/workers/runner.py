from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
import json
import logging
from pathlib import Path
import time
from typing import Any

from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from backend.config import UPLOADS_DIR
from backend.database import engine as default_engine
from backend.models import EstimateVersion, OutboxJob, ProjectRun

logger = logging.getLogger("planie.worker")

JobHandler = Callable[[Session, OutboxJob], int | None]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def compute_backoff_seconds(
    attempts: int,
    base_seconds: float = 1.0,
    max_seconds: float = 60.0,
) -> float:
    exp = max(0, int(attempts) - 1)
    return min(float(max_seconds), float(base_seconds) * (2.0 ** exp))


def record_estimate_version(
    db: Session,
    proj: ProjectRun,
    *,
    data_bank_version: str = "local_json_mirror",
    created_by_id: int | None = None,
) -> EstimateVersion:
    max_ver = (
        db.query(func.max(EstimateVersion.version_number))
        .filter(EstimateVersion.project_id == proj.id)
        .scalar()
    )
    next_num = int(max_ver or 0) + 1
    ev = EstimateVersion(
        project_id=proj.id,
        version_number=next_num,
        payload_json=proj.estimation_json or "{}",
        assumptions_json=proj.assumptions_json or "{}",
        data_bank_version=(data_bank_version or "local_json_mirror")[:120],
        created_by_id=created_by_id if created_by_id is not None else proj.created_by_id,
    )
    db.add(ev)
    db.flush()
    return ev


def enqueue_outbox_job(
    db: Session,
    *,
    project_id: str,
    job_type: str = "estimation_pipeline",
    idempotency_key: str,
    payload: dict[str, Any] | None = None,
    max_attempts: int = 3,
) -> tuple[OutboxJob, bool]:
    """Idempotently enqueue an outbox job. Returns (job, created)."""
    clean_key = idempotency_key.strip()[:160]
    existing = db.query(OutboxJob).filter(OutboxJob.idempotency_key == clean_key).first()
    if existing is not None:
        return existing, False

    job = OutboxJob(
        idempotency_key=clean_key,
        project_id=project_id,
        job_type=job_type,
        payload_json=json.dumps(payload or {}, default=str),
        status="QUEUED",
        attempts=0,
        max_attempts=max(1, int(max_attempts)),
    )
    try:
        with db.begin_nested():
            db.add(job)
            db.flush()
        return job, True
    except IntegrityError:
        existing_after = (
            db.query(OutboxJob).filter(OutboxJob.idempotency_key == clean_key).first()
        )
        if existing_after is not None:
            return existing_after, False
        raise


def _load_staged_files(payload: dict[str, Any]) -> list[tuple[str, bytes]]:
    out: list[tuple[str, bytes]] = []
    for entry in payload.get("staged_files") or []:
        if not isinstance(entry, dict):
            continue
        fname = str(entry.get("filename") or "").strip()
        rel_path = str(entry.get("path") or "").strip()
        if not fname or not rel_path:
            continue
        p = Path(rel_path)
        if not p.is_absolute():
            p = UPLOADS_DIR / rel_path
        try:
            resolved = p.resolve()
            resolved.relative_to(UPLOADS_DIR.resolve())
        except Exception:
            logger.warning("outbox_staged_file_path_rejected", extra={"path": rel_path})
            continue
        if resolved.is_file():
            out.append((fname, resolved.read_bytes()))
    return out


def _default_estimation_pipeline_handler(db: Session, job: OutboxJob) -> int | None:
    from backend.routers.projects_router import run_estimation_pipeline

    payload = json.loads(job.payload_json or "{}")
    staged = _load_staged_files(payload)
    use_sample = bool(payload.get("use_sample", False))
    pacing = float(payload.get("pacing", 0.0))
    sample_preset = str(payload.get("sample_preset") or "commercial_tower")

    bind = db.get_bind()
    run_estimation_pipeline(
        bind=bind,
        project_id=job.project_id,
        uploaded_payloads=staged,
        use_sample=use_sample,
        pacing=pacing,
        sample_preset=sample_preset,
    )
    db.expire_all()
    proj = db.query(ProjectRun).filter(ProjectRun.id == job.project_id).first()
    if proj is None or proj.pipeline_stage == "FAILED":
        raise RuntimeError(
            proj.pipeline_message if proj is not None else "ProjectRun missing during outbox execution."
        )
    latest_ev = (
        db.query(EstimateVersion)
        .filter(EstimateVersion.project_id == job.project_id)
        .order_by(EstimateVersion.version_number.desc(), EstimateVersion.id.desc())
        .first()
    )
    return latest_ev.id if latest_ev is not None else None


def _execute_claimed_job(
    db: Session,
    job: OutboxJob,
    *,
    handlers: dict[str, JobHandler] | None = None,
    base_backoff_seconds: float = 1.0,
    now: datetime | None = None,
) -> OutboxJob:
    ref_now = now or _utcnow()
    handler_map: dict[str, JobHandler] = {
        "estimation_pipeline": _default_estimation_pipeline_handler,
    }
    if handlers:
        handler_map.update(handlers)

    handler = handler_map.get(job.job_type)
    try:
        if handler is None:
            raise ValueError(f"No handler registered for outbox job_type='{job.job_type}'.")
        ev_id = handler(db, job)
        job_reloaded = db.query(OutboxJob).filter(OutboxJob.id == job.id).first()
        if job_reloaded is None:
            return job
        job_reloaded.status = "SUCCEEDED"
        job_reloaded.last_error = None
        job_reloaded.next_run_at = None
        if ev_id is not None:
            job_reloaded.estimate_version_id = ev_id
        job_reloaded.updated_at = ref_now
        db.commit()
        db.refresh(job_reloaded)
        return job_reloaded
    except Exception as exc:
        err_msg = f"{type(exc).__name__}: {str(exc)}"[:1000]
        logger.warning(
            "outbox_job_failed",
            extra={"job_id": job.id, "job_type": job.job_type, "attempt": job.attempts, "error": err_msg},
        )
        db.rollback()
        job_reloaded = db.query(OutboxJob).filter(OutboxJob.id == job.id).first()
        if job_reloaded is None:
            return job
        job_reloaded.last_error = err_msg
        job_reloaded.updated_at = ref_now
        if job_reloaded.attempts >= job_reloaded.max_attempts:
            job_reloaded.status = "DEAD"
            job_reloaded.next_run_at = None
            proj = db.query(ProjectRun).filter(ProjectRun.id == job_reloaded.project_id).first()
            if proj is not None and proj.pipeline_stage != "LAUNCH":
                proj.pipeline_stage = "FAILED"
                proj.pipeline_message = f"Pipeline failed after {job_reloaded.attempts} attempts: {type(exc).__name__}"
        else:
            delay_s = compute_backoff_seconds(job_reloaded.attempts, base_seconds=base_backoff_seconds)
            job_reloaded.status = "RETRY_WAIT"
            job_reloaded.next_run_at = ref_now + timedelta(seconds=delay_s)
        db.commit()
        db.refresh(job_reloaded)
        return job_reloaded


def process_outbox_job_by_id(
    bind: Any,
    job_id: int,
    *,
    handlers: dict[str, JobHandler] | None = None,
    base_backoff_seconds: float = 1.0,
    now: datetime | None = None,
) -> OutboxJob | None:
    LocalSession = sessionmaker(bind=bind, autoflush=False, autocommit=False, expire_on_commit=False)
    db = LocalSession()
    ref_now = now or _utcnow()
    try:
        job = db.query(OutboxJob).filter(OutboxJob.id == job_id).first()
        if job is None:
            return None
        if job.status in ("SUCCEEDED", "DEAD", "RUNNING"):
            return job
        job.status = "RUNNING"
        job.attempts = int(job.attempts or 0) + 1
        job.updated_at = ref_now
        db.commit()
        return _execute_claimed_job(
            db,
            job,
            handlers=handlers,
            base_backoff_seconds=base_backoff_seconds,
            now=ref_now,
        )
    finally:
        db.close()


def process_next_outbox_job(
    bind: Any,
    *,
    handlers: dict[str, JobHandler] | None = None,
    base_backoff_seconds: float = 1.0,
    now: datetime | None = None,
) -> OutboxJob | None:
    LocalSession = sessionmaker(bind=bind, autoflush=False, autocommit=False, expire_on_commit=False)
    db = LocalSession()
    ref_now = now or _utcnow()
    try:
        job = (
            db.query(OutboxJob)
            .filter(
                or_(
                    OutboxJob.status == "QUEUED",
                    (OutboxJob.status == "RETRY_WAIT")
                    & ((OutboxJob.next_run_at.is_(None)) | (OutboxJob.next_run_at <= ref_now)),
                )
            )
            .order_by(OutboxJob.created_at.asc(), OutboxJob.id.asc())
            .first()
        )
        if job is None:
            return None
        job.status = "RUNNING"
        job.attempts = int(job.attempts or 0) + 1
        job.updated_at = ref_now
        db.commit()
        return _execute_claimed_job(
            db,
            job,
            handlers=handlers,
            base_backoff_seconds=base_backoff_seconds,
            now=ref_now,
        )
    finally:
        db.close()


def run_worker_loop(
    bind: Any = None,
    *,
    poll_interval_seconds: float = 1.0,
    max_jobs: int | None = None,
    handlers: dict[str, JobHandler] | None = None,
) -> int:
    target_bind = bind or default_engine
    processed = 0
    while max_jobs is None or processed < max_jobs:
        result = process_next_outbox_job(target_bind, handlers=handlers)
        if result is not None:
            processed += 1
            continue
        if max_jobs is not None:
            break
        time.sleep(max(0.1, float(poll_interval_seconds)))
    return processed


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logger.info("PLANIE outbox worker starting...")
    run_worker_loop()


if __name__ == "__main__":
    main()

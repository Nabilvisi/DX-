from __future__ import annotations

import json
from pathlib import Path
import tempfile
from typing import Annotated, Any, Literal
from zipfile import BadZipFile

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from openpyxl.utils.exceptions import InvalidFileException
from sqlalchemy.orm import Session

from backend.auth import get_current_user, require_pm_user
from backend.config import DATA_DIR, SAMPLE_DATA_DIR, settings
from backend.database import get_db
from backend.models import AuditLog, User
from backend.schemas import BenchmarkExcelUploadResponse, BenchmarkSyncResponse
from backend.scripts.import_benchmarks import (
    generate_anonymized_15_workbook,
    generate_template,
    import_benchmarks_from_excel,
)
from backend.security import validate_upload
from backend.services.file_parser import ensure_sample_spec_pdf
from backend.services.sharepoint_provider import get_sharepoint_provider, reset_sharepoint_provider

router = APIRouter(prefix="/api", tags=["benchmarks"])


@router.get("/benchmarks")
def list_historical_benchmarks(
    current_user: Annotated[User, Depends(get_current_user)],
) -> dict[str, Any]:
    provider = get_sharepoint_provider()
    projects = provider.list_projects()
    if current_user.role == "cm":
        sanitized: list[dict[str, Any]] = []
        for p in projects:
            cp = dict(p)
            cp.pop("unit_cost_usd_per_sqm", None)
            cp.pop("cost_distribution_pct", None)
            sanitized.append(cp)
        projects = sanitized

    return {
        "repository": provider.get_repository_metadata(),
        "projects": projects,
    }


@router.post("/benchmarks/sync", response_model=BenchmarkSyncResponse)
def sync_sharepoint_benchmarks(
    pm_user: Annotated[User, Depends(require_pm_user)],
    db: Annotated[Session, Depends(get_db)],
) -> BenchmarkSyncResponse:
    provider = get_sharepoint_provider()
    result = provider.refresh(force=True)
    db.add(
        AuditLog(
            project_id=None,
            user_id=pm_user.id,
            user_name=pm_user.full_name,
            action="BENCHMARKS_SYNCED",
            details_json=json.dumps(
                {
                    "source": result["source"],
                    "status": result["status"],
                    "record_count": result["record_count"],
                    "error_class": result.get("error_class"),
                    "detail": result.get("detail", ""),
                },
                default=str,
            ),
        )
    )
    db.commit()
    return BenchmarkSyncResponse(**result)


@router.get("/benchmarks/template")
def download_benchmark_template(
    pm_user: Annotated[User, Depends(require_pm_user)],
    preset: Annotated[Literal["starter_6", "anonymized_15"], Query()] = "starter_6",
) -> FileResponse:
    """Download the Shimizu historical project benchmarks Excel template (PM only)."""
    _ = pm_user
    if preset == "anonymized_15":
        template_path = DATA_DIR / "shimizu_benchmarks_15_anonymized.xlsx"
        if not template_path.exists():
            generate_anonymized_15_workbook(template_path)
        filename = "shimizu_benchmarks_15_anonymized.xlsx"
    else:
        template_path = DATA_DIR / "shimizu_benchmarks_template.xlsx"
        if not template_path.exists():
            generate_template(template_path, json_path=Path(settings.HISTORICAL_JSON_PATH))
        filename = "shimizu_benchmarks_template.xlsx"
    return FileResponse(
        path=str(template_path),
        filename=filename,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def _format_excel_validation_detail(exc: ValueError) -> dict[str, Any]:
    lines = [
        line.strip()[2:].strip() if line.strip().startswith("- ") else line.strip()
        for line in str(exc).splitlines()
        if line.strip()
    ]
    if len(lines) > 1 and lines[0].lower().startswith("excel validation failed"):
        return {"message": lines[0], "errors": lines[1:]}
    return {"message": str(exc), "errors": lines}


@router.post("/benchmarks/upload-excel", response_model=BenchmarkExcelUploadResponse)
async def upload_benchmark_excel(
    pm_user: Annotated[User, Depends(require_pm_user)],
    db: Annotated[Session, Depends(get_db)],
    file: UploadFile = File(...),
) -> BenchmarkExcelUploadResponse:
    """Validate and merge an uploaded .xlsx benchmark workbook atomically (PM only)."""
    filename = Path(file.filename or "benchmarks.xlsx").name
    ext = Path(filename).suffix.lower()
    if ext != ".xlsx":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file extension '{ext or 'none'}'. Upload a valid .xlsx Excel workbook.",
        )

    raw = await file.read()
    if not raw:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Uploaded file '{filename}' is empty.",
        )

    validate_upload(filename, raw)

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_xlsx = Path(tmpdir) / filename
        tmp_xlsx.write_bytes(raw)
        try:
            summary = import_benchmarks_from_excel(
                tmp_xlsx,
                json_path=Path(settings.HISTORICAL_JSON_PATH),
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail=_format_excel_validation_detail(exc),
            ) from exc
        except (BadZipFile, InvalidFileException, KeyError, OSError) as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Uploaded file '{filename}' is not a readable .xlsx workbook.",
            ) from exc

    reset_sharepoint_provider()
    provider = get_sharepoint_provider()
    sync_result = provider.refresh(force=True)
    total_count = int(summary["total_benchmarks"])
    detail_msg = (
        f"Synced {total_count} projects "
        f"(+{summary['inserted']} added, {summary['updated']} updated from {filename})."
    )

    db.add(
        AuditLog(
            project_id=None,
            user_id=pm_user.id,
            user_name=pm_user.full_name,
            action="BENCHMARKS_SYNCED",
            details_json=json.dumps(
                {
                    "source": "excel_ui_upload",
                    "filename": filename,
                    "status": sync_result["status"],
                    "record_count": total_count,
                    "rows_validated": summary["rows_validated"],
                    "inserted": summary["inserted"],
                    "updated": summary["updated"],
                    "batch_deduplicated": summary["batch_deduplicated"],
                    "detail": detail_msg,
                },
                default=str,
            ),
        )
    )
    db.commit()

    return BenchmarkExcelUploadResponse(
        status=str(sync_result["status"]),
        source="excel_ui_upload",
        record_count=total_count,
        total_benchmarks=total_count,
        rows_validated=int(summary["rows_validated"]),
        inserted=int(summary["inserted"]),
        updated=int(summary["updated"]),
        batch_deduplicated=int(summary["batch_deduplicated"]),
        synced_at=sync_result["synced_at"],
        detail=detail_msg,
    )


@router.get("/sample-files/{filename}")
def download_sample_file(filename: str) -> FileResponse:
    allowed = {"commercial_tower_schedule.csv", "commercial_tower_specs.pdf"}
    if filename not in allowed:
        raise HTTPException(status_code=404, detail="Sample file not found.")
    target = SAMPLE_DATA_DIR / filename
    if filename == "commercial_tower_specs.pdf":
        ensure_sample_spec_pdf(target)
    if not target.exists():
        raise HTTPException(status_code=404, detail="Sample file missing on disk.")
    media_type = "application/pdf" if filename.endswith(".pdf") else "text/csv"
    return FileResponse(path=str(target), filename=filename, media_type=media_type)

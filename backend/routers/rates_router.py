from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Literal
from zipfile import BadZipFile

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import Response
from openpyxl.utils.exceptions import InvalidFileException
from sqlalchemy import or_
from sqlalchemy.orm import Session

from backend.auth import require_pm_user
from backend.database import get_db
from backend.models import AuditLog, PrivateRateItem, User
from backend.schemas import (
    PrivateRateCreate,
    PrivateRateImportResponse,
    PrivateRateResponse,
    PrivateRateTierResolveRequest,
    PrivateRateTierResolveResponse,
    PrivateRateUpdate,
)
from backend.security import validate_upload
from backend.services.rate_library import (
    generate_rate_template_csv,
    generate_rate_template_xlsx,
    parse_rate_upload,
    private_rate_to_dict,
    resolve_tier_rate,
    upsert_private_rates,
)

router = APIRouter(prefix="/api/rates", tags=["rates"])


@router.get("", response_model=list[PrivateRateResponse])
def list_private_rates(
    pm_user: Annotated[User, Depends(require_pm_user)],
    db: Annotated[Session, Depends(get_db)],
    category: Annotated[str | None, Query()] = None,
    section_code: Annotated[str | None, Query()] = None,
    search: Annotated[str | None, Query()] = None,
    include_inactive: Annotated[bool, Query()] = False,
) -> list[PrivateRateResponse]:
    _ = pm_user
    q = db.query(PrivateRateItem)
    if not include_inactive:
        q = q.filter(PrivateRateItem.is_active.is_(True))
    if category:
        q = q.filter(PrivateRateItem.category == category)
    if section_code:
        q = q.filter(PrivateRateItem.section_code == section_code)
    if search and search.strip():
        like_pat = f"%{search.strip()}%"
        q = q.filter(
            or_(
                PrivateRateItem.rate_code.ilike(like_pat),
                PrivateRateItem.name.ilike(like_pat),
                PrivateRateItem.section_code.ilike(like_pat),
            )
        )
    rows = q.order_by(PrivateRateItem.category.asc(), PrivateRateItem.rate_code.asc()).all()
    return [PrivateRateResponse(**private_rate_to_dict(r)) for r in rows]


@router.get("/template")
def download_private_rate_template(
    pm_user: Annotated[User, Depends(require_pm_user)],
    format: Annotated[Literal["xlsx", "csv"], Query()] = "xlsx",
) -> Response:
    _ = pm_user
    if format == "csv":
        return Response(
            content=generate_rate_template_csv(),
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": 'attachment; filename="PLANIE_Private_Rate_Template.csv"',
                "Access-Control-Expose-Headers": "Content-Disposition",
            },
        )
    return Response(
        content=generate_rate_template_xlsx(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": 'attachment; filename="PLANIE_Private_Rate_Template.xlsx"',
            "Access-Control-Expose-Headers": "Content-Disposition",
        },
    )


@router.post("", response_model=PrivateRateResponse, status_code=status.HTTP_201_CREATED)
def create_private_rate(
    payload: PrivateRateCreate,
    pm_user: Annotated[User, Depends(require_pm_user)],
    db: Annotated[Session, Depends(get_db)],
) -> PrivateRateResponse:
    code = payload.rate_code.strip()
    existing = db.query(PrivateRateItem).filter(PrivateRateItem.rate_code == code).first()
    if existing:
        raise HTTPException(
            status_code=409,
            detail=f"Private rate code '{code}' already exists.",
        )

    tiers = sorted([t.model_dump() for t in payload.tier_rules], key=lambda t: t["max_value"])
    item = PrivateRateItem(
        rate_code=code,
        section_code=payload.section_code.strip(),
        category=payload.category.strip(),
        name=payload.name.strip(),
        unit=payload.unit.strip(),
        currency=payload.currency,
        unit_rate_native=round(float(payload.unit_rate_native), 4),
        tier_rules_json=json.dumps(tiers),
        source_tag=payload.source_tag.strip() or "manual",
        notes=payload.notes.strip(),
        is_active=True,
        updated_by_id=pm_user.id,
    )
    db.add(item)
    db.add(
        AuditLog(
            project_id=None,
            user_id=pm_user.id,
            user_name=pm_user.full_name,
            action="PRIVATE_RATE_CREATED",
            details_json=json.dumps({"rate_code": code, "category": item.category, "currency": item.currency}),
        )
    )
    db.commit()
    db.refresh(item)
    return PrivateRateResponse(**private_rate_to_dict(item))


@router.post("/import", response_model=PrivateRateImportResponse)
async def import_private_rates(
    pm_user: Annotated[User, Depends(require_pm_user)],
    db: Annotated[Session, Depends(get_db)],
    file: UploadFile = File(...),
    source_tag: Annotated[str, Form()] = "upload",
) -> PrivateRateImportResponse:
    filename = Path(file.filename or "rates.xlsx").name
    ext = Path(filename).suffix.lower()
    if ext not in {".csv", ".xlsx"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file extension '{ext or 'none'}'. Upload a .csv or .xlsx file.",
        )

    raw = await file.read()
    if not raw:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Uploaded file '{filename}' is empty.",
        )

    validate_upload(filename, raw)

    try:
        parsed_rows = parse_rate_upload(filename, raw)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (BadZipFile, InvalidFileException, KeyError, OSError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Uploaded file '{filename}' is not a readable CSV or Excel workbook.",
        ) from exc

    tag = (source_tag or "").strip() or f"upload:{filename}"
    result = upsert_private_rates(db, parsed_rows, pm_user, source_tag=tag)
    return PrivateRateImportResponse(
        filename=filename,
        source_tag=result["source_tag"],
        created=result["created"],
        updated=result["updated"],
        total=result["total"],
        items=[PrivateRateResponse(**it) for it in result["items"]],
    )


@router.patch("/{rate_code}", response_model=PrivateRateResponse)
def update_private_rate(
    rate_code: str,
    payload: PrivateRateUpdate,
    pm_user: Annotated[User, Depends(require_pm_user)],
    db: Annotated[Session, Depends(get_db)],
) -> PrivateRateResponse:
    item = db.query(PrivateRateItem).filter(PrivateRateItem.rate_code == rate_code).first()
    if not item:
        raise HTTPException(status_code=404, detail=f"Private rate '{rate_code}' not found.")

    if payload.section_code is not None:
        item.section_code = payload.section_code.strip()
    if payload.category is not None:
        item.category = payload.category.strip()
    if payload.name is not None:
        item.name = payload.name.strip()
    if payload.unit is not None:
        item.unit = payload.unit.strip()
    if payload.currency is not None:
        item.currency = payload.currency
    if payload.unit_rate_native is not None:
        item.unit_rate_native = round(float(payload.unit_rate_native), 4)
    if payload.tier_rules is not None:
        tiers = sorted([t.model_dump() for t in payload.tier_rules], key=lambda t: t["max_value"])
        item.tier_rules_json = json.dumps(tiers)
    if payload.source_tag is not None:
        item.source_tag = payload.source_tag.strip() or "manual"
    if payload.notes is not None:
        item.notes = payload.notes.strip()
    if payload.is_active is not None:
        item.is_active = bool(payload.is_active)
    item.updated_by_id = pm_user.id

    db.add(
        AuditLog(
            project_id=None,
            user_id=pm_user.id,
            user_name=pm_user.full_name,
            action="PRIVATE_RATE_UPDATED",
            details_json=json.dumps({"rate_code": item.rate_code, "is_active": item.is_active}),
        )
    )
    db.commit()
    db.refresh(item)
    return PrivateRateResponse(**private_rate_to_dict(item))


@router.delete("/{rate_code}", status_code=status.HTTP_200_OK)
def deactivate_private_rate(
    rate_code: str,
    pm_user: Annotated[User, Depends(require_pm_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, object]:
    item = db.query(PrivateRateItem).filter(PrivateRateItem.rate_code == rate_code).first()
    if not item:
        raise HTTPException(status_code=404, detail=f"Private rate '{rate_code}' not found.")
    item.is_active = False
    item.updated_by_id = pm_user.id
    db.add(
        AuditLog(
            project_id=None,
            user_id=pm_user.id,
            user_name=pm_user.full_name,
            action="PRIVATE_RATE_DEACTIVATED",
            details_json=json.dumps({"rate_code": item.rate_code}),
        )
    )
    db.commit()
    return {"rate_code": item.rate_code, "is_active": False}


@router.post("/{rate_code}/resolve-tier", response_model=PrivateRateTierResolveResponse)
def resolve_private_rate_tier(
    rate_code: str,
    payload: PrivateRateTierResolveRequest,
    pm_user: Annotated[User, Depends(require_pm_user)],
    db: Annotated[Session, Depends(get_db)],
) -> PrivateRateTierResolveResponse:
    _ = pm_user
    item = (
        db.query(PrivateRateItem)
        .filter(PrivateRateItem.rate_code == rate_code, PrivateRateItem.is_active.is_(True))
        .first()
    )
    if not item:
        raise HTTPException(status_code=404, detail=f"Active private rate '{rate_code}' not found.")
    resolved, label = resolve_tier_rate(item, float(payload.lookup_value))
    return PrivateRateTierResolveResponse(
        rate_code=item.rate_code,
        lookup_value=float(payload.lookup_value),
        resolved_rate=resolved,
        currency=(item.currency or "IDR").upper(),  # type: ignore[arg-type]
        matched_tier_label=label,
    )

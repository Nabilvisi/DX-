from __future__ import annotations

import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from backend.auth import get_current_user, require_pm_user
from backend.database import get_db
from backend.models import AuditLog, FormulaTemplate, User
from backend.schemas import (
    FormulaCalcType,
    FormulaPreviewRequest,
    FormulaPreviewResponse,
    FormulaTemplateCreate,
    FormulaTemplateResponse,
    FormulaTemplateUpdate,
)
from backend.services.boq_engine import formula_template_to_dict, seed_default_formulas
from backend.services.formula_evaluator import (
    FormulaEvaluationError,
    FormulaSyntaxError,
    ParsedRef,
    evaluate_expression,
    inspect_formula_details,
    validate_formula_definition,
)

router = APIRouter(prefix="/api/formulas", tags=["formulas"])


@router.get("", response_model=list[FormulaTemplateResponse])
def list_formula_templates(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    category: Annotated[str | None, Query()] = None,
    calc_type: Annotated[FormulaCalcType | None, Query()] = None,
    include_inactive: Annotated[bool, Query()] = False,
) -> list[FormulaTemplateResponse]:
    _ = current_user
    seed_default_formulas(db)
    q = db.query(FormulaTemplate)
    if not include_inactive:
        q = q.filter(FormulaTemplate.is_active.is_(True))
    if category:
        q = q.filter(FormulaTemplate.category == category)
    if calc_type:
        q = q.filter(FormulaTemplate.calc_type == calc_type)
    rows = q.order_by(FormulaTemplate.category.asc(), FormulaTemplate.code.asc()).all()
    return [FormulaTemplateResponse(**formula_template_to_dict(r)) for r in rows]


@router.post("/preview", response_model=FormulaPreviewResponse)
def preview_formula_expression(
    payload: FormulaPreviewRequest,
    current_user: Annotated[User, Depends(get_current_user)],
) -> FormulaPreviewResponse:
    _ = current_user
    try:
        vars_used, refs, params_used = inspect_formula_details(payload.expression)
        ref_map = {k.strip(): float(v) for k, v in (payload.ref_values or {}).items()}
        param_map = {k.strip(): float(v) for k, v in (payload.params or {}).items()}

        def _preview_ref_resolver(parsed: ParsedRef) -> float:
            full_key = f"{parsed.item_code}.{parsed.field}"
            if full_key in ref_map:
                return ref_map[full_key]
            if parsed.item_code in ref_map:
                return ref_map[parsed.item_code]
            raise FormulaEvaluationError(
                f'Provide sample value in ref_values for "{full_key}" (or "{parsed.item_code}").'
            )

        res = evaluate_expression(
            payload.expression,
            payload.inputs,
            rounding_mode=payload.rounding_mode,
            ref_resolver=_preview_ref_resolver,
            params=param_map if param_map else None,
        )
        return FormulaPreviewResponse(
            valid=True,
            raw_value=res["raw_value"],
            value=res["value"],
            rounding_mode=res["rounding_mode"],
            substituted_expression=res["substituted_expression"],
            variables_used=vars_used,
            referenced_items=[f"{r.item_code}.{r.field}" for r in refs],
            parameters_used=params_used,
        )
    except (FormulaSyntaxError, FormulaEvaluationError) as exc:
        try:
            vars_used, refs, params_used = inspect_formula_details(payload.expression)
            ref_items = [f"{r.item_code}.{r.field}" for r in refs]
        except FormulaSyntaxError:
            vars_used, ref_items, params_used = [], [], []
        return FormulaPreviewResponse(
            valid=False,
            rounding_mode=payload.rounding_mode,
            variables_used=vars_used,
            referenced_items=ref_items,
            parameters_used=params_used,
            error=str(exc),
        )


@router.get("/{code}", response_model=FormulaTemplateResponse)
def get_formula_template(
    code: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> FormulaTemplateResponse:
    _ = current_user
    seed_default_formulas(db)
    tpl = db.query(FormulaTemplate).filter(FormulaTemplate.code == code).first()
    if not tpl:
        raise HTTPException(status_code=404, detail=f"Formula template '{code}' not found.")
    return FormulaTemplateResponse(**formula_template_to_dict(tpl))


@router.post("", response_model=FormulaTemplateResponse, status_code=status.HTTP_201_CREATED)
def create_formula_template(
    payload: FormulaTemplateCreate,
    pm_user: Annotated[User, Depends(require_pm_user)],
    db: Annotated[Session, Depends(get_db)],
) -> FormulaTemplateResponse:
    seed_default_formulas(db)
    existing = db.query(FormulaTemplate).filter(FormulaTemplate.code == payload.code).first()
    if existing:
        raise HTTPException(
            status_code=409,
            detail=f"Formula template code '{payload.code}' already exists.",
        )

    vars_schema_dicts = [v.model_dump() for v in payload.variables_schema]
    try:
        validate_formula_definition(
            payload.expression,
            vars_schema_dicts,
            rounding_mode=payload.rounding_mode,
        )
    except (FormulaSyntaxError, FormulaEvaluationError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    tpl = FormulaTemplate(
        code=payload.code.strip(),
        name=payload.name.strip(),
        description=payload.description.strip(),
        category=payload.category.strip(),
        calc_type=payload.calc_type,
        expression=payload.expression.strip(),
        variables_schema_json=json.dumps(vars_schema_dicts),
        output_unit=payload.output_unit.strip(),
        rounding_mode=payload.rounding_mode,
        version=1,
        is_active=True,
        created_by_id=pm_user.id,
    )
    db.add(tpl)
    db.flush()
    db.add(
        AuditLog(
            project_id=None,
            user_id=pm_user.id,
            user_name=pm_user.full_name,
            action="FORMULA_TEMPLATE_CREATED",
            details_json=json.dumps(
                {
                    "code": tpl.code,
                    "version": tpl.version,
                    "calc_type": tpl.calc_type,
                    "output_unit": tpl.output_unit,
                }
            ),
        )
    )
    db.commit()
    db.refresh(tpl)
    return FormulaTemplateResponse(**formula_template_to_dict(tpl))


@router.patch("/{code}", response_model=FormulaTemplateResponse)
def update_formula_template(
    code: str,
    payload: FormulaTemplateUpdate,
    pm_user: Annotated[User, Depends(require_pm_user)],
    db: Annotated[Session, Depends(get_db)],
) -> FormulaTemplateResponse:
    seed_default_formulas(db)
    tpl = db.query(FormulaTemplate).filter(FormulaTemplate.code == code).first()
    if not tpl:
        raise HTTPException(status_code=404, detail=f"Formula template '{code}' not found.")

    new_expr = payload.expression.strip() if payload.expression is not None else tpl.expression
    new_vars = (
        [v.model_dump() for v in payload.variables_schema]
        if payload.variables_schema is not None
        else json.loads(tpl.variables_schema_json or "[]")
    )
    new_rounding = payload.rounding_mode or tpl.rounding_mode

    formula_logic_changed = (
        (payload.expression is not None and new_expr != tpl.expression)
        or payload.variables_schema is not None
        or (payload.rounding_mode is not None and new_rounding != tpl.rounding_mode)
    )

    if formula_logic_changed:
        try:
            validate_formula_definition(new_expr, new_vars, rounding_mode=new_rounding)
        except (FormulaSyntaxError, FormulaEvaluationError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        tpl.version += 1

    if payload.name is not None:
        tpl.name = payload.name.strip()
    if payload.description is not None:
        tpl.description = payload.description.strip()
    if payload.category is not None:
        tpl.category = payload.category.strip()
    if payload.calc_type is not None:
        tpl.calc_type = payload.calc_type
    tpl.expression = new_expr
    tpl.variables_schema_json = json.dumps(new_vars)
    if payload.output_unit is not None:
        tpl.output_unit = payload.output_unit.strip()
    tpl.rounding_mode = new_rounding
    if payload.is_active is not None:
        tpl.is_active = bool(payload.is_active)

    db.add(
        AuditLog(
            project_id=None,
            user_id=pm_user.id,
            user_name=pm_user.full_name,
            action="FORMULA_TEMPLATE_UPDATED",
            details_json=json.dumps(
                {
                    "code": tpl.code,
                    "version": tpl.version,
                    "is_active": tpl.is_active,
                }
            ),
        )
    )
    db.commit()
    db.refresh(tpl)
    return FormulaTemplateResponse(**formula_template_to_dict(tpl))

from __future__ import annotations

import json
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.auth import get_current_user
from backend.config import settings
from backend.database import get_db
from backend.models import ChatMessage, ProjectRun, User
from backend.routers.projects_router import build_dashboard_response, ensure_project_access
from backend.schemas import ChatHistoryResponse, ChatMessageItem, ChatRequest
from backend.security import rate_limit
from backend.services.ai_engine import (
    AiChatResult,
    _deterministic_engineering_reply,
    build_citations,
    build_suggested_prompts,
    get_active_ai_provider,
    run_ai_chat,
    sanitize_context_for_role,
)

logger = logging.getLogger("planie.chat")
router = APIRouter(prefix="/api/projects", tags=["chat"])


def _is_commercial_chat_text(text: str) -> bool:
    tl = text.lower()
    return ("$" in text) or any(
        kw in tl
        for kw in ("preliminary cost", "unit_cost_usd_per_sqm", "total_cost_millions", "cost_module", "cash flow", "margin")
    )


def _filter_cm_citations(cits: list[Any]) -> list[Any]:
    return [
        c
        for c in cits
        if isinstance(c, dict)
        and c.get("id") != "P3"
        and "$" not in str(c.get("label", ""))
        and "$" not in str(c.get("detail", ""))
    ]


@router.get("/{project_id}/chat", response_model=ChatHistoryResponse)
def get_project_chat_history(
    project_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> ChatHistoryResponse:
    proj = db.query(ProjectRun).filter(ProjectRun.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project estimation run not found.")
    ensure_project_access(db, proj, current_user)

    dash = build_dashboard_response(proj, current_user)
    rows = (
        db.query(ChatMessage)
        .filter(ChatMessage.project_id == project_id)
        .order_by(ChatMessage.created_at.asc(), ChatMessage.id.asc())
        .all()
    )
    items: list[ChatMessageItem] = []
    for r in rows:
        if current_user.role == "cm" and _is_commercial_chat_text(r.content):
            continue
        try:
            cits = json.loads(r.citations_json) if r.citations_json else []
        except Exception:
            cits = []
        if not isinstance(cits, list):
            cits = []
        if current_user.role == "cm":
            cits = _filter_cm_citations(cits)
        items.append(
            ChatMessageItem(
                id=r.id,
                sender=r.sender,  # type: ignore[arg-type]
                content=r.content,
                provider_used=r.provider_used,
                latency_ms=r.latency_ms,
                citations=cits,
                created_at=r.created_at,
            )
        )

    return ChatHistoryResponse(
        messages=items,
        suggested_prompts=build_suggested_prompts(dash.model_dump(), current_user.role),
        active_provider=get_active_ai_provider(),
    )


@router.post(
    "/{project_id}/chat",
    dependencies=[Depends(rate_limit("chat", lambda: settings.RATE_LIMIT_CHAT_PER_MINUTE))],
)
def send_project_chat_message(
    project_id: str,
    payload: ChatRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, object]:
    proj = db.query(ProjectRun).filter(ProjectRun.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project estimation run not found.")
    ensure_project_access(db, proj, current_user)

    dash = build_dashboard_response(proj, current_user, requested_mode=payload.active_mode)

    user_msg = ChatMessage(
        project_id=project_id,
        sender="user",
        content=payload.message.strip(),
        provider_used="human",
    )
    db.add(user_msg)
    db.flush()

    try:
        result = run_ai_chat(
            message=payload.message.strip(),
            project_context=dash.model_dump(),
            user_role=current_user.role,
            active_mode=dash.active_mode,
            db=db,
            current_user=current_user,
            project_id=project_id,
        )
    except Exception as exc:
        err_cls = type(exc).__name__
        logger.warning("chat_router_emergency_fallback", extra={"error_class": err_cls})
        sanitized_ctx = sanitize_context_for_role(
            dash.model_dump(),
            user_role=current_user.role,
            active_mode=dash.active_mode,
        )
        cits = build_citations(sanitized_ctx, user_role=current_user.role)
        reply = _deterministic_engineering_reply(payload.message.strip(), sanitized_ctx, current_user.role)
        result = AiChatResult(
            text=reply,
            provider_used="rule_engine",
            latency_ms=1,
            citations=cits,
            fallback_used=True,
            fallback_notice=f"Switched to Local Rule Engine ({err_cls}).",
        )
    bot_msg = ChatMessage(
        project_id=project_id,
        sender="assistant",
        content=result.text,
        provider_used=result.provider_used,
        latency_ms=result.latency_ms,
        citations_json=json.dumps(result.citations, default=str),
    )
    db.add(bot_msg)
    db.commit()
    db.refresh(user_msg)
    db.refresh(bot_msg)

    return {
        "user_message": ChatMessageItem(
            id=user_msg.id,
            sender="user",
            content=user_msg.content,
            provider_used=user_msg.provider_used,
            latency_ms=None,
            citations=[],
            created_at=user_msg.created_at,
        ),
        "assistant_message": ChatMessageItem(
            id=bot_msg.id,
            sender="assistant",
            content=bot_msg.content,
            provider_used=bot_msg.provider_used,
            latency_ms=bot_msg.latency_ms,
            citations=result.citations,
            created_at=bot_msg.created_at,
        ),
        "provider_used": result.provider_used,
        "latency_ms": result.latency_ms,
        "citations": result.citations,
        "fallback_used": result.fallback_used,
        "fallback_notice": result.fallback_notice,
    }

from __future__ import annotations

from collections.abc import AsyncIterator
import json
import logging
import time
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
import httpx
from sqlalchemy.orm import Session

from backend.auth import get_current_user
from backend.config import settings
from backend.database import get_db
from backend.models import AuditLog, ChatMessage, ProjectRun, User
from backend.routers.projects_router import build_dashboard_response, ensure_project_access
from backend.schemas import ChatHistoryResponse, ChatMessageItem, ChatRequest
from backend.security import rate_limit
from backend.services.ai_engine import (
    AiChatResult,
    _build_local_llm_system_instruction,
    _build_system_instruction,
    _deterministic_engineering_reply,
    _extract_openai_chat_text,
    _extract_token_usage,
    _provider_candidate_order,
    _try_deterministic_boq_whatif,
    build_ai_chat_cache_key,
    build_citations,
    build_suggested_prompts,
    get_active_ai_provider,
    get_ai_concurrency_semaphore,
    get_cached_ai_chat,
    get_model_name_for_provider,
    is_ai_kill_switch_active,
    run_ai_chat,
    sanitize_context_for_role,
    set_cached_ai_chat,
    should_attach_wbs_tool,
)
from backend.services.rbac_sanitizer import (
    contains_commercial_content,
    is_cost_restricted,
    sanitize_citations,
    sanitize_dashboard_payload,
)
from backend.services.boq_whatif import (
    BOQ_WHATIF_TOOL_SCHEMA,
    dispatch_boq_whatif_tool_call,
    should_attach_boq_whatif_tool,
)
from backend.services.wbs_checker import WBS_CHECK_TOOL_SCHEMA, dispatch_wbs_tool_call

logger = logging.getLogger("planie.chat")
router = APIRouter(prefix="/api/projects", tags=["chat"])


def _is_commercial_chat_text(text: str) -> bool:
    return contains_commercial_content(text)


def _filter_cm_citations(cits: list[object]) -> list[dict[str, object]]:
    return sanitize_citations(cits, role="cm")


def _sse_format(event_type: str, payload: dict[str, Any]) -> str:
    data = json.dumps({"type": event_type, **payload}, default=str)
    return f"event: {event_type}\ndata: {data}\n\n"


def _chunk_text_for_stream(text: str, chunk_size: int = 24) -> list[str]:
    if not text:
        return []
    words = text.split(" ")
    chunks: list[str] = []
    buf: list[str] = []
    buf_len = 0
    for idx, word in enumerate(words):
        piece = word if idx == 0 else " " + word
        if buf and buf_len + len(piece) > chunk_size:
            chunks.append("".join(buf))
            buf = [piece]
            buf_len = len(piece)
        else:
            buf.append(piece)
            buf_len += len(piece)
    if buf:
        chunks.append("".join(buf))
    return chunks


_SHARED_ASYNC_HTTP_CLIENT: httpx.AsyncClient | None = None
_SHARED_CLIENT_TIMEOUT: float = 0.0


def get_chat_http_client() -> httpx.AsyncClient:
    """Return a shared keep-alive AsyncClient for local/enterprise LLM requests."""
    global _SHARED_ASYNC_HTTP_CLIENT, _SHARED_CLIENT_TIMEOUT
    read_timeout = max(5.0, float(settings.LLM_TIMEOUT_SECONDS or 90.0))
    if (
        _SHARED_ASYNC_HTTP_CLIENT is None
        or _SHARED_ASYNC_HTTP_CLIENT.is_closed
        or _SHARED_CLIENT_TIMEOUT != read_timeout
    ):
        timeout_cfg = httpx.Timeout(connect=10.0, read=read_timeout, write=30.0, pool=10.0)
        limits = httpx.Limits(max_connections=32, max_keepalive_connections=16, keepalive_expiry=60.0)
        _SHARED_ASYNC_HTTP_CLIENT = httpx.AsyncClient(timeout=timeout_cfg, limits=limits)
        _SHARED_CLIENT_TIMEOUT = read_timeout
    return _SHARED_ASYNC_HTTP_CLIENT


def reset_chat_http_client() -> None:
    """Drop the pooled client reference so tests/mocks always bind a fresh AsyncClient."""
    global _SHARED_ASYNC_HTTP_CLIENT, _SHARED_CLIENT_TIMEOUT
    _SHARED_ASYNC_HTTP_CLIENT = None
    _SHARED_CLIENT_TIMEOUT = 0.0


async def aclose_chat_http_client() -> None:
    """Close the shared AsyncClient cleanly during application shutdown."""
    global _SHARED_ASYNC_HTTP_CLIENT, _SHARED_CLIENT_TIMEOUT
    client = _SHARED_ASYNC_HTTP_CLIENT
    _SHARED_ASYNC_HTTP_CLIENT = None
    _SHARED_CLIENT_TIMEOUT = 0.0
    if client is not None and not client.is_closed:
        await client.aclose()


async def _stream_local_llm_turn(
    messages: list[dict[str, Any]],
    *,
    tools: list[dict[str, Any]] | None = None,
) -> AsyncIterator[dict[str, Any]]:
    base = (settings.LOCAL_LLM_BASE_URL or "").strip().rstrip("/")
    if not base:
        raise ValueError("LOCAL_LLM_BASE_URL is not configured.")
    url = base if base.endswith("/chat/completions") else f"{base}/chat/completions"
    headers: dict[str, str] = {"Content-Type": "application/json"}
    api_key = (settings.LOCAL_LLM_API_KEY or "").strip()
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    def _build_body(include_tools: bool) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": (settings.LOCAL_LLM_MODEL or "qwen2.5:3b").strip(),
            "messages": messages,
            "temperature": 0.1,
            "max_tokens": max(32, int(settings.LLM_MAX_TOKENS or 320)),
            "stream": True,
            "options": {"num_ctx": int(settings.LLM_NUM_CTX or 4096)},
        }
        keep_alive = (settings.LOCAL_LLM_KEEP_ALIVE or "").strip()
        if keep_alive:
            payload["keep_alive"] = keep_alive
        if include_tools and tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        return payload

    client = get_chat_http_client()
    attempts = [True, False] if tools else [False]
    for attempt_idx, include_tools in enumerate(attempts):
        body = _build_body(include_tools)
        async with client.stream("POST", url, headers=headers, json=body) as resp:
            if resp.status_code == 400 and include_tools and attempt_idx + 1 < len(attempts):
                await resp.aread()
                continue
            resp.raise_for_status()
            content_type = (resp.headers.get("content-type") or "").lower()
            if "text/event-stream" in content_type:
                parts: list[str] = []
                tool_calls_by_idx: dict[int, dict[str, Any]] = {}
                usage: dict[str, int] = {}
                async for raw_line in resp.aiter_lines():
                    line = raw_line.strip()
                    if not line or not line.startswith("data:"):
                        continue
                    payload_str = line[5:].strip()
                    if not payload_str or payload_str == "[DONE]":
                        continue
                    try:
                        ev = json.loads(payload_str)
                    except Exception:
                        continue
                    if not isinstance(ev, dict):
                        continue
                    ev_usage = _extract_token_usage(ev)
                    if ev_usage:
                        usage.update(ev_usage)
                    choices = ev.get("choices")
                    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
                        continue
                    delta = choices[0].get("delta") or choices[0].get("message") or {}
                    if not isinstance(delta, dict):
                        continue
                    piece = delta.get("content")
                    if isinstance(piece, str) and piece:
                        parts.append(piece)
                        yield {"kind": "delta", "delta": piece}
                    tc_deltas = delta.get("tool_calls")
                    if isinstance(tc_deltas, list):
                        for tc_d in tc_deltas:
                            if not isinstance(tc_d, dict):
                                continue
                            idx = int(tc_d.get("index", 0) or 0)
                            entry = tool_calls_by_idx.setdefault(
                                idx,
                                {
                                    "id": str(tc_d.get("id") or f"call_wbs_{idx}"),
                                    "type": str(tc_d.get("type") or "function"),
                                    "function": {"name": "", "arguments": ""},
                                },
                            )
                            if tc_d.get("id"):
                                entry["id"] = str(tc_d["id"])
                            fn_d = tc_d.get("function")
                            if isinstance(fn_d, dict):
                                if isinstance(fn_d.get("name"), str) and fn_d["name"]:
                                    entry["function"]["name"] += fn_d["name"]
                                if isinstance(fn_d.get("arguments"), str) and fn_d["arguments"]:
                                    entry["function"]["arguments"] += fn_d["arguments"]
                assembled_tools = [tool_calls_by_idx[i] for i in sorted(tool_calls_by_idx)]
                full_text = "".join(parts).strip()
                yield {
                    "kind": "done",
                    "text": full_text,
                    "tool_calls": assembled_tools,
                    "usage": usage,
                }
                return

            raw_bytes = await resp.aread()
            data = json.loads(raw_bytes.decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError("Malformed Local LLM response: expected JSON object.")
            choices = data.get("choices")
            if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
                raise ValueError("Malformed Local LLM response: missing choices.")
            msg = choices[0].get("message") or {}
            tool_calls = msg.get("tool_calls") if isinstance(msg, dict) else None
            usage = _extract_token_usage(data)
            if isinstance(tool_calls, list) and tool_calls:
                yield {"kind": "done", "text": "", "tool_calls": tool_calls, "usage": usage}
                return
            yield {
                "kind": "done",
                "text": _extract_openai_chat_text(data, "Local LLM"),
                "tool_calls": [],
                "usage": usage,
            }
            return


async def _call_local_llm_async(
    messages: list[dict[str, Any]],
    *,
    tools: list[dict[str, Any]] | None = None,
) -> tuple[str, list[dict[str, Any]], dict[str, int]]:
    text = ""
    tool_calls: list[dict[str, Any]] = []
    usage: dict[str, int] = {}
    async for ev in _stream_local_llm_turn(messages, tools=tools):
        if ev["kind"] == "done":
            text = str(ev.get("text") or "")
            tool_calls = list(ev.get("tool_calls") or [])
            usage = dict(ev.get("usage") or {})
    return text, tool_calls, usage


async def _call_azure_async(
    messages: list[dict[str, Any]],
    *,
    tools: list[dict[str, Any]] | None = None,
) -> tuple[str, list[dict[str, Any]], dict[str, int]]:
    endpoint = (settings.AZURE_OPENAI_ENDPOINT or "").strip().rstrip("/")
    deployment = (settings.AZURE_OPENAI_DEPLOYMENT or "").strip()
    api_version = (settings.AZURE_OPENAI_API_VERSION or "2024-10-21").strip()
    if not endpoint or not deployment or not settings.AZURE_OPENAI_API_KEY:
        raise ValueError("Azure OpenAI settings are incomplete.")
    url = f"{endpoint}/openai/deployments/{deployment}/chat/completions?api-version={api_version}"
    body: dict[str, Any] = {
        "messages": messages,
        "temperature": 0.1,
    }
    if tools:
        body["tools"] = tools
        body["tool_choice"] = "auto"
    timeout = float(settings.LLM_TIMEOUT_SECONDS or 30.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(
            url,
            headers={"api-key": str(settings.AZURE_OPENAI_API_KEY)},
            json=body,
        )
        resp.raise_for_status()
        data = resp.json()
        if not isinstance(data, dict):
            raise ValueError("Malformed Azure OpenAI response: expected JSON object.")
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise ValueError("Malformed Azure OpenAI response: missing choices.")
        msg = choices[0].get("message") or {}
        tool_calls = msg.get("tool_calls") if isinstance(msg, dict) else None
        usage = _extract_token_usage(data)
        if isinstance(tool_calls, list) and tool_calls:
            return "", tool_calls, usage
        return _extract_openai_chat_text(data, "Azure OpenAI"), [], usage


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
    sanitized_dash = sanitize_dashboard_payload(
        dash.model_dump(), role=current_user.role, active_mode=dash.active_mode
    )
    rows = (
        db.query(ChatMessage)
        .filter(ChatMessage.project_id == project_id)
        .order_by(ChatMessage.created_at.asc(), ChatMessage.id.asc())
        .all()
    )
    items: list[ChatMessageItem] = []
    restricted = is_cost_restricted(current_user.role, dash.active_mode)
    for r in rows:
        if restricted and contains_commercial_content(r.content):
            continue
        try:
            cits = json.loads(r.citations_json) if r.citations_json else []
        except Exception:
            cits = []
        if not isinstance(cits, list):
            cits = []
        if restricted:
            cits = sanitize_citations(cits, role=current_user.role)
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
        suggested_prompts=build_suggested_prompts(sanitized_dash, current_user.role),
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
    sanitized_dash = sanitize_dashboard_payload(
        dash.model_dump(), role=current_user.role, active_mode=dash.active_mode
    )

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
            project_context=sanitized_dash,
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
            sanitized_dash,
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
            model_name="deterministic-rule-engine",
            tool_invoked=None,
            token_usage={},
        )

    final_citations = sanitize_citations(result.citations, role=current_user.role)
    bot_msg = ChatMessage(
        project_id=project_id,
        sender="assistant",
        content=result.text,
        provider_used=result.provider_used,
        model_name=result.model_name or get_model_name_for_provider(result.provider_used),
        tool_invoked=result.tool_invoked,
        token_usage_json=json.dumps(result.token_usage or {}, default=str),
        latency_ms=result.latency_ms,
        citations_json=json.dumps(final_citations, default=str),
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
            citations=final_citations,
            created_at=bot_msg.created_at,
        ),
        "provider_used": result.provider_used,
        "model_name": bot_msg.model_name,
        "tool_invoked": bot_msg.tool_invoked,
        "token_usage": result.token_usage or {},
        "latency_ms": result.latency_ms,
        "citations": final_citations,
        "fallback_used": result.fallback_used,
        "fallback_notice": result.fallback_notice,
        "cached": result.cached,
    }


@router.post(
    "/{project_id}/chat/stream",
    dependencies=[Depends(rate_limit("chat", lambda: settings.RATE_LIMIT_CHAT_PER_MINUTE))],
)
async def stream_project_chat_message(
    project_id: str,
    payload: ChatRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> StreamingResponse:
    proj = db.query(ProjectRun).filter(ProjectRun.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project estimation run not found.")
    ensure_project_access(db, proj, current_user)

    dash = build_dashboard_response(proj, current_user, requested_mode=payload.active_mode)
    sanitized_dash = sanitize_dashboard_payload(
        dash.model_dump(), role=current_user.role, active_mode=dash.active_mode
    )
    sanitized_ctx = sanitize_context_for_role(
        sanitized_dash,
        user_role=current_user.role,
        active_mode=dash.active_mode,
    )
    final_citations = sanitize_citations(
        build_citations(sanitized_ctx, user_role=current_user.role),
        role=current_user.role,
    )
    restricted = is_cost_restricted(current_user.role, dash.active_mode, sanitized_ctx)
    clean_message = payload.message.strip()

    user_msg = ChatMessage(
        project_id=project_id,
        sender="user",
        content=clean_message,
        provider_used="human",
    )
    db.add(user_msg)
    db.commit()
    db.refresh(user_msg)

    async def _event_generator() -> AsyncIterator[str]:
        t0 = time.perf_counter()
        yield _sse_format("stage", {"stage": "wbs_check", "message": "Checking WBS rules..."})
        yield _sse_format("stage", {"stage": "benchmarks", "message": "Analyzing Top-3 benchmarks..."})
        for cit in final_citations:
            yield _sse_format("citation", {"citation": cit})

        provider_used = "rule_engine"
        model_name = "deterministic-rule-engine"
        tool_invoked: str | None = None
        token_usage: dict[str, int] = {}
        fallback_used = False
        fallback_notice: str | None = None
        final_text = ""
        cached_hit = False
        active_cache_key: str | None = None
        was_redacted = False

        candidates = _provider_candidate_order()
        if is_ai_kill_switch_active():
            candidates = ["rule_engine"]

        # Fast path: serve role- & version-scoped cache hit without acquiring GPU semaphore
        for cand in candidates:
            if cand == "rule_engine":
                break
            cand_model = get_model_name_for_provider(cand) or cand
            key = build_ai_chat_cache_key(
                project_id=project_id,
                sanitized_ctx=sanitized_ctx,
                user_role=current_user.role,
                active_mode=dash.active_mode,
                provider_candidate=cand,
                model_name=cand_model,
                message=clean_message,
            )
            cached_entry = get_cached_ai_chat(
                key,
                user_role=current_user.role,
                active_mode=dash.active_mode,
                sanitized_ctx=sanitized_ctx,
            )
            if cached_entry is not None:
                final_text = str(cached_entry["text"]).strip()
                provider_used = str(cached_entry.get("provider_used") or cand)
                model_name = str(cached_entry.get("model_name") or cand_model)
                tool_invoked = cached_entry.get("tool_invoked")
                token_usage = dict(cached_entry.get("token_usage") or {})
                fallback_used = False
                fallback_notice = None
                cached_hit = True
                break

        streamed_live_tokens = False
        if not cached_hit:
            stream_tools_list: list[dict[str, Any]] = []
            if should_attach_wbs_tool(clean_message):
                stream_tools_list.append(WBS_CHECK_TOOL_SCHEMA)
            if should_attach_boq_whatif_tool(clean_message):
                stream_tools_list.append(BOQ_WHATIF_TOOL_SCHEMA)
            stream_tools = stream_tools_list or None
            async with get_ai_concurrency_semaphore():
                attempted: list[str] = []
                last_err: str | None = None
                system_prompt = _build_system_instruction(sanitized_ctx, current_user.role, final_citations)
                local_prompt = _build_local_llm_system_instruction(sanitized_ctx, current_user.role, final_citations)
                live_parts: list[str] = []

                for cand in candidates:
                    if cand == "rule_engine":
                        whatif_md = _try_deterministic_boq_whatif(
                            clean_message,
                            db=db,
                            current_user=current_user,
                            project_id=project_id,
                            active_mode=dash.active_mode,
                        )
                        final_text = whatif_md or _deterministic_engineering_reply(clean_message, sanitized_ctx, current_user.role)
                        provider_used = "rule_engine"
                        model_name = "deterministic-rule-engine"
                        if whatif_md:
                            tool_invoked = "simulate_boq_whatif"
                        fallback_used = bool(attempted)
                        if attempted:
                            fallback_notice = (
                                f"Switched to Local Rule Engine because {', '.join(attempted)} was unavailable ({last_err or 'Error'})."
                            )
                        break

                    attempted.append(cand)
                    yield _sse_format(
                        "stage",
                        {
                            "stage": "llm_generate",
                            "message": f"Generating response via {get_model_name_for_provider(cand) or cand}...",
                        },
                    )
                    prompt = local_prompt if cand == "local_llm" else system_prompt
                    messages: list[dict[str, Any]] = [
                        {"role": "system", "content": prompt},
                        {"role": "user", "content": clean_message},
                    ]
                    try:
                        text = ""
                        tool_calls: list[dict[str, Any]] = []
                        usage: dict[str, int] = {}
                        if cand == "local_llm":
                            async for ev in _stream_local_llm_turn(messages, tools=stream_tools):
                                if ev["kind"] == "delta":
                                    if not restricted:
                                        streamed_live_tokens = True
                                        delta_str = str(ev["delta"])
                                        live_parts.append(delta_str)
                                        yield _sse_format("token", {"delta": delta_str})
                                elif ev["kind"] == "done":
                                    text = str(ev.get("text") or "")
                                    tool_calls = list(ev.get("tool_calls") or [])
                                    usage = dict(ev.get("usage") or {})
                        else:
                            text, tool_calls, usage = await _call_azure_async(messages, tools=stream_tools)

                        token_usage.update(usage)
                        if tool_calls:
                            yield _sse_format(
                                "stage",
                                {
                                    "stage": "tool_call",
                                    "message": "Running deterministic WBS rule check...",
                                },
                            )
                            messages.append({"role": "assistant", "content": None, "tool_calls": tool_calls})
                            invoked: list[str] = []
                            for tc in tool_calls[:3]:
                                if not isinstance(tc, dict):
                                    continue
                                fn_obj = tc.get("function") or {}
                                fn_name = str(fn_obj.get("name") or "")
                                raw_args = fn_obj.get("arguments") or "{}"
                                if fn_name == "simulate_boq_whatif":
                                    dispatched = dispatch_boq_whatif_tool_call(
                                        fn_name,
                                        raw_args,
                                        db=db,
                                        current_user=current_user,
                                        expected_project_id=project_id,
                                        active_mode=dash.active_mode,
                                    )
                                else:
                                    dispatched = dispatch_wbs_tool_call(
                                        fn_name,
                                        raw_args,
                                        db=db,
                                        current_user=current_user,
                                        expected_project_id=project_id,
                                    )
                                invoked.append(fn_name)
                                messages.append(
                                    {
                                        "role": "tool",
                                        "tool_call_id": str(tc.get("id") or "call_wbs_check"),
                                        "content": json.dumps(dispatched["tool_result"], default=str),
                                    }
                                )
                            tool_invoked = ",".join(invoked) if invoked else None
                            if cand == "local_llm":
                                text2 = ""
                                usage2: dict[str, int] = {}
                                if live_parts and not restricted:
                                    sep = "\n\n"
                                    live_parts.append(sep)
                                    yield _sse_format("token", {"delta": sep})
                                async for ev in _stream_local_llm_turn(messages, tools=None):
                                    if ev["kind"] == "delta":
                                        if not restricted:
                                            streamed_live_tokens = True
                                            delta_str = str(ev["delta"])
                                            live_parts.append(delta_str)
                                            yield _sse_format("token", {"delta": delta_str})
                                    elif ev["kind"] == "done":
                                        text2 = str(ev.get("text") or "")
                                        usage2 = dict(ev.get("usage") or {})
                            else:
                                text2, _, usage2 = await _call_azure_async(messages, tools=None)
                            for k, v in usage2.items():
                                token_usage[k] = token_usage.get(k, 0) + v
                            text = text2

                        if not text or not text.strip():
                            raise ValueError(f"Empty response from {cand}.")
                        final_text = text.strip()
                        provider_used = cand
                        model_name = get_model_name_for_provider(cand) or cand
                        fallback_used = False
                        fallback_notice = None
                        active_cache_key = build_ai_chat_cache_key(
                            project_id=project_id,
                            sanitized_ctx=sanitized_ctx,
                            user_role=current_user.role,
                            active_mode=dash.active_mode,
                            provider_candidate=cand,
                            model_name=model_name,
                            message=clean_message,
                        )
                        break
                    except Exception as exc:
                        last_err = type(exc).__name__
                        logger.warning(
                            "llm_stream_fallback",
                            extra={"provider": cand, "error_class": last_err},
                        )
                        if streamed_live_tokens:
                            sep = "\n\n---\n"
                            yield _sse_format("token", {"delta": sep})
                            streamed_live_tokens = False
                            live_parts.clear()
                else:
                    final_text = _deterministic_engineering_reply(clean_message, sanitized_ctx, current_user.role)
                    provider_used = "rule_engine"
                    model_name = "deterministic-rule-engine"
                    fallback_used = bool(attempted)
                    if attempted:
                        fallback_notice = (
                            f"Switched to Local Rule Engine because {', '.join(attempted)} was unavailable ({last_err or 'Error'})."
                        )

        # Enforce CM commercial output guard BEFORE emitting any token chunk.
        if restricted and contains_commercial_content(final_text):
            was_redacted = True
            final_text = _deterministic_engineering_reply(clean_message, sanitized_ctx, current_user.role)
            streamed_live_tokens = False
            logger.warning(
                "cm_llm_stream_output_redacted",
                extra={"provider": provider_used, "project_id": project_id},
            )
            db.add(
                AuditLog(
                    project_id=project_id,
                    user_id=current_user.id,
                    user_name=current_user.full_name,
                    action="SECURITY_CM_OUTPUT_REDACTED",
                    details_json=json.dumps(
                        {
                            "provider_used": provider_used,
                            "reason": "commercial_content_detected",
                        }
                    ),
                )
            )
            db.flush()

        if active_cache_key and not fallback_used and not was_redacted and provider_used != "rule_engine":
            set_cached_ai_chat(
                active_cache_key,
                {
                    "text": final_text,
                    "provider_used": provider_used,
                    "model_name": model_name,
                    "tool_invoked": tool_invoked,
                    "token_usage": token_usage,
                },
            )

        if not streamed_live_tokens:
            for delta in _chunk_text_for_stream(final_text):
                yield _sse_format("token", {"delta": delta})

        latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
        bot_msg = ChatMessage(
            project_id=project_id,
            sender="assistant",
            content=final_text,
            provider_used=provider_used,
            model_name=model_name,
            tool_invoked=tool_invoked,
            token_usage_json=json.dumps(token_usage, default=str),
            latency_ms=latency_ms,
            citations_json=json.dumps(final_citations, default=str),
        )
        db.add(bot_msg)
        db.commit()
        db.refresh(bot_msg)

        yield _sse_format(
            "done",
            {
                "provider_used": provider_used,
                "model_name": model_name,
                "tool_invoked": tool_invoked,
                "token_usage": token_usage,
                "latency_ms": latency_ms,
                "fallback_used": fallback_used,
                "fallback_notice": fallback_notice,
                "cached": cached_hit,
                "citations": final_citations,
                "user_message": {
                    "id": user_msg.id,
                    "sender": "user",
                    "content": user_msg.content,
                    "provider_used": user_msg.provider_used,
                    "latency_ms": None,
                    "citations": [],
                    "created_at": user_msg.created_at.isoformat(),
                },
                "assistant_message": {
                    "id": bot_msg.id,
                    "sender": "assistant",
                    "content": bot_msg.content,
                    "provider_used": bot_msg.provider_used,
                    "latency_ms": bot_msg.latency_ms,
                    "citations": final_citations,
                    "created_at": bot_msg.created_at.isoformat(),
                },
            },
        )

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )

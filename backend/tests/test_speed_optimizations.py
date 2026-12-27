from __future__ import annotations

import asyncio
import json
from pathlib import Path

from fastapi.testclient import TestClient
import httpx
import pytest
import respx

import backend.database as database_mod
from backend.config import PLANIE_ROOT, settings
from backend.models import ProjectRun
from backend.routers import chat_router
from backend.security import shared_cache
from backend.services.ai_engine import should_attach_wbs_tool


def _parse_sse(raw: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    cur_event = ""
    for line in raw.splitlines():
        if line.startswith("event:"):
            cur_event = line.split(":", 1)[1].strip()
        elif line.startswith("data:") and cur_event:
            events.append((cur_event, json.loads(line.split(":", 1)[1].strip())))
            cur_event = ""
    return events


def _sse_body(chunks: list[dict]) -> str:
    return "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"


def test_should_attach_wbs_tool_bilingual_and_toggle(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "LLM_SMART_TOOL_GATING", True)
    assert should_attach_wbs_tool("Run a WBS audit on this project.") is True
    assert should_attach_wbs_tool("Periksa aturan jadwal dan ketergantungan proyek.") is True
    assert should_attach_wbs_tool("Are there missing milestone gates?") is True
    assert should_attach_wbs_tool("Why are 2 Tower Cranes recommended for this GFA?") is False
    assert should_attach_wbs_tool("Draft an executive summary for the board.") is False

    monkeypatch.setattr(settings, "LLM_SMART_TOOL_GATING", False)
    assert should_attach_wbs_tool("Why are 2 Tower Cranes recommended for this GFA?") is True


@respx.mock
def test_ollama_payload_uses_keep_alive_max_tokens_and_gates_tools(
    client: TestClient,
    pm_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "LOCAL_LLM_BASE_URL", "http://127.0.0.1:11434/v1")
    monkeypatch.setattr(settings, "LOCAL_LLM_MODEL", "qwen2.5:7b")
    monkeypatch.setattr(settings, "LLM_PROVIDER", "local_llm")
    monkeypatch.setattr(settings, "LLM_SMART_TOOL_GATING", True)
    monkeypatch.setattr(settings, "LLM_MAX_TOKENS", 280)
    monkeypatch.setattr(settings, "LOCAL_LLM_KEEP_ALIVE", "45m")
    monkeypatch.setattr(settings, "AI_CHAT_CACHE_TTL_SECONDS", 0)

    proj_id = client.post(
        "/api/projects",
        headers=pm_headers,
        data={"use_sample": "true", "sample_preset": "commercial_tower", "sync_pipeline": "true"},
    ).json()["id"]

    seen_bodies: list[dict] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        seen_bodies.append(body)
        if body.get("stream"):
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                content=_sse_body([{"choices": [{"delta": {"content": "2x Tower Cranes [P2]."}}]}]).encode("utf-8"),
            )
        return httpx.Response(
            200,
            json={"choices": [{"message": {"role": "assistant", "content": "WBS OK [P1]."}}]},
        )

    respx.post("http://127.0.0.1:11434/v1/chat/completions").mock(side_effect=_handler)

    # 1. General query -> omits tools, sets max_tokens & keep_alive
    r1 = client.post(
        f"/api/projects/{proj_id}/chat/stream",
        headers=pm_headers,
        json={"message": "Why are 2 Tower Cranes recommended for this GFA?", "active_mode": "pm"},
    )
    assert r1.status_code == 200
    assert seen_bodies[0]["max_tokens"] == 280
    assert seen_bodies[0]["keep_alive"] == "45m"
    assert "tools" not in seen_bodies[0]

    # 2. Indonesian WBS query -> attaches tools on both /chat and /chat/stream
    r2 = client.post(
        f"/api/projects/{proj_id}/chat",
        headers=pm_headers,
        json={"message": "Periksa aturan WBS jadwal proyek ini.", "active_mode": "pm"},
    )
    assert r2.status_code == 200
    assert seen_bodies[1]["max_tokens"] == 280
    assert seen_bodies[1]["keep_alive"] == "45m"
    assert seen_bodies[1]["tools"][0]["function"]["name"] == "check_wbs_draft"


@respx.mock
def test_role_and_version_scoped_ai_chat_cache_and_no_fallback_caching(
    client: TestClient,
    pm_headers: dict[str, str],
    cm_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "LOCAL_LLM_BASE_URL", "http://127.0.0.1:11434/v1")
    monkeypatch.setattr(settings, "LOCAL_LLM_MODEL", "qwen2.5:7b")
    monkeypatch.setattr(settings, "LLM_PROVIDER", "local_llm")
    monkeypatch.setattr(settings, "AI_CHAT_CACHE_TTL_SECONDS", 600)
    monkeypatch.setattr(settings, "LLM_SMART_TOOL_GATING", True)
    shared_cache.reset()

    proj_id = client.post(
        "/api/projects",
        headers=pm_headers,
        data={"use_sample": "true", "sample_preset": "commercial_tower", "sync_pipeline": "true"},
    ).json()["id"]

    calls = 0

    def _ok_handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=_sse_body(
                [{"choices": [{"delta": {"content": f"Answer #{calls} for {request.method} [P1]."}}]}]
            ).encode("utf-8"),
        )

    route = respx.post("http://127.0.0.1:11434/v1/chat/completions").mock(side_effect=_ok_handler)

    # First PM request hits LLM
    r1 = client.post(
        f"/api/projects/{proj_id}/chat/stream",
        headers=pm_headers,
        json={"message": "Summarize tower crane utilization.", "active_mode": "pm"},
    )
    ev1 = _parse_sse(r1.text)[-1][1]
    assert ev1["provider_used"] == "local_llm"
    assert ev1["cached"] is False
    assert calls == 1

    # Second identical PM request hits cache (zero extra HTTP call!)
    r2 = client.post(
        f"/api/projects/{proj_id}/chat/stream",
        headers=pm_headers,
        json={"message": "  summarize   tower crane utilization. ", "active_mode": "pm"},
    )
    ev2 = _parse_sse(r2.text)[-1][1]
    assert ev2["provider_used"] == "local_llm"
    assert ev2["cached"] is True
    assert ev2["assistant_message"]["content"] == ev1["assistant_message"]["content"]
    assert calls == 1

    # CM user with exact same prompt MUST NOT hit PM's cache entry
    r_cm = client.post(
        f"/api/projects/{proj_id}/chat/stream",
        headers=cm_headers,
        json={"message": "Summarize tower crane utilization.", "active_mode": "construction"},
    )
    ev_cm = _parse_sse(r_cm.text)[-1][1]
    assert ev_cm["cached"] is False
    assert calls == 2

    # Bumping task_version invalidates PM cache cleanly
    db = database_mod.SessionLocal()
    try:
        proj = db.query(ProjectRun).filter(ProjectRun.id == proj_id).first()
        assert proj is not None
        proj.task_version = int(proj.task_version or 0) + 1
        db.commit()
    finally:
        db.close()

    r3 = client.post(
        f"/api/projects/{proj_id}/chat/stream",
        headers=pm_headers,
        json={"message": "Summarize tower crane utilization.", "active_mode": "pm"},
    )
    ev3 = _parse_sse(r3.text)[-1][1]
    assert ev3["cached"] is False
    assert calls == 3

    # Fallback error (503) is NEVER cached
    route.mock(return_value=httpx.Response(503, json={"error": "overloaded"}))
    r_err1 = client.post(
        f"/api/projects/{proj_id}/chat/stream",
        headers=pm_headers,
        json={"message": "Fallback test query.", "active_mode": "pm"},
    )
    ev_err1 = _parse_sse(r_err1.text)[-1][1]
    assert ev_err1["provider_used"] == "rule_engine"
    assert ev_err1["fallback_used"] is True
    assert ev_err1["cached"] is False

    # Restore healthy LLM -> same query must hit live LLM, NOT cached fallback
    route.mock(side_effect=_ok_handler)
    r_err2 = client.post(
        f"/api/projects/{proj_id}/chat/stream",
        headers=pm_headers,
        json={"message": "Fallback test query.", "active_mode": "pm"},
    )
    ev_err2 = _parse_sse(r_err2.text)[-1][1]
    assert ev_err2["provider_used"] == "local_llm"
    assert ev_err2["cached"] is False


def test_pooled_chat_http_client_reuse_and_aclose() -> None:
    async def _run() -> None:
        chat_router.reset_chat_http_client()
        c1 = chat_router.get_chat_http_client()
        c2 = chat_router.get_chat_http_client()
        assert c1 is c2
        assert not c1.is_closed
        await chat_router.aclose_chat_http_client()
        assert c1.is_closed
        c3 = chat_router.get_chat_http_client()
        assert c3 is not c1
        await chat_router.aclose_chat_http_client()

    asyncio.run(_run())


def test_nginx_gzip_immutable_assets_and_free_arm_stack_present() -> None:
    nginx = (PLANIE_ROOT / "frontend" / "nginx.conf").read_text(encoding="utf-8")
    assert "gzip on;" in nginx
    assert "gzip off;" in nginx
    assert 'Cache-Control "public, immutable"' in nginx
    assert nginx.count('X-Content-Type-Options "nosniff"') >= 2
    assert nginx.count('X-Frame-Options "DENY"') >= 2

    free_arm_compose = (PLANIE_ROOT / "docker-compose.free-arm.yml").read_text(encoding="utf-8")
    assert "127.0.0.1:8080:80" in free_arm_compose
    assert "AI_CHAT_CACHE_TTL_SECONDS" in free_arm_compose
    assert "qwen2.5:1.5b" in free_arm_compose

    free_arm_script = PLANIE_ROOT / "scripts" / "deploy_oracle_free_arm.sh"
    assert free_arm_script.is_file()
    assert "local_only" in free_arm_script.read_text(encoding="utf-8")

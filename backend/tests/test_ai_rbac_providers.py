from __future__ import annotations

from fastapi.testclient import TestClient

from backend.config import settings
from backend.services import ai_engine
from backend.services.sharepoint_provider import SIMILARITY_WEIGHTS


def test_ai_prompt_strips_cost_context_for_cm_and_keeps_for_pm(
    client: TestClient,
    pm_headers: dict[str, str],
    cm_headers: dict[str, str],
    monkeypatch,
) -> None:
    create_resp = client.post(
        "/api/projects",
        headers=pm_headers,
        data={
            "title": "RBAC AI Isolation Tower",
            "client_name": "Board",
            "project_type": "high_rise_commercial",
            "gfa_sqm": "62000",
            "target_duration_months": "24",
            "use_sample": "true",
            "sync_pipeline": "true",
        },
    )
    assert create_resp.status_code == 201
    project_id = create_resp.json()["id"]

    captured_prompts: list[str] = []

    def fake_gemini(system_prompt: str, message: str) -> str:
        captured_prompts.append(system_prompt)
        return "Mocked Gemini answer [P1][B1]."

    monkeypatch.setattr(settings, "LLM_PROVIDER", "auto")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "fake-gemini-key")
    monkeypatch.setattr(ai_engine, "_call_gemini", fake_gemini)

    # 1. CM chat request -> system prompt MUST NOT contain commercial fields
    cm_chat = client.post(
        f"/api/projects/{project_id}/chat",
        headers=cm_headers,
        json={"message": "Explain Tower Crane sizing.", "active_mode": "construction"},
    )
    assert cm_chat.status_code == 200
    cm_body = cm_chat.json()
    assert cm_body["provider_used"] == "gemini"
    assert isinstance(cm_body["latency_ms"], int) and cm_body["latency_ms"] >= 1
    assert len(captured_prompts) == 1
    assert "cost_module" not in captured_prompts[0]
    assert "unit_cost_usd_per_sqm" not in captured_prompts[0]
    assert "total_cost_millions" not in captured_prompts[0]

    # 2. PM chat request -> system prompt includes commercial context + citations
    pm_chat = client.post(
        f"/api/projects/{project_id}/chat",
        headers=pm_headers,
        json={"message": "Summarize cost and cranes.", "active_mode": "pm"},
    )
    assert pm_chat.status_code == 200
    pm_body = pm_chat.json()
    assert len(captured_prompts) == 2
    assert "total_cost_millions" in captured_prompts[1]
    assert "unit_cost_usd_per_sqm" in captured_prompts[1]

    cits = pm_body["citations"]
    b_cits = [c for c in cits if c["id"].startswith("B")]
    assert len(b_cits) == 3
    assert "56%" in b_cits[0]["detail"]
    assert "29%" in b_cits[0]["detail"]
    assert "15%" in b_cits[0]["detail"]
    assert SIMILARITY_WEIGHTS == {"building_type": 0.56, "log_gfa": 0.29, "duration": 0.15}


def test_ai_provider_fallback_chain_auto_mode(monkeypatch) -> None:
    ctx = {
        "title": "Fallback Test",
        "client_name": "Board",
        "gfa_sqm": 50000,
        "effective_duration_months": 20,
        "kpis": {"overall_progress_pct": 40, "schedule_variance_days": 0},
        "equipment_module": {"items": [{"quantity": 2, "recommended_quantity": 2, "utilization_pct": 80, "start_week": 10, "end_week": 70}], "site_logistics": {"recommended_site_office_sqm": 380}},
        "manpower_module": {"peak_workers": 200, "csa_share_pct": 65, "mep_share_pct": 35},
        "matched_benchmarks": [],
    }

    # No keys -> rule_engine
    monkeypatch.setattr(settings, "LLM_PROVIDER", "auto")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", None)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", None)
    res_rule = ai_engine.run_ai_chat("Why 2 cranes?", ctx, user_role="pm")
    assert res_rule.provider_used == "rule_engine"

    # Gemini fails -> falls through to OpenAI -> succeeds
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "g-key")
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "o-key")

    def boom_gemini(sp: str, msg: str) -> str:
        raise RuntimeError("gemini timeout")

    monkeypatch.setattr(ai_engine, "_call_gemini", boom_gemini)
    monkeypatch.setattr(ai_engine, "_call_openai", lambda sp, msg: "OpenAI fallback reply [P1]")
    res_oa = ai_engine.run_ai_chat("Why 2 cranes?", ctx, user_role="pm")
    assert res_oa.provider_used == "openai"
    assert "OpenAI fallback" in res_oa.text

    # Both fail -> falls through to rule_engine
    monkeypatch.setattr(ai_engine, "_call_openai", boom_gemini)
    res_final = ai_engine.run_ai_chat("Why 2 cranes?", ctx, user_role="pm")
    assert res_final.provider_used == "rule_engine"

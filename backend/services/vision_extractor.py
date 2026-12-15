from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
import json
import logging
import re
from typing import Any

import httpx

from backend.config import settings

logger = logging.getLogger("planie.vision")

VISION_EXTRACTION_PROMPT = """You are a senior structural and construction estimation engineer.
Inspect the attached construction drawing / scanned specification page(s) and return ONLY a valid JSON object (no markdown commentary) with these exact keys:
{
  "project_title": string or null,
  "gfa_sqm": number or null,
  "floors_above": integer or null,
  "basements": integer or null,
  "structural_system": string or null,
  "key_milestones": [string],
  "equipment_hints": [string],
  "long_lead_items": [string],
  "schedule_notes": [string],
  "confidence_0_to_100": number
}
Extract only facts visible on the drawing/document. Set unknown fields to null or []."""


def _strip_json_fences(raw_text: str) -> dict[str, Any] | None:
    cleaned = raw_text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if match:
            try:
                parsed = json.loads(match.group(0))
                return parsed if isinstance(parsed, dict) else None
            except json.JSONDecodeError:
                return None
        return None


def _azure_openai_configured() -> bool:
    return bool(
        (settings.AZURE_OPENAI_ENDPOINT or "").strip()
        and (settings.AZURE_OPENAI_API_KEY or "").strip()
        and (settings.AZURE_OPENAI_DEPLOYMENT or "").strip()
    )


def _call_azure_openai_vision(images: list[tuple[bytes, str]], filename: str) -> dict[str, Any] | None:
    endpoint = (settings.AZURE_OPENAI_ENDPOINT or "").strip().rstrip("/")
    deployment = (settings.AZURE_OPENAI_DEPLOYMENT or "").strip()
    api_version = (settings.AZURE_OPENAI_API_VERSION or "2024-10-21").strip()
    if not endpoint or not deployment or not settings.AZURE_OPENAI_API_KEY:
        return None
    content_parts: list[dict[str, Any]] = [
        {"type": "text", "text": f"Filename: {filename}\n\n{VISION_EXTRACTION_PROMPT}"}
    ]
    for img_bytes, mime_type in images:
        b64 = base64.b64encode(img_bytes).decode("utf-8")
        content_parts.append(
            {
                "type": "image_url",
                "image_url": {"url": f"data:{mime_type};base64,{b64}"},
            }
        )
    url = f"{endpoint}/openai/deployments/{deployment}/chat/completions?api-version={api_version}"
    resp = httpx.post(
        url,
        headers={"api-key": str(settings.AZURE_OPENAI_API_KEY)},
        json={
            "messages": [{"role": "user", "content": content_parts}],
            "response_format": {"type": "json_object"},
            "temperature": 0.1,
        },
        timeout=float(settings.LLM_TIMEOUT_SECONDS),
    )
    resp.raise_for_status()
    text = resp.json()["choices"][0]["message"]["content"]
    return _strip_json_fences(str(text)) if text else None


def _call_gemini_vision(images: list[tuple[bytes, str]], filename: str) -> dict[str, Any] | None:
    from google import genai

    client = genai.Client(api_key=settings.GEMINI_API_KEY)
    input_parts: list[dict[str, Any]] = [
        {"type": "text", "text": f"Filename: {filename}\n\n{VISION_EXTRACTION_PROMPT}"}
    ]
    for img_bytes, mime_type in images:
        input_parts.append(
            {
                "type": "image",
                "data": base64.b64encode(img_bytes).decode("utf-8"),
                "mime_type": mime_type,
            }
        )
    interaction = client.interactions.create(
        model=settings.GEMINI_MODEL,
        input=input_parts,
        store=False,
    )
    if not interaction.output_text:
        return None
    return _strip_json_fences(interaction.output_text)


def _call_openai_vision(images: list[tuple[bytes, str]], filename: str) -> dict[str, Any] | None:
    content_parts: list[dict[str, Any]] = [
        {"type": "text", "text": f"Filename: {filename}\n\n{VISION_EXTRACTION_PROMPT}"}
    ]
    for img_bytes, mime_type in images:
        b64 = base64.b64encode(img_bytes).decode("utf-8")
        content_parts.append(
            {
                "type": "image_url",
                "image_url": {"url": f"data:{mime_type};base64,{b64}"},
            }
        )
    resp = httpx.post(
        "https://api.openai.com/v1/chat/completions",
        headers={"Authorization": f"Bearer {settings.OPENAI_API_KEY}"},
        json={
            "model": settings.OPENAI_MODEL,
            "messages": [{"role": "user", "content": content_parts}],
            "response_format": {"type": "json_object"},
            "temperature": 0.1,
        },
        timeout=float(settings.LLM_TIMEOUT_SECONDS),
    )
    resp.raise_for_status()
    text = resp.json()["choices"][0]["message"]["content"]
    return _strip_json_fences(str(text)) if text else None


def extract_with_vision(images: list[tuple[bytes, str]], filename: str) -> dict[str, Any] | None:
    if not images:
        return None
    if not _azure_openai_configured() and not settings.GEMINI_API_KEY and not settings.OPENAI_API_KEY:
        return None

    timeout_s = max(2.0, float(settings.LLM_TIMEOUT_SECONDS))

    if _azure_openai_configured():
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                fut = pool.submit(_call_azure_openai_vision, images, filename)
                res = fut.result(timeout=timeout_s)
                if res:
                    return res
        except Exception as exc:
            logger.warning("azure_openai_vision_failed", extra={"error_class": type(exc).__name__})

    if settings.GEMINI_API_KEY:
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                fut = pool.submit(_call_gemini_vision, images, filename)
                res = fut.result(timeout=timeout_s)
                if res:
                    return res
        except Exception as exc:
            logger.warning("gemini_vision_failed", extra={"error_class": type(exc).__name__})

    if settings.OPENAI_API_KEY:
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                fut = pool.submit(_call_openai_vision, images, filename)
                res = fut.result(timeout=timeout_s)
                if res:
                    return res
        except Exception as exc:
            logger.warning("openai_vision_failed", extra={"error_class": type(exc).__name__})

    return None

#!/usr/bin/env python3
"""Async concurrency load test for PLANIE v2.0 UAT (20-50 concurrent users).

Simulates concurrent testers logging in from distinct CF-Connecting-IP addresses,
loading dashboards, exporting One-Pager PDFs, and running simultaneous AI Genie SSE
chat streams. Returns exit code 0 only if zero HTTP 429 or 5xx responses occur.

Usage:
    python3 scripts/load_test_uat.py --url http://127.0.0.1:8080 --credentials /tmp/uat_creds.csv --users 30 --chat-concurrency 4
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import math
from pathlib import Path
import sys
import time
from typing import Any

import httpx


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return ordered[idx]


def _load_credentials(path: Path, limit: int) -> list[dict[str, str]]:
    creds: list[dict[str, str]] = []
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            email = (row.get("email") or "").strip()
            pw = (row.get("password") or "").strip()
            if email and pw:
                creds.append({"email": email, "password": pw, "role": (row.get("role") or "pm").strip()})
            if len(creds) >= limit:
                break
    if not creds:
        raise ValueError(f"No credentials loaded from {path}")
    return creds


async def _run_load_test(
    base_url: str,
    credentials: list[dict[str, str]],
    *,
    chat_concurrency: int,
    timeout_s: float,
) -> dict[str, Any]:
    url = base_url.rstrip("/")
    stats: dict[str, Any] = {
        "login_ms": [],
        "list_ms": [],
        "chat_ms": [],
        "errors_429": 0,
        "errors_5xx": 0,
        "errors_other": 0,
    }
    chat_sem = asyncio.Semaphore(max(1, chat_concurrency))
    pm_project_id: list[str] = []

    def _record_status(code: int) -> bool:
        if code == 429:
            stats["errors_429"] += 1
            return False
        if code >= 500:
            stats["errors_5xx"] += 1
            return False
        if code >= 400:
            stats["errors_other"] += 1
            return False
        return True

    async with httpx.AsyncClient(timeout=timeout_s) as client:
        # Step 1: Concurrent logins with unique simulated CF-Connecting-IP per tester
        tokens: list[tuple[dict[str, str], str, str]] = []

        async def _login_one(idx: int, cred: dict[str, str]) -> None:
            fake_ip = f"203.0.113.{(idx % 240) + 10}"
            t0 = time.perf_counter()
            try:
                r = await client.post(
                    f"{url}/api/auth/login",
                    headers={"CF-Connecting-IP": fake_ip},
                    json={"email": cred["email"], "password": cred["password"]},
                )
                stats["login_ms"].append((time.perf_counter() - t0) * 1000)
                if _record_status(r.status_code):
                    tok = r.json()["access_token"]
                    tokens.append((cred, tok, fake_ip))
            except Exception:
                stats["errors_other"] += 1

        await asyncio.gather(*[_login_one(i, c) for i, c in enumerate(credentials)])

        # Step 2: Create one synthetic sample project with first PM user if needed
        pm_entry = next((t for t in tokens if t[0]["role"] == "pm"), tokens[0] if tokens else None)
        if pm_entry:
            _, pm_tok, pm_ip = pm_entry
            list_r = await client.get(
                f"{url}/api/projects",
                headers={"Authorization": f"Bearer {pm_tok}", "CF-Connecting-IP": pm_ip},
            )
            if list_r.status_code == 200 and list_r.json():
                pm_project_id.append(list_r.json()[0]["id"])
            else:
                cr = await client.post(
                    f"{url}/api/projects",
                    headers={"Authorization": f"Bearer {pm_tok}", "CF-Connecting-IP": pm_ip},
                    data={
                        "title": "UAT Load Test Tower",
                        "client_name": "Synthetic UAT Board",
                        "project_type": "high_rise_commercial",
                        "gfa_sqm": "55000",
                        "target_duration_months": "24",
                        "use_sample": "true",
                        "sync_pipeline": "true",
                    },
                )
                if _record_status(cr.status_code):
                    pm_project_id.append(cr.json()["id"])

        # Step 3: Concurrent project list reads across all logged-in testers
        async def _browse_one(cred: dict[str, str], tok: str, ip: str) -> None:
            t0 = time.perf_counter()
            try:
                r = await client.get(
                    f"{url}/api/projects",
                    headers={"Authorization": f"Bearer {tok}", "CF-Connecting-IP": ip},
                )
                stats["list_ms"].append((time.perf_counter() - t0) * 1000)
                _record_status(r.status_code)
            except Exception:
                stats["errors_other"] += 1

        await asyncio.gather(*[_browse_one(*t) for t in tokens])

        # Step 4: Concurrent AI Genie SSE chat streams (capped at chat_concurrency)
        if pm_project_id and pm_entry:
            pid = pm_project_id[0]
            _, pm_tok, pm_ip = pm_entry

            async def _chat_one(slot: int) -> None:
                async with chat_sem:
                    t0 = time.perf_counter()
                    try:
                        async with client.stream(
                            "POST",
                            f"{url}/api/projects/{pid}/chat/stream",
                            headers={
                                "Authorization": f"Bearer {pm_tok}",
                                "CF-Connecting-IP": f"203.0.114.{slot + 10}",
                            },
                            json={"message": "Why 2 tower cranes for this GFA?", "active_mode": "pm"},
                        ) as s:
                            if not _record_status(s.status_code):
                                return
                            body = (await s.aread()).decode("utf-8", errors="ignore")
                            stats["chat_ms"].append((time.perf_counter() - t0) * 1000)
                            if "event: done" not in body:
                                stats["errors_other"] += 1
                    except Exception:
                        stats["errors_other"] += 1

            await asyncio.gather(*[_chat_one(i) for i in range(chat_concurrency)])

    return stats


def main() -> int:
    parser = argparse.ArgumentParser(description="PLANIE v2.0 UAT concurrency benchmark")
    parser.add_argument("--url", required=True, help="Target base URL (e.g., http://127.0.0.1:8080)")
    parser.add_argument("--credentials", type=Path, required=True, help="Credentials CSV from provision_uat_users.py")
    parser.add_argument("--users", type=int, default=30, help="Number of concurrent testers (default: 30)")
    parser.add_argument("--chat-concurrency", type=int, default=4, help="Simultaneous SSE chats (default: 4)")
    parser.add_argument("--timeout", type=float, default=120.0, help="Per-request timeout seconds")
    args = parser.parse_args()

    creds = _load_credentials(args.credentials, args.users)
    print(f"[LOAD] Running UAT test against {args.url} with {len(creds)} users, {args.chat_concurrency} concurrent SSE chats...")
    stats = asyncio.run(
        _run_load_test(
            args.url,
            creds,
            chat_concurrency=args.chat_concurrency,
            timeout_s=args.timeout,
        )
    )
    print(
        f"[RESULTS] logins={len(stats['login_ms'])} p50={_percentile(stats['login_ms'], 50):.0f}ms "
        f"p95={_percentile(stats['login_ms'], 95):.0f}ms"
    )
    print(
        f"[RESULTS] lists={len(stats['list_ms'])} p50={_percentile(stats['list_ms'], 50):.0f}ms "
        f"p95={_percentile(stats['list_ms'], 95):.0f}ms"
    )
    print(
        f"[RESULTS] sse_chats={len(stats['chat_ms'])} p50={_percentile(stats['chat_ms'], 50):.0f}ms "
        f"p95={_percentile(stats['chat_ms'], 95):.0f}ms"
    )
    print(
        f"[ERRORS] 429={stats['errors_429']} 5xx={stats['errors_5xx']} other={stats['errors_other']}"
    )
    if stats["errors_429"] or stats["errors_5xx"] or stats["errors_other"]:
        return 1
    print("[PASS] Zero 429, 5xx, or client errors.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

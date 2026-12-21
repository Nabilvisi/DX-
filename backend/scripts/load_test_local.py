from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import math
import time
from typing import Any

import httpx


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, max(0, math.ceil((pct / 100.0) * len(sorted_vals)) - 1))
    return round(sorted_vals[idx], 2)


def run_load_test(
    *,
    base_url: str,
    email: str,
    password: str,
    concurrency: int = 8,
    requests_per_worker: int = 5,
    timeout_s: float = 15.0,
) -> dict[str, Any]:
    clean_base = base_url.rstrip("/")
    with httpx.Client(timeout=timeout_s) as client:
        login = client.post(
            f"{clean_base}/api/auth/login",
            json={"email": email, "password": password},
        )
        login.raise_for_status()
        token = login.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        proj_list = client.get(f"{clean_base}/api/projects?limit=1", headers=headers)
        proj_list.raise_for_status()
        items = proj_list.json()
        project_id = items[0]["id"] if items else None

    targets: list[tuple[str, dict[str, str]]] = [
        ("/api/health", {}),
        ("/api/projects?limit=20&offset=0", headers),
    ]
    if project_id:
        targets.append((f"/api/projects/{project_id}", headers))
        targets.append((f"/api/projects/{project_id}/wbs-check", headers))

    latencies_ms: list[float] = []
    errors = 0
    total = 0

    def _worker(worker_id: int) -> tuple[list[float], int, int]:
        local_lats: list[float] = []
        local_errs = 0
        local_total = 0
        with httpx.Client(timeout=timeout_s) as wc:
            for i in range(requests_per_worker):
                path, hdrs = targets[(worker_id + i) % len(targets)]
                t0 = time.perf_counter()
                local_total += 1
                try:
                    resp = wc.get(f"{clean_base}{path}", headers=hdrs)
                    if resp.status_code >= 400:
                        local_errs += 1
                except Exception:
                    local_errs += 1
                local_lats.append((time.perf_counter() - t0) * 1000.0)
        return local_lats, local_errs, local_total

    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
        futs = [pool.submit(_worker, wid) for wid in range(concurrency)]
        for fut in as_completed(futs):
            lats, errs, cnt = fut.result()
            latencies_ms.extend(lats)
            errors += errs
            total += cnt
    elapsed_s = max(0.001, time.perf_counter() - started)
    latencies_ms.sort()

    return {
        "base_url": clean_base,
        "concurrency": concurrency,
        "total_requests": total,
        "errors": errors,
        "error_rate_pct": round((errors / max(1, total)) * 100.0, 2),
        "rps": round(total / elapsed_s, 2),
        "latency_ms": {
            "p50": _percentile(latencies_ms, 50),
            "p95": _percentile(latencies_ms, 95),
            "p99": _percentile(latencies_ms, 99),
            "max": round(max(latencies_ms), 2) if latencies_ms else 0.0,
        },
        "endpoints_tested": [p for p, _ in targets],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PLANIE APP02 local HTTP load test helper.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8080")
    parser.add_argument("--email", default="pm@shimizu-dx.com")
    parser.add_argument("--password", default="planie2026")
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--requests-per-worker", type=int, default=5)
    args = parser.parse_args(argv)

    result = run_load_test(
        base_url=args.base_url,
        email=args.email,
        password=args.password,
        concurrency=args.concurrency,
        requests_per_worker=args.requests_per_worker,
    )
    print(json.dumps(result, indent=2))
    return 1 if result["errors"] > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())

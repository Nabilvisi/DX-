#!/usr/bin/env python3
"""End-to-end real-browser Playwright QA suite for PLANIE v2.0.

Starts an isolated single-port FastAPI server (SERVE_FRONTEND_DIST=true) backed
by a temporary SQLite database and the 15-project anonymized benchmark workbook,
then exercises PM and CM user journeys through headless Chromium.

Usage:
    /opt/pyenv/shims/python3 scripts/run_e2e_playwright.py
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

from playwright.sync_api import Page, sync_playwright

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_PYTHON = REPO_ROOT / "backend" / ".venv" / "bin" / "python"
BENCHMARK_PACK = REPO_ROOT / "backend" / "data" / "shimizu_benchmarks_15_anonymized.xlsx"


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_for_health(base_url: str, timeout_s: float = 40.0) -> None:
    deadline = time.time() + timeout_s
    last_err: Exception | None = None
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{base_url}/api/health", timeout=2) as r:
                if r.status == 200:
                    return
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_err = exc
            time.sleep(0.5)
    raise RuntimeError(f"Server did not become healthy at {base_url}/api/health: {last_err}")


def _attach_strict_listeners(page: Page, console_errors: list[str], page_errors: list[str], ext_font_hits: list[str]) -> None:
    page.on("pageerror", lambda exc: page_errors.append(str(exc)))
    page.on(
        "console",
        lambda msg: console_errors.append(msg.text)
        if msg.type == "error" and "409" not in msg.text
        else None,
    )
    page.on(
        "request",
        lambda req: ext_font_hits.append(req.url)
        if ("fonts.googleapis.com" in req.url or "fonts.gstatic.com" in req.url)
        else None,
    )


def _download_bytes_via_click(page: Page, button_locator, timeout_ms: int = 30000) -> tuple[str, bytes]:
    with page.expect_download(timeout=timeout_ms) as dl_info:
        button_locator.click()
    dl = dl_info.value
    suggested = dl.suggested_filename
    path = dl.path()
    assert path is not None, f"Download failed for {suggested}"
    return suggested, Path(path).read_bytes()


def run_e2e(screenshots_dir: Path | None) -> None:
    if not (REPO_ROOT / "frontend" / "dist" / "index.html").is_file():
        raise RuntimeError("frontend/dist/index.html missing. Run `cd frontend && npm run build` first.")
    if not BACKEND_PYTHON.is_file():
        python_bin = Path(sys.executable)
    else:
        python_bin = BACKEND_PYTHON
    chrome_path = shutil.which("google-chrome") or shutil.which("chromium") or "/usr/bin/google-chrome"

    port = _find_free_port()
    base_url = f"http://127.0.0.1:{port}"
    if screenshots_dir is not None:
        screenshots_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="planie_e2e_") as tmpdir:
        tmp_path = Path(tmpdir)
        db_path = tmp_path / "e2e_planie.db"
        env = os.environ.copy()
        env.update(
            {
                "DATABASE_URL": f"sqlite:///{db_path}",
                "APP_ENV": "development",
                "AUTH_MODE": "hybrid",
                "AUTO_LOCAL_SESSION": "false",
                "AI_POLICY_MODE": "local_only",
                "LLM_PROVIDER": "rule_engine",
                "OUTBOX_SYNC_FALLBACK": "true",
                "SERVE_FRONTEND_DIST": "true",
                "LOCAL_BENCHMARK_XLSX_PATH": str(BENCHMARK_PACK),
                "JWT_SECRET": secrets.token_hex(32),
                "CORS_ALLOWED_ORIGINS": base_url,
                "UPLOADS_DIR": str(tmp_path / "uploads"),
            }
        )

        # 1. Migrate isolated SQLite database
        subprocess.run(
            [str(python_bin), "-m", "alembic", "-c", "backend/alembic.ini", "upgrade", "head"],
            cwd=str(REPO_ROOT),
            env=env,
            check=True,
        )

        # 2. Launch single-port PLANIE server
        server_log = tmp_path / "uvicorn.log"
        log_fh = server_log.open("wb")
        proc = subprocess.Popen(
            [str(python_bin), "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", str(port)],
            cwd=str(REPO_ROOT),
            env=env,
            stdout=log_fh,
            stderr=subprocess.STDOUT,
        )

        console_errors: list[str] = []
        page_errors: list[str] = []
        ext_font_hits: list[str] = []

        try:
            _wait_for_health(base_url, timeout_s=45.0)
            print(f"[E2E] Server healthy at {base_url}")

            with sync_playwright() as p:
                launch_kwargs: dict[str, object] = {"headless": True}
                use_bundled = os.environ.get("PLAYWRIGHT_USE_BUNDLED", "").strip() in ("1", "true", "yes")
                if not use_bundled and Path(chrome_path).is_file():
                    launch_kwargs["executable_path"] = chrome_path
                browser = p.chromium.launch(**launch_kwargs)

                # --- PM JOURNEY ---
                pm_ctx = browser.new_context(viewport={"width": 1440, "height": 960}, accept_downloads=True)
                pm_page = pm_ctx.new_page()
                _attach_strict_listeners(pm_page, console_errors, page_errors, ext_font_hits)

                pm_page.goto(f"{base_url}/login", wait_until="networkidle")
                pm_page.get_by_role("button", name=re.compile("Sign in|Access PLANIE|Log in", re.I)).first.click()
                pm_page.wait_for_url("**/configure", timeout=15000)
                print("[E2E] PM login -> /configure OK")

                # Launch commercial_tower sample preset
                pm_page.get_by_role("button", name=re.compile(r"Load Sample.*Preset", re.I)).click()
                pm_page.wait_for_url(re.compile(r"/projects/[^/]+/processing"), timeout=15000)
                continue_btn = pm_page.get_by_role("button", name=re.compile("Continue to Dashboard", re.I))
                continue_btn.wait_for(state="visible", timeout=30000)
                continue_btn.click()
                pm_page.wait_for_url(re.compile(r"/projects/[^/]+/dashboard"), timeout=15000)
                pm_page.wait_for_load_state("networkidle")
                m = re.search(r"/projects/([^/]+)/dashboard", pm_page.url)
                assert m is not None, f"Could not extract project ID from URL: {pm_page.url}"
                project_id = m.group(1)
                print(f"[E2E] Pipeline completed -> dashboard for project {project_id}")

                # Verify dashboard content, charts & Draft badge
                pm_page.wait_for_selector("text=Draft — Pending Review", timeout=15000)
                pm_page.wait_for_selector("text=SharePoint Benchmark Match:", timeout=15000)
                svg_count = pm_page.locator("svg.recharts-surface").count()
                assert svg_count >= 2, f"Expected >=2 Recharts SVG graphs, found {svg_count}"
                print(f"[E2E] PM dashboard rendered ({svg_count} Recharts SVG surfaces)")

                # SSE AI Genie Chat streaming check
                pm_page.get_by_role("button", name="AI Genie Chat").click()
                chat_input = pm_page.get_by_placeholder("Ask about Tower Cranes, compression, risks...")
                chat_input.fill("Why 2 tower cranes?")
                chat_input.press("Enter")
                pm_page.wait_for_selector("text=Advisory", timeout=15000)
                pm_page.wait_for_selector("aside .bg-white:has-text('Crane')", timeout=20000)
                # Ensure send button returns after stream finishes
                pm_page.wait_for_selector("aside button[type='submit']", timeout=20000)
                pm_page.screenshot(path=str(screenshots_dir / "e2e_pm_chat.png")) if screenshots_dir else None
                # Close AI Genie drawer
                pm_page.locator("aside button").first.click()
                print("[E2E] SSE AI Genie chat streamed OK")

                # Mandatory 4-checkbox Human Review Gate sign-off
                pm_page.get_by_role("button", name="Human Review Sign-Off").click()
                checkboxes = pm_page.locator("form input[type='checkbox']")
                assert checkboxes.count() == 4, f"Expected 4 review checkboxes, found {checkboxes.count()}"
                for i in range(4):
                    assert not checkboxes.nth(i).is_checked(), f"Checkbox {i} must NOT be pre-checked"
                approve_btn = pm_page.get_by_role("button", name="Approve & Unlock Final Client Deck")
                assert approve_btn.is_disabled(), "Approve button must stay disabled until all 4 items are checked"
                for i in range(4):
                    checkboxes.nth(i).check()
                pm_page.locator("form textarea").fill("E2E verified schedule, fleet, manpower, and 15-project benchmarks.")
                assert approve_btn.is_enabled()
                approve_btn.click()
                pm_page.wait_for_selector("text=Approved for Publication", timeout=15000)
                print("[E2E] Human Review 4-checkbox sign-off OK")

                # Download finalized exports via real browser clicks
                pdf_name, pdf_bytes = _download_bytes_via_click(
                    pm_page, pm_page.get_by_role("button", name="Export One-Pager PDF")
                )
                assert pdf_bytes.startswith(b"%PDF") and len(pdf_bytes) > 10_000, f"Invalid PDF download: {pdf_name}"
                pptx_name, pptx_bytes = _download_bytes_via_click(
                    pm_page, pm_page.get_by_role("button", name=re.compile(r"Export Final Deck \(\.pptx\)", re.I))
                )
                assert pptx_bytes.startswith(b"PK") and len(pptx_bytes) > 50_000, f"Invalid PPTX download: {pptx_name}"
                xlsx_name, xlsx_bytes = _download_bytes_via_click(
                    pm_page, pm_page.get_by_role("button", name=".xlsx")
                )
                assert xlsx_bytes.startswith(b"PK") and len(xlsx_bytes) > 3_000, f"Invalid XLSX download: {xlsx_name}"
                xml_name, xml_bytes = _download_bytes_via_click(
                    pm_page, pm_page.get_by_role("button", name=".xml")
                )
                assert b"<Project" in xml_bytes, f"Invalid MSPDI XML download: {xml_name}"
                print(
                    f"[E2E] Browser downloads OK: PDF={len(pdf_bytes):,}B, PPTX={len(pptx_bytes):,}B, "
                    f"XLSX={len(xlsx_bytes):,}B, XML={len(xml_bytes):,}B"
                )

                if screenshots_dir:
                    pm_page.screenshot(path=str(screenshots_dir / "e2e_pm_dashboard.png"), full_page=True)

                # Mobile landscape viewport check (844x390) ensuring AiChatDrawer messages aren't crushed
                pm_page.set_viewport_size({"width": 844, "height": 390})
                pm_page.get_by_role("button", name="AI Genie Chat").click()
                pm_page.wait_for_selector("aside .bg-white:has-text('Crane')", timeout=10000)
                msg_box = pm_page.locator("aside .overflow-y-auto").first.bounding_box()
                assert msg_box is not None and msg_box["height"] >= 120, (
                    f"Mobile chat messages pane too short: {msg_box}"
                )
                if screenshots_dir:
                    pm_page.screenshot(path=str(screenshots_dir / "e2e_mobile_chat.png"))
                pm_page.locator("aside button").first.click()
                pm_page.set_viewport_size({"width": 1440, "height": 960})
                print(f"[E2E] Mobile landscape chat drawer height OK ({msg_box['height']:.0f}px)")

                # Optimistic locking 409 check using PM session token
                token = pm_page.evaluate("() => localStorage.getItem('planie_token') || localStorage.getItem('token') || ''")
                if not token:
                    # Read from login API directly as fallback
                    import json as _json
                    req = urllib.request.Request(
                        f"{base_url}/api/auth/login",
                        data=_json.dumps({"email": "pm@shimizu-dx.com", "password": "planie2026"}).encode(),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with urllib.request.urlopen(req, timeout=10) as r:
                        token = _json.loads(r.read().decode())["access_token"]
                import json as _json
                tasks_req = urllib.request.Request(
                    f"{base_url}/api/projects/{project_id}/tasks",
                    headers={"Authorization": f"Bearer {token}"},
                )
                with urllib.request.urlopen(tasks_req, timeout=10) as tr:
                    tasks_data = _json.loads(tr.read().decode())
                current_tasks = tasks_data.get("tasks", [])
                assert current_tasks, "Expected seeded WBS tasks for optimistic lock test"
                patch_req = urllib.request.Request(
                    f"{base_url}/api/projects/{project_id}/tasks",
                    data=_json.dumps({"expected_task_version": 99999, "tasks": current_tasks}).encode(),
                    headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
                    method="PATCH",
                )
                try:
                    urllib.request.urlopen(patch_req, timeout=10)
                    raise AssertionError("Expected 409 Conflict for stale expected_task_version!")
                except urllib.error.HTTPError as err:
                    assert err.code == 409, f"Expected HTTP 409, got {err.code}"
                print("[E2E] Optimistic locking 409 Conflict verified")

                pm_ctx.close()

                # --- CM RBAC JOURNEY ---
                cm_ctx = browser.new_context(viewport={"width": 1440, "height": 960}, accept_downloads=True)
                cm_page = cm_ctx.new_page()
                _attach_strict_listeners(cm_page, console_errors, page_errors, ext_font_hits)

                cm_page.goto(f"{base_url}/login", wait_until="networkidle")
                cm_page.locator("input[type='email']").fill("cm@shimizu-dx.com")
                cm_page.locator("input[type='password']").fill("planie2026")
                cm_page.get_by_role("button", name=re.compile("Sign in|Access PLANIE|Log in", re.I)).first.click()
                cm_page.wait_for_url("**/configure", timeout=15000)

                cm_page.goto(f"{base_url}/projects/{project_id}/dashboard?mode=construction", wait_until="networkidle")
                cm_page.wait_for_selector("text=Construction Mode", timeout=15000)
                cm_dom_text = cm_page.locator("body").inner_text()
                assert not re.search(r"\$\s*\d", cm_dom_text), "CM dashboard DOM leaked a '$' currency figure!"
                assert "Preliminary Estimate" not in cm_dom_text and "Cash Flow" not in cm_dom_text, (
                    "CM dashboard DOM leaked commercial section label!"
                )
                cm_pdf_name, cm_pdf_bytes = _download_bytes_via_click(
                    cm_page, cm_page.get_by_role("button", name="Export One-Pager PDF")
                )
                assert cm_pdf_bytes.startswith(b"%PDF") and len(cm_pdf_bytes) > 10_000, f"Invalid CM PDF: {cm_pdf_name}"
                if screenshots_dir:
                    cm_page.screenshot(path=str(screenshots_dir / "e2e_cm_dashboard.png"), full_page=True)
                print("[E2E] CM operational dashboard & PDF RBAC verified (zero '$' leakage)")

                # Verify offline PWA manifest
                manifest_req = urllib.request.urlopen(f"{base_url}/manifest.webmanifest", timeout=10)
                assert manifest_req.status == 200
                manifest_raw = manifest_req.read().decode("utf-8")
                manifest_json = _json.loads(manifest_raw)
                assert manifest_json.get("short_name") == "PLANIE"
                assert "http://" not in manifest_raw and "https://" not in manifest_raw
                print("[E2E] Offline PWA manifest.webmanifest OK")

                # Verify CM sees UAT Feedback button (even on Draft/Approved) and zero Cost Var field
                fb_btn_label = re.compile(r"(UAT Feedback|Pilot Feedback)", re.I)
                cm_fb_btn = cm_page.get_by_role("button", name=fb_btn_label)
                cm_fb_btn.wait_for(state="visible", timeout=10000)
                cm_fb_btn.click()
                cm_page.wait_for_selector("text=Evaluation Feedback", timeout=10000)
                role_select = cm_page.locator("select").filter(has=cm_page.locator("option[value='cm']"))
                assert role_select.input_value() == "cm"
                assert role_select.is_disabled()
                assert cm_page.locator("text=Cost Var.").count() == 0, "CM feedback modal leaked Cost Var (%)!"
                if screenshots_dir:
                    cm_page.screenshot(path=str(screenshots_dir / "e2e_cm_feedback_modal.png"))
                cm_page.get_by_role("button", name="Cancel").click()
                print("[E2E] CM UAT Feedback modal verified (role locked, Cost Var hidden)")

                # Verify Navbar Change Password modal opens and closes cleanly
                cm_page.get_by_role("button", name="Password").click()
                cm_page.wait_for_selector("text=Change Account Password", timeout=10000)
                if screenshots_dir:
                    cm_page.screenshot(path=str(screenshots_dir / "e2e_change_password_modal.png"))
                cm_page.get_by_role("button", name="Cancel").click()
                print("[E2E] Navbar Change Password modal OK")

                cm_ctx.close()
                browser.close()

            assert not page_errors, f"Unhandled browser page errors: {page_errors}"
            assert not console_errors, f"Browser console errors: {console_errors}"
            assert not ext_font_hits, f"External font requests detected (air-gap violation): {ext_font_hits}"
            print("[E2E PASS] Zero page errors, zero console errors, zero external font requests.")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
            log_fh.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run PLANIE v2.0 Playwright E2E suite")
    parser.add_argument(
        "--screenshots-dir",
        type=Path,
        default=None,
        help="Optional directory outside repo to save E2E screenshots",
    )
    args = parser.parse_args()
    run_e2e(args.screenshots_dir)


if __name__ == "__main__":
    main()

# Task 05: DX-05 Monthly Progress Report (MPR) Automation v1
- **Initiative:** DX-05 Monthly Progress Report Automation v1 (1-Template MVP)
- **Branch:** `feat/dx-05-mpr-automation`
- **Data Classification:** Synthetic / Schema Only

## Lane 1 — Gemini (Plan & Constraints)
- **Business Goal (1 sentence):** Automate monthly progress deck generation from frozen, approved DX-01 DSR and DX-02 Long-Lead snapshots into a standardized 6-slide PPTX with deterministic math, missing-data flags, and PM Draft-to-Final sign-off.
- **Out of Scope:** Do not touch or import `backend/` or `frontend/` (PLANIE v2.0); no LLM-generated arithmetic; no live-query rendering without a frozen snapshot; no multi-client custom branding templates in v1; no commercial/cost BOQ figures.
- **Cut-Off, Gate & Lifecycle Guardrails:** Freeze snapshot at `cutoff_date_int` (`YYYYMMDD`) with SHA-256 `snapshot_hash`, including only `DSR_Header.status == "Approved"`. Fail-closed gate: flag `[DATA MISSING]` (never coalesce to `0`) and block `--mode final` if baseline weights != 100% or unapproved DSRs exist. `DRAFT` watermark mandatory until SharePoint/Power Automate `review_status == "Approved"`.
- **Exact Files to Read:**
  - `Development DX/specs/00_canonical_schema_template.md`
  - `Development DX/specs/01_dsr_sharepoint_schema.json`
  - `Development DX/specs/02_long_lead_sharepoint_schema.json`
  - `Development DX/DX_INNOVATION_BACKLOG.md`
- **Exact Files to Create/Modify:**
  - `Development DX/specs/05_mpr_automation.md`
  - `Development DX/specs/05_mpr_snapshot_schema.json`
  - `Development DX/samples/05_mpr_synthetic_snapshot.json`
  - `Development DX/scripts/validate_mpr_snapshot.py`
  - `Development DX/scripts/generate_mpr_draft.py`
  - `Development DX/DX_INNOVATION_BACKLOG.md`

## Lane 2 — GitHub / Copilot (IDE & PR Prep)
- **Inline Work (if any):** Add Power BI Pro DAX cut-off filter measures (`Approved Qty <= Cutoff`, `Missing DSR Days`) and SharePoint `MPR_Reports` library metadata + Power Automate PM approval state machine notes as an appendix in `05_mpr_automation.md`.
- **PR Target:** `docs/dx-2027-plan`

## Lane 3 — Antigravity (Executor Prompt)
> Execute `Development DX/specs/05_mpr_automation.md` in one batch:
1. Define `Development DX/specs/05_mpr_snapshot_schema.json` joining DX-01 (`DSR_Header`, `DSR_Progress_Lines`, `DSR_Resource_Lines`, `DSR_Blockers`) and DX-02 (`LongLead_Items`) via `project_id` + `wbs_code`, with `cutoff_date_int`, `snapshot_hash`, `review_status`, and explicit `data_gaps[]`.
2. Create `Development DX/samples/05_mpr_synthetic_snapshot.json` (1 synthetic project, 1 reporting month, including 1 unapproved DSR and 1 stale long-lead item to trigger `[DATA MISSING]`/`[STALE]` flags).
3. Create `Development DX/scripts/validate_mpr_snapshot.py` (deterministic `Decimal` math for Planned/Actual %, SPI, resource totals, slip rankings; hard-blocks `--mode final` when gaps exist; flags `[DATA MISSING]` without guessing).
4. Create `Development DX/scripts/generate_mpr_draft.py` (`python-pptx`) rendering a 6-slide standardized PPTX with bold `DRAFT` watermark unless `--mode final` passes the gate.
5. Run verification: `python3 "Development DX/scripts/validate_mpr_snapshot.py" --schema "Development DX/specs/05_mpr_snapshot_schema.json" --data "Development DX/samples/05_mpr_synthetic_snapshot.json" && python3 "Development DX/scripts/generate_mpr_draft.py" --data "Development DX/samples/05_mpr_synthetic_snapshot.json" --mode draft --out "/tmp/dx05_mpr_draft.pptx"`
6. Update `Development DX/DX_INNOVATION_BACKLOG.md` for `DX-05`, then `git add`, `git commit`, and `git push`.

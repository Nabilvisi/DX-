# Task 01: DX-00 Canonical Schema & DX-01 Digital DSR MVP
- **Initiative:** DX-00 Canonical Schema + DX-01 Digital DSR MVP (1-Project Pilot)
- **Branch:** `feat/dx-01-dsr-mvp`
- **Data Classification:** Synthetic / Schema Only

## Lane 1 — Gemini (Plan & Constraints)
- **Business Goal (1 sentence):** Retire WhatsApp/paper/Excel daily site reporting and manual re-keying by capturing unit-locked daily progress, resources, and owned blockers once in Power Apps (O365) -> SharePoint Lists for weekly/monthly Planning reporting.
- **Out of Scope:** Do not touch `backend/` or `frontend/` (PLANIE v2.0); no Power Apps Premium-only connectors or direct Power Apps -> Premium Flow triggers (decouple via SharePoint trigger/schedule); no two-way `.mpp` write-back; no true offline-first mobile sync; ACC optional.
- **SoR & Delegation Guardrails:** MS Project stays Baseline WBS/UOM SoR (one-way to read-only `Dim_WBS_Ref`). No SharePoint Lookup columns—use indexed plain-text FKs (`project_id`, `wbs_code`, `dsr_id`), integer `report_date_int` (`YYYYMMDD`), and composite key `dsr_id = <project_id>_<YYYYMMDD>_<zone_code>`.
- **Exact Files to Read:**
  - `Development DX/specs/00_canonical_schema_template.md`
  - `Development DX/DX_INNOVATION_BACKLOG.md`
  - `Development DX/DX_2027_ROADMAP.md`
- **Exact Files to Create/Modify:**
  - `Development DX/specs/01_dsr_mvp.md`
  - `Development DX/specs/01_dsr_sharepoint_schema.json`
  - `Development DX/samples/01_dsr_synthetic_seed.json`
  - `Development DX/scripts/validate_dsr_schema.py`
  - `Development DX/DX_INNOVATION_BACKLOG.md`

## Lane 2 — GitHub / Copilot (IDE & PR Prep)
- **Inline Work (if any):** Add delegable Power Fx `Filter`/`Patch` snippets (`report_date_int`, `dsr_id` upsert) and Power BI DAX measures (`Submission On-Time %`, `Open Overdue Blockers`, `Daily Qty vs Plan`) as an appendix in `01_dsr_mvp.md`.
- **PR Target:** `docs/dx-2027-plan`

## Lane 3 — Antigravity (Executor Prompt)
> Execute `Development DX/specs/01_dsr_mvp.md` in one batch:
1. Read `Development DX/specs/00_canonical_schema_template.md` and define 5 aligned SharePoint lists in `Development DX/specs/01_dsr_sharepoint_schema.json`: `Dim_WBS_Ref`, `DSR_Header` (`Draft|Submitted|Approved|Rejected`), `DSR_Progress_Lines`, `DSR_Resource_Lines` (`Manpower|Equipment`), and `DSR_Blockers` (mandatory `owner_email`, `severity`, `target_close_date`).
2. Create `Development DX/samples/01_dsr_synthetic_seed.json` with 5 days of synthetic pilot data (using `@example.invalid` emails) including 1 late submission, 1 rejected/revised DSR, and 2 overdue high-severity blockers.
3. Create `Development DX/scripts/validate_dsr_schema.py` enforcing: zero Lookup columns, valid `wbs_code` + locked `uom` against `Dim_WBS_Ref`, unique `dsr_id` idempotency, and non-null blocker ownership.
4. Run verification: `python3 "Development DX/scripts/validate_dsr_schema.py" --schema "Development DX/specs/01_dsr_sharepoint_schema.json" --data "Development DX/samples/01_dsr_synthetic_seed.json"`
5. Update `Development DX/DX_INNOVATION_BACKLOG.md` status for `DX-00`/`DX-01`, then `git add`, `git commit`, and `git push`.

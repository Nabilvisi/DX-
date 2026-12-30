# Task 02: DX-02 Long-Lead Material & Submittal Radar (1-Package Pilot)
- **Initiative:** DX-02 Long-Lead Material & Submittal Radar
- **Branch:** `feat/dx-02-long-lead-radar`
- **Data Classification:** Synthetic / Schema Only

## Lane 1 — Gemini (Plan & Constraints)
- **Business Goal (1 sentence):** Replace disconnected Planning ROS, Engineering submittal, and Procurement PO spreadsheets with one role-sliced SharePoint + Power Apps (O365) tracker that flags schedule slippage and stale updates (>7 days) automatically.
- **Out of Scope:** Do not touch `backend/` or `frontend/` (PLANIE v2.0); no Power Apps Premium connectors or direct Power Apps -> Premium Flow triggers; no APS/ACC API integration (nullable `acc_ref_id`/`acc_link` only); no commercial rates/PO values; no two-way `.mpp` write-back.
- **SoR & Anti-Stale Guardrails:** MS Project stays ROS baseline SoR (one-way via `Dim_WBS_Ref`). Single `LongLead_Items` list with role-owned field slices (Planning: ROS/WBS; Engineering: submittal; Procurement: PO/lead-time/ETA) + append-only `LongLead_Events` audit log. Indexed plain-text FKs (`project_id`, `wbs_code`, `item_id`, `pkg_code`) and `YYYYMMDD` int dates; zero Lookup columns.
- **Exact Files to Read:**
  - `Development DX/specs/00_canonical_schema_template.md`
  - `Development DX/specs/01_dsr_sharepoint_schema.json`
  - `Development DX/DX_INNOVATION_BACKLOG.md`
- **Exact Files to Create/Modify:**
  - `Development DX/specs/02_long_lead_radar.md`
  - `Development DX/specs/02_long_lead_sharepoint_schema.json`
  - `Development DX/samples/02_long_lead_synthetic_seed.json`
  - `Development DX/scripts/validate_long_lead_schema.py`
  - `Development DX/DX_INNOVATION_BACKLOG.md`

## Lane 2 — GitHub / Copilot (IDE & PR Prep)
- **Inline Work (if any):** Add delegable Power Fx role-slice `DisplayMode`/`Patch` snippets (stamping `last_verified_date_int`) and Power BI DAX measures (`Slip Days`, `Stale Items >7d`, `Critical Path Exposure Count`) as an appendix in `02_long_lead_radar.md`.
- **PR Target:** `docs/dx-2027-plan`

## Lane 3 — Antigravity (Executor Prompt)
> Execute `Development DX/specs/02_long_lead_radar.md` in one batch:
1. Read `Development DX/specs/00_canonical_schema_template.md` and `01_dsr_sharepoint_schema.json` (`Dim_WBS_Ref`), then define 2 SharePoint lists in `Development DX/specs/02_long_lead_sharepoint_schema.json`: `LongLead_Items` (role-sliced Planning/Eng/Proc fields, nullable `acc_ref_id`/`acc_link`, `last_verified_date_int`, `stage_owner_email`, zero commercial fields) and `LongLead_Events` (append-only stage/ETA change log).
2. Create `Development DX/samples/02_long_lead_synthetic_seed.json` with 12 synthetic items for 1 critical MEP package (`@example.invalid` owners) covering: on-track, submittal bottleneck (`Rev & Resubmit`), ETA > ROS red slip, stale >7d item, and delivered item, plus matching `LongLead_Events`.
3. Create `Development DX/scripts/validate_long_lead_schema.py` enforcing: zero Lookup columns, zero commercial/price field names, valid `wbs_code` join against `Dim_WBS_Ref`, unique `item_id`, deterministic `slip_days` & `is_stale` (>7d) rules, and non-empty `LongLead_Events` for revised items.
4. Run verification: `python3 "Development DX/scripts/validate_long_lead_schema.py" --schema "Development DX/specs/02_long_lead_sharepoint_schema.json" --data "Development DX/samples/02_long_lead_synthetic_seed.json"`
5. Update `Development DX/DX_INNOVATION_BACKLOG.md` status for `DX-02`, then `git add`, `git commit`, and `git push`.

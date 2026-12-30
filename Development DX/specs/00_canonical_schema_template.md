# Spec 00 — Canonical Data Dictionary & DSR SharePoint Schema

## Header
- **ID / Initiative:** `DX-00` (Foundation) → unlocks `DX-01` (DSR), `DX-02` (Radar), `DX-05` (MPR), `DX-06` (PLANIE Feedback)
- **Branch:** `docs/dx-2027-plan`
- **Owner Tool:** `Antigravity` (scaffolding) + `Gemini` (business-field validation)
- **Data Classification:** `Synthetic / Schema Only`

## Objective
Create a single canonical ID & unit taxonomy (plus import-ready SharePoint List CSV templates) so every 2027 DX initiative joins cleanly without duplicate data entry or Power Apps Premium connectors.

## Exact Files to Read / Create
- Read: `Development DX/DX_Innovation_Portfolio_End_to_End.md` (lines 75–100, 188–193)
- Create:
  - `Development DX/schemas/ref_projects.csv`
  - `Development DX/schemas/ref_wbs_master.csv`
  - `Development DX/schemas/ref_units.csv`
  - `Development DX/schemas/dsr_header_template.csv`
  - `Development DX/schemas/dsr_progress_template.csv`
  - `Development DX/schemas/SCHEMA_GUIDE.md`

## Requirements
1. Define stable keys: `Project_ID`, `WBS_ID`, `Zone_ID`, `Cost_Code` (optional mapping), `Unit_Code`, `Shift_Code`, `Source_System`, `Source_Record_ID`.
2. Ensure **100% SharePoint List compatibility** (flat tabular columns, indexed lookup/filter fields documented, no Dataverse/SQL dependency).
3. Include **optional** `ACC_Ref_ID` / `ACC_Link` columns (nullable—never required).
4. Populate **3–5 synthetic example rows** per CSV (clearly tagged `SYNTHETIC`).

## Out of Scope (Do NOT Touch)
- Do **not** modify `backend/` or `frontend/` (PLANIE v2.0).
- Do **not** include real Shimizu project names, client BOQs, or commercial unit rates.
- Do **not** build Power Apps `.msapp` binaries or call APS APIs yet.

## Verification Command / Check
- Confirm all CSV headers parse cleanly with Python `csv.DictReader` and foreign keys (`Project_ID`, `WBS_ID`, `Unit_Code`) match across files.

## Definition of Done
- [ ] All 6 schema files created under `Development DX/schemas/`
- [ ] CSV header & foreign-key sanity check passes
- [ ] `DX_INNOVATION_BACKLOG.md` updated to mark Foundation / DSR in `Research`/`PoC`
- [ ] Committed & pushed to `docs/dx-2027-plan`

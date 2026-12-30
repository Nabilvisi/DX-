# Task Spec Card Template (`≤ 60 lines`)

> Copy this file to `Development DX/specs/<NN>_<short_name>.md` when handing work from **Gemini → Antigravity** or **Gemini → GitHub Copilot**.

## Header
- **ID / Initiative:** `<e.g. DX-01 / Digital DSR MVP>`
- **Branch:** `<e.g. feat/dx-dsr-schema>`
- **Owner Tool:** `<Antigravity | GitHub Copilot | Both (sequential)>`
- **Data Classification:** `Synthetic / Schema Only` *(never real project data)*

## Objective (1–2 sentences)
What concrete deliverable must exist when done?

## Exact Files to Read / Modify
- Read: `Development DX/...`
- Create/Modify: `Development DX/...`

## Requirements
1. `<Concrete, testable requirement 1>`
2. `<Concrete, testable requirement 2>`
3. `<Concrete, testable requirement 3>`

## Out of Scope (Do NOT Touch)
- Do **not** modify `backend/` or `frontend/` (PLANIE v2.0) unless explicitly listed above.
- Do **not** introduce Power Apps Premium-only connectors (Dataverse/SQL) for end-user site apps.
- Do **not** add APS/ACC API as a required runtime dependency.

## Verification Command / Check
- `<Exact command or checklist to prove it works>`

## Definition of Done
- [ ] All requirements met
- [ ] Verification passed
- [ ] `DX_INNOVATION_BACKLOG.md` status updated (if milestone changed)
- [ ] Committed & pushed to target branch

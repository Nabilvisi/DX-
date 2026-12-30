# Tri-Agent Task Runner (Gemini → GitHub/Copilot → Antigravity)

**Purpose:** One unified playbook + fillable Task Card to run any Shimizu 2027 DX task across **Gemini**, **GitHub / Copilot**, and **Antigravity** with minimum token burn, zero merge conflicts, and strict data security.

---

## 1. Operating Rules (5 Token-Saving Invariants)

1. **One Task = One Card (`≤ 60 lines` filled).** Never start coding without filling the 3-lane card in Section 3.
2. **File Paths Over Pasted Code.** Never paste full files into prompts—reference repo paths and line ranges only.
3. **Sequential Ownership (One Writer Per Branch).** Commit/push before handing the branch to the next tool.
4. **Batch Verification.** Antigravity edits + runs checks + commits/pushes in **one** turn.
5. **Security Boundary (`local_only`).** Never paste real Shimizu project data, client BOQs, or commercial rates into cloud Gemini or GitHub Copilot. Use **synthetic/anonymized data, schemas, and code only**.

```mermaid
flowchart LR
    G["1. GEMINI<br/>Plan, Challenge & Write Card"] --> GH["2. GITHUB / COPILOT<br/>Branch, Inline Code & PR"]
    GH --> A["3. ANTIGRAVITY (Executor)<br/>Multi-file Edits, Verify & Push"]
    A --> V["Automated Check + Backlog Update"]
```

---

## 2. Role Split for One Running Task

| Lane | Tool | What It Does | What It Skips |
|---|---|---|---|
| **Lane 1** | **Gemini** *(Strategist)* | Challenges assumptions, picks simplest Microsoft-first/ACC-optional design, fills the Task Card below | Repo scanning, shell commands, multi-file edits |
| **Lane 2** | **GitHub / Copilot** *(IDE & Repo)* | Creates/checks branch in VS Code, writes inline Power Fx / DAX / single-file helpers, drafts PR description | Cross-repo refactors, multi-step migrations |
| **Lane 3** | **Antigravity** *(Executor)* | Reads *only* the files listed on the card, executes multi-file/schema/script work, runs verification, commits & pushes | Open-ended brainstorming |

---

## 3. Fillable 3-Lane Task Card (Copy to `Development DX/specs/<NN>_<task>.md`)

```markdown
# Task <NN>: <Short Name>
- **Initiative:** <e.g. DX-01 Digital DSR MVP>
- **Branch:** <e.g. feat/dx-01-dsr>
- **Data Classification:** Synthetic / Schema Only

## Lane 1 — Gemini (Plan & Constraints)
- **Business Goal (1 sentence):** <what manual step is retired?>
- **Out of Scope:** Do not touch `backend/` or `frontend/` (PLANIE v2.0); no Power Apps Premium-only connectors; ACC optional.
- **Exact Files to Read:** `Development DX/...`
- **Exact Files to Create/Modify:** `Development DX/...`

## Lane 2 — GitHub / Copilot (IDE & PR Prep)
- **Inline Work (if any):** <e.g. DAX measure / Power Fx snippet / unit test stub>
- **PR Target:** `docs/dx-2027-plan` (or `main` after review)

## Lane 3 — Antigravity (Executor Prompt)
> Execute `Development DX/specs/<NN>_<task>.md` in one batch:
1. <Concrete deliverable 1>
2. <Concrete deliverable 2>
3. Run verification: `<exact python/pytest/link check command>`
4. Update `Development DX/DX_INNOVATION_BACKLOG.md` status if milestone changed, then `git add`, `git commit`, and `git push`.
```

# DX Innovation Backlog (v0.1)

**Organization Context:** Shimizu Corporation Indonesia — Planning & Engineering DX  
**Baseline:** Verified PLANIE v2.0 context ([`README.md`](../README.md), [`docs/IT_APPROVAL_BRIEF.md`](../docs/IT_APPROVAL_BRIEF.md)) separated from general construction-industry hypotheses pending internal validation.

---

## 1. Confirmed Context vs. Open Assumptions

- **Confirmed (from repository):**
  - **PLANIE v2.0** targets tender-stage and early planning (WBS, S-curve, equipment/manpower histograms, preliminary cost & cash flow, exports to PDF/PPTX/Excel/MSPDI `.xml`, mandatory human review gate).
  - **Security & AI Policy:** `AI_POLICY_MODE=local_only` (public cloud LLMs hard-blocked), target **Microsoft Entra ID SSO** for production, **SharePoint** benchmark sync, and deny-by-default RBAC stripping commercial data from Construction Manager (`cm`) views.
- **Unconfirmed (needs validation):**
  - Live licensing/adoption of **ACC (Autodesk Construction Cloud)**, **Power Platform Premium** connectors, **MS Project** (Desktop vs. Project Online/Web), and core **ERP / procurement** systems.
  - Specific manual bottlenecks on active job sites, QA/QC, HSE, QS/BOQ, and corporate admin.

---

## 2. DX Innovation Backlog

| # | Initiative | Problem | Department | Solution | Technology | Impact | Complexity | Priority | Timeline | Status |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Standardized WBS & Cost-Code Taxonomy | Siloed codes block cross-dept reporting | Planning, QS, Cost, IT | Canonical mapping table & governance policy | SQL, SharePoint, Power BI | Very High | Medium | P1 | 0–3 mos | Idea |
| 2 | Closed-Loop Actuals → PLANIE | Static benchmarks degrade tender accuracy | Planning, Site, QS | Closeout ETL + validated benchmark staging | Python, PostgreSQL, PLANIE v2.0 | High | Medium | P1 | 3–6 mos | Research |
| 3 | Automated Earned Value & S-Curve | Manual weekly progress consolidation | Planning, PM | Standardized input → automated CPI/SPI | MS Project, Python, SQL, Power BI | High | Medium | P2 | 3–6 mos | Idea |
| 4 | Schedule Logic & AI Risk Check | Hidden CPM logic flaws & slip risks | Planning | DCMA rule checker + local LLM narrative | Python, MPXJ, Ollama, MS Project | High | Low–Med | P2 | 0–3 mos | Idea |
| 5 | ACC ↔ SharePoint Sync Bridge | Duplicate uploads & stale drawing revisions | Engineering, Doc Ctrl | Event sync of IFC/approved revisions only | APS API, Python/Azure, SharePoint | High | Med–High | P2 | 6–12 mos | Idea |
| 6 | Revit → BOQ Revision Diff | Missed quantity deltas across revisions | BIM, QS | Automated model export & rev-to-rev diff | Revit/Dynamo, Python, SQL, Power BI | Very High | Med–High | P2 | 6–12 mos | Idea |
| 7 | AI Spec & Tender Risk Checker | Slow manual cross-reading of tender specs | Engineering, Tender | Citation-backed local RAG checklist | pgvector, OCR, Ollama (on-prem) | High | Medium | P2 | 3–6 mos | Research |
| 8 | 4D/5D BIM Pilot (One Package) | Hard-to-visualize spatial clashes/progress | BIM, Construction | Link WBS & status to structural BIM elements | ACC/APS Viewer, MS Project, SQL | Med–High | High | P3 | 1–3 yrs | Idea |
| 9 | Digital Daily Site Report (DSR) | WhatsApp/paper/Excel lag & re-entry | Site Ops, Planning | Configure ACC Forms or Power Apps DSR | ACC Build / Power Apps, Power Automate | High | Low–Med | P2 | 0–3 mos | Idea |
| 10 | QA/QC NCR & Defect Analytics | Slow closure; unseen repeat defect causes | QA/QC, Construction | Extract ACC issues to aging/root-cause BI | ACC Build, APS/CSV, Power BI, SQL | Med–High | Low–Med | P2 | 0–3 mos | Idea |
| 11 | Digital HSE & PTW Workflow | Lagging safety metrics & paper permit lag | HSE, Site Ops | QR hazard reporting + digital PTW approvals | Power Apps / ACC, Power Automate, BI | High | Low–Med | P2 | 0–3 mos | Idea |
| 12 | 360° Visual Progress (Buy/Pilot) | Subjective manual progress verification | Site Ops, QS | Evaluate commercial 360° capture vendor | Commercial SaaS + BIM Gridlines | Med–High | High | P3 | 1–3 yrs | Idea |
| 13 | Long-Lead Material & PO Radar | Late submittals stall critical-path site work | Procurement, Eng, Planning | Milestone-to-PO tracker + float alerts | Power Automate, SharePoint/SQL, BI | Very High | Low–Med | P1 | 0–3 mos | Idea |
| 14 | Approval Routing & SLA Escalation | Invisible bottlenecks in inbox approvals | Eng, QS, Admin | State-machine workflows with SLA nudges | ACC / Power Automate, Teams | Med–High | Low | P2 | 0–3 mos | Idea |
| 15 | Subcontractor Scorecard | Informal vendor selection without data | Procurement, QA, HSE | Multi-KPI historical vendor registry | SQL/Dataverse, Power Apps, Power BI | High | Medium | P2 | 6–12 mos | Idea |
| 16 | DO / Invoice 3-Way Match Prep | Manual PO/DO/invoice PDF matching | Finance, Site, Proc | On-prem OCR exception-flagging pipeline | Python, OCR/VLM, SQL, Power Automate | Med–High | Med–High | P3 | 6–12 mos | Idea |
| 17 | Engineering Knowledge RAG | Lost institutional lessons across archives | Engineering, Planning | Curated role-scoped RAG assistant | PostgreSQL pgvector, Ollama, Entra ID | High | Medium | P1 | 3–6 mos | Idea |
| 18 | Executive Portfolio Command | Slow, inconsistent monthly PPTX reporting | Exec Mgmt, PM | Standardized cross-project KPI warehouse | SQL/PostgreSQL, Python ETL, Power BI | Very High | Med–High | P2 | 6–12 mos | Idea |
| 19 | Cross-Project Resource Planner | Informal Excel allocation of key staff/plant | Mgmt, Planning, HR | Combine PLANIE demand + active rosters | SharePoint/SQL, Power BI, Python | High | Low–Med | P2 | 3–6 mos | Idea |
| 20 | Automated MPR Drafting Engine | 2–4 days/mo lost building progress decks | Planning, PM | Auto-generated PPTX/PDF + AI variance draft | Python (`python-pptx`), SQL, Ollama | High | Low–Med | P1 | 0–3 mos | Idea |

---

## 3. Recommended Top 5 to Investigate First

1. **#1 Standardized WBS & Cost-Code Taxonomy** — Foundation for every dashboard, BI report, and AI workflow.
2. **#13 Long-Lead Material & Submittal-to-PO Radar** — High schedule ROI with low engineering risk.
3. **#20 Automated MPR Drafting Engine** — Immediate time savings; reuses PLANIE v2.0 export patterns (`python-pptx` / `reportlab`).
4. **#2 Closed-Loop Actuals → PLANIE Benchmark Bank** — Keeps tender benchmarks accurate with real site actuals.
5. **#17 Curated Engineering Knowledge Assistant (On-Prem RAG)** — Reuses `local_only` PostgreSQL `pgvector` + Ollama stack.

---

## 4. Ecosystem Integration Target

```mermaid
flowchart LR
    subgraph PreCon["1. Tender & Planning"]
        PLANIE["PLANIE v2.0 (Estimation & WBS)"]
        BIM["Revit / BIM Authoring"]
    end

    subgraph CDE["2. Source of Truth (CDE)"]
        ACC["ACC (Drawings, RFIs, Submittals, Issues)"]
        SP["SharePoint (Controlled IFC & Corporate Docs)"]
    end

    subgraph Field["3. Site & Execution"]
        MSP["MS Project (Live Schedule)"]
        DSR["Field Capture (DSR, HSE, PTW)"]
        ERP["ERP / Procurement / POs"]
    end

    subgraph Core["4. Canonical Data & Governance Backbone"]
        SQL["PostgreSQL / SQL Warehouse + Master Taxonomy"]
        AUTH["Entra ID SSO + Deny-by-Default RBAC"]
    end

    subgraph Value["5. Intelligence & Automation"]
        PA["Power Automate & Python Workers"]
        PBI["Power BI (Portfolio & KPIs)"]
        MPR["Automated MPR / Executive Exports"]
        AI["On-Prem AI Layer (pgvector + Ollama)"]
    end

    PLANIE --> MSP
    PLANIE --> SQL
    BIM --> ACC
    ACC -- "Approved/IFC Only" --> SP
    ACC --> SQL
    MSP --> SQL
    DSR --> SQL
    ERP --> SQL
    AUTH -. "Enforces Access" .- Core
    AUTH -. "Enforces Access" .- Value
    SQL --> PA
    SQL --> PBI
    SQL --> MPR
    SP --> AI
    SQL --> AI
    SQL -- "Validated Closeout Actuals" --> PLANIE
```

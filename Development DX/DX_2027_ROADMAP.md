# Shimizu DX Innovation Roadmap — 2027

**Scope:** Practical, Microsoft-first, **ACC-optional** roadmap aligned with [`DX_Innovation_Portfolio_End_to_End.md`](./DX_Innovation_Portfolio_End_to_End.md) while **PLANIE v2.0** continues toward production go-live with IT.

---

## 1. Confirmed Licensing & Platform Constraints (Dec 2026)

| Capability | Confirmed License / Status | Architectural Decision |
|---|---|---|
| **Power Apps** | *Power Apps Community* (Dev/Test only!) + *Power Apps for Office 365* (seeded M365) | Use **standard connectors only** (**SharePoint Lists + Document Library**) for production site apps. Do **not** require Dataverse/SQL in Power Apps unless Per-User/Per-App Premium licenses are procured. |
| **Power Automate** | **Power Automate Premium** | Use for scheduled flows, approvals, Teams/Outlook escalations, and backend HTTP/SQL bridges where justified (respecting IT DLP/multiplexing rules). |
| **Power BI & Fabric** | **Power BI Pro** + **Fabric Pro** *(confirm actual F-SKU capacity vs. Pro trial with tenant admin)* | Use **Power BI** for reporting/analytics only—never as the transaction-entry layer. Evaluate Fabric/OneLake only after capacity, workspace, and governance are verified. |
| **Copilot Studio** | **Copilot Studio** available | Pilot only on curated, non-confidential internal docs (e.g., SOPs/DX guides) with IT approval. Never expose client BOQs or commercial rates. |
| **Autodesk ACC / APS** | **ACC is active**, but **APS API key is not yet approved** | **Do NOT make ACC/APS a primary dependency.** Use SharePoint/Microsoft-first as the default operational path; treat ACC as optional (manual/scheduled CSV/Excel export or optional ID/link). |
| **PLANIE v2.0** | **In progress alongside IT** | Keep `backend/` and `frontend/` untouched by unrelated DX prototypes. Plan clean data-contract handoffs (Initiative 6) for Q3 2027. |

---

## 2. Q1–Q4 2027 Delivery Sequence

> **Rule:** Maximum **2 active builds** per quarter. Fix data plumbing and retire manual double-entry before scaling AI.

| Quarter | Theme | Active Deliverables | Exit Gate (Measurable) |
|---|---|---|---|
| **Q1 2027** *(Jan–Mar)* | **Foundation & First Proof** | **#0 Canonical Data Dictionary** (`Project_ID`, `WBS_ID`, `Zone`, `Unit`, `Cost_Code`, `Shift`)<br/>**#1 Digital DSR (MVP)** on 1 pilot project using **Power Apps (O365) + SharePoint Lists + Power Automate** | ≥85% on-time daily submission on pilot site; equivalent manual WhatsApp/Excel daily recap retired. |
| **Q2 2027** *(Apr–Jun)* | **Risk Visibility & Reporting Relief** | **#2 Long-Lead Material & Submittal Radar** (1 critical package, SharePoint + Power Automate + Power BI)<br/>**#5 MPR Automation v1** (1 internal template, deterministic KPIs + PPTX/PDF export reusing PLANIE export patterns) | Critical package tracked end-to-end with RAG alerts; internal MPR draft auto-populated with explicit Draft watermark until PM sign-off. |
| **Q3 2027** *(Jul–Sep)* | **Quality, SLA & Closed Loop** | **#3 Issue/NCR Aging Dashboard** (read-only Power BI over ACC manual export *or* SharePoint register)<br/>**#4 Approval SLA Tracker** (1 internal approval type only—never duplicate ACC)<br/>**#6 Actual Productivity Feedback Staging** (DSR/closeout → staging list → QS/Eng review → PLANIE) | Median NCR closure visible by trade; approval waiting time tracked; first validated benchmark batch approved for PLANIE ingestion. |
| **Q4 2027** *(Oct–Dec)* | **Scale & Approved AI** | Multi-project **Executive Portfolio Power BI** (with Row-Level Security)<br/>**SharePoint vs. SQL/Fabric Scale Review** (based on measured list volume/performance)<br/>**Curated Internal Knowledge Assistant** (IT-approved on-prem `pgvector` + Ollama *or* Copilot Studio on non-sensitive SOPs) | IT-approved 2028 architecture decision grounded in measured pilot usage and list performance data. |

---

## 3. Explicit "Do NOT Build in 2027" List

- No custom snag/RFI clone duplicating ACC on projects already using ACC.
- No custom ERP replacement (use read/export staging for PO visibility).
- No LLM performing arithmetic, CPM scheduling, or BOQ totals (deterministic Python/Power BI owns math).
- No Power Apps production app depending on **Power Apps Community** (violates dev/test-only license) or unbudgeted per-user **Power Apps Premium** connectors.
- No custom 360° computer-vision Digital Twin until multi-site DSR capture discipline is proven.

---

## 4. Next Immediate Step (Q1 Kickoff)

Start with Task Spec Card [`specs/00_canonical_schema_template.md`](./specs/00_canonical_schema_template.md) to lock the shared IDs and SharePoint List CSV import templates for **#0 Canonical Data Dictionary** + **#1 Digital DSR MVP**.

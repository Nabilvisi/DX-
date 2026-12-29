# DX Innovation Portfolio: End-to-End Designs

## 1. Purpose

This document describes six practical DX initiatives for project delivery:

1. Digital Daily Site Report (DSR)
2. Long-Lead Material and Submittal Radar
3. Issue/NCR Aging Dashboard
4. Approval SLA Tracker
5. Monthly Progress Report (MPR) Automation
6. Actual Productivity Feedback to PLANIE

The designs use the Microsoft environment already available where practical: SharePoint, OneDrive, Teams, Outlook, Power Apps, Power Automate, Power BI, and Fabric where tenant capacity and licensing allow. Autodesk Construction Cloud (ACC) is optional and project-specific; it is not a prerequisite for any initiative.

## 2. Shared design principles

### Source systems by project

| Information | Preferred source |
|---|---|
| Daily actual progress | DSR or the project's approved actual-progress process |
| Baseline schedule | MS Project or the project's approved scheduling system |
| Drawings, RFIs, submittals, and technical issues | ACC only where the project uses it; otherwise the project's approved document/control process |
| Purchase order and procurement status | ERP/procurement system where accessible; a SharePoint tracker can support an MVP |
| Approved reports and working documents | SharePoint/Teams according to company document-control rules |
| Dashboard and analysis | Power BI; Fabric/OneLake is optional after workspace, capacity, and licensing are confirmed |
| Tender benchmarks | PLANIE and its approved benchmark governance process |

### Principles

- Keep one authoritative source for each operational record. Do not create a second approval or issue workflow for information already managed in ACC, ERP, or another approved system.
- If data is copied for analysis, retain the source system, source record ID, extraction/update time, and responsible owner.
- Avoid duplicate entry. Decide who owns each field and which process updates it.
- Start with one project, one workflow, and a measurable outcome.
- SharePoint Lists can support a simple MVP, but indexing, query patterns, volume, concurrency, and performance must be monitored. Consider SQL or another managed database only when measured requirements justify it.
- Power BI and Fabric are reporting/analytics layers, not the primary transaction-entry application.
- Verify Power Apps and Power Automate entitlements, premium connectors, ACC API access, Fabric capacity, DLP policies, and user permissions with tenant administrators before relying on them.
- Design for the actual project environment. ACC is optional; the common data definitions and business process should remain consistent even if project source systems differ.

---

# 3. Initiative 1 — Digital Daily Site Report (DSR)

## Objective

Capture daily site facts in a consistent, auditable form: work performed, location, actual quantity/progress, manpower, equipment, blockers, and supporting evidence. DSR is an execution and reporting process; it does not replace the baseline schedule, technical document control, or professional decisions.

**ACC is not required.** DSR runs on Power Apps and SharePoint for projects without ACC. If a project uses ACC, DSR may contain an optional ACC ID/link for a related drawing, RFI, submittal, or issue. Do not copy all ACC technical records into DSR.

## End-to-end mechanism

1. Planning and the project team agree on project/zone identifiers, WBS or activity codes, units of measure, shift cut-off, required fields, and report owners.
2. Foremen or supervisors provide the day's facts to the Site Engineer/Supervisor.
3. The Site Engineer/Supervisor creates one report per agreed project/date/shift and records progress, manpower, equipment, blockers, and evidence.
4. Power Apps validates required fields, formats, and basic ranges. The reporter saves a Draft and submits it when ready.
5. A Site Manager or delegate reviews completeness and reasonableness. The report is Approved or Returned with a reason.
6. An Approved report becomes final. Corrections use an explicit reopen/revision process with an audit trail.
7. Planning checks WBS mapping and analyzes actual versus plan. The PM/Site Manager assigns and follows up blockers.
8. Approved DSR data feeds operational reporting and, once stable, weekly/MPR reporting.

## Roles

| Role | Responsibility |
|---|---|
| Supervisor/Site Engineer | Enter observed site facts and evidence |
| Planning Engineer | Define WBS/unit standards, validate activity mapping, analyze actual versus plan |
| Engineering | Provide technical status only when it affects the work or is a blocker |
| HSE/QA/QC | Provide relevant safety/quality information or continue using the approved specialist system |
| Site Manager/PM | Review reports and ensure blockers have an owner and follow-up |
| DX/IT | Maintain the app, access, data model, support, and governance |

Planning & Engineering may own the process and reporting standards, but should not become the data-entry service for every site fact.

## Data and system design

### Minimum data

- **Report header:** Project ID, reporting date, shift, zone, reporter, submission/review timestamps, status, weather if useful, general remarks.
- **Progress detail:** WBS/activity ID, location, actual quantity, unit, work description, and evidence link. Store planned quantity only when it comes from an agreed schedule/source.
- **Manpower:** subcontractor, trade, headcount; working hours only if there is a defined use for them.
- **Equipment:** type/ID, quantity, operating hours, and idle hours/reason only when it can be collected consistently.
- **Blocker:** category, description, related activity/location, impact, owner, due date, status, and last update.
- **Evidence:** photo/document metadata such as DSR ID, date, location, category, and description.

Prefer measurable quantities with explicit units over unsupported percent-complete estimates. Avoid collecting individual employee data unless there is a justified requirement and appropriate controls.

### SharePoint Lists and library

| List/library | Purpose | Core fields |
|---|---|---|
| `DSR_Header` | One report per project/date/shift | DSR_ID, Project_ID, Report_Date, Shift, Zone, Prepared_By, Status, Submitted_At, Reviewed_By, Approved_At |
| `DSR_Progress` | Activity progress entries | DSR_ID, WBS_ID, Zone, Actual_Quantity, Unit, Work_Description, Evidence_Link |
| `DSR_Manpower` | Manpower by trade/subcontractor | DSR_ID, Subcontractor_ID, Trade, Headcount, Working_Hours (optional) |
| `DSR_Equipment` | Equipment usage | DSR_ID, Equipment_ID/Type, Count, Operating_Hours, Idle_Hours, Remark |
| `DSR_Issue` | Actionable blockers | DSR_ID, Category, Description, Owner, Due_Date, Impact, Status, Last_Updated |
| `DSR_Attachments` library | Photos and supporting files | DSR_ID, Report_Date, Zone, Category, Description |

Use controlled reference lists for projects, WBS, zones, subcontractors, and equipment. Define a duplicate rule, for example Project + Date + Shift. Keep the SharePoint data model simple and index columns used for filtering.

### Architecture

```mermaid
flowchart LR
    U["Supervisor / Site Engineer"] --> A["Power Apps Canvas"]
    A --> L["SharePoint Lists<br/>DSR and details"]
    A --> F["SharePoint Document Library<br/>Photos and evidence"]
    L --> P["Power Automate<br/>Validation, review, reminders"]
    P --> T["Teams / Outlook"]
    L --> B["Power BI<br/>Operational dashboard"]
    L --> R["Weekly summary / MPR preparation"]
    ACC["ACC (optional per project)"] -. "Optional ID/link only" .-> L
    MSP["MS Project / approved schedule"] -. "Baseline reference" .-> B
```

### Systems

- **Power Apps Canvas:** mobile/web input and review experience.
- **SharePoint Lists:** operational MVP records.
- **SharePoint Document Library:** photos and attachments; avoid storing large file contents in list columns.
- **Power Automate:** submission, review notification, reminder, escalation, and status updates.
- **Teams/Outlook:** notifications and approval access.
- **Power BI:** aggregate dashboard and reporting.
- **Fabric/OneLake:** optional for broader history/analytics after tenant capacity, workspace, and licensing are confirmed.
- **ACC:** optional reference/source only on projects that use it.
- **MS Project or approved schedule tool:** baseline source where applicable.

Fabric is not the DSR transaction database. For an initial pilot, Power BI may read SharePoint directly if the data volume and performance are suitable. Power Apps with SharePoint does not automatically provide reliable offline operation; test actual site connectivity and establish a fallback before promising offline use.

## Workflow states and controls

- **Draft:** editable by reporter.
- **Submitted:** waiting for review.
- **Returned:** returned with a reason.
- **Approved:** final for reporting.
- **Cancelled:** withdrawn with a reason.

Record who submitted/reviewed/approved and when. Apply access controls at the SharePoint/site level; hiding controls in the app is not a security boundary. Restrict commercial rates/margins and other sensitive fields because they are not needed for a basic DSR.

## Outputs

1. Approved daily DSR record and linked evidence.
2. Actionable blocker list with owner, due date, status, and aging.
3. Operational dashboard: submission completeness, actual progress by WBS/zone, manpower, equipment, and blockers.
4. Structured actual data for weekly reporting and MPR.

A PDF snapshot may be added, but the approved structured record and controlled attachments remain the primary source. DSR does not automatically revise the schedule or determine the cause of delay; Planning validates and interprets the data.

## Pilot and success measures

Pilot one project and measure:

- time to prepare and consolidate a DSR;
- duplicate entry into Excel/chat/other systems;
- percentage of reports complete and submitted on time;
- corrections after submission;
- time from blocker reporting to owner assignment and resolution;
- time required to prepare the weekly summary/MPR.

## Main risks and mitigations

- **Long or burdensome form:** involve site users and collect only fields used for decisions/reporting.
- **Duplicate process:** retire the equivalent manual report after the pilot is accepted.
- **Poor data quality:** use controlled choices, required fields, units, and a clear owner.
- **Weak connectivity:** test on site; provide a documented fallback.
- **Employee surveillance concerns:** communicate purpose and access rules; use data to address project conditions, not create simplistic individual rankings.
- **Scale/performance:** monitor SharePoint query patterns, indexing, concurrency, and list growth; reassess the store if measured need emerges.

---

# 4. Initiative 2 — Long-Lead Material and Submittal Radar

## Objective

Identify materials, approvals, or purchase orders that may not be ready by the time the related site activity needs them.

## End-to-end mechanism

1. Planning identifies critical WBS activities/packages and the date material is required on site.
2. Engineering/Document Control identifies prerequisite submissions or approvals.
3. Procurement maintains agreed milestones such as PO placement, vendor commitment, fabrication, shipment, and delivery.
4. Planning links each material/package to the relevant activity and required-on-site date.
5. The tracker compares status and forecast dates with the required date.
6. At-risk items are assigned an owner, due date, and next action.
7. Power Automate sends reminders/escalations; the PM reviews the risk list.
8. Actual approval/delivery dates are recorded for later forecast-versus-actual learning.

## Minimum data

Project/package, material/item ID, WBS/activity, location, required-on-site date, approval/submittal status, PO/delivery status, forecast and actual milestone dates, owner, due date, next action, source system/reference, last updater, and last-updated time.

Use only milestone definitions that Procurement and Engineering agree to maintain. Avoid a large status taxonomy in the first release.

## Architecture

```text
MS Project / approved schedule ──┐
ACC or other document source ────┼─> SharePoint Radar List
Procurement/PO source ───────────┘          │
                                            ├─> Power Automate reminders
                                            ├─> Teams/Outlook follow-up
                                            └─> Power BI risk view
```

## Systems

- SharePoint List for the MVP tracker.
- Power Apps or a controlled SharePoint form for updates.
- Power Automate for reminders and agreed escalations.
- Teams/Outlook for communication.
- Power BI for package and project risk views.
- ACC is an optional source for submittal status on projects that use it. Projects without ACC use their approved document process or manually maintain only the tracker fields needed.
- ERP/procurement integration is optional and must be justified by access, licensing, and process ownership.

## Outputs and ownership

- Red/amber/green readiness list with reason and threatened date.
- Owner, next action, and due date for each risk.
- Overdue summary by package, discipline, or vendor.
- Forecast-versus-actual milestone history.

**Process owner:** Project Controls/Planning with Procurement. Engineering/Document Control owns submittal status; Procurement owns PO/delivery status; PM/package owners drive action.

## Pilot and measures

Pilot one project and one critical package. Measure completeness of required dates/owners, risks found before required dates, time from alert to action, forecast-versus-actual variance, and activities actually delayed by an item.

## Risks

Stale status, unreliable schedule dates, duplicate entry with ACC/ERP, and false alarms from inconsistent lead-time definitions. Mitigate with field owners, weekly reconciliation, narrow scope, and human review before automated escalation.

---

# 5. Initiative 3 — Issue/NCR Aging Dashboard

## Objective

Show issues/NCRs that are open, overdue, recurring, or concentrated by location/trade, so QA/QC and PM can prioritize follow-up.

## End-to-end mechanism

1. Create/update an issue in the project's approved system. Use ACC only if that project uses it as the system of record; otherwise use the approved project process (SharePoint can support a simple MVP).
2. Capture category, location, trade, owner, due date, status, and severity/priority if defined.
3. Read/export only the fields needed for analysis into Power BI or an approved staging layer.
4. Calculate aging, overdue status, closure duration, and category trends.
5. QA/QC and PM review high-risk backlog and assign corrective actions.
6. Update the issue in the source system; the dashboard reflects the next refresh.

## Minimum analytical data

Source system and record ID, project, issue/NCR type, category, location/zone, trade/subcontractor, created/due/closed dates, owner, status, and approved severity/priority. Include cause/root-cause only if the project collects it consistently.

## Architecture and systems

```text
ACC (optional) / SharePoint issue register / approved project system
                            │
                  approved export or API
                            │
                            v
               Power BI model / optional history
                            │
                            v
                QA/QC, PM, management dashboard
```

Keep the source system authoritative; the dashboard is read-only. Start with a manual or scheduled export before building an API integration.

Systems: ACC where used, otherwise the approved project issue process; SharePoint only for an MVP register when no suitable system exists; Power BI for visual analysis; Fabric only if history/scale requirements and tenant capacity justify it.

## Outputs, ownership, and measures

Outputs include open/overdue backlog, aging buckets, created-versus-closed trend, median closure duration by category/location/trade, and a review list of potential recurring issues. The dashboard should surface patterns for investigation, not automatically assert root cause.

**Process owner:** QA/QC. PM/Site Manager owns cross-functional follow-up.

Measure owner/due-date completeness, overdue backlog, median closure time, category completeness, and whether actions are closed in the source system. An increase in issue count may mean reporting improved, not that quality worsened.

## Risks

Inconsistent definitions, stale status, weak categorization, and unfair project comparisons. Mitigate with a glossary, data-quality checks, project context, and use for corrective action rather than simplistic rankings.

---

# 6. Initiative 4 — Approval SLA Tracker

## Objective

Make approval waiting time visible and ensure pending requests have a reviewer, target date, and appropriate escalation path.

## Scope and end-to-end mechanism

Start with one approval type, preferably a simple internal process:

1. Requester submits through the agreed channel.
2. System records approval ID/type, project, requester, reviewer, received date, SLA/target date, and document reference.
3. Reviewer makes the decision in the designated system.
4. Power Automate sends reminders before the due date.
5. Overdue items are escalated according to approved delegation/authority rules.
6. Decision, comments, timestamps, and actors are retained.
7. Dashboard reports waiting time by stage and overdue count.

For RFI/submittals already managed in ACC, keep ACC as the workflow source and use a read-only analytics view if data access is available. Do not create a second approval process.

## Architecture and systems

```text
Internal approval:
Power Apps/SharePoint -> Power Automate -> Teams/Outlook -> SharePoint record

Approval already managed in ACC:
ACC system of record -> approved export/API -> read-only Power BI view
```

- SharePoint List for a simple internal approval register.
- Power Apps/SharePoint form for request entry.
- Power Automate for reminders and routing.
- Teams/Outlook for reviewer notification.
- Power BI for cycle-time analysis.
- ACC optional for projects where the approval is already managed there.

## Data and outputs

Approval ID/type, project, requester, reviewer/role, received date, target SLA, decision/date, status, return/reject reason, next owner, source system, and document link.

Outputs: pending/overdue list, cycle time by stage/type, reminders/escalations, and an auditable decision history.

## Ownership, measures, and risks

**Process owner:** the owner of the approval procedure (Engineering, QS, Procurement, or PM). SLA and delegation must be approved by the appropriate authority.

Measure median cycle time, overdue proportion, reviewer/due-date completeness, and returns caused by incomplete submissions.

Risks include duplicate workflow, excessive notifications, outdated delegation, or dashboard use as an individual performance ranking. Use one system of record per approval type, maintain the delegate list, and escalate only under an approved policy.

---

# 7. Initiative 5 — Monthly Progress Report (MPR) Automation

## Objective

Reduce repeated copying and consolidation when preparing the MPR, while retaining Planning/PM review for figures, variances, and narrative.

## End-to-end mechanism

1. PM/Planning selects one internal template and required KPI list.
2. Each KPI is mapped to its owner and authoritative source (DSR, schedule, HSE, QA/QC, procurement, or another project system).
3. Data is mapped into a reporting dataset; missing or unapproved data is flagged rather than guessed.
4. Tables and charts are calculated deterministically.
5. A generator populates the agreed PPTX/PDF/workbook template.
6. Planning validates values, cut-off date, variance, and narrative.
7. PM/approver approves the final version; the approved report and source references are retained in SharePoint.

## Architecture and systems

```text
DSR / schedule / HSE / QAQC / other approved sources
                         │
                  data mapping/checks
                         │
             Power BI model/report dataset
                         │
           PPTX/PDF template generation
                         │
           SharePoint draft -> review -> final
```

- SharePoint for source files, draft/final document, and review.
- Power BI for validated visuals/reporting data.
- Power Automate for review notification and routing.
- Existing PLANIE export capability or a DX-managed Python generator for complex PPTX/PDF layouts.
- Fabric may support a broader reporting dataset if tenant configuration allows.
- LLM is not needed to calculate report values. Any future narrative assistance must be reviewed by a person and comply with the applicable local-only/security policy.

## Outputs and ownership

- Draft MPR with populated tables/charts.
- Data-missing/unapproved checklist.
- Reviewed final report with version and cut-off date.
- Traceability to KPI sources and reviewers.

**Process owner:** Planning/Project Controls. Each KPI has a named data owner.

## Pilot and measures

Use one internal template for one project. Measure preparation hours, correction time, percentage of fields populated automatically, and agreement with authoritative source values.

## Risks

Client-specific layouts, inconsistent KPI definitions, mismatched cut-offs, and reports appearing final before data validation. Start with one internal template, explicit cut-off, and visible Draft status until approval.

---

# 8. Initiative 6 — Actual Productivity Feedback to PLANIE

## Objective

Use validated project actuals to improve future PLANIE productivity, duration, manpower, and equipment benchmarks.

## End-to-end mechanism

1. Collect actual quantity, duration, manpower, equipment, location, and work conditions from agreed project sources.
2. At package/activity closeout, Planning/QS/Engineering checks units, period, scope, and completeness.
3. Record exceptional conditions separately: design changes, restricted access, severe weather, rework, late materials, or other project-specific factors.
4. Place data into a benchmark staging area, not directly into the active PLANIE benchmark bank.
5. Review outliers, representativeness, and data quality.
6. Approve benchmark with version, source, applicable scope/conditions, and approval date.
7. Use the approved benchmark in PLANIE and compare future estimate versus actual to continue learning.

## Architecture and systems

```text
DSR / schedule / approved cost-resource sources
                         │
              validated closeout extract
                         │
                         v
          SharePoint or managed DB staging
                         │
          QS + Planning + Engineering review
                         │
                         v
            approved PLANIE benchmark bank
```

- DSR/SharePoint can provide initial actuals where those fields are captured.
- SharePoint can support simple staging and review; evaluate a managed database only if relationships, volume, audit, or versioning needs justify it.
- PLANIE remains the consumer of approved benchmarks.
- Power BI can show completeness and estimate-versus-actual trends.
- ACC is not required; it may provide references for project records only when used.

## Outputs

- Clean, validated productivity actual dataset.
- Approved benchmark with units, scope, conditions, and source.
- Rejected/held records with reason.
- Estimate-versus-actual comparison for future learning.

## Ownership, measures, and risks

**Process owner:** Planning/Estimating with QS and technical owners. Define who can approve benchmark promotion.

Measure package data completeness, validation turnaround, proportion usable, and estimate-versus-actual variance on comparable future work. Do not judge accuracy from one project with a different scope or conditions.

Risks include mismatched units/scope, treating exceptional delays as normal productivity, incomplete data, and unapproved benchmark changes. Use staging, cross-functional review, condition tags, approval, and version history.

---

# 9. Initiative comparison

| Initiative | Primary value | Main dependency | Relative complexity |
|---|---|---|---|
| DSR | Faster, more consistent field actuals and actionable blockers | Site adoption and simple data standards | Low to medium |
| Long-Lead Radar | Earlier visibility of material/approval readiness risk | Schedule, Procurement, and status ownership | Medium |
| Issue/NCR Dashboard | Visibility of aging and quality patterns | Consistent categories and closure data | Low to medium |
| Approval SLA Tracker | Shorter/visible approval waiting time | Agreed SLA, authority, and one workflow source | Low to medium |
| MPR Automation | Less time spent assembling monthly reports | Stable KPI definitions and source data | Low to medium |
| PLANIE Actual Feedback | Better tender benchmarks over time | Validated closeout actuals and benchmark governance | Medium to high |

These are candidates, not a fixed sequence. Select based on evidenced project pain, process owner availability, data access, licensing, cost, and the manual work that can be retired.

## 10. Decision checklist before selecting a pilot

1. What time, cost, or delivery risk does the current process create? What is the baseline evidence?
2. Who owns the process and each required data field?
3. What is the authoritative source for each field on the pilot project?
4. Is ACC used on the project? If not, what approved process is the alternative?
5. Is the data available and approved for this use?
6. Are licensing, connectors, APIs, Fabric capacity, access, and IT policies sufficient?
7. What success measure and review date will be used?
8. Which manual step will stop once the digital process is accepted?

Resolve source ownership, process ownership, and duplicate-entry questions before building automation.

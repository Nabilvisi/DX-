# Tri-Agent Engineering Workflow (Gemini + GitHub Copilot + Antigravity)

**Purpose:** Ship Shimizu 2027 DX Innovation initiatives quickly with **minimum Antigravity token consumption**, zero merge drift, and strict adherence to corporate AI/data security boundaries.

---

## 1. Tool Roles & Responsibilities

| Tool | Primary Role | Use For | Do NOT Use For |
|---|---|---|---|
| **Gemini** *(Strategist & Architect)* | Plan, challenge, design | Brainstorming, trade-off analysis, drafting short Task Spec Cards (`≤ 60 lines`), DAX / Power Fx / SharePoint schema drafts, business-logic critique | Bulk repo scanning, shell commands, multi-file debugging |
| **GitHub Copilot** *(IDE Co-pilot)* | Fast inline coding | VS Code autocomplete, single-file edits, unit test boilerplate, PR summaries | Cross-repo refactors, multi-step migrations |
| **Antigravity** *(Focused Executor)* | Execute & verify | Reading only files named in a Task Spec Card, applying clean multi-file edits, running tests/builds/checks, committing & pushing to Git | Open-ended ideation loops before requirements are settled |

```mermaid
flowchart LR
    U["DX Planning Engineer"] --> G["Gemini (Plan & Challenge)"]
    G --> S["Task Spec Card<br/>(Development DX/specs/*.md)"]
    S --> C["GitHub Copilot (VS Code)<br/>Inline edits & boilerplate"]
    S --> A["Antigravity (Executor)<br/>Multi-file edits, tests, git push"]
    C --> R["Feature Branch<br/>(e.g. docs/dx-2027-plan)"]
    A --> R
    R --> V["Verification<br/>(Links / Tests / Build)"]
    V --> B["DX_INNOVATION_BACKLOG.md"]
```

---

## 2. Five Token-Saving Rules

1. **One Task = One Short Spec Card (`≤ 60 lines`).** Use [`HANDOFF_TEMPLATE.md`](./HANDOFF_TEMPLATE.md). Specify exact file paths, acceptance criteria, and out-of-scope rules.
2. **File Paths Over Pasted Code.** Never paste whole source files into Antigravity—reference file paths and line ranges.
3. **One Writer Per Branch.** Never let Copilot and Antigravity edit the same file concurrently without committing first.
4. **Batch Execution & Verification.** Instruct Antigravity to edit + verify + commit/push in one turn rather than many micro-turns.
5. **Fresh Context Per Initiative.** Start a new session pointing only at `Development DX/specs/<task>.md` when switching initiatives.

---

## 3. Security & Data Governance Boundary

> **Strict Rule:** Real Shimizu project data, client BOQs, commercial unit rates, margins, and confidential contracts must **never** enter public cloud LLMs (cloud Gemini, GitHub Copilot, etc.).

- **Cloud Tri-Agent Workflow:** Allowed for **code, schemas, templates, synthetic/anonymized sample data, and architecture docs only**.
- **Real Project Data AI:** Route strictly through IT-approved **on-premise `local_only` inference** (e.g., PLANIE v2.0 Ollama / `pgvector` per [`docs/IT_APPROVAL_BRIEF.md`](../docs/IT_APPROVAL_BRIEF.md)) or an explicitly IT-approved private enterprise tenant.
- **Copilot Studio:** Use only over curated, non-confidential SharePoint knowledge sources approved by IT.

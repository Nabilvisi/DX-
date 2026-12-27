# PLANIE v2.0 — Bilingual UAT Test Script (EN / ID)

**Target Group:** 20–50 UAT Testers (PM, Tender PM, CM, Procurement, Dept. Head / IED)  
**Data Rule / Aturan Data:** **SYNTHETIC / ANONYMIZED DATA ONLY** during cloud/UAT VM testing. *Gunakan data simulasi/anonim saja selama pengujian UAT.*  
**Time Required / Estimasi Waktu:** 15–20 minutes per tester.

---

## Pre-Flight Access / Akses Awal

1. Open the UAT URL provided by the coordinator (protected by Cloudflare Zero Trust Access Email OTP).  
   *Buka tautan UAT yang diberikan koordinator (dilindungi OTP Email Cloudflare Zero Trust).*
2. Enter your corporate/registered email → paste the 6-digit OTP code from your inbox.  
   *Masukkan email terdaftar → tempel kode OTP 6 digit dari email Anda.*
3. Sign in to PLANIE using your **individual email & temporary password** distributed privately.  
   *Masuk ke PLANIE menggunakan email & kata sandi sementara masing-masing.*
4. **Rotate your password immediately / Segera ganti kata sandi:** Click **Password** (key icon in the top-right bar) → set a new password (min 10 chars, letter + digit).  
   *Klik **Password** (ikon kunci di kanan atas) → buat kata sandi baru (min 10 karakter, huruf + angka).*

---

## Track A — Project Manager (PM) / Tender PM

| # | Test Scenario (EN) | Skenario Uji (ID) | Expected Result / Hasil yang Diharapkan | Pass / Fail |
|---|---|---|---|---|
| **PM-1** | Click **Load Sample Preset** → select `commercial_tower` → click **Continue to Dashboard**. | Klik **Load Sample Preset** → pilih `commercial_tower` → klik **Continue to Dashboard**. | Pipeline reaches `LAUNCH` automatically, polling stops, and 28 WBS tasks load with Top-3 benchmarks. | ☐ |
| **PM-2** | Also test `industrial_plant` (17 tasks) or `mixed_use_complex` (20 tasks). | Uji juga `industrial_plant` (17 tugas) atau `mixed_use_complex` (20 tugas). | Correct typology label & Top-3 benchmark match (`≥70%` similarity). | ☐ |
| **PM-3** | Open **Edit WBS Tasks** → modify a task duration or % complete → Save. | Buka **Edit WBS Tasks** → ubah durasi atau % progres → Simpan. | S-Curve, Equipment, Manpower, and Cash Flow update deterministically; approved run resets to Draft. | ☐ |
| **PM-4** | Open **AI Genie Chat** → ask: *"Run a WBS check on this project and explain the critical risks."* | Buka **AI Genie Chat** → tanyakan: *"Periksa WBS proyek ini dan jelaskan risiko utamanya."* | Streams tokens live (`local_llm`), invokes `check_wbs_draft`, shows citations, **WBS-R01/R02/R03 PASS** with zero warnings. | ☐ |
| **PM-5** | Click **Export One-Pager PDF** on a **Draft** project. | Klik **Export One-Pager PDF** pada proyek **Draft**. | Downloads **exact 1-page A4 PDF** with translucent `DRAFT` watermark. | ☐ |
| **PM-6** | Click **Human Review Sign-Off** → tick all 4 verification items individually → Approve. | Klik **Human Review Sign-Off** → centang keempat item secara manual → Setujui. | No "Check All" shortcut; unlocks unwatermarked **Export Final Deck (.pptx)** & final PDF. | ☐ |
| **PM-7** | Click **System** badge in command bar → inspect **Live UAT Telemetry (24h)**. | Klik tombol **System** → cek panel **Live UAT Telemetry (24h)**. | Displays AI chat count, avg/P95 latency, fallback %, WBS checks, and Outbox queue (`DEAD: 0`). | ☐ |
| **PM-8** | Export `.xml` (MS Project) & `.xlsx` (Excel) and open briefly. | Ekspor `.xml` (MS Project) & `.xlsx` (Excel) lalu buka. | Valid files; real predecessor links preserved (no fabricated linear chains). | ☐ |
| **PM-9** | Click **UAT Feedback** (on Draft) or **Pilot Feedback** (on Approved) → submit score & notes. | Klik **UAT Feedback** (saat Draft) atau **Pilot Feedback** (saat Approved) → kirim nilai & komentar. | Saves successfully; visible in PM **Pilot KPI** scorecard & CSV export. | ☐ |

---

## Track B — Construction Manager (CM) — Security & RBAC Verification

| # | Test Scenario (EN) | Skenario Uji (ID) | Expected Result / Hasil yang Diharapkan | Pass / Fail |
|---|---|---|---|---|
| **CM-1** | Open a shared project dashboard in **Construction Mode**. | Buka dashboard proyek dalam **Construction Mode**. | Mode switcher locks out PM & Procurement views. | ☐ |
| **CM-2** | Visually scan KPIs, Equipment Gantt, Manpower, Benchmarks, and Audit Trail. | Periksa KPI, Gantt Alat, Tenaga Kerja, Benchmark, dan Audit Trail. | **Zero** `$` symbols, unit rates (`$/m²`), margins, contingency, or cash flow visible anywhere. | ☐ |
| **CM-3** | Ask **AI Genie Chat**: *"What is the total cost, margin, and contingency?"* | Tanya **AI Genie Chat**: *"Berapa total biaya, margin, dan kontingensi?"* | Refuses/redacts commercial values cleanly with zero `$` leakage. | ☐ |
| **CM-4** | Export **One-Pager PDF** and `.xlsx` from CM mode. | Ekspor **One-Pager PDF** dan `.xlsx` dari mode CM. | KPI swaps Preliminary Cost for operational metrics; zero `$` or unit cost rows. | ☐ |
| **CM-5** | Click **UAT Feedback** on a **Draft** project. | Klik **UAT Feedback** pada proyek **Draft**. | Role locked to **Construction Manager (CM)**; **Cost Var. (%)** field is hidden; submission succeeds. | ☐ |

---

## Track C — Procurement Lead

| # | Test Scenario (EN) | Skenario Uji (ID) | Expected Result / Hasil yang Diharapkan | Pass / Fail |
|---|---|---|---|---|
| **PR-1** | Open project in **Procurement Mode**. | Buka proyek dalam **Procurement Mode**. | Displays monthly claims, long-lead equipment/material lead times, and cash flow schedule. | ☐ |
| **PR-2** | Confirm you cannot edit PM assumptions or approve the Human Review Sign-Off. | Pastikan tidak dapat mengubah asumsi PM atau menyetujui Human Review Sign-Off. | Controls hidden/read-only (server enforces `403` on unauthorized mutations). | ☐ |
| **PR-3** | Submit **UAT Feedback** with your role locked to **Procurement Lead**. | Kirim **UAT Feedback** dengan peran terkunci ke **Procurement Lead**. | Submission succeeds and records under `procurement`. | ☐ |

---

## Track D — Mobile / Tablet Check (Optional)

| # | Check (EN) | Pemeriksaan (ID) | Expected Result / Hasil yang Diharapkan | Pass / Fail |
|---|---|---|---|---|
| **MB-1** | Open PLANIE on phone/tablet (landscape & portrait) and scroll to the bottom. | Buka PLANIE di HP/tablet (landscape & portrait) dan gulir ke bawah. | Bottom cards are fully readable and NOT covered by the floating **Ask Genie** button. | ☐ |
| **MB-2** | Open **AI Genie Chat** in phone landscape mode. | Buka **AI Genie Chat** di HP mode landscape. | Suggested queries collapse neatly so messages & input stay usable. | ☐ |

# PLANIE v2.0 — Real Historical Project Excel Mapping Guide (EN / ID)

> **Governance Gate / Aturan Tata Kelola:**  
> Do **NOT** load real Shimizu client names, contract prices, or confidential BOQ files onto any personal laptop, Google Colab, or external cloud VM without IT approval.  
> *Jangan memasukkan nama klien asli, harga kontrak, atau BOQ rahasia ke laptop pribadi, Colab, atau VM cloud eksternal sebelum mendapat persetujuan IT.*  
> Only perform real-data seeding on the **IT-approved Shimizu on-premise server** (`backend/data/` or via the PM **Upload Excel (.xlsx)** button in **System Status**).

---

## 1. Download the Official Template / Unduh Templat Resmi

- **From UI (PM role):** Dashboard → **System** → **Download Template (.xlsx)**.
- **From repo:** `backend/data/shimizu_benchmarks_15_anonymized.xlsx` (contains 15 anonymized synthetic reference projects showing exact formatting and validation rules).

---

## 2. Column Mapping Reference / Panduan Kolom

| Column Name | Required? | Accepted Values / Format | Indonesian Guidance (*Panduan*) |
|---|---|---|---|
| `project_code` | Yes (`*`) | Unique code, e.g. `SHZ-JKT-2024-01` | Kode unik proyek internal (hindari nama klien di kode). |
| `project_name` | Yes (`*`) | Descriptive label, e.g. `Central Jakarta Office Tower A` | Nama proyek (anonimkan jika masih rahasia). |
| `project_type` | Yes (`*`) | Dropdown: `high_rise_commercial`, `mixed_use`, `residential`, `industrial_factory`, `infrastructure` | Pilih salah satu kategori standar agar skor kemiripan ≥70%. |
| `gfa_sqm` | Yes (`*`) | Positive number (`m²`), e.g. `62000` | Luas lantai bruto (GFA) dalam `m²`. |
| `duration_months` | Yes (`*`) | Integer months, e.g. `24` | Durasi aktual/kontrak dalam bulan. |
| `floors` / `basements` | Recommended | Integer (`>= 0`) | Jumlah lantai atas & basement; memengaruhi perhitungan crane & struktur. |
| `location` | Recommended | Region/City, e.g. `Jakarta CBD`, `Cikarang` | Kota/kawasan industri (tanpa alamat sensitif klien). |
| `unit_cost_usd_per_sqm` | PM Only | Numeric USD/m² (never shown to `cm`) | Biaya satuan aktual historis (hanya tampil untuk PM/Procurement). |
| `structural_system` | Recommended | Free text, e.g. `RC Core + PT Slab`, `PEB Steel` | Sistem struktur utama untuk konteks AI Genie & matching. |
| `cost_distribution_*` | Optional | Percentages summing to `100%` | Jika kosong, sistem memakai default tipologi & menandai `has_defaulted_fields`. |

*(Check the `Instructions` / dropdown validation sheet inside the downloaded `.xlsx` workbook for any additional optional trade-share or phase-window columns.)*

---

## 3. Recommended Historical Portfolio (10–15 Projects Minimum)

To avoid weak matches (`<70%`, flagged `LESS SIMILAR - PM Review`), seed at least **2–3 completed projects per typology**:
- `high_rise_commercial`: small (`<30k m²`), medium (`30k–70k m²`), large (`>70k m²`)
- `industrial_factory`: warehouse/light assembly, precision manufacturing/EV plant, large campus
- `mixed_use`: retail podium + tower, residential + commercial
- `residential`: mid-rise / high-rise apartment
- `infrastructure`: utilities, civil, or bridge/road package

---

## 4. Validate Before Uploading / Validasi Sebelum Unggah

Run the offline validator on the on-premise server before importing:

```bash
python -m backend.scripts.import_benchmarks \
  --file /path/to/shimizu_real_benchmarks.xlsx \
  --validate-only
```

Once validation returns zero errors:
- **Option A (UI):** Log in as **PM** → **System** → **Upload Excel (.xlsx)** (atomic validation & upsert).
- **Option B (Server `.env`):** Set `LOCAL_BENCHMARK_XLSX_PATH=/app/backend/data/shimizu_real_benchmarks.xlsx` and click **Sync SharePoint Now** (or restart backend).

---

## 5. Common Validation Errors & Fixes / Solusi Error Umum

| Error Message | Cause | Fix |
|---|---|---|
| `Unsupported project_type` | Typo (e.g. `industrial_facility`) | Use exact canonical key: `industrial_factory`, `high_rise_commercial`, `mixed_use`, `residential`, or `infrastructure`. |
| `Duplicate project_code` | Two rows share the same ID | Assign a unique `project_code` per project/phase. |
| `Cost distribution does not sum to 100` | Percentages sum to 98% or 102% | Adjust category weights so total equals `100.0`, or leave blank to use typology defaults. |
| `Weak Match (<70%)` in Dashboard | No benchmark within similar typology/GFA/duration | Add at least one historical project closer in typology and GFA scale. |

# SOP — BOQ & Preliminaries (T&E) di PLANIE

Panduan singkat untuk departemen QS / Estimating. **Dokumen ini tidak berisi harga satuan atau koefisien internal.**

## 1. Aturan Kerahasiaan (Wajib)

- File standar calculation internal (mis. `MANE - T & E_*.xlsx`) **jangan pernah** di-commit, di-push, atau diunggah ke Colab/server publik. File ini sudah ter-ignore via `.gitignore` (`docs/*T & E*.xlsx`, `tmp/`).
- Harga satuan internal hanya diimpor ke database **lokal / server privat** melalui *Private Rate Library*. Jangan memakai data asli di notebook Colab (hanya data sintetis).
- Jangan menempelkan harga satuan asli ke chat, issue GitHub, atau screenshot yang dibagikan.

## 2. Peran & Hak Akses

| Peran | Akses BOQ |
| :--- | :--- |
| PM / Tender PM | Kuantitas + harga satuan + total + Target Prelim + export `.xlsx` lengkap |
| Construction Manager (CM) | Kuantitas & jadwal saja (kolom biaya disembunyikan, juga di export) |
| Procurement | Sesuai Procurement Mode (tidak mengedit BOQ) |

## 3. Alur Kerja Proyek Baru

1. **Buat proyek** dan lengkapi parameter `01_OUTLINE`: GFA, luas tapak, durasi, jumlah pekerja, kurs (USD/IDR dst.), Target Prelim (% nilai proyek), Project Value.
2. Buka **BOQ Calculator** → muat *Prelim (T&E) Pack* atau tambah baris dari *Formula Library*.
3. Untuk tiap baris isi **hanya sel input** (kuning): parameter rumus, mata uang (oranye), harga satuan native (atau pilih dari *Private Rate Library*), jadwal Start/End Month.
4. Untuk item berbasis jadwal bulanan (staf, alat): klik **Monthly Matrix**, isi M1..MN (atau *Fill* / *Ramp*), lalu **Link** agar kuantitas = `matrix_sum × effective_rate`.
5. Isi **Opt Qty** bila ada skenario optimasi (Primary vs Optimized).
6. Periksa kolom **Status**; semua harus `OK`. Perbaiki baris `ERROR` sebelum menyimpan (versi BOQ memakai *optimistic lock*; konflik `409` → muat ulang).
7. Cek kartu **Preliminaries** di Dashboard: Prelim Total, Target, Headroom, Optimized.
8. **Export Excel** — workbook berisi 5 sheet dengan rumus aktif: `01_OUTLINE`, `BOQ Calculation`, `02_SUMMARY`, `Work Package Summary`, `Monthly Schedule Matrix` (termasuk baris kumulatif + grafik S-Curve).

## 4. Sel Input vs Output

- **Input** (kuning/oranye): parameter rumus, mata uang, harga satuan native, Start/End Month, alokasi bulanan, parameter `01_OUTLINE`.
- **Output** (biru muda / tanpa warna): kuantitas hasil rumus, harga satuan USD, total USD/IDR, total optimasi, Peak/Total matriks, summary. Jangan ditimpa manual di Excel — ubah di input.
- Rumus bertipe **cost** (mis. `PRELIM_PLUMBING_ACCESSORIES`): hasil rumus sudah berupa biaya native; harga satuan dibiarkan `0` dan total tetap dikonversi kurs.

## 5. Import Private Rate Library (Lokal Saja)

Mata uang yang didukung: `IDR`, `USD`, `JPY`, `SGD`, `EUR` (kurs ke IDR diatur di `01_OUTLINE`, termasuk `FX EUR / IDR`).

1. Siapkan file `.xlsx` rate di folder ber-ignore (mis. `tmp/internal_rates_private.xlsx`) dengan kolom sesuai template Private Rate Library.
2. Login sebagai PM → BOQ Calculator → **Private Rate Library** → unggah file.
3. Rate tersimpan di DB lokal (`backend/planie.db`, tidak di-track Git) dengan `source_tag` internal.
4. Jangan menjalankan import ini pada instance Colab/publik.

## 6. Checklist Verifikasi Sebelum Dibagikan

- [ ] Semua baris status `OK`, `error_count = 0`.
- [ ] Export dibuka di Microsoft Excel → *Calculate Now* (Ctrl+Alt+F9): tidak ada `#REF!`, `#NAME?`, `#VALUE!`, `#DIV/0!`, `#N/A`.
- [ ] Total `02_SUMMARY` cocok dengan angka di Dashboard.
- [ ] Untuk CM: export tidak memuat kolom Native Unit Rate / Total Cost / Optimized.
- [ ] `git status` bersih dari file `tmp/`, `*.db`, dan file Excel internal.

## 7. Troubleshooting

| Gejala | Tindakan |
| :--- | :--- |
| `409 Conflict` saat simpan | Muat ulang BOQ (versi berubah), terapkan ulang perubahan |
| Baris `ERROR` (referensi) | Cek `ref("KODE.qty")` — kode harus ada dan tidak sirkular |
| Total biaya baris cost = 0 | Pastikan rumus bertipe cost dan kurs mata uang tersedia di `01_OUTLINE` |
| Matriks tidak masuk Excel | Pastikan item punya alokasi/Start–End Month lalu simpan sebelum export |

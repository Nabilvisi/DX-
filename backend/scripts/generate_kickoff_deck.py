from __future__ import annotations

import os
from pathlib import Path
import shutil
import sys
from typing import Any

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_OUTPUT = REPO_ROOT / "docs" / "PLANIE_v2_DeptHead_Kickoff.pptx"
TEMP_OUTPUT = Path(os.environ.get("TEMP", str(REPO_ROOT / "tmp"))) / "planie_demo_pack" / "PLANIE_v2_DeptHead_Kickoff.pptx"

# Shimizu Corporate Palette matching backend/services/pptx_generator.py
NAVY = RGBColor(0x0F, 0x27, 0x44)
SLATE_ACCENT = RGBColor(0x33, 0x41, 0x55)
TEAL = RGBColor(0x0D, 0x94, 0x88)
BLUE = RGBColor(0x25, 0x63, 0xEB)
AMBER = RGBColor(0xD9, 0x77, 0x06)
EMERALD = RGBColor(0x05, 0x96, 0x69)
CANVAS_BG = RGBColor(0xF1, 0xF5, 0xF9)
KPI_CARD_BG = RGBColor(0xF8, 0xFA, 0xFC)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
BORDER = RGBColor(0xCB, 0xD5, 0xE1)
TEXT_DARK = RGBColor(0x0F, 0x17, 0x2A)
TEXT_MUTED = RGBColor(0x64, 0x74, 0x8B)
SOFT_TEAL_BG = RGBColor(0xF0, 0xFD, 0xFA)
SOFT_BLUE_BG = RGBColor(0xEF, 0xF6, 0xFF)
SOFT_AMBER_BG = RGBColor(0xFF, 0xFB, 0xEB)

SLIDE_W_IN = 13.333
SLIDE_H_IN = 7.5


def _add_shell(
    prs: Presentation,
    title: str,
    subtitle: str,
    badge_text: str,
    slide_num: int,
    total_slides: int = 4,
) -> Any:
    slide = prs.slides.add_slide(prs.slide_layouts[6])

    bg = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(SLIDE_W_IN), Inches(SLIDE_H_IN))
    bg.fill.solid()
    bg.fill.fore_color.rgb = CANVAS_BG
    bg.line.fill.background()

    hdr = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(SLIDE_W_IN), Inches(0.95))
    hdr.fill.solid()
    hdr.fill.fore_color.rgb = NAVY
    hdr.line.fill.background()

    accent = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0.95), Inches(SLIDE_W_IN), Inches(0.05))
    accent.fill.solid()
    accent.fill.fore_color.rgb = TEAL
    accent.line.fill.background()

    tb = slide.shapes.add_textbox(Inches(0.48), Inches(0.10), Inches(9.35), Inches(0.80))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_top = Pt(2)
    tf.margin_bottom = Pt(2)
    p1 = tf.paragraphs[0]
    p1.text = title
    p1.font.size = Pt(18.5)
    p1.font.bold = True
    p1.font.color.rgb = WHITE

    p2 = tf.add_paragraph()
    p2.text = subtitle
    p2.font.size = Pt(9.8)
    p2.font.color.rgb = RGBColor(0xCB, 0xD5, 0xE1)

    pill = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(9.98), Inches(0.24), Inches(2.87), Inches(0.44))
    pill.fill.solid()
    pill.fill.fore_color.rgb = SLATE_ACCENT
    pill.line.color.rgb = RGBColor(0x64, 0x74, 0x8B)
    pill.line.width = Pt(0.75)
    ptf = pill.text_frame
    ptf.vertical_anchor = MSO_ANCHOR.MIDDLE
    pp = ptf.paragraphs[0]
    pp.text = badge_text
    pp.alignment = PP_ALIGN.CENTER
    pp.font.size = Pt(8.5)
    pp.font.bold = True
    pp.font.color.rgb = WHITE

    f_rule = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.48), Inches(7.04), Inches(12.37), Inches(0.015))
    f_rule.fill.solid()
    f_rule.fill.fore_color.rgb = BORDER
    f_rule.line.fill.background()

    ft = slide.shapes.add_textbox(Inches(0.48), Inches(7.09), Inches(12.37), Inches(0.28))
    ftf = ft.text_frame
    ftf.margin_top = Pt(1)
    ftf.margin_bottom = Pt(1)
    fp = ftf.paragraphs[0]
    fp.text = (
        f"Shimizu Corporation Indonesia  |  Engineering & Planning Dept.  |  "
        f"PLANIE v2.0 Dept. Head Kickoff   •   Slide {slide_num} of {total_slides}"
    )
    fp.font.size = Pt(8.5)
    fp.font.color.rgb = SLATE_ACCENT
    return slide


def _add_card(
    slide: Any,
    left: float,
    top: float,
    width: float,
    height: float,
    fill_color: RGBColor = WHITE,
    top_accent: RGBColor | None = None,
) -> Any:
    card = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE, Inches(left), Inches(top), Inches(width), Inches(height)
    )
    card.adjustments[0] = 0.03
    card.fill.solid()
    card.fill.fore_color.rgb = fill_color
    card.line.color.rgb = BORDER
    card.line.width = Pt(1.0)
    if top_accent is not None:
        bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(left), Inches(top), Inches(width), Inches(0.07))
        bar.fill.solid()
        bar.fill.fore_color.rgb = top_accent
        bar.line.fill.background()
    return card


def _add_bullets(
    slide: Any,
    left: float,
    top: float,
    width: float,
    height: float,
    heading: str,
    bullets: list[tuple[str, str]],
    heading_color: RGBColor = NAVY,
    bullet_size: float = 10.2,
) -> None:
    tb = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_top = Pt(2)
    tf.margin_bottom = Pt(2)
    p0 = tf.paragraphs[0]
    p0.text = heading
    p0.font.size = Pt(13)
    p0.font.bold = True
    p0.font.color.rgb = heading_color

    for lead, body in bullets:
        p = tf.add_paragraph()
        p.space_before = Pt(8)
        r1 = p.add_run()
        r1.text = f"• {lead}: " if lead else "• "
        r1.font.size = Pt(bullet_size)
        r1.font.bold = True
        r1.font.color.rgb = TEXT_DARK
        r2 = p.add_run()
        r2.text = body
        r2.font.size = Pt(bullet_size)
        r2.font.color.rgb = SLATE_ACCENT


def _build_slide_1(prs: Presentation) -> None:
    slide = _add_shell(
        prs,
        '01 | Executive Summary: PLANIE v2.0 ("Planning from Our Root")',
        "Mempercepat penyusunan rencana proyek awal berbasis data historis Shimizu Indonesia dengan kendali penuh engineer.",
        "EXECUTIVE BRIEFING",
        1,
    )

    kpis = [
        ("±56 Jam → <5 Menit", "DRAFT AWAL", "Estimasi awal WBS, S-Curve, Alat, Manpower & Biaya dari input multi-format", TEAL),
        ("Top-3 Benchmark (B1–B3)", "BASIS DATA HISTORIS", "Kalibrasi terukur terhadap proyek historis Shimizu Indonesia (bobot Tipe/GFA/Durasi)", BLUE),
        ("38/38 Tests + Live AI", "SIAP UJI LOKAL ZERO-IT", "Terverifikasi lengkap; berjalan lokal mandiri dengan RBAC & Human Review Gate", NAVY),
    ]
    for idx, (headline, tag, desc, color) in enumerate(kpis):
        left = 0.48 + idx * 4.19
        _add_card(slide, left, 1.18, 3.98, 1.56, fill_color=KPI_CARD_BG, top_accent=color)
        tb = slide.shapes.add_textbox(Inches(left + 0.18), Inches(1.30), Inches(3.62), Inches(1.34))
        tf = tb.text_frame
        tf.word_wrap = True
        p0 = tf.paragraphs[0]
        p0.text = tag
        p0.font.size = Pt(8.8)
        p0.font.bold = True
        p0.font.color.rgb = SLATE_ACCENT

        p1 = tf.add_paragraph()
        p1.space_before = Pt(3)
        p1.text = headline
        p1.font.size = Pt(20)
        p1.font.bold = True
        p1.font.color.rgb = color

        p2 = tf.add_paragraph()
        p2.space_before = Pt(4)
        p2.text = desc
        p2.font.size = Pt(9.2)
        p2.font.color.rgb = TEXT_DARK

    # As-Is vs To-Be comparison cards
    _add_card(slide, 0.48, 2.94, 6.04, 3.92, fill_color=WHITE, top_accent=AMBER)
    _add_bullets(
        slide,
        0.70,
        3.12,
        5.60,
        3.60,
        "AS-IS — Proses Penyusunan Rencana Saat Ini",
        [
            ("Durasi Manual ±5–7 Hari", "Penyusunan jadwal awal, rasio alat berat, dan estimasi manpower membutuhkan ±56 jam kerja lintas spreadsheet & dokumen."),
            ("Person-Dependent", "Pengetahuan proyek terdahulu tersebar di arsip lokal masing-masing engineer sehingga sulit ditelusuri cepat saat tender."),
            ("Revisi Iteratif Lambat", "Setiap perubahan GFA, durasi, atau sistem struktur menuntut pembaruan manual S-Curve, histogram pekerja & slide presentasi."),
            ("Risiko Inkonsistensi Format", "Output jadwal, kebutuhan crane, dan deck manajemen sering memerlukan perapihan ulang sebelum review pimpinan."),
        ],
        heading_color=AMBER,
        bullet_size=10.3,
    )

    _add_card(slide, 6.81, 2.94, 6.04, 3.92, fill_color=SOFT_TEAL_BG, top_accent=TEAL)
    _add_bullets(
        slide,
        7.03,
        3.12,
        5.60,
        3.60,
        "TO-BE — Dengan PLANIE v2.0 (Human-in-the-Loop)",
        [
            ("Multi-Format Ingestion (<5 Menit)", "Membaca spesifikasi .pdf (termasuk scan via Vision AI/OCR), CAD .dxf, BOQ Excel, dan jadwal MS Project .xml/.xlsx secara terpadu."),
            ("Benchmark Historis Terkalibrasi", "Memetakan ruang lingkup ke Top-3 proyek Shimizu (B1–B3) lengkap dengan transparansi asumsi & sitasi AI Genie."),
            ("Kontrol Penuh Engineer", "WBS Task Editor & Asumsi interaktif langsung menghitung ulang S-Curve, Tower Crane, CSA/MEP Manpower & Cash Flow."),
            ("Wajib Review Sign-Off", "Deck final hanya dapat dirilis setelah PM memverifikasi 4 butir pengecekan engineering (draft sebelumnya bertanda WATERMARK)."),
        ],
        heading_color=NAVY,
        bullet_size=10.3,
    )


def _build_slide_2(prs: Presentation) -> None:
    slide = _add_shell(
        prs,
        "02 | Kemampuan Inti & Tata Kelola Keamanan (RBAC)",
        "Alur kerja teknis end-to-end dengan kendali penuh engineer dan isolasi data komersial berlapis.",
        "ARCHITECTURE & RBAC",
        2,
    )

    cols = [
        (
            "1. MULTI-FORMAT INPUT",
            "Ingesti Dokumen Proyek",
            NAVY,
            WHITE,
            [
                ("PDF Spesifikasi & Scan", "Ekstraksi teks native + Vision AI / OCR untuk gambar scan."),
                ("CAD & Gambar Kerja", "Parser .dxf (layer & title block) serta .png/.jpg."),
                ("Jadwal & BOQ", "MS Project .xml (MSPDI), .xlsx, .csv & BOQ multi-sheet."),
                ("3 Preset Tipologi", "Commercial Tower, Industrial Plant & Mixed-Use Complex."),
            ],
        ),
        (
            "2. ESTIMATION & HUMAN CONTROL",
            "Kalibrasi & Review Engineer",
            TEAL,
            KPI_CARD_BG,
            [
                ("Top-3 Benchmark (B1–B3)", "Skor kemiripan Tipe (56%), Log-GFA (29%), Durasi (15%)."),
                ("WBS & S-Curve Interaktif", "Edit aktivitas per-baris; S-Curve, Alat & Manpower update otomatis."),
                ("Live AI Genie + Sitasi", "Penjelasan teknis berbasis bukti [P1], [B1]–[B3], [D1]."),
                ("Zero-IT / SharePoint Sync", "Sync benchmark Excel OneDrive atau Microsoft Graph API."),
            ],
        ),
        (
            "3. OUTPUT SIAP KERJA",
            "Deliverables Terstandar",
            BLUE,
            WHITE,
            [
                ("MS Project (.xml)", "Ekspor MSPDI valid siap buka langsung di Microsoft Project."),
                ("Workbook Excel (.xlsx)", "Sheet KPIs, WBS Schedule, S-Curve & Cost (terfilter RBAC)."),
                ("Executive Deck (.pptx)", "Paginasi tabel WBS otomatis & grafik resolusi tinggi."),
                ("PM Sign-Off & Telemetry", "Audit trail lengkap + pencatatan KPI uji coba pilot."),
            ],
        ),
    ]

    col_w = 3.82
    gap = 0.45
    for idx, (title, sub, accent_c, bg_c, items) in enumerate(cols):
        left = 0.48 + idx * (col_w + gap)
        _add_card(slide, left, 1.18, col_w, 4.18, fill_color=bg_c, top_accent=accent_c)

        htb = slide.shapes.add_textbox(Inches(left + 0.16), Inches(1.30), Inches(col_w - 0.32), Inches(0.58))
        htf = htb.text_frame
        htf.word_wrap = True
        hp0 = htf.paragraphs[0]
        hp0.text = title
        hp0.font.size = Pt(11.5)
        hp0.font.bold = True
        hp0.font.color.rgb = accent_c
        hp1 = htf.add_paragraph()
        hp1.text = sub
        hp1.font.size = Pt(9.2)
        hp1.font.color.rgb = TEXT_MUTED

        _add_bullets(slide, left + 0.16, 1.92, col_w - 0.32, 3.30, "", items, heading_color=NAVY, bullet_size=9.5)

        if idx < 2:
            arr = slide.shapes.add_shape(
                MSO_SHAPE.CHEVRON, Inches(left + col_w + 0.08), Inches(3.02), Inches(0.29), Inches(0.45)
            )
            arr.fill.solid()
            arr.fill.fore_color.rgb = TEAL
            arr.line.fill.background()

    # Bottom Governance & Security Banner
    gov = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.48), Inches(5.54), Inches(12.37), Inches(1.32))
    gov.adjustments[0] = 0.03
    gov.fill.solid()
    gov.fill.fore_color.rgb = NAVY
    gov.line.color.rgb = TEAL
    gov.line.width = Pt(1.25)

    gtb = slide.shapes.add_textbox(Inches(0.70), Inches(5.64), Inches(11.95), Inches(1.12))
    gtf = gtb.text_frame
    gtf.word_wrap = True
    gp0 = gtf.paragraphs[0]
    gp0.text = "TATA KELOLA KEAMANAN & RBAC SERVER-SIDE (PROJECT MANAGEMENT vs. CONSTRUCTION MODE)"
    gp0.font.size = Pt(11)
    gp0.font.bold = True
    gp0.font.color.rgb = RGBColor(0x22, 0xD3, 0xEE)

    gp1 = gtf.add_paragraph()
    gp1.space_before = Pt(4)
    gp1.text = (
        "• Isolasi Data Komersial Otomatis: Saat pengguna masuk sebagai Construction Manager (CM), seluruh nilai biaya ($M), harga satuan ($/m²), "
        "kontingensi & cash flow dihapus total di server sebelum dikirim ke Dashboard UI, system prompt AI Genie, ekspor Excel (.xlsx), maupun PowerPoint (.pptx).\n"
        "• Kontrol Perubahan & Audit Trail: Hanya PM yang dapat mengubah asumsi/WBS atau memberi Sign-Off; setiap revisi pasca-approval otomatis mengembalikan status ke Draft."
    )
    gp1.font.size = Pt(9.5)
    gp1.font.color.rgb = WHITE


def _build_slide_3(prs: Presentation) -> None:
    slide = _add_shell(
        prs,
        "03 | Roadmap Implementasi Bertahap (Des 2026 – Q3 2027)",
        "Jalur implementasi pragmatis: validasi Zero-IT langsung berjalan sambil memproses integrasi Enterprise IT secara paralel.",
        "IMPLEMENTATION ROADMAP",
        3,
    )

    # Legend strip separating Zero-IT vs Enterprise IT
    legend = _add_card(slide, 0.48, 1.15, 12.37, 0.48, fill_color=WHITE)
    ltb = slide.shapes.add_textbox(Inches(0.68), Inches(1.23), Inches(11.95), Inches(0.32))
    lp = ltb.text_frame.paragraphs[0]
    lp.text = (
        "Jalur Eksekusi:   [ZERO-IT TRACK] Fase 1–2 berjalan langsung memakai Excel OneDrive & server lokal   "
        "→   [ENTERPRISE IT TRACK] Fase 3–4 mengaktifkan Entra ID SSO, SharePoint Graph & PostgreSQL"
    )
    lp.font.size = Pt(9.5)
    lp.font.bold = True
    lp.font.color.rgb = NAVY

    phases = [
        (
            "FASE 1",
            "Des 2026 – Mid Jan 2027",
            "ZERO-IT DATA SEEDING",
            TEAL,
            SOFT_TEAL_BG,
            [
                ("Seeding 10–15 Proyek", "Input data proyek historis Shimizu ID teranonimkan ke shimizu_benchmarks_template.xlsx."),
                ("OneDrive Sync", "Aktifkan LOCAL_BENCHMARK_XLSX_PATH agar update Excel langsung tersinkron."),
                ("Uji Dokumen Asli", "Validasi PDF spek, CAD .dxf & jadwal MS Project aktual perusahaan."),
            ],
        ),
        (
            "FASE 2",
            "Mid Jan – Feb 2027",
            "SHADOW PILOT & IT TICKET",
            BLUE,
            SOFT_BLUE_BG,
            [
                ("Kalibrasi Teknis", "Review WBS, durasi, rasio Tower Crane & Manpower dengan tim Planning/Tender."),
                ("Validasi Output", "Audit kualitas deck .pptx, MS Project .xml & Excel terhadap standar Shimizu."),
                ("Paralel Tiket IT", "Pengajuan Entra ID App Registration, SharePoint Graph & internal VM."),
            ],
        ),
        (
            "FASE 3",
            "Feb – Mar 2027",
            "ENTERPRISE GO-LIVE",
            NAVY,
            WHITE,
            [
                ("Microsoft SSO & RBAC", "Aktifkan AUTH_MODE=entra dengan mapping grup PM, CM & Procurement."),
                ("SharePoint Live Graph", "Migrasi master benchmark ke SharePoint List (5/5 readiness LIVE)."),
                ("Docker + PostgreSQL 16", "Deploy terpusat via docker-compose.yml & migrasi Alembic."),
            ],
        ),
        (
            "FASE 4",
            "Apr – Mei 2027+",
            "ROLLOUT & v3.0 BI",
            AMBER,
            SOFT_AMBER_BG,
            [
                ("Kohort Pilot Resmi", "Minimal 3 PM + 3 Tender PM & CM mengevaluasi tender/proyek berjalan."),
                ("Sign-Off Pimpinan", "Tinjauan akurasi, <5 min SLA & usability bersama IED & Dept. Head."),
                ("Ekspansi v3.0", "Integrasi telemetry pilot ke Power BI & standarisasi SOP estimasi."),
            ],
        ),
    ]

    pw = 2.95
    pgap = 0.19
    for idx, (f_code, f_time, f_tag, color, bg_c, items) in enumerate(phases):
        left = 0.48 + idx * (pw + pgap)
        _add_card(slide, left, 1.78, pw, 4.34, fill_color=bg_c, top_accent=color)

        badge = slide.shapes.add_shape(
            MSO_SHAPE.ROUNDED_RECTANGLE, Inches(left + 0.14), Inches(1.94), Inches(pw - 0.28), Inches(0.32)
        )
        badge.fill.solid()
        badge.fill.fore_color.rgb = color
        badge.line.fill.background()
        btf = badge.text_frame
        btf.vertical_anchor = MSO_ANCHOR.MIDDLE
        bp = btf.paragraphs[0]
        bp.text = f"{f_code}  •  {f_tag}"
        bp.alignment = PP_ALIGN.CENTER
        bp.font.size = Pt(8.2)
        bp.font.bold = True
        bp.font.color.rgb = WHITE

        tbox = slide.shapes.add_textbox(Inches(left + 0.14), Inches(2.32), Inches(pw - 0.28), Inches(0.34))
        tp = tbox.text_frame.paragraphs[0]
        tp.text = f_time
        tp.font.size = Pt(11)
        tp.font.bold = True
        tp.font.color.rgb = NAVY

        _add_bullets(slide, left + 0.14, 2.70, pw - 0.28, 3.32, "", items, heading_color=NAVY, bullet_size=9.2)

    # Bottom milestone note
    note_card = _add_card(slide, 0.48, 6.26, 12.37, 0.62, fill_color=KPI_CARD_BG)
    ntb = slide.shapes.add_textbox(Inches(0.68), Inches(6.35), Inches(11.95), Inches(0.44))
    ntf = ntb.text_frame
    ntf.word_wrap = True
    np = ntf.paragraphs[0]
    np.text = (
        "Target Kinerja Terukur (Built-in Pilot Scorecard):  ≥ 90% penghematan waktu vs. baseline 56 jam   •   "
        "Respon generasi draft < 5 menit   •   Peningkatan konsistensi benchmark +30%   •   Usability disetujui IED & Engineering Dept. Head."
    )
    np.font.size = Pt(9.5)
    np.font.bold = True
    np.font.color.rgb = SLATE_ACCENT


def _build_slide_4(prs: Presentation) -> None:
    slide = _add_shell(
        prs,
        "04 | Keputusan & Dukungan yang Dibutuhkan Hari Ini",
        "Empat persetujuan terarah dari Department Head untuk memulai Fase 1 Zero-IT dan menyelaraskan dukungan IT.",
        "DECISIONS NEEDED",
        4,
    )

    decisions = [
        (
            "01",
            "Akses Data Historis Teranonimkan",
            "Persetujuan menghimpun 10–15 data proyek historis Shimizu Indonesia (GFA, durasi, unit cost, rasio tower crane & peak manpower) ke template resmi shimizu_benchmarks_template.xlsx.",
            "PIC: Engineering & Tender Admin",
            "Target: Akhir Des 2026",
            TEAL,
            SOFT_TEAL_BG,
        ),
        (
            "02",
            "Penunjukan Core Reviewers",
            "Penunjukan 1–2 perwakilan senior Planning & Tender untuk sesi kalibrasi akurasi WBS, S-Curve, Equipment Gantt & layout presentasi .pptx (±30 menit/minggu).",
            "PIC: Dept. Head / Planning Lead",
            "Target: Awal Jan 2027",
            BLUE,
            SOFT_BLUE_BG,
        ),
        (
            "03",
            "Endorsement Pengajuan Infrastruktur IT",
            "Dukungan pengajuan resmi ke IT/Security untuk App Registration Microsoft Entra ID SSO, akses baca SharePoint List Graph API, dan penyediaan internal Docker VM (PostgreSQL 16).",
            "PIC: Dept. Head & Shimizu IT",
            "Target: Mid Jan 2027",
            NAVY,
            WHITE,
        ),
        (
            "04",
            "Arahan Kebijakan Endpoint AI Enterprise",
            "Arahan standar kebijakan penggunaan AI produksi (Azure OpenAI tenant internal Shimizu vs. Enterprise Gemini API) — arsitektur ai_engine.py PLANIE telah mendukung keduanya.",
            "PIC: Management & IT Security",
            "Target: Jan 2027",
            AMBER,
            SOFT_AMBER_BG,
        ),
    ]

    cw = 6.04
    ch = 2.68
    for idx, (num, heading, body, pic, target, color, bg_c) in enumerate(decisions):
        col = idx % 2
        row = idx // 2
        left = 0.48 + col * (cw + 0.29)
        top = 1.18 + row * (ch + 0.28)
        _add_card(slide, left, top, cw, ch, fill_color=bg_c, top_accent=color)

        num_badge = slide.shapes.add_shape(
            MSO_SHAPE.ROUNDED_RECTANGLE, Inches(left + 0.18), Inches(top + 0.20), Inches(0.56), Inches(0.46)
        )
        num_badge.fill.solid()
        num_badge.fill.fore_color.rgb = color
        num_badge.line.fill.background()
        ntf = num_badge.text_frame
        ntf.vertical_anchor = MSO_ANCHOR.MIDDLE
        np = ntf.paragraphs[0]
        np.text = num
        np.alignment = PP_ALIGN.CENTER
        np.font.size = Pt(14)
        np.font.bold = True
        np.font.color.rgb = WHITE

        htb = slide.shapes.add_textbox(Inches(left + 0.86), Inches(top + 0.18), Inches(cw - 1.04), Inches(0.52))
        htf = htb.text_frame
        htf.word_wrap = True
        hp = htf.paragraphs[0]
        hp.text = heading
        hp.font.size = Pt(13.5)
        hp.font.bold = True
        hp.font.color.rgb = NAVY

        btb = slide.shapes.add_textbox(Inches(left + 0.18), Inches(top + 0.78), Inches(cw - 0.36), Inches(1.24))
        btf = btb.text_frame
        btf.word_wrap = True
        bp = btf.paragraphs[0]
        bp.text = body
        bp.font.size = Pt(10.2)
        bp.font.color.rgb = TEXT_DARK

        ftb = slide.shapes.add_textbox(Inches(left + 0.18), Inches(top + 2.16), Inches(cw - 0.36), Inches(0.36))
        ftf = ftb.text_frame
        fp = ftf.paragraphs[0]
        fp.text = f"{pic}   |   {target}"
        fp.font.size = Pt(9.5)
        fp.font.bold = True
        fp.font.color.rgb = color


def verify_deck_bounds(pptx_path: Path) -> dict[str, Any]:
    prs = Presentation(pptx_path)
    max_w = int(prs.slide_width)
    max_h = int(prs.slide_height)
    tol = 2000
    overflows: list[str] = []
    for s_idx, slide in enumerate(prs.slides, start=1):
        for sh in slide.shapes:
            if sh.left < -tol or sh.top < -tol or (sh.left + sh.width) > (max_w + tol) or (sh.top + sh.height) > (max_h + tol):
                overflows.append(f"Slide {s_idx} {sh.name}")
    return {
        "slides": len(prs.slides),
        "overflow_count": len(overflows),
        "overflows": overflows,
        "bytes": pptx_path.stat().st_size,
    }


def generate_kickoff_deck(
    docs_path: Path = DOCS_OUTPUT,
    temp_path: Path = TEMP_OUTPUT,
) -> dict[str, Any]:
    prs = Presentation()
    prs.slide_width = Inches(SLIDE_W_IN)
    prs.slide_height = Inches(SLIDE_H_IN)

    _build_slide_1(prs)
    _build_slide_2(prs)
    _build_slide_3(prs)
    _build_slide_4(prs)

    docs_path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(docs_path)

    temp_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(docs_path, temp_path)

    check = verify_deck_bounds(docs_path)
    return {
        "docs_path": str(docs_path),
        "temp_path": str(temp_path),
        **check,
    }


if __name__ == "__main__":
    result = generate_kickoff_deck()
    print(
        f"[OK] Generated Kickoff Deck: {result['slides']} slides, "
        f"{result['bytes']} bytes, overflows={result['overflow_count']}\n"
        f"     docs: {result['docs_path']}\n"
        f"     temp: {result['temp_path']}"
    )
    if result["slides"] != 4 or result["overflow_count"] > 0:
        sys.exit(1)

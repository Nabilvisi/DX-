from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from backend.config import SAMPLE_DATA_DIR
from backend.services.file_parser import ensure_sample_spec_pdf

VALID_SAMPLE_PRESETS: tuple[str, ...] = (
    "commercial_tower",
    "industrial_plant",
    "mixed_use_complex",
)

PRESET_METADATA: dict[str, dict[str, Any]] = {
    "commercial_tower": {
        "preset_key": "commercial_tower",
        "title": "Commercial Tower Development",
        "client_name": "Client Executive Board",
        "project_type": "high_rise_commercial",
        "gfa_sqm": 62000.0,
        "target_duration_months": 24,
        "schedule_filename": "commercial_tower_schedule.csv",
        "spec_filename": "commercial_tower_specs.pdf",
    },
    "industrial_plant": {
        "preset_key": "industrial_plant",
        "title": "Cikarang Precision Manufacturing & EV Plant",
        "client_name": "PT Nusantara Mobility Manufacturing",
        "project_type": "industrial_factory",
        "gfa_sqm": 48000.0,
        "target_duration_months": 16,
        "schedule_filename": "industrial_plant_schedule.csv",
        "spec_filename": "industrial_plant_specs.pdf",
    },
    "mixed_use_complex": {
        "preset_key": "mixed_use_complex",
        "title": "Thamrin Mixed-Use Podium & Executive Complex",
        "client_name": "PT Sentra Urban Properti",
        "project_type": "mixed_use",
        "gfa_sqm": 82000.0,
        "target_duration_months": 28,
        "schedule_filename": "mixed_use_complex_schedule.csv",
        "spec_filename": "mixed_use_complex_specs.pdf",
    },
}

INDUSTRIAL_PLANT_TASKS: list[dict[str, Any]] = [
    {"wbs": "1.1", "name": "Site Grading, Perimeter Fencing & Temporary Facilities", "phase": "Substructure", "days": 20, "start": "2026-06-01", "finish": "2026-06-26", "preds": "", "pct": 100, "res": "CSA"},
    {"wbs": "1.2", "name": "PCa Spun Foundation Piling & Pile Cap Excavation", "phase": "Substructure", "days": 45, "start": "2026-06-15", "finish": "2026-08-14", "preds": "1SS+10d", "pct": 100, "res": "CSA"},
    {"wbs": "1.3", "name": "Heavy Machine Foundations, Pit Basements & Tie Beams", "phase": "Substructure", "days": 40, "start": "2026-07-20", "finish": "2026-09-11", "preds": "2SS+20d", "pct": 90, "res": "CSA"},
    {"wbs": "1.4", "name": "Underground Process Piping, Retention Sump Tanks & Substructure TOP", "phase": "Substructure", "days": 35, "start": "2026-08-10", "finish": "2026-09-25", "preds": "3SS+15d", "pct": 75, "res": "MEP"},
    {"wbs": "2.1", "name": "PEB Structural Steel Columns & Long-Span Truss Fabrication", "phase": "Superstructure", "days": 65, "start": "2026-06-22", "finish": "2026-09-18", "preds": "1SS+15d", "pct": 95, "res": "Steel"},
    {"wbs": "2.2", "name": "Main Production Hall Structural Steel Erection (Zone A-B)", "phase": "Superstructure", "days": 55, "start": "2026-09-01", "finish": "2026-11-16", "preds": "3FS-10d;5FS-12d", "pct": 55, "res": "Steel"},
    {"wbs": "2.3", "name": "2-Storey Office Annex RC Frame & Composite Deck Slabs", "phase": "Superstructure", "days": 45, "start": "2026-09-21", "finish": "2026-11-20", "preds": "4FS-4d", "pct": 40, "res": "CSA"},
    {"wbs": "2.4", "name": "Laser-Screed Superflat Industrial Floor Slab Pour", "phase": "Superstructure", "days": 40, "start": "2026-11-02", "finish": "2026-12-25", "preds": "6FS-10d", "pct": 10, "res": "CSA"},
    {"wbs": "2.5", "name": "20T Overhead EOT Gantry Crane Rail & Superstructure Topping Out", "phase": "Superstructure", "days": 30, "start": "2026-11-16", "finish": "2026-12-25", "preds": "6", "pct": 0, "res": "Steel"},
    {"wbs": "3.1", "name": "Insulated PIR Metal Roof Sheeting & Skylight Monitors", "phase": "Facade", "days": 42, "start": "2026-10-19", "finish": "2026-12-15", "preds": "6SS+30d", "pct": 25, "res": "Facade"},
    {"wbs": "3.2", "name": "Insulated Sandwich Wall Cladding, Louvers & Dock Doors", "phase": "Facade", "days": 45, "start": "2026-11-09", "finish": "2027-01-08", "preds": "10SS+15d", "pct": 10, "res": "Facade"},
    {"wbs": "4.1", "name": "20kV Substation Switchgear, Transformers & Busbar Trunking", "phase": "Finishing", "days": 60, "start": "2026-12-01", "finish": "2027-02-22", "preds": "7", "pct": 0, "res": "MEP"},
    {"wbs": "4.2", "name": "Cleanroom AHU, Process Exhaust Scrubbers & Chiller Plant", "phase": "Finishing", "days": 70, "start": "2026-12-14", "finish": "2027-03-19", "preds": "8FS-8d;10", "pct": 0, "res": "MEP"},
    {"wbs": "4.3", "name": "Compressed Air, Process Chilled Water & Sprinkler Header Loop", "phase": "Finishing", "days": 65, "start": "2027-01-04", "finish": "2027-04-02", "preds": "9;11FS-4d", "pct": 0, "res": "MEP"},
    {"wbs": "4.4", "name": "Epoxy ESD Flooring, Partitioning & Office Fit-Out", "phase": "Finishing", "days": 55, "start": "2027-02-15", "finish": "2027-04-30", "preds": "11;12FS-5d", "pct": 0, "res": "CSA"},
    {"wbs": "4.5", "name": "External Asphalt Roads, Truck Apron & Drainage Works", "phase": "Finishing", "days": 45, "start": "2027-03-15", "finish": "2027-05-14", "preds": "13FS-10d", "pct": 0, "res": "CSA"},
    {"wbs": "4.6", "name": "Utility Energization, Testing & Commissioning & Plant Handover", "phase": "Finishing", "days": 40, "start": "2027-05-10", "finish": "2027-07-02", "preds": "14;15;16", "pct": 0, "res": "MEP"},
]

MIXED_USE_COMPLEX_TASKS: list[dict[str, Any]] = [
    {"wbs": "1.1", "name": "Site Logistics, Hoarding & Utilities Diversion", "phase": "Substructure", "days": 30, "start": "2026-06-01", "finish": "2026-07-10", "preds": "", "pct": 100, "res": "CSA"},
    {"wbs": "1.2", "name": "800mm Diaphragm Wall & King Post Piles (4 Basements)", "phase": "Substructure", "days": 80, "start": "2026-06-22", "finish": "2026-10-09", "preds": "1SS+15d", "pct": 100, "res": "CSA"},
    {"wbs": "1.3", "name": "Deep Bored Foundation Piling Inside Site Footprint", "phase": "Substructure", "days": 70, "start": "2026-07-20", "finish": "2026-10-23", "preds": "2SS+20d", "pct": 95, "res": "CSA"},
    {"wbs": "1.4", "name": "Top-Down Excavation Level B1 to B4 & Strutting", "phase": "Substructure", "days": 95, "start": "2026-10-12", "finish": "2027-02-19", "preds": "2;3FS-10d", "pct": 70, "res": "CSA"},
    {"wbs": "1.5", "name": "Mass Mat Foundation, Basement B4-B1 Slabs & Substructure TOP", "phase": "Substructure", "days": 75, "start": "2027-01-18", "finish": "2027-04-30", "preds": "4FS-20d", "pct": 45, "res": "CSA"},
    {"wbs": "2.1", "name": "3x Luffing Jib Tower Cranes Erection & Load Test", "phase": "Superstructure", "days": 20, "start": "2027-02-15", "finish": "2027-03-12", "preds": "4", "pct": 100, "res": "CSA"},
    {"wbs": "2.2", "name": "6-Level Retail Podium Composite Frame & Transfer Girders", "phase": "Superstructure", "days": 90, "start": "2027-04-05", "finish": "2027-08-06", "preds": "5FS-15d;6", "pct": 30, "res": "Steel"},
    {"wbs": "2.3", "name": "Tower Core Wall Jumpform Cycle L7-L24", "phase": "Superstructure", "days": 110, "start": "2027-06-14", "finish": "2027-11-12", "preds": "7SS+40d", "pct": 15, "res": "CSA"},
    {"wbs": "2.4", "name": "Tower Post-Tensioned Floor Slabs L7-L24", "phase": "Superstructure", "days": 105, "start": "2027-07-12", "finish": "2027-12-03", "preds": "8SS+20d", "pct": 0, "res": "CSA"},
    {"wbs": "2.5", "name": "Tower Core Wall, Slabs L25-L38 Crown & Superstructure Topping Out", "phase": "Superstructure", "days": 120, "start": "2027-11-15", "finish": "2028-04-28", "preds": "8;9FS-12d", "pct": 0, "res": "CSA"},
    {"wbs": "3.1", "name": "Retail Podium Double-Height Spider Glazing & Skylight", "phase": "Facade", "days": 70, "start": "2027-09-06", "finish": "2027-12-10", "preds": "7", "pct": 0, "res": "Facade"},
    {"wbs": "3.2", "name": "Tower Unitized Curtain Wall L7-L24", "phase": "Facade", "days": 95, "start": "2027-10-18", "finish": "2028-02-25", "preds": "9SS+60d", "pct": 0, "res": "Facade"},
    {"wbs": "3.3", "name": "Tower Unitized Curtain Wall L25-Crown & Acoustic Fins", "phase": "Facade", "days": 85, "start": "2028-02-07", "finish": "2028-06-02", "preds": "12FS-12d;10SS+50d", "pct": 0, "res": "Facade"},
    {"wbs": "4.1", "name": "Basement Utility Plantrooms, Cisterns & STP Piping", "phase": "Finishing", "days": 90, "start": "2027-05-10", "finish": "2027-09-10", "preds": "5", "pct": 0, "res": "MEP"},
    {"wbs": "4.2", "name": "Retail Mall MEP Rough-In, Escalators & Atrium Smoke Control", "phase": "Finishing", "days": 110, "start": "2027-08-23", "finish": "2028-01-21", "preds": "7;14SS+65d", "pct": 0, "res": "MEP"},
    {"wbs": "4.3", "name": "Tower HVAC Risers, 20kV Substation & 3x 2000kVA Gensets", "phase": "Finishing", "days": 120, "start": "2027-11-01", "finish": "2028-04-14", "preds": "14;8FS-8d", "pct": 0, "res": "MEP"},
    {"wbs": "4.4", "name": "High-Speed Office & Hotel Elevator Banks Installation", "phase": "Finishing", "days": 115, "start": "2027-12-06", "finish": "2028-05-12", "preds": "9", "pct": 0, "res": "MEP"},
    {"wbs": "4.5", "name": "Retail Atrium Stone Flooring & Back-of-House Fit-Out", "phase": "Finishing", "days": 95, "start": "2028-01-17", "finish": "2028-05-26", "preds": "11;15FS-4d", "pct": 0, "res": "CSA"},
    {"wbs": "4.6", "name": "Tower Floors & Executive Sky Lobby Architectural Fit-Out", "phase": "Finishing", "days": 100, "start": "2028-03-06", "finish": "2028-07-21", "preds": "12;16SS+80d", "pct": 0, "res": "CSA"},
    {"wbs": "4.7", "name": "Integrated Testing & Commissioning, Authority Inspection & TOP", "phase": "Finishing", "days": 55, "start": "2028-06-26", "finish": "2028-09-08", "preds": "13;17;18;19FS-18d", "pct": 0, "res": "MEP"},
]


def _tasks_to_csv_bytes(rows: list[dict[str, Any]]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "Task_ID",
            "WBS",
            "Task_Name",
            "Phase",
            "Duration_Days",
            "Start_Date",
            "Finish_Date",
            "Predecessors",
            "Percent_Complete",
            "Resource_Group",
            "Calendar_Name",
        ]
    )
    for idx, r in enumerate(rows, start=1):
        writer.writerow(
            [
                idx,
                r["wbs"],
                r["name"],
                r["phase"],
                r["days"],
                r["start"],
                r["finish"],
                r.get("preds", ""),
                r["pct"],
                r["res"],
                r.get("calendar", "Shimizu Standard 6-Day"),
            ]
        )
    return buf.getvalue().encode("utf-8")


def _build_spec_pdf_bytes(title: str, client: str, lines: list[str]) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    w, h = A4
    c.setFont("Helvetica-Bold", 14)
    c.drawString(48, h - 55, "CONSULTANT TECHNICAL SPECIFICATION & DESIGN BRIEF")
    c.setFont("Helvetica", 10)
    c.drawString(48, h - 73, f"Project: {title} | Employer: {client}")
    c.line(48, h - 82, w - 48, h - 82)
    y = h - 108
    for line in lines:
        c.setFont("Helvetica-Bold" if line[:2].strip().endswith(".") else "Helvetica", 10)
        c.drawString(48, y, line)
        y -= 18
    c.showPage()
    c.save()
    return buf.getvalue()


def get_sample_preset_payloads(preset_key: str | None) -> tuple[dict[str, Any], list[tuple[str, bytes]]]:
    key = (preset_key or "commercial_tower").strip().lower()
    if key not in PRESET_METADATA:
        raise ValueError(f"Unsupported sample_preset '{preset_key}'. Allowed: {', '.join(VALID_SAMPLE_PRESETS)}")

    meta = dict(PRESET_METADATA[key])
    if key == "commercial_tower":
        files: list[tuple[str, bytes]] = []
        csv_path = SAMPLE_DATA_DIR / "commercial_tower_schedule.csv"
        pdf_path = ensure_sample_spec_pdf(SAMPLE_DATA_DIR / "commercial_tower_specs.pdf")
        for sp in (csv_path, pdf_path):
            if sp.exists():
                files.append((sp.name, sp.read_bytes()))
        return meta, files

    if key == "industrial_plant":
        csv_bytes = _tasks_to_csv_bytes(INDUSTRIAL_PLANT_TASKS)
        pdf_bytes = _build_spec_pdf_bytes(
            meta["title"],
            meta["client_name"],
            [
                "1. GENERAL PLANT PARAMETERS",
                "   - Project Classification: Precision Automotive & EV Manufacturing Plant",
                "   - Gross Floor Area (GFA): 48,000 sqm across 2 floors + 0 basements",
                "   - Project Location: GIIC Cikarang, West Java",
                "   - Structural System: PCa Spun Piles + Long-Span PEB Structural Steel Truss + Superflat Floor Slab",
                "",
                "2. PROCESS MEP & HEAVY EQUIPMENT LOGISTICS",
                "   - Facade Envelope: Insulated PIR Sandwich Metal Cladding + Louvers",
                "   - Critical Plant: Cleanroom AHU & Exhaust Scrubbers, 20kV Substation, 20T Overhead Gantry Cranes",
                "   - Construction Plant: Mobile Cranes (3x), Concrete Pumps, Excavators & Modular Site Office",
            ],
        )
        return meta, [(meta["schedule_filename"], csv_bytes), (meta["spec_filename"], pdf_bytes)]

    # mixed_use_complex
    csv_bytes = _tasks_to_csv_bytes(MIXED_USE_COMPLEX_TASKS)
    pdf_bytes = _build_spec_pdf_bytes(
        meta["title"],
        meta["client_name"],
        [
            "1. MIXED-USE COMPLEX PARAMETERS",
            "   - Project Classification: Mixed-Use Retail Podium & Executive High-Rise Tower",
            "   - Gross Floor Area (GFA): 82,000 sqm across 38 floors + 4 basements",
            "   - Project Location: Central Jakarta CBD",
            "   - Structural System: Top-Down Diaphragm Wall Basement + RC Core & Composite Columns",
            "",
            "2. ENVELOPE, VERTICAL TRANSPORT & PLANT",
            "   - Facade System: Unitized Curtain Wall + Retail Double-Height Spider Glazing",
            "   - Power & Life Safety: 20kV Switchgear + 3 x 2,000 kVA Emergency Diesel Generators",
            "   - Site Plant: 3x High-Capacity Luffing Tower Cranes, 3x Twin-Cage Passenger Hoists, Hydraulic Jumpform",
        ],
    )
    return meta, [(meta["schedule_filename"], csv_bytes), (meta["spec_filename"], pdf_bytes)]

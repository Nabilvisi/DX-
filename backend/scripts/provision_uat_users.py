#!/usr/bin/env python3
"""Bulk-provision UAT local user accounts with strong random passwords.

Usage:
    python -m backend.scripts.provision_uat_users --generate-batch 30 --out /tmp/uat_creds.csv
    python -m backend.scripts.provision_uat_users --csv testers.csv --out /tmp/uat_creds.csv
    python -m backend.scripts.provision_uat_users --csv testers.csv --out /tmp/uat_creds.csv --rotate-passwords

Security:
    - Never prints plaintext passwords to stdout or logs.
    - Writes credentials CSV with chmod 0600 (owner read/write only).
    - Delete the generated credentials CSV immediately after distributing securely.
"""
from __future__ import annotations

import argparse
import csv
import os
from pathlib import Path
import secrets
import sys
from typing import Any

from sqlalchemy.orm import Session

from backend.auth import ROLE_TITLE_BADGES, hash_password
from backend.database import SessionLocal
from backend.models import User

VALID_ROLES = frozenset({"pm", "cm", "procurement"})


def _generate_password() -> str:
    # 12 random bytes -> 16 URL-safe chars (~96 bits entropy)
    return secrets.token_urlsafe(12)


def generate_batch_rows(count: int, domain: str = "shimizu-uat.local") -> list[dict[str, str]]:
    if count < 1 or count > 200:
        raise ValueError("Batch count must be between 1 and 200.")
    rows: list[dict[str, str]] = []
    # Mix: ~20% PM, ~55% CM, ~25% Procurement (realistic UAT engineering mix)
    role_counts = {"pm": 0, "cm": 0, "procurement": 0}
    for idx in range(1, count + 1):
        mod = idx % 10
        if mod in (1, 2):
            role = "pm"
        elif mod in (3, 4, 5):
            role = "procurement"
        else:
            role = "cm"
        role_counts[role] += 1
        num = role_counts[role]
        prefix = "proc" if role == "procurement" else role
        rows.append(
            {
                "email": f"uat-{prefix}-{num:02d}@{domain}",
                "full_name": f"UAT {ROLE_TITLE_BADGES[role]} {num:02d}",
                "role": role,
                "department": "Engineering & Planning Dept (UAT)",
            }
        )
    return rows


def load_rows_from_csv(csv_path: Path) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        for line_no, raw in enumerate(reader, start=2):
            email = (raw.get("email") or "").strip().lower()
            if not email or "@" not in email:
                raise ValueError(f"Row {line_no}: invalid email '{email}'")
            role = (raw.get("role") or "").strip().lower()
            if role not in VALID_ROLES:
                raise ValueError(
                    f"Row {line_no}: invalid role '{role}'. Allowed: {', '.join(sorted(VALID_ROLES))}"
                )
            full_name = (raw.get("full_name") or "").strip() or ROLE_TITLE_BADGES[role]
            department = (raw.get("department") or "").strip() or "Engineering & Planning Dept (UAT)"
            rows.append(
                {
                    "email": email,
                    "full_name": full_name,
                    "role": role,
                    "department": department,
                }
            )
    if not rows:
        raise ValueError(f"No tester rows found in {csv_path}")
    return rows


def provision_users(
    db: Session,
    rows: list[dict[str, Any]],
    *,
    rotate_passwords: bool = False,
) -> tuple[dict[str, int], list[dict[str, str]]]:
    summary = {"created": 0, "updated": 0, "skipped": 0}
    issued: list[dict[str, str]] = []

    for row in rows:
        email = str(row.get("email") or "").strip().lower()
        role = str(row.get("role") or "").strip().lower()
        if not email or "@" not in email:
            raise ValueError(f"Invalid email address: '{email}'")
        if role not in VALID_ROLES:
            raise ValueError(f"Invalid role '{role}' for {email}. Allowed: pm, cm, procurement.")
        full_name = str(row.get("full_name") or ROLE_TITLE_BADGES[role]).strip()
        department = str(row.get("department") or "Engineering & Planning Dept (UAT)").strip()
        title_badge = ROLE_TITLE_BADGES[role]

        existing = db.query(User).filter(User.email == email).first()
        if existing is None:
            pw = _generate_password()
            db.add(
                User(
                    email=email,
                    full_name=full_name,
                    password_hash=hash_password(pw),
                    role=role,
                    title_badge=title_badge,
                    department=department,
                    auth_provider="local",
                )
            )
            summary["created"] += 1
            issued.append(
                {
                    "email": email,
                    "password": pw,
                    "role": role,
                    "full_name": full_name,
                    "department": department,
                    "status": "created",
                }
            )
        elif rotate_passwords:
            pw = _generate_password()
            existing.full_name = full_name
            existing.role = role
            existing.title_badge = title_badge
            existing.department = department
            existing.auth_provider = "local"
            existing.password_hash = hash_password(pw)
            summary["updated"] += 1
            issued.append(
                {
                    "email": email,
                    "password": pw,
                    "role": role,
                    "full_name": full_name,
                    "department": department,
                    "status": "password_rotated",
                }
            )
        else:
            changed = False
            if existing.role != role:
                existing.role = role
                existing.title_badge = title_badge
                changed = True
            if existing.full_name != full_name:
                existing.full_name = full_name
                changed = True
            if existing.department != department:
                existing.department = department
                changed = True
            if changed:
                summary["updated"] += 1
            else:
                summary["skipped"] += 1

    db.commit()
    return summary, issued


def _write_credentials_csv(out_path: Path, issued: list[dict[str, str]]) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(out_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=["email", "password", "role", "full_name", "department", "status"],
        )
        writer.writeheader()
        for item in issued:
            writer.writerow(item)


def main() -> int:
    parser = argparse.ArgumentParser(description="Bulk-provision PLANIE UAT local user accounts")
    src_group = parser.add_mutually_exclusive_group(required=True)
    src_group.add_argument("--csv", type=Path, help="Input CSV with email,full_name,role,department")
    src_group.add_argument("--generate-batch", type=int, help="Generate N synthetic UAT accounts (1..200)")
    parser.add_argument(
        "--domain",
        default="shimizu-uat.local",
        help="Email domain for --generate-batch (default: shimizu-uat.local)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        required=True,
        help="Output CSV path for newly generated credentials (chmod 0600)",
    )
    parser.add_argument(
        "--rotate-passwords",
        action="store_true",
        help="Rotate passwords for existing users listed in input",
    )
    args = parser.parse_args()

    rows = load_rows_from_csv(args.csv) if args.csv else generate_batch_rows(args.generate_batch, args.domain)

    db = SessionLocal()
    try:
        summary, issued = provision_users(db, rows, rotate_passwords=args.rotate_passwords)
    finally:
        db.close()

    if issued:
        _write_credentials_csv(args.out, issued)
        print(
            f"[OK] Provisioned UAT users -> created={summary['created']} "
            f"updated={summary['updated']} skipped={summary['skipped']}"
        )
        print(f"[SECURITY] Wrote {len(issued)} credential(s) to {args.out} (chmod 0600).")
        print("[SECURITY] Distribute privately and delete this CSV immediately after UAT onboarding.")
    else:
        print(
            f"[OK] No new passwords issued -> created={summary['created']} "
            f"updated={summary['updated']} skipped={summary['skipped']}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())

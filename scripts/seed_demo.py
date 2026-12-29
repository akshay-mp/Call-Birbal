#!/usr/bin/env python3
"""Seed demo caller profile and vault documents via the Birbal admin API."""

from __future__ import annotations

import argparse
import os
import sys

import httpx
from dotenv import load_dotenv


def _upsert_user(
    client: httpx.Client,
    base_url: str,
    headers: dict[str, str],
    phone: str,
    caller_name: str,
    preferred_language: str,
) -> None:
    resp = client.put(
        f"{base_url}/admin/users",
        headers=headers,
        json={
            "phone": phone,
            "caller_name": caller_name,
            "preferred_language": preferred_language,
        },
    )
    resp.raise_for_status()
    print(f"Seeded user: {caller_name} ({phone}, {preferred_language})")


def _upsert_doc(
    client: httpx.Client,
    base_url: str,
    headers: dict[str, str],
    phone: str,
    title: str,
    content: str,
    tags: list[str] | None = None,
) -> None:
    resp = client.put(
        f"{base_url}/admin/vault",
        headers=headers,
        json={
            "phone": phone,
            "title": title,
            "content": content,
            "tags": tags or [],
        },
    )
    resp.raise_for_status()
    print(f"Seeded vault doc: '{title}' for {phone}")


def main() -> int:
    load_dotenv()

    parser = argparse.ArgumentParser(description="Seed Birbal callers and vault docs.")
    parser.add_argument(
        "--base-url",
        required=True,
        help="Base URL of the deployed or local Birbal backend (e.g. https://...modal.run).",
    )
    parser.add_argument(
        "--add-phone",
        default="",
        help="Optional extra phone number to seed for live test calls.",
    )
    parser.add_argument(
        "--name",
        default="Test Caller",
        help="Caller name when using --add-phone.",
    )
    parser.add_argument(
        "--language",
        default="English",
        help="Preferred language when using --add-phone.",
    )
    parser.add_argument(
        "--skip-demo",
        action="store_true",
        help="Skip seeding the default Lakshmi demo profile.",
    )
    args = parser.parse_args()

    admin_key = os.environ.get("ADMIN_API_KEY", "").strip()
    if not admin_key:
        print("ERROR: ADMIN_API_KEY is missing from environment / .env", file=sys.stderr)
        return 1

    base_url = args.base_url.rstrip("/")
    headers = {"X-Admin-Key": admin_key, "Content-Type": "application/json"}

    with httpx.Client(timeout=15.0) as client:
        if not args.skip_demo:
            demo_phone = "+919876543210"
            _upsert_user(client, base_url, headers, demo_phone, "Lakshmi", "Kannada")
            _upsert_doc(
                client,
                base_url,
                headers,
                demo_phone,
                "Prescription from Dr. Rao",
                (
                    "Patient: Lakshmi. Date: 12 November 2025. Doctor: Dr. Ramesh Rao, "
                    "Mysore Heart Care Clinic. Diagnosis: Mild hypertension. "
                    "Medication: Tab Amlong 5 mg once daily after breakfast. "
                    "Tab Ecosprin 75 mg once daily after lunch. "
                    "Follow-up visit: 15 January 2026."
                ),
                tags=["BP", "blood pressure", "Amlong", "Ecosprin", "Dr Rao", "medicine", "heart"],
            )
            _upsert_doc(
                client,
                base_url,
                headers,
                demo_phone,
                "Land tax receipt 2025",
                (
                    "Receipt No: MYS-2025-4418. Date paid: 18 April 2025. "
                    "Owner: Lakshmi. Property ID: PID-04-219-88. "
                    "Amount paid: Rs. 2,450 for financial year 2025-26. "
                    "Office: Mysore City Corporation Ward 14."
                ),
                tags=["land tax", "property tax", "tax receipt", "Mysore", "2025"],
            )

        if args.add_phone:
            _upsert_user(
                client,
                base_url,
                headers,
                args.add_phone,
                args.name,
                args.language,
            )

    print("Seeding complete.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

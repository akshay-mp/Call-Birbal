#!/usr/bin/env python3
"""Deploy Birbal inbound line on Sarvam using Modal secret 'Sarvam'."""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

import modal
from dotenv import load_dotenv

ALL_DAYS = [
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
]


def main() -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Deploy Birbal agent on Sarvam.")
    parser.add_argument("--app-version", type=int, required=True, help="Committed Birbal version.")
    parser.add_argument("--name", default="Birbal inbound line")
    parser.add_argument("--description", default="Birbal elder voice assistant inbound line")
    parser.add_argument("--org-id", default=os.environ.get("SARVAM_ORG_ID", "").strip())
    parser.add_argument("--workspace-id", default=os.environ.get("SARVAM_WORKSPACE_ID", "").strip())
    parser.add_argument("--app-id", default=os.environ.get("SARVAM_APP_ID", "").strip())
    parser.add_argument(
        "--connection-id",
        default=os.environ.get("SARVAM_CONNECTION_ID", "").strip(),
    )
    parser.add_argument("--phone", default=os.environ.get("SARVAM_AGENT_PHONE", "").strip())
    parser.add_argument("--start-time", default="00:00")
    parser.add_argument("--end-time", default="23:59")
    parser.add_argument("--webhook-id", default=os.environ.get("SARVAM_WEBHOOK_ID", "").strip())
    parser.add_argument("--secret-name", default="Sarvam")
    args = parser.parse_args()

    missing = [
        name
        for name, val in (
            ("SARVAM_ORG_ID / --org-id", args.org_id),
            ("SARVAM_WORKSPACE_ID / --workspace-id", args.workspace_id),
            ("SARVAM_APP_ID / --app-id", args.app_id),
            ("SARVAM_CONNECTION_ID / --connection-id", args.connection_id),
            ("SARVAM_AGENT_PHONE / --phone", args.phone),
        )
        if not val
    ]
    if missing:
        print(f"ERROR: Missing required config: {', '.join(missing)}", file=sys.stderr)
        return 1

    payload: dict[str, Any] = {
        "name": args.name,
        "description": args.description,
        "app_id": args.app_id,
        "app_version": args.app_version,
        "connection_configs": [
            {
                "connection_id": args.connection_id,
                "phone_numbers": [args.phone],
            }
        ],
        "inbound_config": {
            "start_time": args.start_time,
            "end_time": args.end_time,
            "allowed_days": ALL_DAYS,
            "timezone": "Asia/Kolkata",
        },
    }
    if args.webhook_id:
        payload["webhook_config"] = {"webhook_id": args.webhook_id}

    modal_app = modal.App("birbal-sarvam-deploy-agent")
    image = modal.Image.debian_slim(python_version="3.13").pip_install("httpx")

    @modal_app.function(
        image=image,
        secrets=[modal.Secret.from_name(args.secret_name)],
        serialized=True,
        timeout=30,
    )
    def create_deployment(org_id: str, workspace_id: str, body: dict[str, Any]) -> dict[str, Any]:
        import httpx

        api_key = (os.getenv("SARVAM_API_KEY") or "").strip()
        if not api_key:
            return {"error": "SARVAM_API_KEY missing in Modal secret"}
        endpoint = (
            f"https://apps.sarvam.ai/api/app-authoring/v1/orgs/{org_id}"
            f"/workspaces/{workspace_id}/deployments"
        )
        with httpx.Client(timeout=20.0) as client:
            r = client.post(
                endpoint,
                headers={"X-API-Key": api_key, "Content-Type": "application/json"},
                json=body,
            )
            try:
                resp_body = r.json()
            except Exception:
                resp_body = r.text[:800]
            return {"status_code": r.status_code, "body": resp_body}

    with modal_app.run():
        result = create_deployment.remote(args.org_id, args.workspace_id, payload)

    if result.get("error"):
        print(f"ERROR: {result['error']}", file=sys.stderr)
        return 1

    print(f"HTTP {result['status_code']}")
    print(json.dumps(result["body"], indent=2))
    return 0 if int(result["status_code"]) in {200, 201} else 1


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Create (or reuse) a Sarvam Saved Workspace Webhook Config using Modal secret 'Sarvam'."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any

import modal
from dotenv import load_dotenv


def _upsert_env_vars(env_path: Path, updates: dict[str, str]) -> None:
    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    remaining = dict(updates)
    new_lines: list[str] = []

    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in line:
            key = line.split("=", 1)[0].strip()
            if key in remaining:
                new_lines.append(f"{key}={remaining.pop(key)}")
                continue
        new_lines.append(line)

    for key, value in remaining.items():
        new_lines.append(f"{key}={value}")

    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


def _extract_webhooks_list(body: Any) -> list[dict[str, Any]]:
    if isinstance(body, list):
        return [item for item in body if isinstance(item, dict)]
    if isinstance(body, dict):
        for key in ("items", "webhooks", "data"):
            val = body.get(key)
            if isinstance(val, list):
                return [item for item in val if isinstance(item, dict)]
    return []


def main() -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Create Sarvam saved webhook config.")
    parser.add_argument(
        "--base-url",
        required=True,
        help="Deployed Birbal backend base URL (e.g. https://...modal.run).",
    )
    parser.add_argument("--name", default="Birbal Call-End Webhook")
    parser.add_argument("--org-id", default=os.environ.get("SARVAM_ORG_ID", "").strip())
    parser.add_argument("--workspace-id", default=os.environ.get("SARVAM_WORKSPACE_ID", "").strip())
    parser.add_argument("--secret-name", default="Sarvam")
    parser.add_argument("--force-new", action="store_true")
    args = parser.parse_args()

    if not args.org_id or not args.workspace_id:
        print(
            "ERROR: SARVAM_ORG_ID and SARVAM_WORKSPACE_ID are required (via .env or flags).",
            file=sys.stderr,
        )
        return 1

    tool_key = os.environ.get("TOOL_API_KEY", "").strip()
    if not tool_key:
        print("ERROR: TOOL_API_KEY is missing from .env", file=sys.stderr)
        return 1

    target_url = f"{args.base_url.rstrip('/')}/hooks/on-end"
    modal_app = modal.App("birbal-sarvam-webhook-setup")
    image = modal.Image.debian_slim(python_version="3.13").pip_install("httpx")

    @modal_app.function(
        image=image,
        secrets=[modal.Secret.from_name(args.secret_name)],
        serialized=True,
        timeout=30,
    )
    def ensure_webhook(
        org_id: str,
        workspace_id: str,
        name: str,
        url: str,
        x_tool_key: str,
        force_new: bool,
    ) -> dict[str, Any]:
        import httpx

        api_key = (os.getenv("SARVAM_API_KEY") or "").strip()
        if not api_key:
            return {"error": "SARVAM_API_KEY missing in Modal secret"}

        endpoint = (
            f"https://apps.sarvam.ai/api/scheduling/v1/orgs/{org_id}"
            f"/workspaces/{workspace_id}/webhooks"
        )
        headers = {"X-API-Key": api_key, "Content-Type": "application/json"}

        with httpx.Client(timeout=15.0) as client:
            if not force_new:
                r_list = client.get(endpoint, headers=headers)
                if r_list.status_code != 200:
                    return {
                        "step": "list",
                        "status_code": r_list.status_code,
                        "body": r_list.text[:600],
                    }
                for item in _extract_webhooks_list(r_list.json()):
                    if str(item.get("url") or "").rstrip("/") == url.rstrip("/"):
                        return {
                            "reused": True,
                            "status_code": 200,
                            "webhook_id": item.get("webhook_id") or item.get("id") or "",
                            "name": item.get("name") or "",
                            "url": item.get("url") or "",
                        }

            r_create = client.post(
                endpoint,
                headers=headers,
                json={
                    "name": name,
                    "url": url,
                    "custom_headers": {"X-Tool-Key": x_tool_key},
                },
            )
            try:
                body = r_create.json()
            except Exception:
                body = r_create.text[:600]
            return {
                "reused": False,
                "status_code": r_create.status_code,
                "body": body,
            }

    with modal_app.run():
        result = ensure_webhook.remote(
            args.org_id,
            args.workspace_id,
            args.name,
            target_url,
            tool_key,
            args.force_new,
        )

    if result.get("error"):
        print(f"ERROR: {result['error']}", file=sys.stderr)
        return 1

    status_code = int(result.get("status_code") or 0)
    if result.get("reused"):
        webhook_id = str(result.get("webhook_id") or "")
        print(f"Reused existing webhook config: id={webhook_id} url={target_url}")
        if webhook_id:
            _upsert_env_vars(Path(".env"), {"SARVAM_WEBHOOK_ID": webhook_id})
        print("Note: signing_secret is only returned at creation time.")
        return 0

    if status_code not in {200, 201}:
        print(f"ERROR creating webhook: HTTP {status_code}", file=sys.stderr)
        print(result.get("body"), file=sys.stderr)
        return 1

    body = result.get("body")
    if not isinstance(body, dict):
        print(f"ERROR: unexpected response body type: {type(body).__name__}", file=sys.stderr)
        return 1

    webhook_id = str(body.get("webhook_id") or body.get("id") or "")
    signing_secret = str(body.get("signing_secret") or "")
    if not webhook_id or not signing_secret:
        safe_keys = sorted(body.keys())
        print(
            f"ERROR: missing webhook_id or signing_secret in response; keys={safe_keys}",
            file=sys.stderr,
        )
        return 1

    _upsert_env_vars(
        Path(".env"),
        {
            "SARVAM_WEBHOOK_ID": webhook_id,
            "SARVAM_WEBHOOK_SIGNING_SECRET": signing_secret,
        },
    )
    print(f"Created Sarvam webhook config: id={webhook_id}")
    print(f"Saved SARVAM_WEBHOOK_ID and SARVAM_WEBHOOK_SIGNING_SECRET (len={len(signing_secret)})")
    print("Next: redeploy Modal (`./scripts/deploy.sh v1`) so birbal-secrets picks up the secret.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

from __future__ import annotations

from typing import Any

import httpx


class OutboundCallError(Exception):
    """Raised when Sarvam Instant Outbound API call fails."""


async def call_sarvam_instant_outbound(
    payload: dict[str, Any],
    workspace_api_key: str,
    org_id: str,
    workspace_id: str,
) -> dict[str, Any]:
    key = workspace_api_key.strip()
    if not key:
        raise OutboundCallError("sarvam_workspace_api_key_missing")

    url = (
        f"https://apps.sarvam.ai/api/outbounds/v1/orgs/{org_id}"
        f"/workspaces/{workspace_id}/outbounds"
    )
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            url,
            headers={"X-API-Key": key, "Content-Type": "application/json"},
            json=payload,
        )
        if resp.status_code not in {200, 201, 202}:
            raise OutboundCallError(f"outbound_http_{resp.status_code}: {resp.text[:300]}")
        try:
            body = resp.json()
        except ValueError:
            body = {"raw": resp.text[:200]}
        return body if isinstance(body, dict) else {"attempt_id": str(body)}

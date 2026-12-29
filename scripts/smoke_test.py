#!/usr/bin/env python3
"""Pre-deploy provider probe and live endpoint smoke test for Call Birbal."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import hmac
import json
import sys
import time

import httpx
from dotenv import load_dotenv

from birbal_backend.config import Settings
from birbal_backend.llm import SarvamLLMClient
from birbal_backend.search import WebSearchClient


def _json_field(resp: httpx.Response, key: str) -> str:
    content_type = resp.headers.get("content-type", "")
    if not content_type.startswith("application/json"):
        return ""
    data = resp.json()
    return str(data.get(key) or "") if isinstance(data, dict) else ""


async def probe_providers() -> int:
    settings = Settings()
    failed = False

    async with httpx.AsyncClient() as http:
        search = WebSearchClient(http, settings)
        if not search.configured_providers:
            print("FAIL  search: neither TAVILY_API_KEY nor SERPER_API_KEY is set")
            failed = True
        else:
            t0 = time.perf_counter()
            try:
                results = await search.search("Mysore weather today")
                ms = round((time.perf_counter() - t0) * 1000)
                providers = ",".join(search.configured_providers)
                print(f"PASS  search ({providers}): {len(results)} results in {ms} ms")
            except Exception as exc:
                print(f"FAIL  search: {type(exc).__name__}: {exc}")
                failed = True

        if not settings.sarvam_api_key.strip():
            print("FAIL  sarvam: SARVAM_API_KEY is not set")
            failed = True
        else:
            llm = SarvamLLMClient(http, settings)
            t0 = time.perf_counter()
            try:
                data = await llm.chat_json(
                    system_prompt='Return strictly JSON: {"ok": true, "message": "string"}.',
                    user_prompt="Say hello in one short sentence.",
                    temperature=0.0,
                    max_tokens=80,
                )
                ms = round((time.perf_counter() - t0) * 1000)
                print(
                    f"PASS  sarvam ({settings.sarvam_model}): "
                    f"keys={list(data.keys())} in {ms} ms"
                )
            except Exception as exc:
                print(f"FAIL  sarvam ({settings.sarvam_model}): {type(exc).__name__}: {exc}")
                failed = True

    return 1 if failed else 0


async def smoke_test_url(base_url: str, latency_limit_s: float = 8.0) -> int:
    settings = Settings()
    tool_key = settings.tool_api_key.strip()
    admin_key = settings.admin_api_key.strip()
    if not tool_key or not admin_key:
        print("ERROR: TOOL_API_KEY and ADMIN_API_KEY must be set in .env", file=sys.stderr)
        return 1

    url = base_url.rstrip("/")
    tool_headers = {"X-Tool-Key": tool_key}
    admin_headers = {"X-Admin-Key": admin_key}
    failed = False

    def check(label: str, ok: bool, elapsed_s: float, detail: str = "") -> None:
        nonlocal failed
        status = "PASS" if ok else "FAIL"
        if not ok:
            failed = True
        print(f"{status}  {label:<28} {elapsed_s * 1000:6.0f} ms  {detail}")

    async with httpx.AsyncClient(timeout=12.0) as client:
        # 1. Health
        t0 = time.perf_counter()
        r = await client.get(f"{url}/health")
        check(
            "GET /health",
            r.status_code == 200 and r.json().get("status") == "ok",
            time.perf_counter() - t0,
            f"HTTP {r.status_code}",
        )

        # 2. Auth isolation
        t0 = time.perf_counter()
        r_no = await client.post(f"{url}/hooks/on-start", json={})
        r_cross = await client.get(f"{url}/admin/analytics", headers=tool_headers)
        r_adm_on_tool = await client.post(
            f"{url}/tools/web-lookup",
            headers=admin_headers,
            json={"question": "hi"},
        )
        auth_ok = (
            r_no.status_code == 401
            and r_cross.status_code == 401
            and r_adm_on_tool.status_code == 401
        )
        detail = (
            f"missing={r_no.status_code} tool->admin={r_cross.status_code} "
            f"admin->tool={r_adm_on_tool.status_code}"
        )
        check("Auth & key isolation", auth_ok, time.perf_counter() - t0, detail)

        # 3. on-start (demo user Lakshmi)
        t0 = time.perf_counter()
        r = await client.post(
            f"{url}/hooks/on-start",
            headers=tool_headers,
            json={"caller_number": "+919876543210", "call_id": "smoke-call-1"},
        )
        dt = time.perf_counter() - t0
        body = r.json() if r.status_code == 200 else {}
        caller_name = body.get("agent_variables", {}).get("caller_name", "")
        vars_ok = r.status_code == 200 and "agent_variables" in body and dt < latency_limit_s
        check("POST /hooks/on-start", vars_ok, dt, f"HTTP {r.status_code} name={caller_name!r}")

        # 4. web-lookup
        t0 = time.perf_counter()
        r = await client.post(
            f"{url}/tools/web-lookup",
            headers=tool_headers,
            json={"question": "What is the weather in Mysore today?"},
        )
        dt = time.perf_counter() - t0
        ans = _json_field(r, "answer")
        web_ok = r.status_code == 200 and bool(ans.strip()) and dt < latency_limit_s
        check(
            "POST /tools/web-lookup",
            web_ok,
            dt,
            f"HTTP {r.status_code} words={len(ans.split())}",
        )

        # 5. vault-query
        t0 = time.perf_counter()
        r = await client.post(
            f"{url}/tools/vault-query",
            headers=tool_headers,
            json={
                "question": "What dose did the doctor prescribe?",
                "document_title": "Prescription from Dr. Rao",
                "call_id": "smoke-call-1",
            },
        )
        dt = time.perf_counter() - t0
        ans = _json_field(r, "answer")
        vault_ok = r.status_code == 200 and "5" in ans and dt < latency_limit_s
        check("POST /tools/vault-query", vault_ok, dt, f"HTTP {r.status_code}")

        # 6. diy-stepper (safe + unsafe multilingual)
        t0 = time.perf_counter()
        r_safe = await client.post(
            f"{url}/tools/diy-stepper",
            headers=tool_headers,
            json={"task": "fix a leaking tap"},
        )
        dt = time.perf_counter() - t0
        total_steps = r_safe.json().get("total_steps", 0) if r_safe.status_code == 200 else 0
        steps_ok = r_safe.status_code == 200 and total_steps > 0 and dt < latency_limit_s
        check(
            "POST /tools/diy-stepper safe",
            steps_ok,
            dt,
            f"HTTP {r_safe.status_code} steps={total_steps}",
        )

        t0 = time.perf_counter()
        r_unsafe = await client.post(
            f"{url}/tools/diy-stepper",
            headers=tool_headers,
            json={"task": "गैस लीक कैसे ठीक करें"},
        )
        dt = time.perf_counter() - t0
        check(
            "POST /tools/diy-stepper unsafe",
            r_unsafe.status_code == 422 and dt < 1.0,
            dt,
            f"HTTP {r_unsafe.status_code}",
        )

        # 7. on-end ignore check (+ optional HMAC verification check)
        body_bytes = json.dumps({"caller_number": "+919876543210"}).encode("utf-8")
        signing_secret = settings.sarvam_webhook_signing_secret.strip()
        if signing_secret:
            t0 = time.perf_counter()
            r_unsigned = await client.post(
                f"{url}/hooks/on-end",
                headers={**tool_headers, "Content-Type": "application/json"},
                content=body_bytes,
            )
            check(
                "POST /hooks/on-end unsigned",
                r_unsigned.status_code == 401,
                time.perf_counter() - t0,
                f"HTTP {r_unsigned.status_code}",
            )

            ts = str(int(time.time()))
            sig_hex = hmac.new(
                signing_secret.encode("utf-8"),
                ts.encode("utf-8") + b"." + body_bytes,
                hashlib.sha256,
            ).hexdigest()
            t0 = time.perf_counter()
            r_ign = await client.post(
                f"{url}/hooks/on-end",
                headers={
                    **tool_headers,
                    "Content-Type": "application/json",
                    "Sarvam-Timestamp": ts,
                    "Sarvam-Signature": f"sha256={sig_hex}",
                },
                content=body_bytes,
            )
            ign_ok = r_ign.status_code == 200 and r_ign.json().get("status") == "ignored"
            check(
                "POST /hooks/on-end (signed)",
                ign_ok,
                time.perf_counter() - t0,
                f"HTTP {r_ign.status_code}",
            )
        else:
            t0 = time.perf_counter()
            r_ign = await client.post(
                f"{url}/hooks/on-end",
                headers={**tool_headers, "Content-Type": "application/json"},
                content=body_bytes,
            )
            ign_ok = r_ign.status_code == 200 and r_ign.json().get("status") == "ignored"
            check(
                "POST /hooks/on-end (ignore)",
                ign_ok,
                time.perf_counter() - t0,
                f"HTTP {r_ign.status_code}",
            )

        # 8. Inline outbound callback must reject invalid HMAC signature
        t0 = time.perf_counter()
        r_out_bad = await client.post(
            f"{url}/hooks/outbound-end?occ=smoke&sig=invalid",
            json={"duration": 10},
        )
        check(
            "POST /hooks/outbound-end bad",
            r_out_bad.status_code == 401,
            time.perf_counter() - t0,
            f"HTTP {r_out_bad.status_code}",
        )

        # 9. Caretaker Web Portal + outbound readiness
        t0 = time.perf_counter()
        r_root = await client.get(f"{url}/")
        r_me = await client.get(f"{url}/portal/auth/me")
        me_json = r_me.json() if r_me.status_code == 200 else {}
        portal_ok = (
            r_root.status_code == 200
            and "Birbal Caretaker Portal" in r_root.text
            and r_me.status_code == 200
            and me_json.get("outbound_configured") is True
        )
        check(
            "Caretaker Portal + outbound",
            portal_ok,
            time.perf_counter() - t0,
            f"root={r_root.status_code} outbound={me_json.get('outbound_configured')}",
        )

    return 1 if failed else 0


def main() -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Smoke test Birbal providers or deployed API.")
    parser.add_argument(
        "--probe-providers",
        action="store_true",
        help="Test Sarvam & Search API keys directly from .env.",
    )
    parser.add_argument(
        "--base-url",
        default="",
        help="Test a running local or deployed Birbal backend URL.",
    )
    args = parser.parse_args()

    if not args.probe_providers and not args.base_url:
        parser.error("Provide --probe-providers and/or --base-url <url>")

    exit_code = 0
    if args.probe_providers:
        exit_code |= asyncio.run(probe_providers())
    if args.base_url:
        exit_code |= asyncio.run(smoke_test_url(args.base_url))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())

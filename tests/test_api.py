from __future__ import annotations

import json
import logging
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from birbal_backend.app import create_app
from birbal_backend.config import Settings
from birbal_backend.llm import LLMError
from birbal_backend.models import UserProfile, VaultDocument
from birbal_backend.phone import ist_date_str
from birbal_backend.search import SearchResult, SearchUnavailableError
from birbal_backend.storage import InMemoryStore
from tests.conftest import FakeLLM, FakeSearch


async def test_health_does_not_require_auth(client: AsyncClient) -> None:
    resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}
    assert "x-request-id" in resp.headers


@pytest.mark.parametrize(
    "path",
    [
        "/hooks/on-start",
        "/tools/web-lookup",
        "/tools/vault-query",
        "/tools/diy-stepper",
        "/hooks/on-end",
        "/admin/analytics",
    ],
)
async def test_protected_routes_reject_missing_or_wrong_key(
    client: AsyncClient,
    path: str,
) -> None:
    method = "GET" if path == "/admin/analytics" else "POST"
    resp_missing = await client.request(method, path, json={})
    assert resp_missing.status_code == 401
    assert resp_missing.json()["error"] == "unauthorized"

    resp_wrong = await client.request(
        method,
        path,
        headers={"X-Tool-Key": "wrong-key", "X-Admin-Key": "wrong-admin"},
        json={},
    )
    assert resp_wrong.status_code == 401
    assert resp_wrong.json()["error"] == "unauthorized"


async def test_tool_and_admin_keys_are_strictly_isolated(
    client: AsyncClient,
    auth_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    # Tool key cannot call admin routes
    assert (await client.get("/admin/analytics", headers=auth_headers)).status_code == 401
    assert (
        await client.put(
            "/admin/users",
            headers=auth_headers,
            json={"phone": "+919876543210", "caller_name": "X"},
        )
    ).status_code == 401

    # Admin key cannot call tool/hook routes
    assert (
        await client.post("/hooks/on-start", headers=admin_headers, json={})
    ).status_code == 401
    assert (
        await client.post("/tools/web-lookup", headers=admin_headers, json={"question": "hi"})
    ).status_code == 401


async def test_auth_fails_closed_when_keys_empty() -> None:
    app = create_app(
        settings=Settings(TOOL_API_KEY="", ADMIN_API_KEY=""),
        store=InMemoryStore(),
        llm_client=FakeLLM(),
        search_client=FakeSearch(),
    )
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            assert (
                await ac.post(
                    "/hooks/on-start",
                    headers={"X-Tool-Key": ""},
                    json={"caller_number": "+919876543210"},
                )
            ).status_code == 401
            assert (
                await ac.get("/admin/analytics", headers={"X-Admin-Key": ""})
            ).status_code == 401


async def test_on_start_known_caller_exact_contract(
    client: AsyncClient,
    store: InMemoryStore,
    auth_headers: dict[str, str],
) -> None:
    await store.upsert_user(
        UserProfile(
            phone="+919876543210",
            caller_name="Lakshmi",
            preferred_language="Kannada",
        )
    )
    await store.upsert_vault_doc(
        VaultDocument(
            phone="+919876543210",
            title="Prescription from Dr. Rao",
            content="Tab Amlong 5 mg once daily after breakfast.",
            tags=["BP", "Amlong", "medicine"],
        )
    )
    await store.upsert_vault_doc(
        VaultDocument(
            phone="+919876543210",
            title="Land tax receipt 2025",
            content="Amount paid: Rs. 2,450.",
        )
    )

    resp = await client.post(
        "/hooks/on-start",
        headers=auth_headers,
        json={
            "caller_number": "098765-43210",
            "call_id": "20261226-abc123",
            "unexpected_extra": "ignored",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert list(body.keys()) == ["agent_variables"]
    vars_dict = body["agent_variables"]
    assert set(vars_dict.keys()) == {
        "caller_number",
        "call_id",
        "caller_name",
        "preferred_language",
        "vault_doc_titles",
        "quota_exceeded",
    }
    assert all(isinstance(v, str) for v in vars_dict.values())
    assert vars_dict["caller_number"] == "098765-43210"
    assert vars_dict["call_id"] == "20261226-abc123"
    assert vars_dict["caller_name"] == "Lakshmi"
    assert vars_dict["preferred_language"] == "Kannada"
    assert "Prescription from Dr. Rao" in vars_dict["vault_doc_titles"]
    assert "Land tax receipt 2025" in vars_dict["vault_doc_titles"]
    assert vars_dict["quota_exceeded"] == "false"

    session = await store.get_call_session("20261226-abc123")
    assert session is not None
    assert session.preferred_language == "Kannada"


async def test_on_start_unknown_caller_returns_empty_strings(
    client: AsyncClient,
    auth_headers: dict[str, str],
) -> None:
    resp = await client.post(
        "/hooks/on-start",
        headers=auth_headers,
        json={"caller_number": "+919111122222", "call_id": "call-unknown"},
    )
    assert resp.status_code == 200
    vars_dict = resp.json()["agent_variables"]
    assert vars_dict == {
        "caller_number": "+919111122222",
        "call_id": "call-unknown",
        "caller_name": "",
        "preferred_language": "",
        "vault_doc_titles": "",
        "quota_exceeded": "false",
    }


async def test_web_lookup_success_sanitization_and_cache(
    client: AsyncClient,
    fake_search: FakeSearch,
    fake_llm: FakeLLM,
    auth_headers: dict[str, str],
) -> None:
    fake_search.next_results = [
        SearchResult(
            title="Mysore Mandi Prices",
            snippet="Tomatoes traded at Rs 28 per kg today in Mysore APMC.",
            url="https://example.com/prices",
            source="tavily",
        )
    ]
    fake_llm.next_response = {
        "grounded": True,
        "answer": (
            "**Tomatoes** are about Rs 28 per kilo in Mysore market today [1]. "
            "See https://example.com/prices"
        ),
    }

    resp1 = await client.post(
        "/tools/web-lookup",
        headers=auth_headers,
        json={"question": "What is the price of tomatoes in Mysore market today?"},
    )
    assert resp1.status_code == 200
    answer = resp1.json()["answer"]
    assert "http" not in answer
    assert "**" not in answer
    assert "[1]" not in answer
    assert "Rs 28" in answer
    assert len(fake_search.queries) == 1
    assert len(fake_llm.calls) == 1

    # Second identical query hits cache and skips search + LLM
    resp2 = await client.post(
        "/tools/web-lookup",
        headers=auth_headers,
        json={"question": "what is the price of tomatoes in mysore market today?"},
    )
    assert resp2.status_code == 200
    assert resp2.json()["answer"] == answer
    assert len(fake_search.queries) == 1
    assert len(fake_llm.calls) == 1


async def test_web_lookup_failures_never_return_200(
    client: AsyncClient,
    fake_search: FakeSearch,
    fake_llm: FakeLLM,
    auth_headers: dict[str, str],
) -> None:
    fake_search.next_results = SearchUnavailableError("boom")
    assert (
        await client.post(
            "/tools/web-lookup",
            headers=auth_headers,
            json={"question": "Weather today?"},
        )
    ).status_code == 503

    fake_search.next_results = []
    assert (
        await client.post(
            "/tools/web-lookup",
            headers=auth_headers,
            json={"question": "Weather today?"},
        )
    ).status_code == 404

    fake_search.next_results = [
        SearchResult(title="Unrelated", snippet="Some unrelated article", source="serper")
    ]
    fake_llm.next_response = {"grounded": False, "answer": ""}
    assert (
        await client.post(
            "/tools/web-lookup",
            headers=auth_headers,
            json={"question": "Weather today?"},
        )
    ).status_code == 404

    fake_llm.next_response = {"grounded": True, "answer": "   "}
    assert (
        await client.post(
            "/tools/web-lookup",
            headers=auth_headers,
            json={"question": "Weather today?"},
        )
    ).status_code == 502


async def test_vault_query_verbatim_units_tags_and_call_id_scoping(
    client: AsyncClient,
    store: InMemoryStore,
    fake_llm: FakeLLM,
    auth_headers: dict[str, str],
) -> None:
    await store.upsert_vault_doc(
        VaultDocument(
            phone="+919876543210",
            title="Prescription from Dr. Rao",
            content="Tab Amlong 5 mg once daily after breakfast.",
            tags=["BP", "blood pressure", "Amlong", "medicine"],
        )
    )
    await client.post(
        "/hooks/on-start",
        headers=auth_headers,
        json={"caller_number": "+919876543210", "call_id": "call-vault-1"},
    )

    # Match via tags ("BP medicine") rather than exact title
    fake_llm.next_response = {
        "found": True,
        "answer": "The document says: Tab Amlong 5 mg once daily after breakfast.",
    }
    resp = await client.post(
        "/tools/vault-query",
        headers=auth_headers,
        json={
            "question": "What dose did the doctor prescribe?",
            "document_title": "BP medicine",
            "call_id": "call-vault-1",
        },
    )
    assert resp.status_code == 200
    assert resp.json()["answer"] == "The document says: Tab Amlong 5 mg once daily after breakfast."

    # Catch unit swap (5 ml instead of 5 mg)
    fake_llm.next_response = {
        "found": True,
        "answer": "The document says: Tab Amlong 5 ml once daily after breakfast.",
    }
    resp_unit = await client.post(
        "/tools/vault-query",
        headers=auth_headers,
        json={
            "question": "What dose did the doctor prescribe?",
            "document_title": "Prescription from Dr. Rao",
            "caller_number": "+919876543210",
        },
    )
    assert resp_unit.status_code == 502
    assert resp_unit.json()["error"] == "verbatim_verification_failed"

    # Last referenced document tracked on session
    session = await store.get_call_session("call-vault-1")
    assert session is not None
    assert session.last_document_title == "Prescription from Dr. Rao"


async def test_vault_query_ambiguity_and_missing(
    client: AsyncClient,
    store: InMemoryStore,
    fake_llm: FakeLLM,
    auth_headers: dict[str, str],
) -> None:
    await store.upsert_vault_doc(
        VaultDocument(phone="+919876543210", title="Prescription", content="Dose 5 mg.")
    )
    await store.upsert_vault_doc(
        VaultDocument(phone="+919876543211", title="Prescription", content="Dose 20 mg.")
    )

    resp_amb = await client.post(
        "/tools/vault-query",
        headers=auth_headers,
        json={"question": "What dose?", "document_title": "Prescription"},
    )
    assert resp_amb.status_code == 409

    fake_llm.next_response = {"found": True, "answer": "The document says: Dose 20 mg."}
    resp_ok = await client.post(
        "/tools/vault-query",
        headers=auth_headers,
        json={
            "question": "What dose?",
            "document_title": "Prescription",
            "caller_number": "+919876543211",
        },
    )
    assert resp_ok.status_code == 200
    assert "20 mg" in resp_ok.json()["answer"]

    resp_miss = await client.post(
        "/tools/vault-query",
        headers=auth_headers,
        json={
            "question": "What dose?",
            "document_title": "Nonexistent file",
            "caller_number": "+919876543211",
        },
    )
    assert resp_miss.status_code == 404


async def test_diy_stepper_safe_and_multilingual_unsafe(
    client: AsyncClient,
    fake_llm: FakeLLM,
    auth_headers: dict[str, str],
) -> None:
    for unsafe_task in (
        "fix a gas leak near the LPG cylinder",
        "repair electrical wiring inside the breaker panel",
        "गैस लीक कैसे ठीक करें",
        "ಗ್ಯಾಸ್ ಸಿಲಿಂಡರ್ ವಾಲ್ವ್ ರಿಪೇರಿ",
        "bijli ka taar kaise jode",
    ):
        resp_unsafe = await client.post(
            "/tools/diy-stepper",
            headers=auth_headers,
            json={"task": unsafe_task},
        )
        assert resp_unsafe.status_code == 422, unsafe_task
    assert len(fake_llm.calls) == 0

    fake_llm.next_response = {
        "safe": True,
        "reason": "",
        "steps": [
            "Step 1: Turn off the water valve under the sink.",
            "2. **Wrap** the leaking thread gently with plumber tape.",
            "Turn the water back on slowly and check for drips.",
        ],
    }
    resp_ok = await client.post(
        "/tools/diy-stepper",
        headers=auth_headers,
        json={"task": "fix a leaking tap"},
    )
    assert resp_ok.status_code == 200
    body = resp_ok.json()
    assert body["total_steps"] == 3
    assert body["steps"][0] == "Turn off the water valve under the sink."
    assert body["steps"][1] == "Wrap the leaking thread gently with plumber tape."

    fake_llm.next_response = LLMError("llm_timeout")
    assert (
        await client.post(
            "/tools/diy-stepper",
            headers=auth_headers,
            json={"task": "tighten a loose chair leg"},
        )
    ).status_code == 502


async def test_hard_deadline_returns_504() -> None:
    slow_llm = FakeLLM()
    slow_llm.delay_seconds = 0.4
    slow_llm.next_response = {"safe": True, "steps": ["Wait."]}
    app = create_app(
        settings=Settings(TOOL_API_KEY="tk", ADMIN_API_KEY="ak", REQUEST_DEADLINE_SECONDS=0.1),
        store=InMemoryStore(),
        llm_client=slow_llm,
        search_client=FakeSearch(),
    )
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            resp = await ac.post(
                "/tools/diy-stepper",
                headers={"X-Tool-Key": "tk"},
                json={"task": "tighten a loose screw"},
            )
            assert resp.status_code == 504
            assert resp.json()["error"] == "tool_timeout"


async def test_on_end_ignores_missing_or_mismatched_deployment_id_and_dedupes(
    store: InMemoryStore,
) -> None:
    dispatched: list[dict[str, Any]] = []

    async def fake_dispatcher(payload: dict[str, Any]) -> None:
        dispatched.append(payload)

    app_pinned = create_app(
        settings=Settings(
            _env_file=None,
            TOOL_API_KEY="tk",
            ADMIN_API_KEY="ak",
            EXPECTED_DEPLOYMENT_ID="dep-prod",
        ),
        store=store,
        llm_client=FakeLLM(),
        search_client=FakeSearch(),
        on_end_dispatcher=fake_dispatcher,
    )
    async with app_pinned.router.lifespan_context(app_pinned):
        transport = ASGITransport(app=app_pinned)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            r_miss = await ac.post("/hooks/on-end", headers={"X-Tool-Key": "tk"}, json={})
            assert r_miss.json()["status"] == "ignored"

            r_wrong = await ac.post(
                "/hooks/on-end",
                headers={"X-Tool-Key": "tk"},
                json={"deployment_id": "dep-other"},
            )
            assert r_wrong.json()["status"] == "ignored"
            assert r_wrong.json()["reason"] == "deployment_mismatch"
            assert len(dispatched) == 0

            r_ok = await ac.post(
                "/hooks/on-end",
                headers={"X-Tool-Key": "tk"},
                json={"deployment_id": "dep-prod", "interaction_id": "i-1"},
            )
            assert r_ok.status_code == 200
            assert r_ok.json() == {"status": "accepted"}
            assert len(dispatched) == 1


async def test_on_end_dedupes_quota_and_flips_quota_exceeded(
    client: AsyncClient,
    store: InMemoryStore,
    auth_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    await store.upsert_user(
        UserProfile(phone="+919876543210", caller_name="Lakshmi", preferred_language="Kannada")
    )

    resp_ign = await client.post(
        "/hooks/on-end",
        headers=auth_headers,
        json={"caller_number": "+919876543210", "duration_seconds": 600},
    )
    assert resp_ign.status_code == 200
    assert resp_ign.json()["status"] == "ignored"
    assert await store.get_daily_usage_seconds("+919876543210", ist_date_str()) == 0.0

    payload = {
        "deployment_id": "dep-123",
        "interaction_id": "int-001",
        "caller_number": "+919876543210",
        "duration_seconds": 180,
        "primary_topic": "vault_query",
        "call_resolved": True,
        "call_summary": "Checked Dr. Rao prescription dosage.",
    }
    await client.post("/hooks/on-end", headers=auth_headers, json=payload)
    await client.post("/hooks/on-end", headers=auth_headers, json=payload)

    start1 = await client.post(
        "/hooks/on-start",
        headers=auth_headers,
        json={"caller_number": "+919876543210", "call_id": "c-check-1"},
    )
    assert start1.json()["agent_variables"]["quota_exceeded"] == "false"

    payload2 = {**payload, "interaction_id": "int-002", "duration_seconds": 150}
    await client.post("/hooks/on-end", headers=auth_headers, json=payload2)

    start2 = await client.post(
        "/hooks/on-start",
        headers=auth_headers,
        json={"caller_number": "+919876543210", "call_id": "c-check-2"},
    )
    assert start2.json()["agent_variables"]["quota_exceeded"] == "true"

    analytics = await client.get("/admin/analytics", headers=admin_headers)
    assert analytics.status_code == 200
    assert analytics.json()["count"] == 2


async def test_on_end_real_sarvam_webhook_payload(
    client: AsyncClient,
    store: InMemoryStore,
    auth_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    await store.upsert_user(
        UserProfile(
            phone="+919876543210",
            caller_name="Lakshmi",
            preferred_language="Kannada",
        )
    )

    real_payload = {
        "app_id": "app-test-123",
        "app_version": 3,
        "deployment_id": "birbal-dep-001",
        "interaction_id": "20261226/8448d531-19:10:00-0f1a2cb7",
        "user_phone_number": "+919876543210",
        "agent_phone_number": "+918044620704",
        "duration": 312.5,
        "final_agent_variables": {
            "caller_name": "Lakshmi",
            "preferred_language": "Kannada",
            "call_id": "call-real-1",
        },
        "output_agent_variables": {
            "primary_topic": "vault_query",
            "call_resolved": True,
            "call_summary": "Verified Dr. Rao Amlong 5 mg dosage.",
        },
        "interaction_transcript": [
            {"role": "agent", "en_text": "Namaskara Lakshmi!"},
            {"role": "user", "en_text": "What dose did Dr. Rao give me?"},
        ],
        "start_datetime": "2026-12-26T19:00:00Z",
        "end_datetime": "2026-12-26T19:05:12Z",
    }

    resp = await client.post("/hooks/on-end", headers=auth_headers, json=real_payload)
    assert resp.status_code == 200
    assert resp.json() == {"status": "accepted"}

    # 2026-12-26T19:05:12Z == 2026-12-27 00:35:12 IST
    assert await store.get_daily_usage_seconds("+919876543210", "2026-12-27") == 312.5

    analytics = await client.get("/admin/analytics", headers=admin_headers)
    assert analytics.status_code == 200
    rec = analytics.json()["records"][0]
    assert rec["normalized_phone"] == "+919876543210"
    assert rec["date_ist"] == "2026-12-27"
    assert rec["primary_topic"] == "vault_query"
    assert rec["call_resolved"] is True
    assert rec["call_summary"] == "Verified Dr. Rao Amlong 5 mg dosage."
    assert len(rec["transcript"]) == 2
    assert rec["variables"]["caller_name"] == "Lakshmi"

    # on-start also accepts user_phone_number and reflects today's quota_exceeded flip
    today_payload = {
        **real_payload,
        "interaction_id": "20261227/today-call-001",
        "end_datetime": f"{ist_date_str()}T06:00:00Z",
    }
    resp_today = await client.post("/hooks/on-end", headers=auth_headers, json=today_payload)
    assert resp_today.status_code == 200

    start_resp = await client.post(
        "/hooks/on-start",
        headers=auth_headers,
        json={"user_phone_number": "+919876543210", "call_id": "call-real-2"},
    )
    assert start_resp.status_code == 200
    vars_dict = start_resp.json()["agent_variables"]
    assert vars_dict["caller_name"] == "Lakshmi"
    assert vars_dict["quota_exceeded"] == "true"


async def test_on_end_hmac_signature_enforcement() -> None:
    import hashlib
    import hmac
    import time

    secret = "whsec_live_test"
    app_signed = create_app(
        settings=Settings(
            _env_file=None,
            TOOL_API_KEY="tk",
            ADMIN_API_KEY="ak",
            SARVAM_WEBHOOK_SIGNING_SECRET=secret,
            SARVAM_WEBHOOK_TOLERANCE_SECONDS=300,
        ),
        store=InMemoryStore(),
        llm_client=FakeLLM(),
        search_client=FakeSearch(),
    )
    raw_body = json.dumps({"deployment_id": "dep-hmac", "duration": 42}).encode("utf-8")
    now_ts = str(int(time.time()))
    valid_sig = "sha256=" + hmac.new(
        secret.encode("utf-8"),
        now_ts.encode("utf-8") + b"." + raw_body,
        hashlib.sha256,
    ).hexdigest()

    async with app_signed.router.lifespan_context(app_signed):
        transport = ASGITransport(app=app_signed)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            base_headers = {"X-Tool-Key": "tk", "Content-Type": "application/json"}

            # Missing signature -> 401
            r_miss = await ac.post("/hooks/on-end", headers=base_headers, content=raw_body)
            assert r_miss.status_code == 401
            assert r_miss.json()["error"] == "invalid_webhook_signature"

            # Wrong signature -> 401
            r_bad = await ac.post(
                "/hooks/on-end",
                headers={
                    **base_headers,
                    "Sarvam-Timestamp": now_ts,
                    "Sarvam-Signature": "sha256=" + "0" * 64,
                },
                content=raw_body,
            )
            assert r_bad.status_code == 401

            # Expired timestamp -> 401
            old_ts = str(int(time.time()) - 900)
            old_sig = "sha256=" + hmac.new(
                secret.encode("utf-8"),
                old_ts.encode("utf-8") + b"." + raw_body,
                hashlib.sha256,
            ).hexdigest()
            r_old = await ac.post(
                "/hooks/on-end",
                headers={
                    **base_headers,
                    "Sarvam-Timestamp": old_ts,
                    "Sarvam-Signature": old_sig,
                },
                content=raw_body,
            )
            assert r_old.status_code == 401

            # Valid signature -> 200 accepted
            r_ok = await ac.post(
                "/hooks/on-end",
                headers={
                    **base_headers,
                    "Sarvam-Timestamp": now_ts,
                    "Sarvam-Signature": valid_sig,
                },
                content=raw_body,
            )
            assert r_ok.status_code == 200
            assert r_ok.json() == {"status": "accepted"}


async def test_pure_asgi_logging_middleware_captures_call_id(
    client: AsyncClient,
    auth_headers: dict[str, str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.INFO, logger="birbal.http"):
        resp = await client.post(
            "/hooks/on-start",
            headers=auth_headers,
            json={"caller_number": "+919000000000", "call_id": "trace-xyz-99"},
        )
    assert resp.status_code == 200
    records = [json.loads(r.message) for r in caplog.records if r.name == "birbal.http"]
    assert records
    assert records[-1]["call_id"] == "trace-xyz-99"
    assert records[-1]["status_code"] == 200
    assert records[-1]["path"] == "/hooks/on-start"


async def test_admin_crud_with_tags_and_quota_reset(
    client: AsyncClient,
    admin_headers: dict[str, str],
) -> None:
    resp_u = await client.put(
        "/admin/users",
        headers=admin_headers,
        json={
            "phone": "9876543210",
            "caller_name": "Lakshmi",
            "preferred_language": "Kannada",
        },
    )
    assert resp_u.status_code == 200
    assert resp_u.json()["user"]["phone"] == "+919876543210"

    resp_d = await client.put(
        "/admin/vault",
        headers=admin_headers,
        json={
            "phone": "9876543210",
            "title": "Gas receipt",
            "content": "Paid Rs. 950 on 10 May 2025.",
            "tags": ["cylinder", "gas bill"],
        },
    )
    assert resp_d.status_code == 200
    assert resp_d.json()["document"]["tags"] == ["cylinder", "gas bill"]

    resp_get = await client.get("/admin/users/9876543210", headers=admin_headers)
    assert resp_get.status_code == 200
    assert len(resp_get.json()["vault_docs"]) == 1

    resp_del = await client.request(
        "DELETE",
        "/admin/vault",
        headers=admin_headers,
        json={"phone": "9876543210", "title": "Gas receipt"},
    )
    assert resp_del.status_code == 200

    resp_reset = await client.post(
        "/admin/quota/reset",
        headers=admin_headers,
        json={"phone": "9876543210"},
    )
    assert resp_reset.status_code == 200
    assert resp_reset.json()["reset"] is True

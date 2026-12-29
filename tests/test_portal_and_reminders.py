from __future__ import annotations

import io
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import respx
from httpx import ASGITransport, AsyncClient

from birbal_backend.app import create_app
from birbal_backend.config import Settings
from birbal_backend.models import CallAnalyticsRecord, Reminder, UserProfile
from birbal_backend.ocr import SarvamDocumentAIClient
from birbal_backend.phone import IST, mask_phone_last4
from birbal_backend.reminders import (
    compute_next_run_epoch,
    dispatch_due_reminders,
    is_in_quiet_hours,
)
from birbal_backend.sqlite_store import SqliteStore
from tests.conftest import FakeLLM, FakeSearch


class FakeOCR:
    def __init__(self, text: str) -> None:
        self.text = text

    async def extract_text(
        self,
        file_bytes: bytes,
        filename: str,
        mime_type: str,
        language: str = "en-IN",
    ) -> str:
        return self.text


async def test_portal_auth_ocr_draft_verify_and_ground_truth_gating(tmp_path: Path) -> None:
    store = SqliteStore(data_dir=str(tmp_path))
    llm = FakeLLM()
    settings = Settings(
        _env_file=None,
        TOOL_API_KEY="tk",
        ADMIN_API_KEY="ak",
        PORTAL_PASSCODE="123456",
        PORTAL_SESSION_SECRET="sess-secret",
        APP_BASE_URL="http://test",
    )
    app = create_app(
        settings=settings,
        store=store,
        llm_client=llm,
        search_client=FakeSearch(),
        ocr_client=FakeOCR("Patient: Lakshmi. Tab Amlong 5 mg once daily after breakfast."),
    )
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            # Portal HTML served cleanly
            r_html = await ac.get("/")
            assert r_html.status_code == 200
            assert "Birbal Caretaker Portal" in r_html.text

            # Unauthenticated portal API -> 401
            assert (await ac.get("/portal/overview")).status_code == 401

            # Wrong passcode -> 401
            assert (
                await ac.post("/portal/auth/login", json={"passcode": "000000"})
            ).status_code == 401

            # Correct passcode sets signed session cookie
            r_login = await ac.post("/portal/auth/login", json={"passcode": "123456"})
            assert r_login.status_code == 200
            assert "birbal_session" in ac.cookies

            # Add elder
            r_elder = await ac.put(
                "/portal/elders",
                json={
                    "caller_name": "Lakshmi",
                    "phone": "9876543210",
                    "preferred_language": "Kannada",
                },
            )
            assert r_elder.status_code == 200

            # Upload prescription photo -> creates DRAFT
            llm.next_response = {
                "title": "Prescription from Dr. Rao",
                "tags": ["BP", "Amlong"],
                "cleaned_text": "Patient: Lakshmi. Tab Amlong 5 mg once daily after breakfast.",
                "suggested_reminders": [
                    {
                        "title": "Morning Amlong",
                        "message": "Please take Tab Amlong 5 mg after breakfast.",
                        "time_ist": "08:30",
                        "recurrence": "daily",
                    }
                ],
            }
            r_up = await ac.post(
                "/portal/documents/upload",
                data={"phone": "+919876543210", "language": "en-IN"},
                files={"file": ("rx.png", b"\x89PNG\r\n\x1a\nfakedata", "image/png")},
            )
            assert r_up.status_code == 200
            doc = r_up.json()["document"]
            assert doc["status"] == "draft"
            assert doc["source_file_id"].startswith("f_")
            assert len(doc["suggested_reminders"]) == 1

            # Preview uploaded original file works
            r_file = await ac.get(r_up.json()["preview_url"])
            assert r_file.status_code == 200
            assert r_file.content.startswith(b"\x89PNG")

            # CRITICAL: draft doc MUST NOT appear in on-start or vault-query!
            r_start_draft = await ac.post(
                "/hooks/on-start",
                headers={"X-Tool-Key": "tk"},
                json={"caller_number": "+919876543210", "call_id": "c-draft"},
            )
            assert r_start_draft.json()["agent_variables"]["vault_doc_titles"] == ""
            r_vq_draft = await ac.post(
                "/tools/vault-query",
                headers={"X-Tool-Key": "tk"},
                json={
                    "question": "What dose?",
                    "document_title": "Prescription from Dr. Rao",
                    "caller_number": "+919876543210",
                },
            )
            assert r_vq_draft.status_code == 404

            # Verify doc -> becomes ground truth
            r_ver = await ac.post(
                f"/portal/documents/{doc['doc_id']}/verify",
                json={
                    "title": "Prescription from Dr. Rao",
                    "content": "Patient: Lakshmi. Tab Amlong 5 mg once daily after breakfast.",
                    "tags": ["BP", "Amlong"],
                },
            )
            assert r_ver.status_code == 200
            assert r_ver.json()["document"]["status"] == "verified"

            # Now visible to on-start & vault-query & test-query
            r_start_ok = await ac.post(
                "/hooks/on-start",
                headers={"X-Tool-Key": "tk"},
                json={"caller_number": "+919876543210", "call_id": "c-live"},
            )
            titles = r_start_ok.json()["agent_variables"]["vault_doc_titles"]
            assert "Prescription from Dr. Rao" in titles

            llm.next_response = {
                "found": True,
                "answer": "The document says: Tab Amlong 5 mg once daily after breakfast.",
            }
            r_test = await ac.post(
                f"/portal/documents/{doc['doc_id']}/test-query",
                json={"question": "What dose?"},
            )
            assert r_test.status_code == 200
            assert "5 mg" in r_test.json()["answer"]

            # Logout clears cookie
            await ac.post("/portal/auth/logout")
            assert (await ac.get("/portal/overview")).status_code == 401


@respx.mock
async def test_sarvam_doc_ai_zip_fallback_and_plain_text() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("page_1.md", "Tab Ecosprin 75 mg once daily.")
    zip_bytes = buf.getvalue()

    respx.post("https://api.sarvam.ai/doc-ai/v1/job/parse").mock(
        return_value=httpx.Response(200, json={"job_id": "job-123"})
    )
    respx.get("https://api.sarvam.ai/doc-ai/v1/job/job-123/status").mock(
        return_value=httpx.Response(200, json={"status": "completed"})
    )
    respx.get("https://api.sarvam.ai/doc-ai/v1/job/job-123/results").mock(
        return_value=httpx.Response(404)
    )
    respx.get("https://api.sarvam.ai/doc-ai/v1/job/job-123/download-url").mock(
        return_value=httpx.Response(200, json={"url": "https://files.example/out.zip"})
    )
    respx.get("https://files.example/out.zip").mock(
        return_value=httpx.Response(200, content=zip_bytes)
    )

    settings = Settings(SARVAM_API_KEY="sk-test", OCR_POLL_TIMEOUT_SECONDS=10.0)
    async with httpx.AsyncClient() as http:
        client = SarvamDocumentAIClient(http, settings)
        txt = await client.extract_text(b"fake-pdf", "rx.pdf", "application/pdf")
        assert txt == "Tab Ecosprin 75 mg once daily."
        plain = await client.extract_text(b"Hello notes", "note.txt", "text/plain")
        assert plain == "Hello notes"


async def test_reminder_dispatch_idempotency_retry_missed_and_quota_exempt(
    tmp_path: Path,
) -> None:
    store = SqliteStore(data_dir=str(tmp_path))
    await store.upsert_user(
        UserProfile(
            phone="+919876543210",
            caller_name="Lakshmi",
            preferred_language="Kannada",
            quiet_start_ist="22:00",
            quiet_end_ist="07:00",
        )
    )
    dialed: list[dict[str, Any]] = []

    async def fake_outbound(payload: dict[str, Any]) -> dict[str, Any]:
        dialed.append(payload)
        return {"attempt_id": f"att_{len(dialed)}"}

    settings = Settings(
        _env_file=None,
        TOOL_API_KEY="tk",
        ADMIN_API_KEY="ak",
        EXPECTED_DEPLOYMENT_ID="dep-test-123",
        SARVAM_WEBHOOK_ID="wh-test-123",
        SARVAM_APP_ID="app-inbound-1",
        SARVAM_OUTBOUND_APP_ID="app-reminder-1",
        APP_BASE_URL="https://birbal.example.modal.run",
    )

    # Quiet hours check
    assert is_in_quiet_hours(datetime(2026, 12, 27, 23, 30, tzinfo=IST))
    assert not is_in_quiet_hours(datetime(2026, 12, 27, 9, 0, tzinfo=IST))

    # Due daily reminder (dynamic timestamp so retry +15 min never collides with tomorrow)
    due_dt = datetime.now(tz=IST).replace(second=0, microsecond=0)
    today_str = due_dt.strftime("%Y-%m-%d")
    rem = Reminder(
        reminder_id="rem_bp",
        phone="+919876543210",
        title="Morning BP tablet",
        message="Please take Tab Amlong 5 mg after breakfast.",
        recurrence="daily",
        time_ist=due_dt.strftime("%H:%M"),
        next_run_at_epoch=due_dt.timestamp(),
        allow_quiet_hours=True,
    )
    await store.upsert_reminder(rem)

    # Dispatch once
    stats1 = await dispatch_due_reminders(store, fake_outbound, settings, now_dt=due_dt)
    assert stats1["dialed"] == 1
    assert len(dialed) == 1
    assert dialed[0]["app_config"]["app_id"] == "app-reminder-1"
    assert dialed[0]["user_config"] == {"user_phone_number": "+919876543210"}
    assert "webhook_id" not in dialed[0]["webhook_config"]
    cb_url = dialed[0]["webhook_config"]["url"]
    assert cb_url.startswith("https://birbal.example.modal.run/hooks/outbound-end?occ=")
    parsed_cb = parse_qs(urlparse(cb_url).query)
    occ_id = parsed_cb["occ"][0]
    occ_sig = parsed_cb["sig"][0]

    # Re-run dispatch immediately -> must NOT double-dial
    stats2 = await dispatch_due_reminders(store, fake_outbound, settings, now_dt=due_dt)
    assert stats2["dialed"] == 0
    assert len(dialed) == 1

    app = create_app(
        settings=settings,
        store=store,
        llm_client=FakeLLM(),
        search_client=FakeSearch(),
        outbound_caller=fake_outbound,
    )
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            # While occurrence is 'dialed', /hooks/on-start injects reminder context
            r_start_rem = await ac.post(
                "/hooks/on-start",
                headers={"X-Tool-Key": "tk"},
                json={"caller_number": "+919876543210", "call_id": "call-rem-1"},
            )
            assert r_start_rem.status_code == 200
            rem_vars = r_start_rem.json()["agent_variables"]
            assert rem_vars["call_purpose"] == "reminder"
            assert rem_vars["reminder_title"] == "Morning BP tablet"
            assert rem_vars["reminder_message"] == "Please take Tab Amlong 5 mg after breakfast."
            assert rem_vars["occurrence_id"] == occ_id
            assert rem_vars["quota_exceeded"] == "false"
            assert "Lakshmi" in rem_vars["opening_greeting"]
            assert "Tab Amlong 5 mg" in rem_vars["opening_greeting"]

            # Inline outbound callback rejects invalid HMAC signature
            r_bad_sig = await ac.post(
                f"/hooks/outbound-end?occ={occ_id}&sig=bad",
                json={"duration": 0},
            )
            assert r_bad_sig.status_code == 401

            # Simulate unanswered outbound callback via signed /hooks/outbound-end
            r_unans = await ac.post(
                f"/hooks/outbound-end?occ={occ_id}&sig={occ_sig}",
                json={
                    "deployment_id": "outbound-attempt",
                    "interaction_id": "int-out-1",
                    "user_phone_number": "+919876543210",
                    "duration": 0,
                    "connectivity_status": "no_answer",
                },
            )
            assert r_unans.status_code == 200
            assert r_unans.json()["status"] == "accepted"

            occ_after = await store.get_occurrence(occ_id)
            assert occ_after is not None
            assert occ_after.status == "retry_scheduled"
            assert occ_after.retry_at_epoch is not None

            # Advance past 15-min retry window -> dials 2nd attempt
            retry_dt = datetime.fromtimestamp(occ_after.retry_at_epoch + 10, tz=IST)
            stats_retry = await dispatch_due_reminders(
                store, fake_outbound, settings, now_dt=retry_dt
            )
            assert stats_retry["retried"] == 1
            assert len(dialed) == 2

            # Second attempt answered (65s) -> marked answered, MUST NOT consume inbound chat quota
            r_ans = await ac.post(
                f"/hooks/outbound-end?occ={occ_id}&sig={occ_sig}",
                json={
                    "deployment_id": "outbound-attempt",
                    "interaction_id": "int-out-2",
                    "user_phone_number": "+919876543210",
                    "duration": 65,
                    "connectivity_status": "connected",
                },
            )
            assert r_ans.status_code == 200
            occ_final = await store.get_occurrence(occ_id)
            assert occ_final is not None and occ_final.status == "answered"
            assert await store.get_daily_usage_seconds("+919876543210", today_str) == 0.0

            # Subsequent /hooks/on-start returns normal 6-key inbound dict without call_purpose
            r_start_norm = await ac.post(
                "/hooks/on-start",
                headers={"X-Tool-Key": "tk"},
                json={"caller_number": "+919876543210", "call_id": "call-in-1"},
            )
            assert r_start_norm.status_code == 200
            norm_vars = r_start_norm.json()["agent_variables"]
            assert "call_purpose" not in norm_vars
            assert set(norm_vars.keys()) == {
                "caller_number",
                "call_id",
                "caller_name",
                "preferred_language",
                "vault_doc_titles",
                "quota_exceeded",
            }

            # Stray non-matching inbound webhook still ignored
            r_stray = await ac.post(
                "/hooks/on-end",
                headers={"X-Tool-Key": "tk"},
                json={"deployment_id": "stray-test-dep", "duration": 999},
            )
            assert r_stray.json() == {"status": "ignored", "reason": "deployment_mismatch"}


async def test_elder_voice_schedule_reminder_tool(tmp_path: Path) -> None:
    store = SqliteStore(data_dir=str(tmp_path))
    llm = FakeLLM()
    settings = Settings(
        _env_file=None,
        TOOL_API_KEY="tk",
        ADMIN_API_KEY="ak",
        PORTAL_PASSCODE="123456",
    )
    app = create_app(
        settings=settings,
        store=store,
        llm_client=llm,
        search_client=FakeSearch(),
    )

    future_ts = compute_next_run_epoch("daily", "20:30")
    assert future_ts is not None

    llm.next_response = {
        "valid": True,
        "title": "Night tablet",
        "message": "Please take Tab Ecosprin 75 mg after dinner.",
        "recurrence": "daily",
        "time_ist": "20:30",
        "once_date_ist": "",
        "days_of_week": [],
        "confirmation_spoken": "Done, I will call you every day at 8:30 PM for Tab Ecosprin 75 mg.",
    }
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            r = await ac.post(
                "/tools/schedule-reminder",
                headers={"X-Tool-Key": "tk"},
                json={
                    "reminder_text": "take Tab Ecosprin 75 mg after dinner",
                    "when_text": "every night at 8:30 pm",
                    "caller_number": "+919876543210",
                },
            )
            assert r.status_code == 200
            body = r.json()
            assert "8:30 PM" in body["answer"]
            assert body["confirmation"] == body["answer"]

            rems = await store.list_reminders("+919876543210")
            assert len(rems) == 1
            assert rems[0].created_by == "elder_voice"
            assert rems[0].time_ist == "20:30"


async def test_on_start_prepends_tablet_title_when_omitted_from_message(tmp_path: Path) -> None:
    from birbal_backend.models import ReminderOccurrence

    store = SqliteStore(data_dir=str(tmp_path))
    await store.upsert_user(
        UserProfile(
            phone="+919876543210",
            caller_name="Rashmi",
            preferred_language="Kannada",
        )
    )
    rem = Reminder(
        reminder_id="rem_dolo",
        phone="+919876543210",
        title="Dolo 650 Night",
        message="Take 1 tablet at night after food for fever",
        recurrence="daily",
        time_ist="21:00",
    )
    await store.upsert_reminder(rem)
    await store.create_occurrence_if_absent(
        ReminderOccurrence(
            occurrence_id="rem_dolo:manual:1",
            reminder_id="rem_dolo",
            phone="+919876543210",
            scheduled_for_ist="2026-12-29 21:00 IST (manual)",
            status="dialed",
        )
    )
    settings = Settings(_env_file=None, TOOL_API_KEY="tk", ADMIN_API_KEY="ak")
    app = create_app(
        settings=settings,
        store=store,
        llm_client=FakeLLM(),
        search_client=FakeSearch(),
    )
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            r = await ac.post(
                "/hooks/on-start",
                headers={"X-Tool-Key": "tk"},
                json={"caller_number": "+919876543210", "call_id": "call-dolo-1"},
            )
            assert r.status_code == 200
            av = r.json()["agent_variables"]
            assert av["reminder_message"] == (
                "Dolo 650 Night: Take 1 tablet at night after food for fever"
            )
            assert "Dolo 650 Night" in av["opening_greeting"]
            assert av["opening_greeting"].endswith("fever. Have you taken your tablets?")


async def test_portal_analytics_masks_phone_last4_and_clear_analytics(tmp_path: Path) -> None:
    assert mask_phone_last4("+919876543210") == "••••••••3210"
    assert mask_phone_last4("1234") == "1234"
    assert mask_phone_last4("") == ""

    store = SqliteStore(data_dir=str(tmp_path))
    await store.save_analytics(
        CallAnalyticsRecord(
            dedupe_id="call-mask-1",
            deployment_id="dep-test-1",
            caller_number="+919876543210",
            normalized_phone="+919876543210",
            date_ist="2026-12-29",
            duration_seconds=42.0,
            primary_topic="vault_query",
            call_resolved=True,
            call_summary="Answered dosage question.",
            variables={"caller_number": "+919876543210"},
        )
    )

    settings = Settings(
        _env_file=None,
        TOOL_API_KEY="tk",
        ADMIN_API_KEY="ak",
        PORTAL_PASSCODE="123456",
    )
    app = create_app(
        settings=settings,
        store=store,
        llm_client=FakeLLM(),
        search_client=FakeSearch(),
    )
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            r_get = await ac.get("/portal/analytics", headers={"X-Admin-Key": "ak"})
            assert r_get.status_code == 200
            body_text = r_get.text
            assert "987654" not in body_text
            data = r_get.json()
            assert data["count"] == 1
            rec = data["records"][0]
            assert rec["normalized_phone"] == "••••••••3210"
            assert rec["caller_number"] == "••••••••3210"
            assert rec["variables"]["caller_number"] == "••••••••3210"

            r_del = await ac.delete("/admin/analytics", headers={"X-Admin-Key": "ak"})
            assert r_del.status_code == 200
            assert r_del.json() == {"deleted_count": 1}

            r_after = await ac.get("/portal/analytics", headers={"X-Admin-Key": "ak"})
            assert r_after.status_code == 200
            assert r_after.json() == {"count": 0, "records": []}

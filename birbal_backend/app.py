from __future__ import annotations

import hmac
import logging
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from fastapi import (
    BackgroundTasks,
    Cookie,
    Depends,
    FastAPI,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse

from birbal_backend.config import Settings
from birbal_backend.llm import SarvamLLMClient
from birbal_backend.logging_middleware import StructuredRequestLoggingMiddleware
from birbal_backend.models import (
    AnswerResponse,
    CreateReminderRequest,
    DeleteVaultDocRequest,
    DiyStepperResponse,
    HealthResponse,
    OnStartResponse,
    PortalLoginRequest,
    Reminder,
    ResetQuotaRequest,
    ScheduleReminderResponse,
    TestVaultQueryRequest,
    UpdateReminderRequest,
    UpsertUserRequest,
    UpsertVaultDocRequest,
    UserProfile,
    VaultDocument,
    VerifyDocumentRequest,
)
from birbal_backend.ocr import OCRError, SarvamDocumentAIClient, analyze_document_for_vault
from birbal_backend.phone import ist_date_str, mask_phone_last4, normalize_phone
from birbal_backend.portal_auth import (
    SESSION_COOKIE_NAME,
    SESSION_TTL_SECONDS,
    create_session_token,
    derive_session_secret,
    verify_session_token,
)
from birbal_backend.reminders import (
    OutboundCallerFn,
    compute_next_run_epoch,
    dispatch_due_reminders,
    format_ist_epoch,
    handle_schedule_reminder_voice,
    trigger_single_reminder_now,
    verify_outbound_occurrence,
)
from birbal_backend.safety import verify_sarvam_webhook_signature
from birbal_backend.search import WebSearchClient
from birbal_backend.services import (
    LLMProtocol,
    SearchProtocol,
    ToolFailureError,
    handle_diy_stepper,
    handle_on_start,
    handle_vault_query,
    handle_web_lookup,
    process_on_end_background,
)
from birbal_backend.sqlite_store import SqliteStore
from birbal_backend.storage import Store

logger = logging.getLogger("birbal.app")

OnEndDispatcher = Callable[[dict[str, Any]], Awaitable[Any]]
_WEB_INDEX_PATH = Path(__file__).parent / "web" / "index.html"


def _configure_logging() -> None:
    root = logging.getLogger()
    if not root.handlers:
        logging.basicConfig(level=logging.INFO, format="%(message)s")
    else:
        logging.getLogger("birbal").setLevel(logging.INFO)


async def _read_json_dict(request: Request) -> dict[str, Any]:
    try:
        body = await request.json()
    except Exception:
        return {}
    if not isinstance(body, dict):
        return {}
    call_id = body.get("call_id")
    interaction_id = body.get("interaction_id")
    if call_id:
        request.state.call_id = str(call_id).strip()
    if interaction_id:
        request.state.interaction_id = str(interaction_id).strip()
    return body


def _serialize_reminder(rem: Reminder) -> dict[str, Any]:
    data = rem.model_dump()
    data["next_run_ist"] = format_ist_epoch(rem.next_run_at_epoch)
    return data


def _mask_analytics_record(record: Any) -> dict[str, Any]:
    data = record.model_dump()
    if data.get("normalized_phone"):
        data["normalized_phone"] = mask_phone_last4(str(data["normalized_phone"]))
    if data.get("caller_number"):
        data["caller_number"] = mask_phone_last4(str(data["caller_number"]))
    if isinstance(data.get("variables"), dict):
        masked_vars = dict(data["variables"])
        for key in ("caller_number", "user_phone_number", "phone"):
            if masked_vars.get(key):
                masked_vars[key] = mask_phone_last4(str(masked_vars[key]))
        data["variables"] = masked_vars
    return data


def create_app(
    settings: Settings | None = None,
    store: Store | None = None,
    llm_client: LLMProtocol | None = None,
    search_client: SearchProtocol | None = None,
    ocr_client: Any = None,
    outbound_caller: OutboundCallerFn | None = None,
    on_end_dispatcher: OnEndDispatcher | None = None,
) -> FastAPI:
    _configure_logging()
    app_settings = settings or Settings()
    app_store: Store = store or SqliteStore(data_dir=app_settings.data_dir)
    session_secret = derive_session_secret(
        app_settings.portal_session_secret,
        app_settings.admin_api_key,
        app_settings.portal_passcode,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        limits = httpx.Limits(max_keepalive_connections=20, max_connections=50)
        async with httpx.AsyncClient(limits=limits) as http_client:
            app.state.http_client = http_client
            app.state.llm_client = llm_client or SarvamLLMClient(http_client, app_settings)
            app.state.search_client = search_client or WebSearchClient(http_client, app_settings)
            app.state.ocr_client = ocr_client or SarvamDocumentAIClient(http_client, app_settings)
            app.state.outbound_caller = outbound_caller
            yield

    app = FastAPI(title="Birbal Caretaker & Voice Backend", version="0.3.0", lifespan=lifespan)
    app.add_middleware(StructuredRequestLoggingMiddleware)

    def require_tool_key(
        x_tool_key: str | None = Header(default=None, alias="X-Tool-Key"),
    ) -> None:
        expected = app_settings.tool_api_key.strip()
        if not expected or not x_tool_key or not hmac.compare_digest(x_tool_key, expected):
            raise HTTPException(status_code=401, detail="unauthorized")

    def require_admin_key(
        x_admin_key: str | None = Header(default=None, alias="X-Admin-Key"),
    ) -> None:
        expected = app_settings.admin_api_key.strip()
        if not expected or not x_admin_key or not hmac.compare_digest(x_admin_key, expected):
            raise HTTPException(status_code=401, detail="unauthorized")

    def require_portal_auth(
        x_admin_key: str | None = Header(default=None, alias="X-Admin-Key"),
        birbal_session: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
    ) -> None:
        admin_expected = app_settings.admin_api_key.strip()
        if admin_expected and x_admin_key and hmac.compare_digest(x_admin_key, admin_expected):
            return
        if verify_session_token(birbal_session, session_secret):
            return
        raise HTTPException(status_code=401, detail="unauthorized")

    @app.exception_handler(ToolFailureError)
    async def tool_failure_handler(_request: Request, exc: ToolFailureError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": exc.error, "detail": exc.detail},
        )

    @app.exception_handler(HTTPException)
    async def http_exception_handler(_request: Request, exc: HTTPException) -> JSONResponse:
        error_code = "unauthorized" if exc.status_code == 401 else "http_error"
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": error_code, "detail": str(exc.detail)},
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        _request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={"error": "validation_error", "detail": str(exc.errors()[:3])},
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
        logger.error("unhandled_error type=%s", type(exc).__name__)
        return JSONResponse(
            status_code=500,
            content={"error": "internal_error", "detail": "Internal server error."},
        )

    # --- Caretaker Web App (Self-contained SPA) ---
    def _serve_portal_html() -> HTMLResponse:
        if not _WEB_INDEX_PATH.exists():
            return HTMLResponse("<h1>Portal UI missing</h1>", status_code=500)
        return HTMLResponse(_WEB_INDEX_PATH.read_text(encoding="utf-8"))

    @app.get("/", response_class=HTMLResponse)
    async def portal_root() -> HTMLResponse:
        return _serve_portal_html()

    @app.get("/portal", response_class=HTMLResponse)
    async def portal_page() -> HTMLResponse:
        return _serve_portal_html()

    # --- Health ---
    @app.get("/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        return HealthResponse(status="ok")

    # --- Sarvam Voice Agent Endpoints (X-Tool-Key) ---
    @app.post(
        "/hooks/on-start",
        response_model=OnStartResponse,
        dependencies=[Depends(require_tool_key)],
    )
    async def on_start(request: Request) -> OnStartResponse:
        payload = await _read_json_dict(request)
        return await handle_on_start(payload, app_store, app_settings)

    @app.post(
        "/tools/web-lookup",
        response_model=AnswerResponse,
        dependencies=[Depends(require_tool_key)],
    )
    async def web_lookup(request: Request) -> AnswerResponse:
        payload = await _read_json_dict(request)
        return await handle_web_lookup(
            payload,
            request.app.state.search_client,
            request.app.state.llm_client,
            store=app_store,
            settings=app_settings,
        )

    @app.post(
        "/tools/vault-query",
        response_model=AnswerResponse,
        dependencies=[Depends(require_tool_key)],
    )
    async def vault_query(request: Request) -> AnswerResponse:
        payload = await _read_json_dict(request)
        return await handle_vault_query(
            payload,
            app_store,
            request.app.state.llm_client,
            settings=app_settings,
        )

    @app.post(
        "/tools/diy-stepper",
        response_model=DiyStepperResponse,
        dependencies=[Depends(require_tool_key)],
    )
    async def diy_stepper(request: Request) -> DiyStepperResponse:
        payload = await _read_json_dict(request)
        return await handle_diy_stepper(
            payload,
            request.app.state.llm_client,
            settings=app_settings,
        )

    @app.post(
        "/tools/schedule-reminder",
        response_model=ScheduleReminderResponse,
        dependencies=[Depends(require_tool_key)],
    )
    async def schedule_reminder_voice(request: Request) -> ScheduleReminderResponse:
        payload = await _read_json_dict(request)
        return await handle_schedule_reminder_voice(
            payload,
            app_store,
            request.app.state.llm_client,
            settings=app_settings,
        )

    @app.post(
        "/hooks/on-end",
        dependencies=[Depends(require_tool_key)],
    )
    async def on_end(
        request: Request,
        background_tasks: BackgroundTasks,
        sarvam_signature: str | None = Header(default=None, alias="Sarvam-Signature"),
        sarvam_timestamp: str | None = Header(default=None, alias="Sarvam-Timestamp"),
    ) -> dict[str, str]:
        raw_body = await request.body()
        signing_secret = app_settings.sarvam_webhook_signing_secret.strip()
        if signing_secret and not verify_sarvam_webhook_signature(
            raw_body=raw_body,
            signature_header=sarvam_signature,
            timestamp_header=sarvam_timestamp,
            signing_secret=signing_secret,
            tolerance_seconds=app_settings.sarvam_webhook_tolerance_seconds,
        ):
            raise ToolFailureError(
                401,
                "invalid_webhook_signature",
                "Invalid or expired Sarvam webhook signature.",
            )

        payload = await _read_json_dict(request)
        deployment_id = str(payload.get("deployment_id") or "").strip()
        meta = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
        final_vars = (
            payload.get("final_agent_variables")
            if isinstance(payload.get("final_agent_variables"), dict)
            else {}
        )
        is_outbound_callback = bool(
            meta.get("occurrence_id")
            or meta.get("reminder_id")
            or final_vars.get("occurrence_id")
        )

        if not deployment_id and not is_outbound_callback:
            return {"status": "ignored", "reason": "missing_deployment_id"}

        expected_dep = app_settings.expected_deployment_id.strip()
        if expected_dep and deployment_id != expected_dep and not is_outbound_callback:
            return {"status": "ignored", "reason": "deployment_mismatch"}

        if on_end_dispatcher is not None:
            try:
                await on_end_dispatcher(payload)
                return {"status": "accepted"}
            except Exception as exc:
                logger.warning("on_end_dispatcher_fallback error=%s", type(exc).__name__)

        background_tasks.add_task(process_on_end_background, payload, app_store)
        return {"status": "accepted"}

    @app.post("/hooks/outbound-end")
    async def outbound_end(
        request: Request,
        background_tasks: BackgroundTasks,
        occ: str = Query(default=""),
        sig: str = Query(default=""),
    ) -> dict[str, str]:
        if not verify_outbound_occurrence(occ, sig, app_settings.tool_api_key):
            raise ToolFailureError(
                401,
                "invalid_outbound_signature",
                "Invalid outbound callback signature.",
            )

        payload = await _read_json_dict(request)
        meta = payload.get("metadata")
        if not isinstance(meta, dict):
            meta = {}
            payload["metadata"] = meta
        meta.setdefault("occurrence_id", occ)
        meta.setdefault("call_purpose", "reminder")

        if on_end_dispatcher is not None:
            try:
                await on_end_dispatcher(payload)
                return {"status": "accepted"}
            except Exception as exc:
                logger.warning("outbound_end_dispatcher_fallback error=%s", type(exc).__name__)

        background_tasks.add_task(process_on_end_background, payload, app_store)
        return {"status": "accepted"}

    # --- Caretaker Portal Auth ---
    @app.post("/portal/auth/login")
    async def portal_login(req: PortalLoginRequest, response: Response) -> dict[str, Any]:
        expected = app_settings.portal_passcode.strip()
        if not expected or not hmac.compare_digest(req.passcode.strip(), expected):
            raise HTTPException(status_code=401, detail="invalid_passcode")
        token = create_session_token(session_secret)
        response.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=token,
            max_age=SESSION_TTL_SECONDS,
            httponly=True,
            samesite="lax",
            secure=app_settings.app_base_url.startswith("https://"),
            path="/",
        )
        return {"authenticated": True}

    @app.post("/portal/auth/logout")
    async def portal_logout(response: Response) -> dict[str, Any]:
        response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
        return {"authenticated": False}

    @app.get("/portal/auth/me")
    async def portal_me(
        x_admin_key: str | None = Header(default=None, alias="X-Admin-Key"),
        birbal_session: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
    ) -> dict[str, Any]:
        admin_expected = app_settings.admin_api_key.strip()
        authed = bool(
            (admin_expected and x_admin_key and hmac.compare_digest(x_admin_key, admin_expected))
            or verify_session_token(birbal_session, session_secret)
        )
        return {
            "authenticated": authed,
            "outbound_configured": outbound_caller is not None,
        }

    # --- Caretaker Portal API (Cookie OR X-Admin-Key) ---
    @app.get("/portal/overview", dependencies=[Depends(require_portal_auth)])
    async def portal_overview() -> dict[str, Any]:
        today_ist = ist_date_str()
        users = await app_store.list_users()
        all_docs = await app_store.list_vault_docs(include_drafts=True)
        all_rems = await app_store.list_reminders()
        recent_calls = await app_store.list_analytics(limit=100)

        elders = []
        for u in users:
            u_docs = [d for d in all_docs if d.phone == u.phone]
            u_rems = [r for r in all_rems if r.phone == u.phone and r.active]
            u_rems.sort(key=lambda r: r.next_run_at_epoch or float("inf"))
            u_calls = [c for c in recent_calls if c.normalized_phone == u.phone]
            used_sec = await app_store.get_daily_usage_seconds(u.phone, today_ist)
            limit_min = (
                u.daily_quota_minutes_override
                if u.daily_quota_minutes_override is not None
                else app_settings.daily_quota_minutes
            )
            elders.append(
                {
                    "user": u.model_dump(),
                    "used_seconds_today": round(used_sec, 1),
                    "quota_limit_minutes": limit_min,
                    "verified_docs": sum(1 for d in u_docs if d.status == "verified"),
                    "draft_docs": sum(1 for d in u_docs if d.status == "draft"),
                    "active_reminders": len(u_rems),
                    "next_reminder": _serialize_reminder(u_rems[0]) if u_rems else None,
                    "last_call": (
                        {
                            "date_ist": u_calls[0].date_ist,
                            "primary_topic": u_calls[0].primary_topic,
                            "call_summary": u_calls[0].call_summary,
                            "duration_seconds": u_calls[0].duration_seconds,
                            "call_resolved": u_calls[0].call_resolved,
                        }
                        if u_calls
                        else None
                    ),
                }
            )
        return {
            "date_ist": today_ist,
            "outbound_configured": outbound_caller is not None,
            "elders": elders,
        }

    @app.put("/portal/elders", dependencies=[Depends(require_portal_auth)])
    async def portal_upsert_elder(req: UpsertUserRequest) -> dict[str, Any]:
        profile = UserProfile(
            phone=normalize_phone(req.phone),
            caller_name=req.caller_name.strip(),
            preferred_language=req.preferred_language.strip(),
            daily_quota_minutes_override=req.daily_quota_minutes_override,
            quiet_start_ist=req.quiet_start_ist.strip() or "22:00",
            quiet_end_ist=req.quiet_end_ist.strip() or "07:00",
        )
        stored = await app_store.upsert_user(profile)
        return {"user": stored.model_dump()}

    @app.delete("/portal/elders/{phone}", dependencies=[Depends(require_portal_auth)])
    async def portal_delete_elder(phone: str) -> dict[str, Any]:
        deleted = await app_store.delete_user(phone)
        if not deleted:
            raise HTTPException(status_code=404, detail="user_not_found")
        return {"deleted": True}

    @app.post("/portal/elders/{phone}/quota/reset", dependencies=[Depends(require_portal_auth)])
    async def portal_reset_elder_quota(phone: str) -> dict[str, Any]:
        today_ist = ist_date_str()
        norm = normalize_phone(phone)
        await app_store.reset_daily_usage(norm, today_ist)
        return {"reset": True, "phone": norm, "date_ist": today_ist}

    @app.get("/portal/documents", dependencies=[Depends(require_portal_auth)])
    async def portal_list_documents(phone: str | None = Query(default=None)) -> dict[str, Any]:
        docs = await app_store.list_vault_docs(phone=phone or None, include_drafts=True)
        return {"documents": [d.model_dump() for d in docs]}

    @app.post("/portal/documents/upload", dependencies=[Depends(require_portal_auth)])
    async def portal_upload_document(
        request: Request,
        phone: str = Form(...),
        title: str = Form(default=""),
        text_content: str = Form(default=""),
        language: str = Form(default="en-IN"),
        file: UploadFile | None = File(default=None),
    ) -> dict[str, Any]:
        norm_phone = normalize_phone(phone)
        if not norm_phone:
            raise ToolFailureError(400, "missing_phone", "Elder phone number is required.")

        source_file_id = ""
        source_filename = ""
        source_mime = ""
        raw_text = text_content.strip()

        if file is not None and file.filename:
            data = await file.read()
            source_filename = file.filename
            source_mime = file.content_type or "application/octet-stream"
            source_file_id = await app_store.save_upload_file(data, source_filename, source_mime)
            try:
                raw_text = await request.app.state.ocr_client.extract_text(
                    data, source_filename, source_mime, language=language
                )
            except OCRError as exc:
                raise ToolFailureError(422, "ocr_failed", str(exc)) from exc

        if not raw_text:
            raise ToolFailureError(400, "empty_document", "Upload a file or paste document text.")

        analysis = await analyze_document_for_vault(
            raw_text=raw_text,
            filename=source_filename,
            llm_client=request.app.state.llm_client,
        )
        doc = VaultDocument(
            phone=norm_phone,
            title=title.strip() or analysis["title"],
            content=analysis["cleaned_text"],
            tags=analysis["tags"],
            status="draft",
            source_file_id=source_file_id,
            source_filename=source_filename,
            source_mime=source_mime,
            ocr_raw_text=raw_text,
            suggested_reminders=analysis["suggested_reminders"],
        )
        stored = await app_store.upsert_vault_doc(doc)
        return {
            "document": stored.model_dump(),
            "preview_url": f"/portal/files/{source_file_id}" if source_file_id else "",
        }

    @app.post("/portal/documents/{doc_id}/verify", dependencies=[Depends(require_portal_auth)])
    async def portal_verify_document(
        doc_id: str,
        req: VerifyDocumentRequest,
    ) -> dict[str, Any]:
        doc = await app_store.get_vault_doc_by_id(doc_id)
        if not doc:
            raise HTTPException(status_code=404, detail="document_not_found")
        updated = doc.model_copy(
            update={
                "title": req.title.strip() or doc.title,
                "content": req.content.strip(),
                "tags": [t.strip() for t in req.tags if t.strip()],
                "status": "verified",
                "verified_by": req.verified_by.strip() or "caretaker",
                "verified_at": datetime.now(tz=UTC).isoformat(),
                "updated_at": datetime.now(tz=UTC).isoformat(),
            }
        )
        if not updated.content:
            raise ToolFailureError(400, "empty_content", "Document text cannot be empty.")
        stored = await app_store.upsert_vault_doc(updated)
        return {"document": stored.model_dump()}

    @app.post("/portal/documents/{doc_id}/test-query", dependencies=[Depends(require_portal_auth)])
    async def portal_test_document_query(
        doc_id: str,
        req: TestVaultQueryRequest,
        request: Request,
    ) -> AnswerResponse:
        doc = await app_store.get_vault_doc_by_id(doc_id)
        if not doc:
            raise HTTPException(status_code=404, detail="document_not_found")
        if doc.status != "verified":
            raise ToolFailureError(
                409,
                "document_not_verified",
                "Approve this document as ground truth before testing Birbal.",
            )
        return await handle_vault_query(
            {
                "question": req.question,
                "document_title": doc.title,
                "caller_number": doc.phone,
            },
            app_store,
            request.app.state.llm_client,
            settings=app_settings,
        )

    @app.delete("/portal/documents/{doc_id}", dependencies=[Depends(require_portal_auth)])
    async def portal_delete_document(doc_id: str) -> dict[str, Any]:
        deleted = await app_store.delete_vault_doc_by_id(doc_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="document_not_found")
        return {"deleted": True}

    @app.get("/portal/files/{file_id}", dependencies=[Depends(require_portal_auth)])
    async def portal_get_file(file_id: str) -> Response:
        loaded = await app_store.read_upload_file(file_id)
        if not loaded:
            raise HTTPException(status_code=404, detail="file_not_found")
        content, filename, mime_type = loaded
        return Response(
            content=content,
            media_type=mime_type or "application/octet-stream",
            headers={"Content-Disposition": f'inline; filename="{filename}"'},
        )

    # --- Portal Reminders ---
    @app.get("/portal/reminders", dependencies=[Depends(require_portal_auth)])
    async def portal_list_reminders(phone: str | None = Query(default=None)) -> dict[str, Any]:
        rems = await app_store.list_reminders(phone=phone or None)
        return {"reminders": [_serialize_reminder(r) for r in rems]}

    @app.post("/portal/reminders", dependencies=[Depends(require_portal_auth)])
    async def portal_create_reminder(req: CreateReminderRequest) -> dict[str, Any]:
        rec = req.recurrence.strip().lower()
        if rec not in {"once", "daily", "weekly"}:
            raise ToolFailureError(400, "invalid_recurrence", "Use once, daily, or weekly.")
        nxt = (
            compute_next_run_epoch(
                recurrence=rec,
                time_ist=req.time_ist,
                once_date_ist=req.once_date_ist,
                days_of_week=req.days_of_week,
                end_date_ist=req.end_date_ist,
            )
            if req.active
            else None
        )
        rem = Reminder(
            phone=normalize_phone(req.phone),
            title=req.title.strip(),
            message=req.message.strip(),
            recurrence=rec,
            time_ist=req.time_ist.strip(),
            days_of_week=req.days_of_week,
            once_date_ist=req.once_date_ist.strip(),
            end_date_ist=req.end_date_ist.strip(),
            next_run_at_epoch=nxt,
            source_doc_id=req.source_doc_id.strip(),
            created_by="caretaker",
            allow_quiet_hours=req.allow_quiet_hours,
            active=req.active,
        )
        stored = await app_store.upsert_reminder(rem)
        return {"reminder": _serialize_reminder(stored)}

    @app.patch("/portal/reminders/{reminder_id}", dependencies=[Depends(require_portal_auth)])
    async def portal_update_reminder(
        reminder_id: str,
        req: UpdateReminderRequest,
    ) -> dict[str, Any]:
        rem = await app_store.get_reminder(reminder_id)
        if not rem:
            raise HTTPException(status_code=404, detail="reminder_not_found")
        updates = req.model_dump(exclude_none=True)
        merged = rem.model_copy(update=updates)
        merged = merged.model_copy(
            update={
                "next_run_at_epoch": (
                    compute_next_run_epoch(
                        recurrence=merged.recurrence,
                        time_ist=merged.time_ist,
                        once_date_ist=merged.once_date_ist,
                        days_of_week=merged.days_of_week,
                        end_date_ist=merged.end_date_ist,
                    )
                    if merged.active
                    else None
                ),
                "updated_at": datetime.now(tz=UTC).isoformat(),
            }
        )
        stored = await app_store.upsert_reminder(merged)
        return {"reminder": _serialize_reminder(stored)}

    @app.delete("/portal/reminders/{reminder_id}", dependencies=[Depends(require_portal_auth)])
    async def portal_delete_reminder(reminder_id: str) -> dict[str, Any]:
        deleted = await app_store.delete_reminder(reminder_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="reminder_not_found")
        return {"deleted": True}

    @app.post(
        "/portal/reminders/{reminder_id}/call-now",
        dependencies=[Depends(require_portal_auth)],
    )
    async def portal_call_reminder_now(reminder_id: str, request: Request) -> dict[str, Any]:
        occ = await trigger_single_reminder_now(
            reminder_id,
            app_store,
            request.app.state.outbound_caller,
            app_settings,
        )
        return {"occurrence": occ.model_dump()}

    @app.get("/portal/reminders/occurrences", dependencies=[Depends(require_portal_auth)])
    async def portal_list_occurrences(
        phone: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
    ) -> dict[str, Any]:
        occs = await app_store.list_occurrences(phone=phone or None, limit=limit)
        return {"occurrences": [o.model_dump() for o in occs]}

    @app.get("/portal/analytics", dependencies=[Depends(require_portal_auth)])
    async def portal_analytics(limit: int = Query(default=50, ge=1, le=200)) -> dict[str, Any]:
        records = await app_store.list_analytics(limit=limit)
        return {"count": len(records), "records": [_mask_analytics_record(r) for r in records]}

    @app.delete("/portal/analytics", dependencies=[Depends(require_portal_auth)])
    async def portal_clear_analytics() -> dict[str, Any]:
        deleted = await app_store.clear_analytics() if hasattr(app_store, "clear_analytics") else 0
        return {"deleted_count": deleted}

    # --- Admin endpoints (X-Admin-Key) ---
    @app.post("/admin/reminders/dispatch-due", dependencies=[Depends(require_admin_key)])
    async def admin_dispatch_due(request: Request) -> dict[str, Any]:
        stats = await dispatch_due_reminders(
            app_store,
            request.app.state.outbound_caller,
            app_settings,
        )
        return stats

    @app.put("/admin/users", dependencies=[Depends(require_admin_key)])
    async def admin_upsert_user(req: UpsertUserRequest) -> dict[str, Any]:
        profile = UserProfile(
            phone=normalize_phone(req.phone),
            caller_name=req.caller_name.strip(),
            preferred_language=req.preferred_language.strip(),
            daily_quota_minutes_override=req.daily_quota_minutes_override,
            quiet_start_ist=req.quiet_start_ist,
            quiet_end_ist=req.quiet_end_ist,
        )
        stored = await app_store.upsert_user(profile)
        return {"user": stored.model_dump()}

    @app.get("/admin/users/{phone}", dependencies=[Depends(require_admin_key)])
    async def admin_get_user(phone: str) -> dict[str, Any]:
        norm = normalize_phone(phone)
        user = await app_store.get_user(norm)
        if not user:
            raise HTTPException(status_code=404, detail="user_not_found")
        docs = await app_store.list_vault_docs(norm, include_drafts=True)
        today_ist = ist_date_str()
        used_seconds = await app_store.get_daily_usage_seconds(norm, today_ist)
        return {
            "user": user.model_dump(),
            "vault_docs": [d.model_dump() for d in docs],
            "date_ist": today_ist,
            "used_seconds_today": used_seconds,
        }

    @app.put("/admin/vault", dependencies=[Depends(require_admin_key)])
    async def admin_upsert_vault(req: UpsertVaultDocRequest) -> dict[str, Any]:
        status = req.status if req.status in {"draft", "verified"} else "verified"
        doc = VaultDocument(
            phone=normalize_phone(req.phone),
            title=req.title.strip(),
            content=req.content.strip(),
            tags=[t.strip() for t in req.tags if t.strip()],
            status=status,
            verified_by="admin" if status == "verified" else "",
            verified_at=datetime.now(tz=UTC).isoformat() if status == "verified" else "",
        )
        stored = await app_store.upsert_vault_doc(doc)
        return {"document": stored.model_dump()}

    @app.delete("/admin/vault", dependencies=[Depends(require_admin_key)])
    async def admin_delete_vault(req: DeleteVaultDocRequest) -> dict[str, Any]:
        deleted = await app_store.delete_vault_doc(req.phone, req.title)
        if not deleted:
            raise HTTPException(status_code=404, detail="document_not_found")
        return {"deleted": True}

    @app.get("/admin/analytics", dependencies=[Depends(require_admin_key)])
    async def admin_list_analytics(limit: int = Query(default=50, ge=1, le=200)) -> dict[str, Any]:
        records = await app_store.list_analytics(limit=limit)
        return {"count": len(records), "records": [r.model_dump() for r in records]}

    @app.delete("/admin/analytics", dependencies=[Depends(require_admin_key)])
    async def admin_clear_analytics() -> dict[str, Any]:
        deleted = await app_store.clear_analytics() if hasattr(app_store, "clear_analytics") else 0
        return {"deleted_count": deleted}

    @app.post("/admin/quota/reset", dependencies=[Depends(require_admin_key)])
    async def admin_reset_quota(req: ResetQuotaRequest) -> dict[str, Any]:
        date_ist = req.date_ist or ist_date_str()
        norm = normalize_phone(req.phone)
        await app_store.reset_daily_usage(norm, date_ist)
        return {"reset": True, "phone": norm, "date_ist": date_ist}

    return app


def create_default_app() -> FastAPI:
    return create_app()

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
from datetime import UTC, datetime
from typing import Any, Protocol

from birbal_backend.config import Settings
from birbal_backend.llm import LLMError
from birbal_backend.models import (
    AnswerResponse,
    CallAnalyticsRecord,
    CallSession,
    DiyStepperResponse,
    OnStartResponse,
    parse_diy_stepper_payload,
    parse_on_end_payload,
    parse_on_start_payload,
    parse_vault_query_payload,
    parse_web_lookup_payload,
)
from birbal_backend.phone import ist_date_str
from birbal_backend.safety import (
    clean_step_text,
    enforce_word_budget,
    is_obviously_unsafe_diy,
    sanitize_spoken_text,
    verify_numbers_grounded,
)
from birbal_backend.search import SearchResult, SearchUnavailableError
from birbal_backend.storage import Store

logger = logging.getLogger("birbal.services")
_WS_RE = re.compile(r"\s+")
_DOSAGE_IN_MSG_RE = re.compile(r"\b\d+(?:\.\d+)?\s*(?:mg|mcg|ml|gm|g|iu)\b", re.IGNORECASE)


def _format_spoken_reminder(title: str, message: str) -> str:
    """Ensure the spoken reminder always names the tablet/medicine when omitted from message."""
    t = (title or "").strip()
    m = (message or "").strip()
    if not m:
        return t
    if not t:
        return m
    if _DOSAGE_IN_MSG_RE.search(m) or t.lower() in m.lower():
        return m
    return f"{t}: {m}"


class LLMProtocol(Protocol):
    async def chat_json(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.1,
        max_tokens: int = 350,
        timeout_seconds: float | None = None,
    ) -> dict[str, Any]: ...


class SearchProtocol(Protocol):
    async def search(
        self,
        query: str,
        timeout_seconds: float | None = None,
    ) -> list[SearchResult]: ...


class ToolFailureError(Exception):
    """Structured non-2xx failure returned cleanly so Birbal speaks its fallback."""

    def __init__(self, status_code: int, error: str, detail: str = "") -> None:
        super().__init__(detail or error)
        self.status_code = status_code
        self.error = error
        self.detail = detail or error


def _web_cache_key(question: str) -> str:
    norm = _WS_RE.sub(" ", question.strip().lower())
    raw = f"{ist_date_str()}:{norm}".encode()
    return hashlib.sha256(raw).hexdigest()[:24]


async def handle_on_start(
    payload: dict[str, Any],
    store: Store,
    settings: Settings,
) -> OnStartResponse:
    parsed = parse_on_start_payload(payload)
    today_ist = ist_date_str()

    if not parsed.normalized_phone:
        return OnStartResponse(
            agent_variables={
                "caller_number": parsed.caller_number_raw,
                "call_id": parsed.call_id,
                "caller_name": "",
                "preferred_language": "",
                "vault_doc_titles": "",
                "quota_exceeded": "false",
            }
        )

    user, docs, used_seconds = await asyncio.gather(
        store.get_user(parsed.normalized_phone),
        store.list_vault_docs(parsed.normalized_phone),
        store.get_daily_usage_seconds(parsed.normalized_phone, today_ist),
    )

    caller_name = user.caller_name if user else ""
    preferred_language = user.preferred_language if user else ""
    vault_doc_titles = ", ".join(doc.title for doc in docs) if (user or docs) else ""

    if parsed.call_id:
        await store.bind_call_session(
            CallSession(
                call_id=parsed.call_id,
                phone=parsed.normalized_phone,
                preferred_language=preferred_language,
            )
        )

    active_occ = (
        await store.get_recent_dialed_occurrence(parsed.normalized_phone, max_age_seconds=300)
        if hasattr(store, "get_recent_dialed_occurrence")
        else None
    )
    active_rem = (
        await store.get_reminder(active_occ.reminder_id)
        if active_occ is not None and hasattr(store, "get_reminder")
        else None
    )

    limit_minutes = (
        user.daily_quota_minutes_override
        if user and user.daily_quota_minutes_override is not None
        else settings.daily_quota_minutes
    )
    quota_exceeded = "true" if used_seconds >= limit_minutes * 60.0 else "false"

    agent_vars: dict[str, str] = {
        "caller_number": str(parsed.caller_number_raw),
        "call_id": str(parsed.call_id),
        "caller_name": str(caller_name),
        "preferred_language": str(preferred_language),
        "vault_doc_titles": str(vault_doc_titles),
        "quota_exceeded": quota_exceeded,
    }
    if active_occ is not None and active_rem is not None:
        greet_name = f" {caller_name}" if caller_name else ""
        spoken_reminder = _format_spoken_reminder(active_rem.title, active_rem.message)
        end_punct = "" if spoken_reminder.endswith((".", "!", "?")) else "."
        agent_vars["quota_exceeded"] = "false"
        agent_vars["call_purpose"] = "reminder"
        agent_vars["reminder_title"] = str(active_rem.title)
        agent_vars["reminder_message"] = spoken_reminder
        agent_vars["occurrence_id"] = str(active_occ.occurrence_id)
        agent_vars["reminder_id"] = str(active_rem.reminder_id)
        agent_vars["opening_greeting"] = (
            f"Namaskara{greet_name}, this is Birbal calling with your medicine reminder: "
            f"{spoken_reminder}{end_punct} Have you taken your tablets?"
        )

    return OnStartResponse(agent_variables=agent_vars)


async def _run_web_lookup(
    payload: dict[str, Any],
    search_client: SearchProtocol,
    llm_client: LLMProtocol,
    store: Store | None,
    settings: Settings,
) -> AnswerResponse:
    parsed = parse_web_lookup_payload(payload)
    if not parsed.question:
        raise ToolFailureError(400, "missing_question", "Field 'question' is required.")

    cache_key = _web_cache_key(parsed.question)
    if store is not None and settings.web_cache_ttl_seconds > 0:
        cached = await store.get_cached_web_answer(cache_key)
        if cached:
            return AnswerResponse(answer=cached)

    start = time.monotonic()
    deadline = start + settings.request_deadline_seconds
    search_budget = min(
        settings.search_timeout_seconds,
        max(0.4, (deadline - time.monotonic()) - 1.5),
    )

    try:
        results = await search_client.search(parsed.question, timeout_seconds=search_budget)
    except SearchUnavailableError as exc:
        raise ToolFailureError(
            503,
            "search_unavailable",
            "Live search could not be completed right now.",
        ) from exc

    if not results:
        raise ToolFailureError(
            404,
            "no_reliable_results",
            "No reliable search results were found.",
        )

    snippets = "\n".join(
        f"[{i}] {item.title}: {item.snippet}"
        for i, item in enumerate(results, start=1)
    )
    today_ist = ist_date_str()

    system_prompt = (
        "You answer current-information questions for an elderly caller on a phone call. "
        "Use ONLY the provided search snippets. "
        "Respond strictly as JSON with keys: "
        '{"grounded": boolean, "answer": string}. '
        "Rules for answer: plain spoken words, NO URLs, NO markdown, NO bullet lists, "
        "NO citation numbers, 1 to 2 clear sentences, strictly under 40 words. "
        "If the snippets do not reliably answer the question, "
        'set "grounded": false and "answer": "".'
    )
    user_prompt = (
        f"Today's date (IST): {today_ist}\n"
        f"Caller's question: {parsed.question}\n\n"
        f"Search snippets:\n{snippets}"
    )

    llm_budget = min(
        settings.llm_timeout_seconds,
        max(0.3, (deadline - time.monotonic()) - 0.3),
    )
    try:
        result = await llm_client.chat_json(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=0.1,
            max_tokens=220,
            timeout_seconds=llm_budget,
        )
    except LLMError as exc:
        raise ToolFailureError(502, "llm_failed", str(exc)) from exc

    if result.get("grounded") is not True:
        raise ToolFailureError(
            404,
            "ungrounded_answer",
            "Search results did not reliably answer the question.",
        )

    answer = sanitize_spoken_text(str(result.get("answer") or ""))
    answer = enforce_word_budget(answer, max_words=42)
    if not answer:
        raise ToolFailureError(
            502,
            "empty_answer",
            "Unable to produce a clear spoken answer.",
        )

    if store is not None and settings.web_cache_ttl_seconds > 0:
        await store.set_cached_web_answer(cache_key, answer, settings.web_cache_ttl_seconds)

    return AnswerResponse(answer=answer)


async def handle_web_lookup(
    payload: dict[str, Any],
    search_client: SearchProtocol,
    llm_client: LLMProtocol,
    store: Store | None = None,
    settings: Settings | None = None,
) -> AnswerResponse:
    cfg = settings or Settings()
    try:
        return await asyncio.wait_for(
            _run_web_lookup(payload, search_client, llm_client, store, cfg),
            timeout=cfg.request_deadline_seconds,
        )
    except TimeoutError as exc:
        raise ToolFailureError(
            504,
            "tool_timeout",
            "Request exceeded latency budget.",
        ) from exc


async def _run_vault_query(
    payload: dict[str, Any],
    store: Store,
    llm_client: LLMProtocol,
    settings: Settings,
) -> AnswerResponse:
    parsed = parse_vault_query_payload(payload)
    if not parsed.question:
        raise ToolFailureError(400, "missing_question", "Field 'question' is required.")
    if not parsed.document_title:
        raise ToolFailureError(
            400,
            "missing_document_title",
            "Field 'document_title' is required.",
        )

    start = time.monotonic()
    deadline = start + settings.request_deadline_seconds

    phone = parsed.normalized_phone
    if not phone and parsed.call_id:
        session = await store.get_call_session(parsed.call_id)
        if session and session.phone:
            phone = session.phone

    doc, err = await store.find_vault_doc(
        parsed.document_title,
        phone=phone or None,
    )
    if err == "ambiguous":
        raise ToolFailureError(
            409,
            "ambiguous_document",
            "Multiple documents match that title; caller identity is required.",
        )
    if not doc:
        raise ToolFailureError(
            404,
            "document_not_found",
            "The requested document was not found in the vault.",
        )

    if parsed.call_id:
        await store.update_call_last_doc(parsed.call_id, doc.title)

    system_prompt = (
        "You answer questions strictly from a single stored document for an elderly caller. "
        "Quote ALL numbers, dosages, units, dates, amounts, and names VERBATIM from the document. "
        "NEVER round, estimate, convert, infer, or paraphrase doses, units, or numbers. "
        "Respond strictly as JSON with keys: "
        '{"found": boolean, "answer": string}. '
        'Start the answer with "The document says: " when found is true. '
        "Plain spoken text only, NO markdown, NO URLs. "
        'If the document does not contain the answer, set "found": false and "answer": "".'
    )
    user_prompt = (
        f"Document title: {doc.title}\n"
        f"Document text:\n{doc.content}\n\n"
        f"Question: {parsed.question}"
    )

    llm_budget = min(
        settings.llm_timeout_seconds,
        max(0.3, (deadline - time.monotonic()) - 0.3),
    )
    try:
        result = await llm_client.chat_json(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=0.0,
            max_tokens=260,
            timeout_seconds=llm_budget,
        )
    except LLMError as exc:
        raise ToolFailureError(502, "llm_failed", str(exc)) from exc

    if result.get("found") is not True:
        raise ToolFailureError(
            404,
            "answer_not_in_document",
            "The document does not answer that question.",
        )

    answer = sanitize_spoken_text(str(result.get("answer") or ""))
    if not answer:
        raise ToolFailureError(
            404,
            "answer_not_in_document",
            "The document does not answer that question.",
        )

    if not verify_numbers_grounded(answer, doc.content, parsed.question):
        raise ToolFailureError(
            502,
            "verbatim_verification_failed",
            "Generated answer did not preserve document numbers and units verbatim.",
        )

    return AnswerResponse(answer=answer)


async def handle_vault_query(
    payload: dict[str, Any],
    store: Store,
    llm_client: LLMProtocol,
    settings: Settings | None = None,
) -> AnswerResponse:
    cfg = settings or Settings()
    try:
        return await asyncio.wait_for(
            _run_vault_query(payload, store, llm_client, cfg),
            timeout=cfg.request_deadline_seconds,
        )
    except TimeoutError as exc:
        raise ToolFailureError(
            504,
            "tool_timeout",
            "Request exceeded latency budget.",
        ) from exc


async def _run_diy_stepper(
    payload: dict[str, Any],
    llm_client: LLMProtocol,
    settings: Settings,
) -> DiyStepperResponse:
    parsed = parse_diy_stepper_payload(payload)
    if not parsed.task:
        raise ToolFailureError(400, "missing_task", "Field 'task' is required.")

    unsafe_reason = is_obviously_unsafe_diy(parsed.task)
    if unsafe_reason:
        raise ToolFailureError(
            422,
            "unsafe_task",
            f"Unsafe DIY task involving {unsafe_reason}. Contact a licensed professional.",
        )

    system_prompt = (
        "You break simple, safe household tasks into short spoken steps for an elderly caller. "
        "Safety rule (in ANY language: English, Hindi, Kannada, or mixed): if the task involves "
        "electrical wiring, switchboards, inverters, geyser elements, mains power, gas/LPG, "
        "pressure cooker safety valves, roofs/heights/overhead tanks, hazardous chemicals/acids, "
        "fuels, poisons, structural work, or medical emergencies/self-treatment, "
        "set safe to false. "
        "Respond strictly as JSON with keys: "
        '{"safe": boolean, "reason": string, "steps": [string]}. '
        "When safe is true, return 3 to 7 independently understandable spoken steps. "
        "Each step must be plain spoken text (NO markdown, NO URLs, NO step numbers) and "
        "strictly under 25 words."
    )
    user_prompt = f"Household task: {parsed.task}"

    llm_budget = min(
        settings.llm_timeout_seconds,
        max(0.3, settings.request_deadline_seconds - 0.3),
    )
    try:
        result = await llm_client.chat_json(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=0.2,
            max_tokens=450,
            timeout_seconds=llm_budget,
        )
    except LLMError as exc:
        raise ToolFailureError(502, "llm_failed", str(exc)) from exc

    if result.get("safe") is not True:
        reason = sanitize_spoken_text(str(result.get("reason") or "Task is not safe for DIY."))
        raise ToolFailureError(422, "unsafe_task", reason)

    raw_steps = result.get("steps")
    if not isinstance(raw_steps, list):
        raise ToolFailureError(502, "invalid_steps", "Could not generate steps for this task.")

    steps = [enforce_word_budget(clean_step_text(str(item)), max_words=28) for item in raw_steps]
    steps = [step for step in steps if step]
    if not steps:
        raise ToolFailureError(502, "empty_steps", "Could not generate steps for this task.")

    return DiyStepperResponse(steps=steps, total_steps=len(steps))


async def handle_diy_stepper(
    payload: dict[str, Any],
    llm_client: LLMProtocol,
    settings: Settings | None = None,
) -> DiyStepperResponse:
    cfg = settings or Settings()
    try:
        return await asyncio.wait_for(
            _run_diy_stepper(payload, llm_client, cfg),
            timeout=cfg.request_deadline_seconds,
        )
    except TimeoutError as exc:
        raise ToolFailureError(
            504,
            "tool_timeout",
            "Request exceeded latency budget.",
        ) from exc


async def process_on_end_background(
    payload: dict[str, Any],
    store: Store,
) -> None:
    parsed = parse_on_end_payload(payload)
    try:
        phone = parsed.normalized_phone
        if not phone and parsed.call_id:
            session = await store.get_call_session(parsed.call_id)
            if session and session.phone:
                phone = session.phone

        added = False
        total_today_seconds = 0.0
        occurrence_id = str(
            parsed.metadata.get("occurrence_id")
            or parsed.variables.get("occurrence_id")
            or ""
        ).strip()
        is_outbound_reminder = bool(occurrence_id) or (
            str(parsed.variables.get("call_purpose") or "").strip().lower() == "reminder"
        )

        # Update outbound reminder occurrence outcome (and exempt reminders from chat quota)
        if occurrence_id and hasattr(store, "get_occurrence"):
            occ = await store.get_occurrence(occurrence_id)
            if occ is not None:
                answered = (
                    parsed.duration_seconds >= 5.0
                    or parsed.call_resolved is True
                    or str(parsed.call_resolved).strip().lower() == "true"
                    or parsed.connectivity_status.strip().lower() == "connected"
                )
                if answered:
                    new_status = "answered"
                    retry_epoch = None
                    summary = parsed.call_summary or f"Answered ({int(parsed.duration_seconds)}s)."
                elif occ.attempt_count < 2:
                    new_status = "retry_scheduled"
                    retry_epoch = time.time() + 15 * 60
                    summary = "Unanswered; 1 retry scheduled in 15 min."
                else:
                    new_status = "missed"
                    retry_epoch = None
                    summary = "Reminder call missed after retry."

                await store.update_occurrence(
                    occ.model_copy(
                        update={
                            "status": new_status,
                            "interaction_id": parsed.interaction_id,
                            "retry_at_epoch": retry_epoch,
                            "outcome_summary": summary,
                            "updated_at": datetime.now(tz=UTC).isoformat(),
                        }
                    )
                )

        if phone and parsed.duration_seconds > 0 and not is_outbound_reminder:
            added, total_today_seconds = await store.record_call_duration(
                phone=phone,
                date_ist=parsed.date_ist,
                call_id=parsed.dedupe_id,
                duration_seconds=parsed.duration_seconds,
            )

        record = CallAnalyticsRecord(
            dedupe_id=parsed.dedupe_id,
            deployment_id=parsed.deployment_id,
            interaction_id=parsed.interaction_id,
            call_id=parsed.call_id,
            caller_number=parsed.caller_number_raw,
            normalized_phone=phone,
            date_ist=parsed.date_ist,
            duration_seconds=parsed.duration_seconds,
            primary_topic=parsed.primary_topic,
            call_resolved=parsed.call_resolved,
            call_summary=parsed.call_summary,
            transcript=parsed.transcript,
            variables=parsed.variables,
        )
        await store.save_analytics(record)

        logger.info(
            json.dumps(
                {
                    "event": "on_end_processed",
                    "interaction_id": parsed.interaction_id,
                    "call_id": parsed.call_id,
                    "dedupe_id": parsed.dedupe_id,
                    "deployment_id": parsed.deployment_id,
                    "date_ist": parsed.date_ist,
                    "duration_seconds": parsed.duration_seconds,
                    "added_to_quota": added,
                    "total_today_seconds": total_today_seconds,
                }
            )
        )
    except Exception as exc:
        logger.error(
            json.dumps(
                {
                    "event": "on_end_failed",
                    "interaction_id": parsed.interaction_id,
                    "call_id": parsed.call_id,
                    "dedupe_id": parsed.dedupe_id,
                    "error": type(exc).__name__,
                }
            )
        )

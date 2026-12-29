from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field

from birbal_backend.phone import ist_date_str, normalize_phone


class UserProfile(BaseModel):
    phone: str
    caller_name: str
    preferred_language: str = ""
    daily_quota_minutes_override: float | None = None
    quiet_start_ist: str = "22:00"
    quiet_end_ist: str = "07:00"
    updated_at: str = Field(default_factory=lambda: datetime.now(tz=UTC).isoformat())


class VaultDocument(BaseModel):
    doc_id: str = Field(default_factory=lambda: uuid.uuid4().hex[:12])
    phone: str
    title: str
    content: str
    tags: list[str] = Field(default_factory=list)
    status: str = "verified"  # "draft" | "verified"
    source_file_id: str = ""
    source_filename: str = ""
    source_mime: str = ""
    ocr_raw_text: str = ""
    suggested_reminders: list[dict[str, Any]] = Field(default_factory=list)
    verified_by: str = ""
    verified_at: str = ""
    updated_at: str = Field(default_factory=lambda: datetime.now(tz=UTC).isoformat())


class Reminder(BaseModel):
    reminder_id: str = Field(default_factory=lambda: f"rem_{uuid.uuid4().hex[:10]}")
    phone: str
    title: str
    message: str
    recurrence: str = "daily"  # "once" | "daily" | "weekly"
    time_ist: str = "08:30"  # "HH:MM" in IST
    days_of_week: list[str] = Field(default_factory=list)  # e.g. ["Monday", "Wednesday"]
    once_date_ist: str = ""  # "YYYY-MM-DD" when recurrence == "once"
    end_date_ist: str = ""  # optional "YYYY-MM-DD"
    next_run_at_epoch: float | None = None
    source_doc_id: str = ""
    created_by: str = "caretaker"  # "caretaker" | "elder_voice"
    allow_quiet_hours: bool = False
    active: bool = True
    created_at: str = Field(default_factory=lambda: datetime.now(tz=UTC).isoformat())
    updated_at: str = Field(default_factory=lambda: datetime.now(tz=UTC).isoformat())


class ReminderOccurrence(BaseModel):
    occurrence_id: str
    reminder_id: str
    phone: str
    scheduled_for_ist: str
    status: str = "dialing"  # dialing|dialed|answered|retry_scheduled|missed|failed
    attempt_count: int = 1
    sarvam_attempt_id: str = ""
    interaction_id: str = ""
    retry_at_epoch: float | None = None
    outcome_summary: str = ""
    updated_at: str = Field(default_factory=lambda: datetime.now(tz=UTC).isoformat())


class CallSession(BaseModel):
    call_id: str
    phone: str
    preferred_language: str = ""
    last_document_title: str = ""
    created_at_epoch: float = Field(default_factory=lambda: datetime.now(tz=UTC).timestamp())


class DailyQuotaRecord(BaseModel):
    phone: str
    date_ist: str
    total_seconds: float = 0.0
    processed_call_ids: list[str] = Field(default_factory=list)


class CallAnalyticsRecord(BaseModel):
    dedupe_id: str
    deployment_id: str = ""
    interaction_id: str = ""
    call_id: str = ""
    caller_number: str = ""
    normalized_phone: str = ""
    date_ist: str = ""
    duration_seconds: float = 0.0
    primary_topic: str = ""
    call_resolved: bool | str | None = None
    call_summary: str = ""
    transcript: Any = None
    variables: dict[str, Any] = Field(default_factory=dict)
    recorded_at: str = Field(default_factory=lambda: datetime.now(tz=UTC).isoformat())


# Exact contract response models
class HealthResponse(BaseModel):
    status: str = "ok"


class OnStartResponse(BaseModel):
    agent_variables: dict[str, str]


class AnswerResponse(BaseModel):
    answer: str


class ScheduleReminderResponse(BaseModel):
    answer: str
    confirmation: str


class DiyStepperResponse(BaseModel):
    steps: list[str]
    total_steps: int


# Admin API request models
class UpsertUserRequest(BaseModel):
    phone: str
    caller_name: str
    preferred_language: str = ""
    daily_quota_minutes_override: float | None = None
    quiet_start_ist: str = "22:00"
    quiet_end_ist: str = "07:00"


class UpsertVaultDocRequest(BaseModel):
    phone: str
    title: str
    content: str
    tags: list[str] = Field(default_factory=list)
    status: str = "verified"


class DeleteVaultDocRequest(BaseModel):
    phone: str
    title: str


class ResetQuotaRequest(BaseModel):
    phone: str
    date_ist: str | None = None


# Portal request models
class PortalLoginRequest(BaseModel):
    passcode: str


class VerifyDocumentRequest(BaseModel):
    title: str
    content: str
    tags: list[str] = Field(default_factory=list)
    verified_by: str = "caretaker"


class TestVaultQueryRequest(BaseModel):
    question: str


class CreateReminderRequest(BaseModel):
    phone: str
    title: str
    message: str
    recurrence: str = "daily"
    time_ist: str = "08:30"
    days_of_week: list[str] = Field(default_factory=list)
    once_date_ist: str = ""
    end_date_ist: str = ""
    source_doc_id: str = ""
    allow_quiet_hours: bool = False
    active: bool = True


class UpdateReminderRequest(BaseModel):
    title: str | None = None
    message: str | None = None
    recurrence: str | None = None
    time_ist: str | None = None
    days_of_week: list[str] | None = None
    once_date_ist: str | None = None
    end_date_ist: str | None = None
    allow_quiet_hours: bool | None = None
    active: bool | None = None


# Tolerant parsers for incoming webhook / tool JSON dicts
def _as_clean_str(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _parse_float(value: Any) -> float:
    if value is None or isinstance(value, bool):
        return 0.0
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return 0.0
    return parsed if parsed >= 0 else 0.0


def _parse_timestamp_to_ist_date(raw: Any) -> str:
    if raw is None or raw == "":
        return ist_date_str()
    if isinstance(raw, (int, float)):
        ts = float(raw)
        if ts > 1e12:  # milliseconds
            ts /= 1000.0
        try:
            return ist_date_str(datetime.fromtimestamp(ts, tz=UTC))
        except (OSError, OverflowError, ValueError):
            return ist_date_str()
    text = str(raw).strip()
    if not text:
        return ist_date_str()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return text
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return ist_date_str(dt)
    except ValueError:
        return ist_date_str()


class ParsedOnStartRequest(BaseModel):
    caller_number_raw: str = ""
    normalized_phone: str = ""
    call_id: str = ""


def parse_on_start_payload(payload: dict[str, Any]) -> ParsedOnStartRequest:
    caller_raw = _as_clean_str(
        payload.get("user_phone_number")
        or payload.get("caller_number")
        or payload.get("phone")
        or payload.get("from_number")
        or payload.get("user_number")
    )
    call_id = _as_clean_str(payload.get("call_id") or payload.get("interaction_id"))
    return ParsedOnStartRequest(
        caller_number_raw=caller_raw,
        normalized_phone=normalize_phone(caller_raw),
        call_id=call_id,
    )


class ParsedWebLookupRequest(BaseModel):
    question: str = ""
    call_id: str = ""


def parse_web_lookup_payload(payload: dict[str, Any]) -> ParsedWebLookupRequest:
    return ParsedWebLookupRequest(
        question=_as_clean_str(payload.get("question") or payload.get("query")),
        call_id=_as_clean_str(payload.get("call_id") or payload.get("interaction_id")),
    )


class ParsedVaultQueryRequest(BaseModel):
    question: str = ""
    document_title: str = ""
    caller_number_raw: str = ""
    normalized_phone: str = ""
    call_id: str = ""


def parse_vault_query_payload(payload: dict[str, Any]) -> ParsedVaultQueryRequest:
    caller_raw = _as_clean_str(
        payload.get("user_phone_number")
        or payload.get("caller_number")
        or payload.get("phone")
        or payload.get("from_number")
    )
    return ParsedVaultQueryRequest(
        question=_as_clean_str(payload.get("question") or payload.get("query")),
        document_title=_as_clean_str(
            payload.get("document_title") or payload.get("document") or payload.get("title")
        ),
        caller_number_raw=caller_raw,
        normalized_phone=normalize_phone(caller_raw),
        call_id=_as_clean_str(payload.get("call_id") or payload.get("interaction_id")),
    )


class ParsedDiyStepperRequest(BaseModel):
    task: str = ""
    call_id: str = ""


def parse_diy_stepper_payload(payload: dict[str, Any]) -> ParsedDiyStepperRequest:
    return ParsedDiyStepperRequest(
        task=_as_clean_str(payload.get("task") or payload.get("query")),
        call_id=_as_clean_str(payload.get("call_id") or payload.get("interaction_id")),
    )


class ParsedScheduleReminderRequest(BaseModel):
    reminder_text: str = ""
    when_text: str = ""
    recurrence: str = ""
    caller_number_raw: str = ""
    normalized_phone: str = ""
    call_id: str = ""


def parse_schedule_reminder_payload(payload: dict[str, Any]) -> ParsedScheduleReminderRequest:
    caller_raw = _as_clean_str(
        payload.get("user_phone_number")
        or payload.get("caller_number")
        or payload.get("phone")
        or payload.get("from_number")
    )
    return ParsedScheduleReminderRequest(
        reminder_text=_as_clean_str(
            payload.get("reminder_text")
            or payload.get("message")
            or payload.get("reminder")
            or payload.get("task")
        ),
        when_text=_as_clean_str(
            payload.get("when_text")
            or payload.get("when")
            or payload.get("time")
            or payload.get("schedule")
        ),
        recurrence=_as_clean_str(payload.get("recurrence") or payload.get("frequency")),
        caller_number_raw=caller_raw,
        normalized_phone=normalize_phone(caller_raw),
        call_id=_as_clean_str(payload.get("call_id") or payload.get("interaction_id")),
    )


def _extract_nested_dict(payload: dict[str, Any], *keys: str) -> dict[str, Any]:
    merged: dict[str, Any] = {}
    for key in keys:
        candidate = payload.get(key)
        if isinstance(candidate, dict):
            merged.update(candidate)
    return merged


class ParsedOnEndRequest(BaseModel):
    deployment_id: str
    interaction_id: str
    call_id: str
    dedupe_id: str
    caller_number_raw: str
    normalized_phone: str
    date_ist: str
    duration_seconds: float
    primary_topic: str
    call_resolved: bool | str | None
    call_summary: str
    transcript: Any
    variables: dict[str, Any]
    metadata: dict[str, Any]
    connectivity_status: str = ""
    completion_status: str = ""


def parse_on_end_payload(payload: dict[str, Any]) -> ParsedOnEndRequest:
    variables = _extract_nested_dict(
        payload,
        "final_agent_variables",
        "variables",
        "agent_variables",
        "final_variables",
        "call_variables",
    )
    extracted = _extract_nested_dict(
        payload,
        "output_agent_variables",
        "extracted_outputs",
        "outputs",
        "post_call_outputs",
    )
    metadata = _extract_nested_dict(
        payload,
        "metadata",
        "webhook_metadata",
    )

    deployment_id = _as_clean_str(payload.get("deployment_id"))
    interaction_id = _as_clean_str(payload.get("interaction_id"))
    call_id = _as_clean_str(payload.get("call_id") or variables.get("call_id"))

    if interaction_id:
        dedupe_id = interaction_id
    elif call_id:
        dedupe_id = call_id
    else:
        canonical = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
        dedupe_id = f"hash:{hashlib.sha256(canonical).hexdigest()[:24]}"

    caller_raw = _as_clean_str(
        payload.get("user_phone_number")
        or payload.get("caller_number")
        or payload.get("from_number")
        or payload.get("user_number")
        or payload.get("phone")
        or variables.get("user_phone_number")
        or variables.get("caller_number")
    )

    duration_seconds = _parse_float(
        payload.get("duration_seconds")
        if payload.get("duration_seconds") is not None
        else payload.get("duration")
        if payload.get("duration") is not None
        else payload.get("call_duration_seconds")
    )

    date_ist = _parse_timestamp_to_ist_date(
        payload.get("end_datetime")
        or payload.get("start_datetime")
        or payload.get("ended_at")
        or payload.get("started_at")
        or payload.get("timestamp")
        or payload.get("call_ended_at")
        or payload.get("created_at")
    )

    primary_topic = _as_clean_str(
        payload.get("primary_topic")
        or extracted.get("primary_topic")
        or variables.get("primary_topic")
    )
    if "call_resolved" in payload:
        call_resolved = payload.get("call_resolved")
    elif "call_resolved" in extracted:
        call_resolved = extracted.get("call_resolved")
    else:
        call_resolved = variables.get("call_resolved")
    call_summary = _as_clean_str(
        payload.get("call_summary")
        or extracted.get("call_summary")
        or variables.get("call_summary")
    )
    transcript = (
        payload.get("interaction_transcript")
        if "interaction_transcript" in payload
        and payload.get("interaction_transcript") is not None
        else payload.get("transcript")
    )

    return ParsedOnEndRequest(
        deployment_id=deployment_id,
        interaction_id=interaction_id,
        call_id=call_id,
        dedupe_id=dedupe_id,
        caller_number_raw=caller_raw,
        normalized_phone=normalize_phone(caller_raw),
        date_ist=date_ist,
        duration_seconds=duration_seconds,
        primary_topic=primary_topic,
        call_resolved=call_resolved,
        call_summary=call_summary,
        transcript=transcript,
        variables=variables,
        metadata=metadata,
        connectivity_status=_as_clean_str(payload.get("connectivity_status")),
        completion_status=_as_clean_str(payload.get("completion_status")),
    )

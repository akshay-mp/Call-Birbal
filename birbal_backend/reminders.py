from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import re
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote

from birbal_backend.config import Settings
from birbal_backend.llm import LLMError
from birbal_backend.models import (
    Reminder,
    ReminderOccurrence,
    ScheduleReminderResponse,
    parse_schedule_reminder_payload,
)
from birbal_backend.outbound import OutboundCallError
from birbal_backend.phone import IST, normalize_phone
from birbal_backend.safety import sanitize_spoken_text
from birbal_backend.services import LLMProtocol, ToolFailureError

logger = logging.getLogger("birbal.reminders")

OutboundCallerFn = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]

_HHMM_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
_WEEKDAY_NAMES = [
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
]
_WEEKDAY_INDEX = {name.lower(): idx for idx, name in enumerate(_WEEKDAY_NAMES)}
RETRY_DELAY_SECONDS = 15 * 60


def parse_hhmm(raw: str, default: tuple[int, int] = (8, 30)) -> tuple[int, int]:
    match = _HHMM_RE.match((raw or "").strip())
    if not match:
        return default
    return int(match.group(1)), int(match.group(2))


def format_ist_epoch(epoch: float | None) -> str:
    if epoch is None:
        return ""
    dt = datetime.fromtimestamp(epoch, tz=UTC).astimezone(IST)
    return dt.strftime("%Y-%m-%d %H:%M IST")


def is_in_quiet_hours(
    now_dt: datetime | None = None,
    quiet_start: str = "22:00",
    quiet_end: str = "07:00",
) -> bool:
    dt = (now_dt or datetime.now(tz=IST)).astimezone(IST)
    sh, sm = parse_hhmm(quiet_start, (22, 0))
    eh, em = parse_hhmm(quiet_end, (7, 0))
    cur = dt.hour * 60 + dt.minute
    start = sh * 60 + sm
    end = eh * 60 + em
    if start == end:
        return False
    if start < end:
        return start <= cur < end
    return cur >= start or cur < end


def compute_next_run_epoch(
    recurrence: str,
    time_ist: str,
    once_date_ist: str = "",
    days_of_week: list[str] | None = None,
    end_date_ist: str = "",
    now_dt: datetime | None = None,
) -> float | None:
    """Compute the next scheduled trigger timestamp (UTC epoch) in IST."""
    now_ist = (now_dt or datetime.now(tz=IST)).astimezone(IST)
    hour, minute = parse_hhmm(time_ist, (8, 30))
    rec = (recurrence or "daily").strip().lower()

    end_date = None
    if end_date_ist:
        try:
            end_date = datetime.strptime(end_date_ist.strip(), "%Y-%m-%d").date()
        except ValueError:
            end_date = None

    if rec == "once":
        if once_date_ist:
            try:
                target_date = datetime.strptime(once_date_ist.strip(), "%Y-%m-%d").date()
            except ValueError:
                return None
        else:
            target_date = now_ist.date()
            candidate = datetime(
                target_date.year, target_date.month, target_date.day, hour, minute, tzinfo=IST
            )
            if candidate <= now_ist:
                target_date = target_date + timedelta(days=1)
        candidate = datetime(
            target_date.year, target_date.month, target_date.day, hour, minute, tzinfo=IST
        )
        if candidate <= now_ist:
            return None
        if end_date and candidate.date() > end_date:
            return None
        return candidate.timestamp()

    allowed_weekdays: set[int] | None = None
    if rec == "weekly":
        parsed_days = {
            _WEEKDAY_INDEX[d.strip().lower()]
            for d in (days_of_week or [])
            if d.strip().lower() in _WEEKDAY_INDEX
        }
        allowed_weekdays = parsed_days or {now_ist.weekday()}

    for offset in range(0, 15):
        day = now_ist.date() + timedelta(days=offset)
        if end_date and day > end_date:
            return None
        if allowed_weekdays is not None and day.weekday() not in allowed_weekdays:
            continue
        candidate = datetime(day.year, day.month, day.day, hour, minute, tzinfo=IST)
        if candidate > now_ist:
            return candidate.timestamp()
    return None


def sign_outbound_occurrence(occurrence_id: str, tool_api_key: str) -> str:
    """Compute a short HMAC-SHA256 tag authenticating an inline outbound callback URL."""
    return hmac.new(
        tool_api_key.strip().encode("utf-8"),
        occurrence_id.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()[:32]


def verify_outbound_occurrence(occurrence_id: str, sig: str, tool_api_key: str) -> bool:
    """Verify the per-occurrence HMAC tag on POST /hooks/outbound-end (fails closed)."""
    key = (tool_api_key or "").strip()
    occ = (occurrence_id or "").strip()
    provided = (sig or "").strip()
    if not key or not occ or not provided:
        return False
    expected = sign_outbound_occurrence(occ, key)
    return hmac.compare_digest(provided, expected)


def _build_outbound_payload(
    reminder: Reminder,
    occurrence_id: str,
    settings: Settings,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "app_config": {
            "app_id": settings.sarvam_outbound_app_id.strip() or settings.sarvam_app_id,
            "app_version": settings.sarvam_outbound_app_version,
            "connection_config": {
                "connection_id": settings.sarvam_connection_id,
                "agent_phone_number": settings.sarvam_agent_phone,
            },
        },
        "user_config": {
            "user_phone_number": normalize_phone(reminder.phone),
        },
    }
    base = settings.app_base_url.strip().rstrip("/")
    tool_key = settings.tool_api_key.strip()
    if base and tool_key:
        sig = sign_outbound_occurrence(occurrence_id, tool_key)
        callback_url = f"{base}/hooks/outbound-end?occ={quote(occurrence_id, safe='')}&sig={sig}"
        payload["webhook_config"] = {"url": callback_url}
    return payload


async def _dial_occurrence(
    reminder: Reminder,
    occ: ReminderOccurrence,
    store: Any,
    outbound_caller: OutboundCallerFn,
    settings: Settings,
) -> ReminderOccurrence:
    payload = _build_outbound_payload(
        reminder=reminder,
        occurrence_id=occ.occurrence_id,
        settings=settings,
    )

    try:
        resp = await outbound_caller(payload)
        attempt_id = str(resp.get("attempt_id") or resp.get("id") or "")
        occ = occ.model_copy(
            update={
                "status": "dialed",
                "sarvam_attempt_id": attempt_id,
                "retry_at_epoch": None,
                "outcome_summary": "Outbound call queued.",
                "updated_at": datetime.now(tz=UTC).isoformat(),
            }
        )
    except Exception as exc:
        detail = str(exc)[:180] if isinstance(exc, OutboundCallError) else type(exc).__name__
        occ = occ.model_copy(
            update={
                "status": "failed",
                "retry_at_epoch": None,
                "outcome_summary": f"Dial failed: {detail}",
                "updated_at": datetime.now(tz=UTC).isoformat(),
            }
        )
        logger.error(
            json.dumps(
                {
                    "event": "reminder_dial_failed",
                    "reminder_id": reminder.reminder_id,
                    "occurrence_id": occ.occurrence_id,
                    "error": type(exc).__name__,
                    "detail": detail,
                }
            )
        )

    await store.update_occurrence(occ)
    return occ


async def dispatch_due_reminders(
    store: Any,
    outbound_caller: OutboundCallerFn | None,
    settings: Settings,
    now_dt: datetime | None = None,
) -> dict[str, int]:
    now_ist = (now_dt or datetime.now(tz=IST)).astimezone(IST)
    now_epoch = now_ist.timestamp()
    stats = {"dialed": 0, "retried": 0, "skipped_quiet": 0, "deduped": 0, "failed": 0}

    if outbound_caller is None:
        return stats

    due_reminders = await store.list_due_reminders(now_epoch)
    for reminder in due_reminders:
        user = await store.get_user(reminder.phone)
        q_start = user.quiet_start_ist if user else "22:00"
        q_end = user.quiet_end_ist if user else "07:00"
        if not reminder.allow_quiet_hours and is_in_quiet_hours(now_ist, q_start, q_end):
            # Push next run slightly out so we re-check after quiet hours
            eh, em = parse_hhmm(q_end, (7, 0))
            next_wake = datetime(
                now_ist.year, now_ist.month, now_ist.day, eh, em, tzinfo=IST
            )
            if next_wake <= now_ist:
                next_wake += timedelta(days=1)
            await store.upsert_reminder(
                reminder.model_copy(
                    update={
                        "next_run_at_epoch": next_wake.timestamp(),
                        "updated_at": datetime.now(tz=UTC).isoformat(),
                    }
                )
            )
            stats["skipped_quiet"] += 1
            continue

        scheduled_dt = datetime.fromtimestamp(
            reminder.next_run_at_epoch or now_epoch, tz=UTC
        ).astimezone(IST)
        slot_key = scheduled_dt.strftime("%Y-%m-%dT%H:%M")
        occurrence_id = f"{reminder.reminder_id}:{slot_key}"

        occ = ReminderOccurrence(
            occurrence_id=occurrence_id,
            reminder_id=reminder.reminder_id,
            phone=reminder.phone,
            scheduled_for_ist=scheduled_dt.strftime("%Y-%m-%d %H:%M IST"),
            status="dialing",
            attempt_count=1,
        )
        created = await store.create_occurrence_if_absent(occ)
        if not created:
            stats["deduped"] += 1
        else:
            # Advance schedule first so retries never re-trigger the same slot
            if reminder.recurrence == "once":
                updated_rem = reminder.model_copy(
                    update={
                        "active": False,
                        "next_run_at_epoch": None,
                        "updated_at": datetime.now(tz=UTC).isoformat(),
                    }
                )
            else:
                nxt = compute_next_run_epoch(
                    recurrence=reminder.recurrence,
                    time_ist=reminder.time_ist,
                    days_of_week=reminder.days_of_week,
                    end_date_ist=reminder.end_date_ist,
                    now_dt=now_ist + timedelta(minutes=1),
                )
                updated_rem = reminder.model_copy(
                    update={
                        "active": nxt is not None,
                        "next_run_at_epoch": nxt,
                        "updated_at": datetime.now(tz=UTC).isoformat(),
                    }
                )
            await store.upsert_reminder(updated_rem)

            result_occ = await _dial_occurrence(reminder, occ, store, outbound_caller, settings)
            if result_occ.status == "dialed":
                stats["dialed"] += 1
            else:
                stats["failed"] += 1

    due_retries = await store.list_due_retries(now_epoch)
    for occ in due_retries:
        reminder = await store.get_reminder(occ.reminder_id)
        if not reminder:
            continue
        user = await store.get_user(reminder.phone)
        if not reminder.allow_quiet_hours and is_in_quiet_hours(
            now_ist,
            user.quiet_start_ist if user else "22:00",
            user.quiet_end_ist if user else "07:00",
        ):
            continue
        occ = occ.model_copy(
            update={
                "status": "dialing",
                "attempt_count": occ.attempt_count + 1,
                "retry_at_epoch": None,
                "updated_at": datetime.now(tz=UTC).isoformat(),
            }
        )
        await store.update_occurrence(occ)
        result_occ = await _dial_occurrence(reminder, occ, store, outbound_caller, settings)
        if result_occ.status == "dialed":
            stats["retried"] += 1
        else:
            stats["failed"] += 1

    return stats


async def trigger_single_reminder_now(
    reminder_id: str,
    store: Any,
    outbound_caller: OutboundCallerFn | None,
    settings: Settings,
) -> ReminderOccurrence:
    reminder = await store.get_reminder(reminder_id)
    if not reminder:
        raise ToolFailureError(404, "reminder_not_found", "Reminder not found.")
    if outbound_caller is None:
        raise ToolFailureError(
            503,
            "outbound_unavailable",
            "Outbound calling is not configured in this environment.",
        )
    now_ist = datetime.now(tz=IST)
    occ_id = f"{reminder.reminder_id}:manual:{int(time.time())}"
    occ = ReminderOccurrence(
        occurrence_id=occ_id,
        reminder_id=reminder.reminder_id,
        phone=reminder.phone,
        scheduled_for_ist=f"{now_ist.strftime('%Y-%m-%d %H:%M IST')} (manual)",
        status="dialing",
        attempt_count=1,
    )
    await store.create_occurrence_if_absent(occ)
    return await _dial_occurrence(reminder, occ, store, outbound_caller, settings)


async def _run_schedule_reminder_voice(
    payload: dict[str, Any],
    store: Any,
    llm_client: LLMProtocol,
    settings: Settings,
) -> ScheduleReminderResponse:
    parsed = parse_schedule_reminder_payload(payload)
    if not parsed.reminder_text:
        raise ToolFailureError(400, "missing_reminder", "Please tell me what to remind you about.")

    phone = parsed.normalized_phone
    if not phone and parsed.call_id:
        session = await store.get_call_session(parsed.call_id)
        if session and session.phone:
            phone = session.phone
    if not phone:
        raise ToolFailureError(
            400,
            "missing_caller",
            "I could not identify your phone number to schedule a reminder.",
        )

    now_ist = datetime.now(tz=IST)
    system_prompt = (
        "You convert an elderly caller's spoken reminder request into a strict JSON schedule "
        "in IST (Asia/Kolkata). "
        "Respond strictly as JSON with keys:\n"
        '{"valid": boolean, "title": string, "message": string, '
        '"recurrence": "once"|"daily"|"weekly", "time_ist": "HH:MM", '
        '"once_date_ist": "YYYY-MM-DD" or "", "days_of_week": [string], '
        '"confirmation_spoken": string}.\n'
        "Rules:\n"
        "- Preserve ALL medicine names, dosages, and numbers verbatim.\n"
        "- Use 24-hour HH:MM in IST (morning=08:30, afternoon=13:30, evening=18:00, night=20:30).\n"
        "- confirmation_spoken: warm plain sentence under 28 words confirming time & message.\n"
        "- If the time is ambiguous or missing completely, set valid=false."
    )
    user_prompt = (
        f"Current IST time: {now_ist.strftime('%Y-%m-%d %H:%M (%A)')}\n"
        f"What to remind: {parsed.reminder_text}\n"
        f"When: {parsed.when_text or 'not specified'}\n"
        f"Recurrence hint: {parsed.recurrence or 'auto'}"
    )

    try:
        res = await llm_client.chat_json(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=0.0,
            max_tokens=300,
            timeout_seconds=min(settings.llm_timeout_seconds, 4.5),
        )
    except LLMError as exc:
        raise ToolFailureError(502, "llm_failed", str(exc)) from exc

    if res.get("valid") is not True:
        raise ToolFailureError(
            422,
            "unclear_reminder_time",
            "Please tell me the exact time for the reminder.",
        )

    recurrence = str(res.get("recurrence") or "once").strip().lower()
    if recurrence not in {"once", "daily", "weekly"}:
        recurrence = "once"
    time_ist = str(res.get("time_ist") or "").strip()
    if not _HHMM_RE.match(time_ist):
        raise ToolFailureError(422, "invalid_time", "I could not understand the reminder time.")

    once_date_ist = str(res.get("once_date_ist") or "").strip()
    days_of_week = (
        [str(d).strip() for d in res.get("days_of_week") if str(d).strip()]
        if isinstance(res.get("days_of_week"), list)
        else []
    )
    next_epoch = compute_next_run_epoch(
        recurrence=recurrence,
        time_ist=time_ist,
        once_date_ist=once_date_ist,
        days_of_week=days_of_week,
        now_dt=now_ist,
    )
    if next_epoch is None:
        raise ToolFailureError(
            422,
            "time_in_past",
            "That reminder time has already passed. Please pick a future time.",
        )

    message = sanitize_spoken_text(str(res.get("message") or parsed.reminder_text))
    title = sanitize_spoken_text(str(res.get("title") or message[:40]))
    reminder = Reminder(
        phone=phone,
        title=title or "Voice reminder",
        message=message or parsed.reminder_text,
        recurrence=recurrence,
        time_ist=time_ist,
        days_of_week=days_of_week,
        once_date_ist=once_date_ist if recurrence == "once" else "",
        next_run_at_epoch=next_epoch,
        created_by="elder_voice",
        active=True,
    )
    await store.upsert_reminder(reminder)

    confirmation = sanitize_spoken_text(str(res.get("confirmation_spoken") or ""))
    if not confirmation:
        confirmation = (
            f"Done, I will call you at {format_ist_epoch(next_epoch)} to remind you: {message}."
        )
    return ScheduleReminderResponse(answer=confirmation, confirmation=confirmation)


async def handle_schedule_reminder_voice(
    payload: dict[str, Any],
    store: Any,
    llm_client: LLMProtocol,
    settings: Settings | None = None,
) -> ScheduleReminderResponse:
    cfg = settings or Settings()
    try:
        return await asyncio.wait_for(
            _run_schedule_reminder_voice(payload, store, llm_client, cfg),
            timeout=cfg.request_deadline_seconds,
        )
    except TimeoutError as exc:
        raise ToolFailureError(
            504,
            "tool_timeout",
            "Request exceeded latency budget.",
        ) from exc

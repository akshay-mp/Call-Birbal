from __future__ import annotations

import re
from datetime import datetime
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
_NON_DIGIT_OR_PLUS = re.compile(r"[^\d+]")
_NON_DIGIT = re.compile(r"\D")


def normalize_phone(raw: str | None) -> str:
    """Normalize phone numbers to E.164-like form with Indian format handling."""
    if not raw:
        return ""
    stripped = str(raw).strip()
    if not stripped:
        return ""

    compact = _NON_DIGIT_OR_PLUS.sub("", stripped)
    if compact.startswith("+"):
        digits = _NON_DIGIT.sub("", compact[1:])
        return f"+{digits}" if digits else stripped

    digits = _NON_DIGIT.sub("", compact)
    if not digits:
        return stripped
    if len(digits) == 10:
        return f"+91{digits}"
    if len(digits) == 11 and digits.startswith("0"):
        return f"+91{digits[1:]}"
    if len(digits) == 12 and digits.startswith("91"):
        return f"+{digits}"
    return f"+{digits}"


def mask_phone_last4(raw: str | None) -> str:
    """Mask all digits except the last 4 (e.g. +919876543210 -> ••••••••3210)."""
    if not raw:
        return ""
    digits = _NON_DIGIT.sub("", str(raw))
    if not digits:
        return ""
    if len(digits) <= 4:
        return digits
    return "•" * (len(digits) - 4) + digits[-4:]


def ist_date_str(dt: datetime | None = None) -> str:
    """Return YYYY-MM-DD in IST (Asia/Kolkata)."""
    if dt is None:
        return datetime.now(tz=IST).strftime("%Y-%m-%d")
    if dt.tzinfo is None:
        return dt.replace(tzinfo=IST).strftime("%Y-%m-%d")
    return dt.astimezone(IST).strftime("%Y-%m-%d")

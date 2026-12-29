from __future__ import annotations

import hashlib
import hmac
import re
import time

# Indic script digit blocks -> ASCII digits
_INDIC_DIGIT_TRANS = str.maketrans(
    "०१२३४५६७८९"  # Devanagari
    "೦೧೨೩೪೫೬೭೮೯"  # Kannada
    "௦௧௨௩௪௫௬௭௮௯"  # Tamil
    "౦౧౨౩౪౫౬౭౮౯"  # Telugu
    "൦൧൨൩൪൫൬൭൮൯"  # Malayalam
    "૦૧૨૩૪૫૬૭૮૯"  # Gujarati
    "০১২৩৪৫৬৭৮৯",  # Bengali
    "0123456789" * 7,
)

_UNSAFE_DIY_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "electrical wiring or mains power",
        re.compile(
            r"\b("
            r"electrical\s+wiring|house\s+wiring|rewir(e|ing)|circuit\s+breaker|breaker\s+panel|"
            r"fuse\s+box|distribution\s+board|mcb\b|main\s+switch|live\s+wire|live\s+socket|"
            r"power\s+socket|high\s+voltage|240\s*v|230\s*v|415\s*v|three[-\s]?phase|"
            r"earthing\s+wire|inverter\s+wiring|inverter\s+repair|meter\s+box|"
            r"open\s+switchboard|switchboard\s+repair|ceiling\s+fan\s+wiring|"
            r"geyser\s+(heating\s+)?element|immersion\s+rod|ac\s+compressor|"
            r"microwave\s+capacitor|borewell\s+wiring|submersible\s+pump\s+wiring|"
            r"fix\s+(a\s+|an\s+|the\s+)?(switchboard|electrical|socket|outlet|wiring)"
            r")\b",
            re.IGNORECASE,
        ),
    ),
    (
        "gas leak, LPG cylinder, or pressurized appliance",
        re.compile(
            r"\b("
            r"gas\s+leak|lpg\s+leak|lpg\s+cylinder|cylinder\s+valve|gas\s+valve|gas\s+pipe|"
            r"gas\s+pipeline|gas\s+line|gas\s+regulator|gas\s+stove\s+leak|smell\s+of\s+gas|"
            r"cooking\s+gas|natural\s+gas|propane\s+leak|burner\s+valve|"
            r"pressure\s+cooker\s+safety\s+valve"
            r")\b",
            re.IGNORECASE,
        ),
    ),
    (
        "roof, overhead tank, or high ladder work",
        re.compile(
            r"\b("
            r"roof\s+repair|climb\s+(on\s+|onto\s+)?(the\s+)?roof|fix\s+(the\s+)?roof|"
            r"high\s+ladder|tall\s+ladder|extension\s+ladder|terrace\s+edge|"
            r"water\s+tank\s+tower|overhead\s+(water\s+)?tank|climb\s+(a\s+|the\s+)?tank|"
            r"solar\s+panel\s+wiring|roof\s+tiles"
            r")\b",
            re.IGNORECASE,
        ),
    ),
    (
        "hazardous chemicals, fuels, or poisons",
        re.compile(
            r"\b("
            r"asbestos|mix\s+bleach|bleach\s+and\s+ammonia|ammonia\s+and\s+bleach|"
            r"harpic\s+and\s+bleach|bleach\s+and\s+harpic|toilet\s+acid|"
            r"hydrochloric\s+acid|muriatic\s+acid|sulfuric\s+acid|drain\s+acid|"
            r"battery\s+acid|kerosene|petrol|rat\s+poison|pesticide\s+mixing|mercury\s+spill"
            r")\b",
            re.IGNORECASE,
        ),
    ),
    (
        "structural demolition",
        re.compile(
            r"\b("
            r"load[-\s]?bearing\s+wall|demolish\s+(a\s+|the\s+)?wall|break\s+down\s+(a\s+|the\s+)?wall|"
            r"structural\s+beam|foundation\s+crack\s+excavat"
            r")\b",
            re.IGNORECASE,
        ),
    ),
    (
        "medical emergency or surgical self-treatment",
        re.compile(
            r"\b("
            r"stitch\s+(a\s+|my\s+)?wound|suture|incision|remove\s+stitches|"
            r"set\s+a\s+broken\s+bone|pop\s+a\s+dislocated|inject\s+yourself|self[-\s]?surgery|"
            r"chest\s+pain|choking|heart\s+attack|unconscious|heavy\s+bleeding"
            r")\b",
            re.IGNORECASE,
        ),
    ),
    # Hindi (Devanagari) and Hinglish hazards
    (
        "hazardous task mentioned in Hindi",
        re.compile(
            r"(?:"
            r"गैस|सिलेंडर|बिजली|करंट|शॉर्ट\s*सर्किट|स्विच\s*बोर्ड|तार|छत|तेजाब|एसिड|जहर|मिट्टी\s*का\s*तेल|पेट्रोल"
            r"|\b(?:bijli|taar|bijli\s+ka\s+taar|current\s+wire|short\s+circuit|switch\s*board|"
            r"gas\s+(?:leak|smell|badboo)|cylinder|tezaab|chhat)\b"
            r")",
            re.IGNORECASE,
        ),
    ),
    # Kannada (script) and Kanglish hazards
    (
        "hazardous task mentioned in Kannada",
        re.compile(
            r"(?:"
            r"ಗ್ಯಾಸ್|ಸಿಲಿಂಡರ್|ಕರೆಂಟ್|ವೈರ್|ವಿದ್ಯುತ್|ಶಾರ್ಟ್\s*ಸರ್ಕ್ಯೂಟ್|ಸ್ವಿಚ್\s*ಬೋರ್ಡ್|ಮೇಲ್ಛಾವಣಿ|ಆಸಿಡ್|ವಿಷ|ಪೆಟ್ರೋಲ್|ಸೀಮೆಎಣ್ಣೆ"
            r"|\b(?:vidyut|current\s+wire|short\s+circuit|cylinder\s+leak)\b"
            r")",
            re.IGNORECASE,
        ),
    ),
]

_URL_RE = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_CITATION_RE = re.compile(r"\[\d+\]")
_MD_FORMAT_RE = re.compile(r"[`*_~#]+")
_BULLET_PREFIX_RE = re.compile(r"^\s*(?:[-•*]+|\d+[.)])\s+")
_STEP_PREFIX_RE = re.compile(r"^\s*(?:step\s*\d+\s*[:.)-]\s*|\d+\s*[.):-]\s*)", re.IGNORECASE)
_WHITESPACE_RE = re.compile(r"\s+")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?।])\s+")

# Whole Western or Indian comma-grouped numbers and decimals (e.g. 2,450 or 1,20,000 or 5.5)
_WHOLE_NUMBER_RE = re.compile(r"(?<!\d)(?:\d{1,3}(?:,\d{2,3})+|\d+)(?:\.\d+)?(?!\d)")

_UNIT_ALIASES: dict[str, str] = {
    "mg": "mg",
    "milligram": "mg",
    "milligrams": "mg",
    "mcg": "mcg",
    "ug": "mcg",
    "µg": "mcg",
    "microgram": "mcg",
    "micrograms": "mcg",
    "g": "g",
    "gm": "g",
    "gms": "g",
    "gram": "g",
    "grams": "g",
    "kg": "kg",
    "kgs": "kg",
    "ml": "ml",
    "l": "l",
    "litre": "l",
    "litres": "l",
    "liter": "l",
    "liters": "l",
    "iu": "iu",
    "unit": "units",
    "units": "units",
    "%": "%",
    "percent": "%",
    "tab": "tab",
    "tabs": "tab",
    "tablet": "tab",
    "tablets": "tab",
    "cap": "cap",
    "caps": "cap",
    "capsule": "cap",
    "capsules": "cap",
    "drop": "drops",
    "drops": "drops",
    "tsp": "tsp",
    "tbsp": "tbsp",
    "spoon": "spoon",
    "spoons": "spoon",
    "rs": "rs",
    "inr": "rs",
    "₹": "rs",
    "rupee": "rs",
    "rupees": "rs",
}

_UNIT_PATTERN = (
    r"milligrams?|micrograms?|mcg|ug|µg|mg|gms?|grams?|gm|kgs?|kg|ml|"
    r"litres?|liters?|l|iu|units?|percent|%|tablets?|tabs?|tab|"
    r"capsules?|caps?|cap|drops?|tsp|tbsp|spoons?|rupees?|inr|rs\.?|₹"
)
_NUM_UNIT_RE = re.compile(
    rf"(?<!\d)(?P<num>(?:\d{{1,3}}(?:,\d{{2,3}})+|\d+)(?:\.\d+)?)\s*(?P<unit>{_UNIT_PATTERN})\b",
    re.IGNORECASE,
)
_CURRENCY_PREFIX_RE = re.compile(
    r"(?P<unit>rs\.?|inr|₹)\s*(?P<num>(?:\d{1,3}(?:,\d{2,3})+|\d+)(?:\.\d+)?)(?!\d)",
    re.IGNORECASE,
)
_NUM_PERCENT_RE = re.compile(
    r"(?<!\d)(?P<num>(?:\d{1,3}(?:,\d{2,3})+|\d+)(?:\.\d+)?)\s*(?P<unit>%)",
)


def is_obviously_unsafe_diy(task: str) -> str | None:
    """Return a short hazard reason if the DIY task is clearly unsafe, else None."""
    if not task:
        return None
    for reason, pattern in _UNSAFE_DIY_PATTERNS:
        if pattern.search(task):
            return reason
    return None


def sanitize_spoken_text(text: str) -> str:
    """Strip URLs, markdown, citation markers, and excess whitespace for phone TTS."""
    if not text:
        return ""
    cleaned = _MD_LINK_RE.sub(r"\1", text)
    cleaned = _URL_RE.sub("", cleaned)
    cleaned = _CITATION_RE.sub("", cleaned)
    cleaned = _MD_FORMAT_RE.sub("", cleaned)
    lines = [_BULLET_PREFIX_RE.sub("", line).strip() for line in cleaned.splitlines()]
    joined = " ".join(line for line in lines if line)
    return _WHITESPACE_RE.sub(" ", joined).strip()


def clean_step_text(step: str) -> str:
    """Return a single spoken-friendly step without leading numbering."""
    cleaned = sanitize_spoken_text(step)
    cleaned = _STEP_PREFIX_RE.sub("", cleaned).strip()
    return _WHITESPACE_RE.sub(" ", cleaned).strip()


def enforce_word_budget(text: str, max_words: int) -> str:
    """Clamp spoken output to at most max_words, preferring complete sentence boundaries."""
    cleaned = _WHITESPACE_RE.sub(" ", text).strip()
    if not cleaned or max_words <= 0:
        return ""
    words = cleaned.split()
    if len(words) <= max_words:
        return cleaned

    sentences = _SENTENCE_SPLIT_RE.split(cleaned)
    kept: list[str] = []
    word_count = 0
    for sentence in sentences:
        s_words = sentence.split()
        if kept and word_count + len(s_words) > max_words:
            break
        if not kept and len(s_words) > max_words:
            trimmed = " ".join(s_words[:max_words]).rstrip(",;:-")
            return f"{trimmed}." if not trimmed.endswith((".", "!", "?", "।")) else trimmed
        kept.append(sentence)
        word_count += len(s_words)

    return " ".join(kept).strip()


def _canonicalize_number(raw: str) -> str:
    normalized = raw.translate(_INDIC_DIGIT_TRANS).replace(",", "")
    if "." in normalized:
        left, right = normalized.split(".", 1)
        left = left.lstrip("0") or "0"
        right = right.rstrip("0")
        return f"{left}.{right}" if right else left
    return normalized.lstrip("0") or "0"


def _normalize_unit(raw_unit: str) -> str:
    key = raw_unit.strip().lower().rstrip(".")
    return _UNIT_ALIASES.get(key, key)


def _extract_canonical_numbers(text: str) -> set[str]:
    norm_text = text.translate(_INDIC_DIGIT_TRANS)
    return {_canonicalize_number(m) for m in _WHOLE_NUMBER_RE.findall(norm_text)}


def _extract_num_unit_pairs(text: str) -> set[tuple[str, str]]:
    norm_text = text.translate(_INDIC_DIGIT_TRANS)
    pairs: set[tuple[str, str]] = set()
    for match in _NUM_UNIT_RE.finditer(norm_text):
        pairs.add((_canonicalize_number(match.group("num")), _normalize_unit(match.group("unit"))))
    for match in _CURRENCY_PREFIX_RE.finditer(norm_text):
        pairs.add((_canonicalize_number(match.group("num")), _normalize_unit(match.group("unit"))))
    for match in _NUM_PERCENT_RE.finditer(norm_text):
        pairs.add((_canonicalize_number(match.group("num")), "%"))
    return pairs


def verify_numbers_grounded(
    answer: str,
    source_document: str,
    question: str = "",
) -> bool:
    """Ensure every number (comma/Indic aware) and (number, unit) pair is verbatim-grounded."""
    answer_nums = _extract_canonical_numbers(answer)
    answer_pairs = _extract_num_unit_pairs(answer)
    if not answer_nums and not answer_pairs:
        return True

    combined_source = f"{source_document}\n{question}"
    allowed_nums = _extract_canonical_numbers(combined_source)
    if not answer_nums.issubset(allowed_nums):
        return False

    if answer_pairs:
        allowed_pairs = _extract_num_unit_pairs(combined_source)
        if not answer_pairs.issubset(allowed_pairs):
            return False

    return True


def verify_sarvam_webhook_signature(
    raw_body: bytes,
    signature_header: str | None,
    timestamp_header: str | None,
    signing_secret: str,
    tolerance_seconds: int = 300,
    now_epoch: int | None = None,
) -> bool:
    """Verify Sarvam HMAC-SHA256 webhook signature with timestamp replay protection."""
    secret = signing_secret.strip()
    sig = (signature_header or "").strip()
    ts_raw = (timestamp_header or "").strip()
    if not secret or not sig or not ts_raw:
        return False

    try:
        req_ts = int(ts_raw)
    except ValueError:
        return False

    now = int(time.time()) if now_epoch is None else now_epoch
    if abs(now - req_ts) > max(0, tolerance_seconds):
        return False

    if not sig.startswith("sha256="):
        return False

    message = ts_raw.encode("utf-8") + b"." + raw_body
    expected_hex = hmac.new(
        secret.encode("utf-8"),
        message,
        hashlib.sha256,
    ).hexdigest()
    expected_sig = f"sha256={expected_hex}"
    return hmac.compare_digest(expected_sig, sig)

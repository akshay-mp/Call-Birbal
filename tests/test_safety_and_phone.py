from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from birbal_backend.models import UserProfile, VaultDocument
from birbal_backend.phone import ist_date_str, normalize_phone
from birbal_backend.safety import (
    clean_step_text,
    enforce_word_budget,
    is_obviously_unsafe_diy,
    sanitize_spoken_text,
    verify_numbers_grounded,
    verify_sarvam_webhook_signature,
)
from birbal_backend.storage import LocalJsonStore


def test_normalize_phone_indian_formats() -> None:
    assert normalize_phone("9876543210") == "+919876543210"
    assert normalize_phone("09876543210") == "+919876543210"
    assert normalize_phone("919876543210") == "+919876543210"
    assert normalize_phone("+91 98765-43210") == "+919876543210"
    assert normalize_phone("+1 (415) 555-0100") == "+14155550100"
    assert normalize_phone("") == ""


def test_ist_date_rollover() -> None:
    dt = datetime(2026, 12, 26, 19, 0, tzinfo=UTC)
    assert ist_date_str(dt) == "2026-12-27"


def test_multilingual_unsafe_diy_detection() -> None:
    # English + Indian domestic hazards
    assert is_obviously_unsafe_diy("fix electrical wiring in kitchen") is not None
    assert is_obviously_unsafe_diy("replace geyser heating element") is not None
    assert is_obviously_unsafe_diy("check LPG leak near gas valve") is not None
    assert is_obviously_unsafe_diy("fix pressure cooker safety valve") is not None
    assert is_obviously_unsafe_diy("climb overhead water tank") is not None
    assert is_obviously_unsafe_diy("mix harpic and bleach") is not None
    # Hindi & Hinglish
    assert is_obviously_unsafe_diy("गैस सिलेंडर से बदबू आ रही है") is not None
    assert is_obviously_unsafe_diy("bijli ka taar theek karna") is not None
    # Kannada & Kanglish
    assert is_obviously_unsafe_diy("ಕರೆಂಟ್ ವೈರ್ ರಿಪೇರಿ ಮಾಡುವುದು ಹೇಗೆ") is not None
    assert is_obviously_unsafe_diy("vidyut switch board repair") is not None
    # Safe tasks
    assert is_obviously_unsafe_diy("fix a leaking tap") is None
    assert is_obviously_unsafe_diy("remove a tea stain from cotton") is None


def test_spoken_sanitization_step_cleanup_and_word_budget() -> None:
    raw = "**Hello** visit [APMC](https://example.com) or https://foo.bar [2]\n- Next line"
    assert sanitize_spoken_text(raw) == "Hello visit APMC or Next line"
    assert clean_step_text("Step 2: **Close** the valve.") == "Close the valve."
    assert clean_step_text("3) Wipe dry.") == "Wipe dry."

    two_sent = "First sentence is short. Second sentence makes the whole text exceed the limit."
    assert enforce_word_budget(two_sent, max_words=6) == "First sentence is short."
    long_one = " ".join(["word"] * 20)
    clamped = enforce_word_budget(long_one, max_words=5)
    assert len(clamped.split()) == 5
    assert clamped.endswith(".")


def test_verify_numbers_grounded_indian_commas_indic_and_units() -> None:
    doc = "Tab Amlong 5 mg once daily. Paid Rs. 2,450 on 18 April 2025. Value 1,20,000."
    # Comma-formatted numbers canonicalize properly
    assert verify_numbers_grounded("Paid Rs. 2450 on 18 April 2025.", doc)
    assert verify_numbers_grounded("Paid ₹ 2,450.", doc)
    assert verify_numbers_grounded("Value is 120000.", doc)
    # Fragment from Indian comma number MUST fail
    assert not verify_numbers_grounded("Value is 20.", doc)
    # Indic digits match ASCII canonically
    assert verify_numbers_grounded("Tab Amlong ५ mg once daily.", doc)
    assert verify_numbers_grounded("Tab Amlong ೫ mg once daily.", doc)
    # Dosage unit swap MUST fail
    assert not verify_numbers_grounded("Tab Amlong 5 ml once daily.", doc)
    assert not verify_numbers_grounded("Tab Amlong 5 mcg once daily.", doc)
    # Unit aliases match safely (tablets <-> tab, gm <-> g)
    assert verify_numbers_grounded(
        "Take 1 tablet daily.",
        "Take 1 tab daily after food.",
    )
    assert verify_numbers_grounded(
        "The document from 2025 lists Tab Amlong 5 mg.",
        "Tab Amlong 5 mg.",
        question="What does my 2025 prescription say?",
    )


async def test_local_json_store_persists_across_instances(tmp_path: Path) -> None:
    store_file = tmp_path / "store.json"
    store1 = LocalJsonStore(str(store_file))
    await store1.upsert_user(
        UserProfile(phone="9876543210", caller_name="Lakshmi", preferred_language="Kannada")
    )
    await store1.upsert_vault_doc(
        VaultDocument(
            phone="+919876543210",
            title="Prescription",
            content="Tab Amlong 5 mg.",
            tags=["BP", "Amlong"],
        )
    )
    added, total = await store1.record_call_duration("+919876543210", "2026-12-26", "c1", 120.0)
    assert added is True
    assert total == 120.0

    store2 = LocalJsonStore(str(store_file))
    user = await store2.get_user("+919876543210")
    assert user is not None and user.caller_name == "Lakshmi"
    docs = await store2.list_vault_docs("+919876543210")
    assert len(docs) == 1
    assert docs[0].tags == ["BP", "Amlong"]
    added_dup, total_dup = await store2.record_call_duration(
        "+919876543210", "2026-12-26", "c1", 120.0
    )
    assert added_dup is False
    assert total_dup == 120.0


def test_verify_sarvam_webhook_signature() -> None:
    import hashlib
    import hmac

    secret = "whsec_test_secret_123"
    raw_body = b'{"deployment_id":"dep-1","duration":12.5}'
    ts = "1700000000"
    sig = "sha256=" + hmac.new(
        secret.encode("utf-8"),
        ts.encode("utf-8") + b"." + raw_body,
        hashlib.sha256,
    ).hexdigest()

    assert verify_sarvam_webhook_signature(
        raw_body, sig, ts, secret, tolerance_seconds=300, now_epoch=1700000100
    )
    # Tampered body
    assert not verify_sarvam_webhook_signature(
        b'{"deployment_id":"dep-1","duration":99.0}',
        sig,
        ts,
        secret,
        tolerance_seconds=300,
        now_epoch=1700000100,
    )
    # Expired timestamp
    assert not verify_sarvam_webhook_signature(
        raw_body, sig, ts, secret, tolerance_seconds=300, now_epoch=1700001000
    )
    # Missing headers or wrong prefix
    assert not verify_sarvam_webhook_signature(raw_body, None, ts, secret, now_epoch=1700000100)
    assert not verify_sarvam_webhook_signature(raw_body, sig, None, secret, now_epoch=1700000100)
    assert not verify_sarvam_webhook_signature(
        raw_body, sig.replace("sha256=", "sha1="), ts, secret, now_epoch=1700000100
    )

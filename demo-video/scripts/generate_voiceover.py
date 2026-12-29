#!/usr/bin/env python3
"""Generate normalized Sarvam Bulbul v3 voiceover clips for the Call Birbal demo video."""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = Path(__file__).resolve().parents[1] / "assets" / "voice"

LINES: list[tuple[str, str]] = [
    (
        "vo_1_hook",
        "AI can write entire codebases, yet our parents still struggle with tiny phone screens and handwritten prescriptions.",
    ),
    (
        "vo_2_verify",
        "With Call Birbal, family uploads a prescription once, checks every highlighted dose side by side, and approves it as verified ground truth.",
    ),
    (
        "vo_3_call",
        "Then parents just make a normal phone call. No apps, no typing. Birbal greets them in their language and reads every dosage verbatim: Tab Amlong 5 mg once daily after breakfast.",
    ),
    (
        "vo_4_safety",
        "It checks live local market prices, guides safe household fixes step by step, and immediately blocks dangerous gas or electrical tasks.",
    ),
    (
        "vo_5_reminder",
        "At 8:30 every morning, Birbal calls automatically for medicines, retries if missed, and logs every answer for the family.",
    ),
    (
        "vo_6_outro",
        "Call Birbal. Ground-truth AI that speaks your parents' language, in one familiar phone call.",
    ),
]


def _probe_duration(path: Path) -> float:
    out = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        text=True,
    ).strip()
    return float(out)


def _normalize_wav(src: Path, dst: Path) -> None:
    subprocess.check_call(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(src),
            "-af",
            "silenceremove=start_periods=1:start_duration=0.05:start_threshold=-45dB,loudnorm=I=-16:TP=-1.5:LRA=11",
            "-ar",
            "44100",
            "-ac",
            "1",
            str(dst),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def main() -> int:
    load_dotenv(ROOT / ".env")
    api_key = os.environ.get("SARVAM_API_KEY", "").strip()
    if not api_key:
        print("ERROR: SARVAM_API_KEY missing in .env", file=sys.stderr)
        return 1

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    speakers_to_try = ["shubh", "aditya", "rahul", "ritu"]
    chosen_speaker: str | None = None
    durations: dict[str, float] = {}

    headers = {
        "api-subscription-key": api_key,
        "Content-Type": "application/json",
    }

    with httpx.Client(timeout=30.0) as client:
        for clip_id, text in LINES:
            raw_wav = OUT_DIR / f"{clip_id}_raw.wav"
            final_wav = OUT_DIR / f"{clip_id}.wav"

            candidates = [chosen_speaker] if chosen_speaker else speakers_to_try
            success = False
            last_err = ""
            for spk in candidates:
                resp = client.post(
                    "https://api.sarvam.ai/text-to-speech",
                    headers=headers,
                    json={
                        "text": text,
                        "language_code": "en-IN",
                        "model": "bulbul:v3",
                        "speaker": spk,
                        "pace": 1.06,
                    },
                )
                if resp.status_code == 200:
                    data = resp.json()
                    audios = data.get("audios") or []
                    if not audios:
                        last_err = f"empty audios for speaker={spk}"
                        continue
                    raw_wav.write_bytes(base64.b64decode("".join(audios)))
                    chosen_speaker = spk
                    success = True
                    break
                last_err = f"HTTP {resp.status_code} ({spk}): {resp.text[:250]}"

            if not success:
                print(f"ERROR generating {clip_id}: {last_err}", file=sys.stderr)
                return 1

            _normalize_wav(raw_wav, final_wav)
            raw_wav.unlink(missing_ok=True)
            dur = round(_probe_duration(final_wav), 3)
            durations[clip_id] = dur
            print(f"OK {clip_id}.wav  speaker={chosen_speaker}  duration={dur:.3f}s")

    meta_path = OUT_DIR / "durations.json"
    meta_path.write_text(json.dumps({"speaker": chosen_speaker, "durations": durations}, indent=2))
    print(f"Saved {meta_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

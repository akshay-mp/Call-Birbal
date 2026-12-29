#!/usr/bin/env python3
"""Generate normalized Sarvam Bulbul v3 voiceover clips for demo-video-v2."""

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
        "One wrong digit on a prescription isn't a typo. And elders shouldn't need ten apps just to be sure.",
    ),
    (
        "vo_2_verify",
        "Family snaps a photo once in the Caretaker Portal, checks every dose, and approves it as ground truth.",
    ),
    (
        "vo_3_call",
        "Then Amma dials one phone number. Birbal answers in her own language, quoting five milligrams verbatim.",
    ),
    (
        "vo_4_proof",
        "Today's market prices in plain words. Safe tap fixes step by step. And gas or wiring hazards? Blocked in fourteen milliseconds.",
    ),
    (
        "vo_5_reminder",
        "At eight thirty sharp, Birbal calls her automatically for medicines — with smart retries, and live proof for family.",
    ),
    (
        "vo_6_outro",
        "Call Birbal. No apps, no fear — just a trusted voice, one call away.",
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
            "silenceremove=start_periods=1:start_duration=0.05:start_threshold=-45dB,loudnorm=I=-15.5:TP=-1.5:LRA=11",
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
    speaker = "shubh"
    durations: dict[str, float] = {}
    headers = {"api-subscription-key": api_key, "Content-Type": "application/json"}

    with httpx.Client(timeout=30.0) as client:
        for clip_id, text in LINES:
            raw_wav = OUT_DIR / f"{clip_id}_raw.wav"
            final_wav = OUT_DIR / f"{clip_id}.wav"
            resp = client.post(
                "https://api.sarvam.ai/text-to-speech",
                headers=headers,
                json={
                    "text": text,
                    "language_code": "en-IN",
                    "model": "bulbul:v3",
                    "speaker": speaker,
                    "pace": 1.08,
                },
            )
            if resp.status_code != 200:
                print(f"ERROR {clip_id}: HTTP {resp.status_code}: {resp.text[:250]}", file=sys.stderr)
                return 1
            audios = resp.json().get("audios") or []
            if not audios:
                print(f"ERROR {clip_id}: empty audio payload", file=sys.stderr)
                return 1
            raw_wav.write_bytes(base64.b64decode("".join(audios)))
            _normalize_wav(raw_wav, final_wav)
            raw_wav.unlink(missing_ok=True)
            dur = round(_probe_duration(final_wav), 3)
            durations[clip_id] = dur
            print(f"OK {clip_id}.wav  speaker={speaker}  duration={dur:.3f}s")

    meta_path = OUT_DIR / "durations.json"
    meta_path.write_text(json.dumps({"speaker": speaker, "durations": durations}, indent=2))
    print(f"Saved {meta_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

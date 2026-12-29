# Call Birbal — "5 mg, Never 50." Review Note (`demo-video-v2`)

## Creative Format & Why It Stands Out
Instead of another whiteboard or slide-deck walkthrough, **`demo-video-v2`** fuses **4 live cinema shots** (reused directly from the user's open Google Flow project — zero new credits spent) with **real 2× DPR Caretaker Portal UI** and **high-craft kinetic product-demo visual play**:
- **Frame-0 social hook + slot-machine match-cut:** Opens immediately on bold `50 mg`, slashes it, mechanically rolls to `5 mg` in `#FFF3B0`, then expands that pill into live cinema (`amma_prescription.mp4`).
- **Establish → Isolate → Click → Iris from click:** Pairs the smiling son (`son_desk_clean.mp4`) with the flat real Caretaker Portal screenshot, isolates a 1.8× real verification card, drives an oversized cursor onto **`Approve as Ground Truth`**, and bursts a Birbal-teal iris **dead-center** out of the clicked button.
- **Full-bleed cinema voice call + deterministic equalizer + language roller:** Smiling Amma on her phone (`amma_call_clean.mp4`) beside a directional teal matte, timeline-driven waveform bars (zero `Math.random()` / `repeat: -1`), rolling `ಕನ್ನಡ → हिन्दी → English` chip, and verbatim `5 mg` quote card.
- **Single-container morphing proof stage + colour floods:** One container morphs cleanly across ivory (Mysore tomato price lookup) → deep teal (leaking tap DIY steps `1–2–3`) → hazard crimson (native Hindi gas leak query + slamming `HTTP 422 · Blocked in 14 ms` Safety Shield).
- **Mechanical split-flap `08:30 IST` clock + dual-world payoff:** Flips `08:29 → 08:30 IST`, carries cleanly top-left while unveiling Amma safely turning off her kitchen tap (`amma_home_clean.mp4`) next to a phone-legible **`ANSWERED`** proof card and real Call History strip.
- **Performed signature end card:** Oversized cursor clicks the minimalist Birbal ring-and-wave emblem, triggering a rising deep-teal liquid fill before **`Call Birbal`** wipes in and holds dead still for `3.8 s`.

## Visual Review Pass Fixes
1. **Eliminated Flow mid-clip cuts & garbled AI phone text:** Inspecting `contact-sheet-1/2.jpg` caught that `amma_call.mp4` cut to the son at `~2.2 s`, `amma_home.mp4` cut to a CGI gas-stove dome at `~2.7 s`, and `son_desk.mp4` showed garbled phone text. Re-trimmed to clean single-shot slow-mo windows (`amma_call_clean.mp4` = `0.00–1.95s` @ `3.2×`, `son_desk_clean.mp4` = `2.65–7.00s` @ `1.35×`, `amma_home_clean.mp4` = `0.00–2.55s` @ `2.7×`) and verified frame-by-frame in `v2_fix/contact-sheet.jpg`.
2. **Centered iris-from-click burst:** Nudged `s2_verify` cursor target and iris origin from `(1340, 710)` to `(1330, 752)` so the teal circle erupts dead-center out of `"Approve as Ground Truth"`.
3. **Resolved all `hyperframes check` findings (`0 errors, 0 warnings`):** Frame-0 hero visible immediately (`first_frame_empty`), `data-layout-allow-occlusion` on the expanding pill seam, faded `s2-establish` behind `s2-isolate` (`contrast_aa_failure`), bumped `s2-url` & `s3-chip` to `28 px`, scaled carried `08:30 IST` clock to `0.50` (`IST` renders at `31 px`), and tightened `s4_proof` Step 3 & shield copy to pass reading-time floors.

## Measured vs. Looked At
- **Measured:** `hyperframes check --json` (0 errors, 0 warnings across lint, runtime, layout, contrast, craft, audio), `ffprobe` durations/resolutions, and `hyperframes audio` loudness/peaks.
- **Looked at:** `v2_sheet/contact-sheet-1.jpg`, `v2_sheet/contact-sheet-2.jpg`, raw clip boundary frames, and `v2_fix/contact-sheet.jpg` (`6.5s, 11.05s, 14.8s, 17.1s, 29.8s, 38.95s`).
- **Not heard:** Audio mix (Sarvam Bulbul v3 VO + 4 bundled SFX, no BGM track) was measured programmatically (`loudness`, `truePeakDb`, clipping count), not listened to by human ears.

# Call Birbal Demo Film — Review Note

## Creative Calls
- **Selected storyline:** Option A ("One Prescription, Two Phones") — follows one real dosage (`Tab Amlong 5 mg`) from a sunlit prescription pad into the real Caretaker Portal draft review, through approval, into Amma's phone call, across live lookup / DIY / multilingual safety gates, and into the `08:30 IST` reminder call & call log.
- **Not built:** Option B ("08:30 AM in Mysore" split-screen) and Option C ("5 mg, Never 50" match-cut editorial). Recorded in `STORYLINES.md`.
- **Visual sources:** Real 2× DPR captures of the live Caretaker Portal (`portal_draft_review.png`, `portal_verified_vault.png`, `portal_reminders.png`, `portal_calls.png`) plus two bespoke editorial daylight photographs (`prescription_desk.jpg`, `elder_phone_call.jpg`). Zero fake mockups or generic dark-void UI.
- **Audio:** Sarvam Bulbul v3 (`en-IN`, speaker `shubh`) narration normalized to −16 LUFS + 4 HyperFrames bundled SFX (`click`, `pop`, `whoosh`, `chime`) timed with peaks 1 frame after visual hits.

## Review Pass Fixes
1. `s5_reminder`: Fixed collapsed `0px` width on `.s5-clock-window` that hid `08:29 IST` / `08:30 IST`, changed screenshot framing from `cover` to `contain` so zero text crops, bumped caption bar to 28 px, and added `data-hold`.
2. `s1_hook`: Shifted headline left (`width: 670px, 76px`) and focus box / pill right so zero collision; added `immediateRender: false` on exit `fromTo` tweens.
3. `s2_verify`: Moved cursor click target cleanly onto the `"Approve as Ground Truth"` button (`x: 325, y: 922`) and added `immediateRender: false` on repeated `fromTo` tweens.
4. `s3_call`: Bumped quote eyebrow to 28 px, pulled verbatim card arrival slightly earlier (`4.6s`), and added `immediateRender: false` on `#s3-hl`.
5. `s4_safety`: Tightened Beat 1 & Beat 2 sub-lines to eliminate `line_unread` warnings.
6. `s6_outro`: Tightened claim line to `"AI that speaks your parents' language."` and added `immediateRender: false` on exit `fromTo`.
7. `index.html`: Moved overlapping `sfx_s2_verified` onto its own Studio lane (`data-track-index="4"`).

## What Was Measured vs Looked At
- **Measured:** `npx hyperframes check --json` (0 errors, 0 lint/layout/contrast/audio warnings), `ffprobe` durations of all 6 voiceover clips & final MP4, and `npx hyperframes audio` loudness/peaks on the SFX and final render.
- **Looked at:** `review-beats-1/2.jpg`, `review-phone-1/2.jpg`, and targeted `contact-sheet.jpg` (`2.7s, 9.8s, 19.9s, 31.6s, 32.5s, 35.5s, 39.2s, 44.95s`).
- **Not heard:** Audio mix was measured programmatically (`loudness`, `truePeakDb`, clipping count), not listened to by human ears.

## Weakest Shot & Next Iteration
- `s5_reminder` proof screen (`35.5s`) displays two full portal pages side by side; with more time, a punch-in zooming specifically onto the green `answered` chip and the expanded 4-turn transcript would make it even more legible on phones.
- Once ComfyUI (`Z-Image-Turbo` / `Qwen`) URL is shared, we can also swap in custom ComfyUI frames or add a subtle background music bed (currently VO + SFX only).

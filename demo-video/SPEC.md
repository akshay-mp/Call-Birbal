# Call Birbal — Demo Film Spec

```text
GOAL:    Make a stranger feel why Call Birbal matters in 45s by following one real dosage ("Tab Amlong 5 mg") from prescription upload to verified ground truth to Amma's ear and 8:30 AM reminder call.
OUTPUT:  HyperFrames, 1920 x 1080, 30 fps
TIME:    45.2 s x 30 fps = 1356 frames (clocked to Sarvam Bulbul v3 en-IN narration, speaker: shubh)
LOOK:    ground #F6F3EC (warm ivory editorial stage), deep-teal world #0F5C4D,
         ink #1A2621, muted #5A6A63, border #DFD8CA;
         single dosage highlight #FFF3B0 (ink #1A2621), safety amber #C96F2D, verified green #0F5C4D on #E6F4EE;
         display: Outfit 700/800, 64–96px, -0.02em tracking;
         body: Inter 400/600/700, 28–38px;
         tabular numbers: Space Mono 700 for 08:30 IST, prices, and 5 mg;
         medium: real Caretaker Portal 2x DPR captures + editorial photography + crisp vector UI overlays;
         depth: soft contact shadow 0 24px 60px rgba(26,38,33,0.16).
OBJECTS: prescription_desk.jpg (Dr. R. Raghavan pad with "Tab Amlong 5 mg once daily after breakfast"),
         portal_draft_review.png (real side-by-side draft UI), portal_verified_vault.png (real verified UI),
         elder_phone_call.jpg (grandmother smiling on phone in Mysore veranda),
         portal_reminders.png & portal_calls.png (real reminder delivery & transcript UI),
         64px solid pointer cursor, safety shield icon, deep-teal B mark.
MOTION:  arrivals: expo.out (0.45–0.7s); camera moves & color flood: power2.inOut (0.55–0.85s);
         exits: power3.in (0.22–0.32s); badge locks: back.out(1.4) (0.35s);
         landed titles hold dead still; zero floating/breathing loops; deterministic waveform driven by tl progress.
SHOTS:
  s1_hook     [0.00–6.00s,  0–180f]:   Full-bleed prescription_desk.jpg -> gentle push-in + bracket lock on "5 mg" -> headline "Apps weren't built for our parents" -> lift yellow "5 mg" pill into s2.
  s2_verify   [6.00–13.60s, 180–408f]: Real portal_draft_review.png -> punch-in toward Approve button -> 64px cursor clicks "Approve as Ground Truth" -> click SFX -> morph swap to portal_verified_vault.png + green "Verified Ground Truth" badge.
  s3_call     [13.60–23.80s, 408–714f]: Teal color flood -> elder_phone_call.jpg left + live voice stage right -> deterministic waveform bars -> "No apps. Just a phone call." -> verbatim answer card "Tab Amlong 5 mg once daily after breakfast."
  s4_safety   [23.80–31.30s, 714–939f]: Three sequential full-stage wipes (never 3 cards in a row): live market price ("Rs. 28 / kg") -> safe tap DIY (Step 1 of 5) -> multilingual gas-leak safety shield ("Blocked · Call a technician").
  s5_reminder [31.30–38.50s, 939–1155f]: Giant Space Mono clock flips 08:29 -> 08:30 IST with chime SFX -> calling banner -> pull back to real portal_reminders.png ("answered") and portal_calls.png ("Resolved").
  s6_outro    [38.50–45.20s, 1155–1356f]: Warm ivory stage -> claim "No apps for parents. Just one familiar phone call." -> sound-wave bars converge into teal "B" mark + "Call Birbal" wordmark wipe + "Kannada · Hindi · English" subtitle, held 2.0s.
BANNED:  Dark void with floating windows, 3D-tilted product UI, glow/bloom/particles, 3 cards in a row, corner-docked logo, drifting titles, text below 28px, blank frame 0, synthesized tones.
QA:      Verify frame 0 thumbnail (non-empty prescription desk), cursor click alignment in s2, right-half negative-space legibility over elder_phone_call.jpg in s3, 3 distinct wipe states in s4, clean 08:30 IST + portal proof in s5, centered outro mark hold in s6, and phone-width (360px) legibility across all beats.
```

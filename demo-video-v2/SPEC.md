# Call Birbal — "5 mg, Never 50." Launch Film Spec (`demo-video-v2`)

## Format & Clock
- **Canvas:** `1920×1080`, `30 fps`, SDR sRGB
- **Duration:** `39.2 s` (clocked strictly to Sarvam Bulbul v3 voiceover clips + crisp visual breaths + 2.4 s end-card hold)
- **Visual System:** Live moving Google Flow cinema footage fused with flat 2× DPR real Caretaker Portal UI, kinetic slot-machine typography, single-container morphing proof stage with color floods, mechanical split-flap clock, and performed cursor-filled signature end card.
- **Voiceover:** Sarvam Bulbul v3 (`en-IN`, speaker `shubh`, `pace=1.08`), normalized to `-15.5 LUFS / -1.5 dBTP` (44.1 kHz mono).
- **Sound Effects:** Bundled local SFX placed with peaks landing 1 frame (`+0.033s`) after visual hits (`click.mp3` peak `0.073s`, `pop.mp3` peak `0.120s`, `whoosh.mp3` peak `0.162s`, `chime.mp3` peak `0.229s`). No synthesized tones or fake music beds.

## Palette & Typography
- **Warm Ivory ground:** `#F6F3EC`
- **Birbal Deep Teal:** `#0F5C4D`
- **Primary Ink:** `#1A2621`
- **Muted Sage:** `#4E6058`
- **Dosage Highlight:** `#FFF3B0`
- **Safety Amber:** `#C96F2D`
- **Hazard Crimson:** `#8F1D1D`
- **Surface White:** `#FFFFFF` (border `#DFD8CA`)
- **Fonts (bundled):** `Outfit` (display headlines & mark), `Inter` (UI & body), `Space Mono` (tabular digits, clock, HTTP codes, timings)
- **Minimum readable label size:** `>= 28 px` at 1080p inside the 80% title-safe box (`x: 192..1728, y: 108..972`).

## Scene Timing (derived from `assets/voice/durations.json`)
| Scene | File | Start | Duration | VO Start | VO Dur | Transition Out |
|---|---|---:|---:|---:|---:|---|
| 1. Hook (`50 mg → 5 mg`) | `compositions/s1_hook.html` | `0.00 s` | `5.60 s` | `0.45 s` | `4.802 s` | Object becomes world (`#FFF3B0` pill expands) |
| 2. Verify (Portal + Click) | `compositions/s2_verify.html` | `5.60 s` | `5.80 s` | `5.85 s` | `4.966 s` | Iris from click (`clip-path: circle()` teal) |
| 3. Call (Live Cinema + Verbatim) | `compositions/s3_call.html` | `11.40 s` | `6.10 s` | `11.65 s` | `5.146 s` | Whip smear (horizontal `power3.in`) |
| 4. Proof (Morph + Floods + Shield) | `compositions/s4_proof.html` | `17.50 s` | `8.30 s` | `17.70 s` | `7.598 s` | Dip cut (3-frame 40% darken) |
| 5. Reminder (`08:30 IST` + Dual World) | `compositions/s5_reminder.html` | `25.80 s` | `6.80 s` | `26.05 s` | `5.839 s` | Ivory carry sweep |
| 6. Outro (Performed Signature Mark) | `compositions/s6_outro.html` | `32.60 s` | `6.60 s` | `32.85 s` | `3.844 s` | Held dead still `>= 2.2 s` |

**Total root duration:** `39.20 s`

## Banned Defaults
- No 3D-tilted product UI screenshots
- No 3-card feature list grid
- No generic slide-up fades on every headline
- No floating/pulsing/breathing loops on UI or titles
- No unseeded `Math.random()`, `Date.now()`, timers, or `repeat: -1`
- No invented dashboards or fake product buttons
- No CSS `filter` grades on `<video>` or `<img>` (keep footage natural)
- No transforms directly on timed `<video>` elements (wrap/mask cleanly)

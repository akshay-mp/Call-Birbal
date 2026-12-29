# Edit, cutdowns and post copy — "Namaskara, Lakshmi."

Companion files: [01-shooting-script.md](01-shooting-script.md) · [02-pre-shoot-checklist.md](02-pre-shoot-checklist.md)

---

## Look

Take the palette from the portal itself (`birbal_backend/web/index.html:8-26`). The film should look like the product.

| Token | Hex | In the film |
|---|---|---|
| Cream | `#f6f3ec` | End card, text chips, caption box |
| Teal | `#0f5c4d` | Headline text, the phone number |
| Terracotta | `#c96f2d` | One accent only: the two moments a call happens |
| Ink | `#1a2621` | Body text |
| Yellow highlight | `#fff3b0` | **The motif.** Marks every number a human checked |

- **The motif.** Yellow means "a person approved this." It appears three times: on the portal card, on the flashback, and on the dose in the caption when Birbal says it. Nowhere else.
- **The B tile.** Build the end card from the same CSS as the portal: a white rounded square, 9 px radius at 28 px, with a bold teal "B" (`index.html:43-48`). Scale it up.
- **Type.** The portal uses the system font stack. Use the editing machine's system UI font. No display face.
- **The split.** 50 / 50 with a thin cream gutter. The right side is always a real screen recording. Never a mockup.
- **Cuts.** Hard cuts inside the call; the conversation is continuous, so no dissolves while anyone is speaking. One slow push-in when the split opens in Beat 2.

### Sound

- No music until the end card. A low bed there is optional.
- The two rings are the loudest sounds in the film: the call key in Beat 1, the keypad phone in Beat 5.
- Keep the real pause before each answer, trimmed to no more than about three seconds. If it is cut to nothing the film feels canned, and the wait is part of the honesty.

---

## Privacy pass (do not skip)

The elder's real phone number is printed in all of these places:

- the elder card on **Elders**
- every card on **Vault & OCR**, drafts and verified
- every reminder card and every row under *Recent Delivery Attempts*
- every **Call History** card
- the *Elder* dropdown on the upload and reminder forms

For every right-hand frame, either track a blur over the number or cover it with a neutral patch (`+91 ••••• •••`) on a cream chip. Cropping it out is fine if the card still reads. Review at 100%, frame by frame. Also check the screen recordings for the lock screen, the passcode, and the `IST Date:` line if you would rather not show the shoot date.

---

## Captions

- **Left frame, lower third.** Two lines. Kannada on top in white; English beneath in cream. On a 60% ink box.
- **Right frame, top left.** The beat's text on a cream chip, teal type, eight words or fewer, held for the whole beat.
- **Sizes at 1080p.** Kannada 46 px semibold. English 34 px. Beat text 40 px.
- **9:16 layout.** Elder on top, portal below. Keep captions clear of the top 200 px and the bottom 250 px, where the platform's own controls sit.

### Where the words come from

1. **The elder's Kannada:** transcribe from the recording. Clean up filler, keep the phrasing.
2. **Birbal's Kannada:** transcribe from the recording. It is generated live by Sarvam and will not match anything written in advance.
3. **The English for Birbal's lines:** cross-check with **Call History** → `Toggle transcript`. The portal shows the English text Sarvam returns. If it is a clean translation, use it.
4. Burn captions into every cut, and also export an `.srt` for LinkedIn.

---

## Cutdowns

| Cut | Length | Source | Where it goes |
|---|---|---|---|
| **Master 16:9** | 48 s | Beats 1–7 | LinkedIn. Burned captions plus an `.srt`. |
| **Vertical 9:16** | 45 s | Same takes, restacked | X. Re-post on LinkedIn a week later. |
| **X clip** | 13 s | Beat 5 from Shot G, then a 2 s end card | X. Opens on the tap, not the thumb hovering. |
| **"5 mg" clip** | 12 s | Beat 3, then a 2 s end card | X and LinkedIn. The verbatim moment on its own. |
| **Demo Day** | 60 s | Master, plus Shot F in full after Beat 3, plus a 6 s end card | On screen, then dial the number live on stage. |

- **X clip text:** "One take." over the Shot G footage. Then "One tap from family. Birbal made the call."
- **"5 mg" clip text:** "Word for word." Then "From a document her family approved."
- **Shot G is the only footage that may carry "one take · unedited".** The split-screen is an edit of separate captures and is never labelled otherwise.

### End card

Cream background. The B tile. **Call Birbal** in teal, 72 px. "For everyone who never downloaded an app." in ink, 36 px. The number in teal, 56 px, tabular figures: `+91 80642 78340` `[CONFIRM LIVE]`. Below it, small: "Works on any phone. Kannada, Hindi, English and more." Hold at least three seconds.

---

## Before you publish

- [ ] The number on the end card is the live one. Dial it.
- [ ] The line can take the volume a post brings. Check the Sarvam dashboard's limits and your telephony balance.
- [ ] Unknown callers get the generic path and cannot reach any elder's documents. You tested this in checklist §2.
- [ ] Privacy pass done on every cut, including the short ones.
- [ ] Every caption matches the audio, not the script.

---

## Post copy

Brackets are yours to fill. Keep only what is true.

### LinkedIn

> My [relation] has never installed an app.
>
> They pick up a keypad phone, call a number, and Birbal answers in Kannada, by name. It reads their prescription back word for word, because someone in the family approved it first. If the model drifts by even one unit, mg instead of ml, the answer is thrown away before it is spoken.
>
> One tap from me, and it calls them.
>
> No app. No login. Just a phone call.
>
> Call it yourself: +91 80642 78340 `[CONFIRM LIVE]`
>
> Numbers that aren't registered get a polite generic greeting. Nobody's documents are reachable.

- The first line only if it is true.
- Say in the post which languages the call in the video uses.

### X

> No app. No login. A phone call.
>
> My [relation] asks Birbal for their BP dose in Kannada. It answers word for word from a prescription I approved. One tap, and it calls them.
>
> Call it: +91 80642 78340 `[CONFIRM LIVE]`

About 200 characters with a one-word relation, so it fits with room for the video. Drop the bracket once the number is confirmed.

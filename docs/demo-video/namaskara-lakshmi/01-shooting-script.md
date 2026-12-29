# "Namaskara, Lakshmi." — shooting script

**Call Birbal** · split-screen live-call film · 48 s · 16:9 master, 9:16 crop

> The real call is the soundtrack. There is no narrator. The viewer learns everything from what is said on the line and read in the captions.

**Name and pronouns.** On-screen copy is written with she/her and the name "Lakshmi" to match the demo persona in the plan. Birbal greets the caller with whatever is in the portal's *Name* field. If the person on camera uses a different name, or he/his or they/their, change the copy to match. Nothing else in this script depends on it.

Companion files: [02-pre-shoot-checklist.md](02-pre-shoot-checklist.md) · [03-edit-and-cutdowns.md](03-edit-and-cutdowns.md)

---

## Audio tags

| Tag | Meaning |
|---|---|
| `BACKEND` | Wording the backend is built to return (`birbal_backend/services.py`, `birbal_backend/reminders.py`). The Sarvam agent speaks the final line in Kannada. Caption from the recording, never from this page. |
| `LLM` | Generated fresh on every call under a fixed rule (the reminder confirmation). Never the same twice. |
| `CAPTURE` | The Sarvam agent's own words. Its prompt is not in this repo, so the wording is unknown until you record it. |
| `SUGGESTED` | A prompt for the elder. They should use their own words. The product is built for natural speech and the take is better for it. |

---

## Cast and devices

| Role | Who | Device |
|---|---|---|
| The elder | A family member. Consent given. | A basic keypad phone with its own SIM. **This number is what Birbal recognises.** Save the Birbal number as a contact called "Birbal". |
| The caretaker | You. Hands only. | Any phone with the Caretaker Portal open. |
| Birbal | — | The live inbound line. `[CONFIRM LIVE: +91 80642 78340]` |

---

## The film, beat by beat

### Beat 1 · 0:00–0:03 · She calls. It knows her.

- **Frame:** Extreme close-up. A thumb finds the call key on a keypad phone and presses. Cut: she lifts the phone to her ear. She has not said a word.
- **Audio:** Keypad beep. A breath of connect time (trim it in the edit). Then `CAPTURE`: the greeting, and it must say her name.
- **On the last 12 frames:** freeze on her face. Text over the freeze: **"It knew who was calling."**
- **Cut:** hard, to the split.

> The hook only works if *she* places the call. A phone that rings and is answered makes Birbal the caller, and the line means nothing.
>
> **If the greeting does not include her name**, fix it in the Sarvam agent prompt before the shoot. It receives `caller_name` the moment the call connects (`services.py:126`). Do not shoot Beat 1 until it does.

### Beat 2 · 0:03–0:07 · The split opens

- **Left:** Medium shot. She is in her kitchen, phone at her ear, listening.
- **Right:** Portal, **Elders** tab. Her card: name, `Kannada`, `2 verified docs`, `Next reminder: …`. (Shot B1.)
- **Audio:** whatever she says next, under room tone.
- **Text (right, top):** **"No app. No login. A phone call."**
- **Cut:** as she starts her question, straight to Beat 3.

### Beat 3 · 0:07–0:17 · Word for word

- **Left:** Same medium. She asks the dose question (`SUGGESTED`, below). Hold through the real pause. Birbal answers (`BACKEND`): "The document says: …" followed by the exact dose and unit from the document.
- **Right:** **Vault & OCR** tab. Her prescription card, badge `Verified Ground Truth`, the dose highlighted yellow. (Shot B2.)
- **The one-second flashback (Shot F):** on the words "The document says", cut to the same card as it looked before approval: badge `Draft — not live`, a thumb pressing `Approve as Ground Truth`. Back to the verified card.
- **Text (right, top):** **"Word for word. From a document her family approved."**
- **Caption:** mark the dose and unit in yellow, the way the portal does.
- **Cut:** hard, on the end of the answer.

### Beat 4 · 0:17–0:26 · She sets a reminder by voice

- **Left:** She asks for a daily reminder (`SUGGESTED`). Birbal confirms (`LLM`).
- **Right:** **Reminders** tab, *Active & Paused Reminders*. A new card with the orange `Elder Voice` badge. (Shot B3. If you caught it arriving on a `Refresh` tap, use that take.)
- **Text (right, top):** **"She set that by voice. Her family can see it, pause it."**
- **Cut:** on the end of the confirmation.

### Beat 5 · 0:26–0:37 · One tap, one call

- **Right:** Camera insert (Shot C). A thumb presses the orange `Call Now` on the `Morning BP tablet` card. Toast: `Outbound reminder call queued!`
- **Left:** Cut to the wide kitchen shot (Shot D). The keypad phone is ringing on the shelf. She crosses to it and answers. Birbal reads the reminder (`CAPTURE`).
- **Audio:** the second ring of the film. This one was caused by something the viewer just watched happen. Make it the loudest sound in the film.
- **Text (right, top, held):** **"One tap from family. Birbal made the call."**
- **Cut:** let the reminder finish. Hold her reaction for a beat.

> Do not add "800 km away" or any other distance claim unless it is true. Nothing on screen says where the thumb is.

### Beat 6 · 0:37–0:42 · Every word

- **Left:** Hold on her, quiet. A freeze is fine.
- **Right:** **Call History** tab (Shot E). Newest card at the top. A thumb taps `Toggle transcript (n turns)` and the exchange unfolds.
- **Text (right, top):** **"Every word, visible to family."**

### Beat 7 · 0:42–0:48 · Close

- **Left:** Her real reaction. A laugh, a shake of the head. Unscripted. Pick the best of the day.
- **End card** (cream `#f6f3ec`, hold at least 3 s): the B tile · **Call Birbal** · "For everyone who never downloaded an app." · `+91 80642 78340` `[CONFIRM LIVE]`

| Beat | 1 | 2 | 3 | 4 | 5 | 6 | 7 | Total |
|---|---|---|---|---|---|---|---|---|
| Seconds | 3 | 4 | 10 | 9 | 11 | 5 | 6 | **48** |

---

## Suggested prompts for the elder

Give these as topics, not lines. If she rephrases, let her.

| Moment | Suggested Kannada | Sounds like | Meaning |
|---|---|---|---|
| Beat 3 | ನನ್ನ ಬಿಪಿ ಮಾತ್ರೆಯ ಡೋಸ್ ಎಷ್ಟು? | *nanna BP mātreya ḍōs eṣṭu?* | "What's the dose of my BP tablet?" |
| Beat 4 | ಎಲ್ಲಾ ದಿನವೂ ರಾತ್ರಿ ಎಂಟೂ ಮೂವತ್ತಕ್ಕೆ ಎಕೋಸ್ಪ್ರಿನ್ ಮಾತ್ರೆ ನೆನಪಿಸು | *ellā dinamvu rātri eṇṭū mūvattakke Ekōsprin mātre nenapisu* | "Every day at 8:30 at night, remind me about the Ecosprin tablet" |

- Beat 3 works with any medicine that is in the uploaded prescription. Ask for something the document actually states, so the answer is a clean quote.
- Beat 4: say the time out loud ("at night", "in the morning"). If the time is missing or ambiguous, Birbal is built to ask for it (`reminders.py:443-448`).

---

## Shot list

Shoot in this order. Steps that touch the portal are spelled out in [02-pre-shoot-checklist.md](02-pre-shoot-checklist.md).

| Shot | What | Capture | Portal state before | Action | Notes |
|---|---|---|---|---|---|
| **F** | Draft becomes ground truth | Screen recording, made once during checklist §1 | Fresh upload sitting under *Pending Verification* | Press `Approve as Ground Truth`. Toast: `Approved as ground truth!` | Only a second is used. Record it properly, once. |
| **A** | Inbound call: greeting, dose question, reminder request | Camera on the elder (locked) + lav at the earpiece + room recorder | Elder registered, two verified docs, `Morning BP tablet` active, quota reset | She calls "Birbal" from contacts | 4–6 takes. After each take except the keeper, delete the new `Elder Voice` card. |
| **B3-live** *(optional)* | The reminder card arriving | Screen recording, made during one Shot A take | **Reminders** tab open | Tap `Refresh` a few seconds after she asks | Real arrival beats a staged one. |
| **B1** | Elder card | Screen recording | Quota restored to default and reset | Open **Elders**, slow scroll | Card should read `Kannada` · `2 verified docs` · `Next reminder: …` |
| **B2** | Verified prescription | Screen recording | — | Open **Vault & OCR**, scroll to her card | The yellow-highlighted dose must be on screen. |
| **B3** | `Elder Voice` card | Screen recording | The keeper take's voice reminder still present | Open **Reminders**, scroll to it | Delete the card right after this shot. |
| **E** | Transcript | Screen recording | Keeper take's call has landed in **Call History** | Tap `Toggle transcript (n turns)` | Wait for the webhook. Tap `Refresh` if it has not appeared. |
| **C** | Thumb taps `Call Now` | Camera, close-up | **Reminders** tab, scrolled to `Morning BP tablet` | Tap once, hold two seconds for the toast | Every press places a real call. Plan it with Shot D or G. |
| **D** | The phone rings, she answers | Camera on the kitchen shelf, wide enough to see her cross to it | After a `Call Now` | She answers and stays on at least 10 seconds | If she misses it, the system retries in 15 minutes. |
| **G** | One take: tap, then ring | Single locked top-down shot. Keypad phone left, caretaker phone right, both in frame | `Morning BP tablet` active | Thumb taps `Call Now`. The keypad phone rings in the same frame. | The only shot that may be labelled "one take · unedited". 3–4 takes. |

**"The keeper take"** is the Shot A take you will actually edit. Its voice reminder and its transcript are what Shots B3 and E show, so do not delete them until those shots are captured.

---

## On the day, in order

1. Checklist §1–§3. Shot F gets captured along the way.
2. Shot A takes. Keep the keeper's `Elder Voice` reminder.
3. Restore the quota to default and reset it (checklist §3), so the elder card reads `0.0 / 5 min`.
4. Shots B1, B2, B3, E.
5. Delete the keeper's `Elder Voice` reminder.
6. Shots C, D, G.
7. Wrap (checklist §8).

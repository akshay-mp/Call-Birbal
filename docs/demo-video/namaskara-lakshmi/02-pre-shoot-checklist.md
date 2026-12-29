# Pre-shoot checklist — "Namaskara, Lakshmi."

Work top to bottom. Every label in backticks is the exact text on screen in the Caretaker Portal (`birbal_backend/web/index.html`).

The portal is the deployed instance: the URL in your `.env` as `APP_BASE_URL`, path `/portal`. A local run has no outbound dialler, so `Call Now` only works against the deployed one.

Companion files: [01-shooting-script.md](01-shooting-script.md) · [03-edit-and-cutdowns.md](03-edit-and-cutdowns.md)

---

## §0 · Consent and privacy

- [ ] Consent from the family member to appear, to have their voice recorded, and to have the call posted.
- [ ] Decide the on-camera name. Birbal greets the caller with whatever is in the *Name* field. A real first name or a screen name both work.
- [ ] Use a **prop prescription**, not a real one, unless they are explicitly fine with their diagnosis and doctor being on camera. The vault card shows the full document text. Print it: the OCR draft comes out clean and the yellow highlights land on the numbers.
- [ ] `.env` is never on a screen that is filmed. It holds live API keys and the portal passcode.
- [ ] The caretaker hands are yours or someone else's. The on-screen copy says "family", so no relation is claimed either way.

---

## §1 · Data (about 10 minutes, in the portal)

**1. Register the elder.**
**Elders** tab → `+ Add Elder` → *Name* → *Phone (India +91)*: the keypad phone's own SIM number in `+91…` form → *Preferred Language*: `Kannada` → *Daily Chat Quota (minutes)*: `30` → `Save Elder`. Toast: `Elder saved`.

The 30 is a shoot-day override. The default is 5 minutes of conversation per caller per day (`config.py:78`). You will put it back in §3.

**2. Upload the prescription, on camera.**
**Vault & OCR** tab. *Elder*: her name. *Document Language (for OCR)*: as printed, `English (en-IN)` or `Kannada (kn-IN)`. *Photo or PDF*: a clear photo of the printed prop. Leave *Title* empty so the auto-suggested title appears.

**Start the screen recording first.** This is Shot F. Press `Extract & Create Draft`. You will see `Processing document...`, then the toast `Draft created — please verify below`.

**3. Review and approve, still recording.**
Under *Pending Verification*: the card `Review: …` with the badge `Draft — not live`. The photo sits on the left; the extracted text on the right with every number, dose and unit highlighted yellow. Check each one against the photo. If something is wrong, fix it in the text box while the camera rolls. That correction is the whole point of the scene.

If a **Detected Medicine Reminders** list appears, **untick every line.** Each ticked line becomes a real daily reminder that will call the demo phone at the detected time.

Press `Approve as Ground Truth`. Toast: `Approved as ground truth!`. Stop recording.

**4. Add a second document.**
Any non-sensitive prop: a bill, a lab report. Upload and approve it the same way. The elder card then reads `2 verified docs`. With one document it reads `1 verified docs`; the UI does not pluralise.

**5. Create the reminder the film triggers.**
**Reminders** tab. *Elder*: her name. *Reminder Title*: `Morning BP tablet`. *Spoken Message (read aloud by Birbal)*: a line that matches the prescription, for example `Please take Tab Amlong 5 mg after breakfast.` *Recurrence*: `Daily`. *Time (IST, 24h HH:MM)*: a time well away from the shoot, for example `08:30` for an afternoon shoot. Leave *Allow during quiet hours (22:00–07:00 IST)* unchecked. Press `Create Reminder`. Toast: `Reminder scheduled`.

**6. Rehearse the answer.**
On the verified prescription card, type `What is the dose of the BP tablet?` into the *Test Ask Birbal* box → `Test Ask`. You will see `Asking Birbal...`, then `Birbal: "The document says: …"`. Confirm it quotes the dose and unit exactly as printed. This is not in the film. It tells you what she will hear.

---

## §2 · Verify the line (about 5 minutes)

- [ ] **Unknown-caller path.** Dial the Birbal number from a phone that is **not** registered. Expect a polite greeting with no name and no documents. This is your proof that publishing the number is safe: an unknown caller cannot reach anyone's documents.
- [ ] **The greeting.** Dial from the keypad phone. Record it. It must say her name (Beat 1).
- [ ] **The transcript.** After that call: **Call History** tab → `Refresh` → `Toggle transcript`. See what a Kannada call looks like. The portal shows the English text Sarvam returns, so this is where your English captions will come from. Check the `Resolved` badge is right for the card you will show.
- [ ] **Outbound.** **Reminders** tab. The badge must read `Outbound dialing live` in green. If it reads `Outbound disabled locally`, `Call Now` will only produce an error.

---

## §3 · Portal state for camera

- [ ] Her card on **Elders** reads `Kannada` · `2 verified docs` · `Next reminder: Morning BP tablet`.
- [ ] Nothing stray under *Pending Verification*.
- [ ] **Reminders** shows only the reminders you want on camera.
- [ ] **After Shot A is done:** `+ Add Elder` → same name, phone and language → clear *Daily Chat Quota (minutes)* → `Save Elder`. Then `Reset Quota` on her card. Toast: `Quota reset`. The card now reads `0.0 / 5 min`.
- [ ] Caretaker phone: Do Not Disturb on, brightness full, no banner notifications. Screen-record with the browser bar hidden.

---

## §4 · Devices and props

- [ ] Keypad phone: charged, ringing profile on, ring volume at maximum, vibrate off. A buzzing phone is quieter on camera than a ringing one.
- [ ] The Birbal number saved on it as a contact named "Birbal".
- [ ] Caretaker phone with the portal open and signed in.
- [ ] A third phone for the unknown-caller test in §2.
- [ ] Steel tumbler, the prop prescription, a second prop document.
- [ ] Paper tape for the microphone.

---

## §5 · Audio

The product does not record call audio. Only the text transcript comes back from Sarvam. You are recording the sound yourself.

- [ ] Lavalier microphone with its capsule fixed about a centimetre from the keypad phone's earpiece, taped along the top edge of the phone's back. It picks up her voice and Birbal's voice through the earpiece. The phone-line timbre is authentic. Keep it.
- [ ] A second phone as a room recorder, for tone and for sync.
- [ ] Test one call before anyone performs. If Birbal is too quiet, have her hold the phone a little off the ear for the keeper take.
- [ ] Clap once in frame before each take. Leave five seconds of room tone after each.

---

## §6 · Camera

- [ ] 4K, frame rate locked, exposure locked on her face.
- [ ] Tripod for Shots A, D and G.
- [ ] Compose for the centre. The 16:9 master gets cropped to 9:16, so keep her face and the phone in the middle third of the frame.
- [ ] Shot D: wide enough to see the shelf and her crossing to it.

---

## §7 · Between takes

- [ ] **After every Shot A take except the keeper:** **Reminders** tab → the new card with the `Elder Voice` badge → `Delete`. Toast: `Reminder deleted`. A leftover card means the demo phone is called at that time every night, once per leftover.
- [ ] **Quota.** Each Shot A take is 30 to 60 seconds. The 30-minute override covers the day. Reminder calls placed with `Call Now` do not count against the quota at all (`services.py:515`).
- [ ] **Every `Call Now` press is a real call.** Press it only when Shot D or G is rolling.
- [ ] **Answer and stay on ten seconds or more.** A call that lasts under five seconds can be treated as unanswered, and the system then schedules a retry 15 minutes later (`services.py:484-497`). Harmless, but it will ring mid-shoot if you are not expecting it.
- [ ] `Call Now` ignores quiet hours (`reminders.py:359-385`). An evening shoot is fine.

---

## §8 · Wrap

- [ ] Restore the quota override: clear *Daily Chat Quota (minutes)* and `Save Elder`.
- [ ] Delete every `Elder Voice` reminder created during the shoot. Pause or delete `Morning BP tablet` unless you want it for real.
- [ ] Look at the *Next:* times on **Reminders**. Nothing should call the demo phone after you pack up.
- [ ] Open **Call History** → `Toggle transcript` on the keeper take and save the text. It is your caption cross-check.
- [ ] Scrub every screen recording for the passcode and the elder's phone number before editing (see 03, privacy pass).

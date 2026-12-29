# Call Birbal

Elder-first voice companion over any basic phone call — powered by **Sarvam AI** (`sarvam-105b`, Document Intelligence, Bulbul v3, and Voice Agents) — paired with a mobile-first **Caretaker Web Portal** for ground-truth document verification and two-way medicine reminders.

No smartphone, no app install, no passwords for elders. They just call one number in English, Kannada, Hindi (or other Indian languages), and Birbal answers grounded in family-verified prescriptions, receipts, live web search, and safe household step-by-step guidance.

## Architecture

```text
  Elder's phone (no app needed)            Family Caretaker (mobile/desktop)
               |                                          |
        Sarvam Voice Agent                          HTTPS (PIN cookie)
        (inbound + outbound)                              |
               |                                          v
               +-------- HTTPS (JSON / HMAC) ----> Modal FastAPI Backend
                                                   (single-writer SQLite Volume)
                                                   |       |        |        |
                             +---------------------+       |        |        +---------------------+
                             v                             v        v                              v
                   Sarvam LLM (v2)           Sarvam Document AI   Tavily / Serper      IST Reminder Cron
                    (sarvam-105b)            (OCR -> draft text)  (raced + cached)     (1-min Modal Cron)
                                                                                              |
                                                                                              v
                                                                                Stateless Outbound Worker
                                                                                (Sarvam Instant Outbound)
```

## Key Capabilities

- **Verified Ground-Truth Document Vault**: Caretakers upload prescription photos, PDFs, or text via the portal. **Sarvam Document Intelligence** extracts draft text and highlights numbers, dosages, units, and dates. Voice endpoints **only read `status='verified'` documents** — OCR drafts remain invisible until a human approves them.
- **Verbatim Number & Unit Guardrails**: `verify_numbers_grounded()` enforces exact preservation of dosages, amounts, and units across Western/Indian comma grouping (`Rs. 2,450`, `1,20,000`), 7 Indic digit scripts, and `(number, unit)` pairs (`5 mg` != `5 ml`).
- **Two-Way Outbound Medicine Reminders**:
  - Scheduled by caretakers in the portal (daily, weekly, or one-time, plus **Call Now**) or by elders mid-call via `POST /tools/schedule-reminder`.
  - Dispatched by a 1-minute IST (`Asia/Kolkata`) Modal Cron with quiet-hours enforcement, per-occurrence idempotency, 15-minute retry on unanswered calls, and inbound chat-quota exemption.
  - Inline outbound completion callbacks (`/hooks/outbound-end`) are authenticated with per-occurrence HMAC-SHA256 signatures, and `/hooks/on-start` injects reminder context (`call_purpose`, `reminder_title`, `reminder_message`, `occurrence_id`) for active dialed calls.
- **Live Web Lookup**: Smart parallel racing across Tavily and/or Serper (`gl="in"`) with a 15-minute normalized query cache, strict `7.5 s` end-to-end deadline, and `<42`-word plain spoken output.
- **Multilingual Safety-Gated DIY Stepper**: Pre-filters electrical, gas/LPG, heights, chemicals, pressure-cooker valve, and medical-emergency tasks across English, Hindi/Hinglish, and Kannada/Kanglish before returning short spoken steps.
- **Caretaker Web Portal**: Self-contained responsive SPA served from `/` and `/portal` with `HttpOnly` HMAC-signed cookie auth (`PORTAL_PASSCODE`), side-by-side OCR review, **Test Ask Birbal**, reminder CRUD, and call transcript history.

## Security & Auth Isolation

- `X-Tool-Key` (`TOOL_API_KEY`): `/hooks/on-start`, `/hooks/on-end`, `/tools/*` (shared with Sarvam voice agent).
- `Sarvam-Signature` + `Sarvam-Timestamp` (HMAC-SHA256, 300 s tolerance): verified on `/hooks/on-end` when `SARVAM_WEBHOOK_SIGNING_SECRET` is configured.
- Per-occurrence HMAC query tag (`occ` + `sig`): verified on `/hooks/outbound-end` for Sarvam Instant Outbound inline URL callbacks.
- `HttpOnly` signed session cookie (`PORTAL_PASSCODE`) **or** `X-Admin-Key`: `/portal/*`.
- `X-Admin-Key` (`ADMIN_API_KEY`): `/admin/*` (never shared with Sarvam).
- Separate Modal Secrets: `birbal-secrets` stores the inference key (`api.sarvam.ai`) and app config; Modal secret `Sarvam` stores the Workspace/Agents API key (`apps.sarvam.ai`) used only by the stateless outbound worker and Sarvam setup scripts.

## API Reference

| Method | Path | Auth | Purpose |
|---|---|---|---|
| `GET` | `/health` | None | Health check (`{"status": "ok"}`) |
| `GET` | `/` or `/portal` | None | Caretaker Web Portal SPA |
| `POST` | `/hooks/on-start` | `X-Tool-Key` | Caller profile, verified vault titles, quota flag, and active reminder context |
| `POST` | `/tools/web-lookup` | `X-Tool-Key` | Raced/cached search + concise spoken answer |
| `POST` | `/tools/vault-query` | `X-Tool-Key` | Verbatim Q&A strictly from verified vault docs |
| `POST` | `/tools/diy-stepper` | `X-Tool-Key` | Multilingual safety-gated spoken DIY steps |
| `POST` | `/tools/schedule-reminder` | `X-Tool-Key` | Elder voice-scheduled IST reminder |
| `POST` | `/hooks/on-end` | `X-Tool-Key` (+ HMAC) | Inbound/saved-webhook call-end analytics & quota ledger |
| `POST` | `/hooks/outbound-end` | Per-call HMAC `sig` | Instant outbound call outcome callback (retries / answered / missed) |
| `GET/POST/PUT/PATCH/DELETE` | `/portal/*` | Session cookie or `X-Admin-Key` | Elders, OCR upload & verify, test query, reminders, call history |
| `GET/PUT/POST/DELETE` | `/admin/*` | `X-Admin-Key` | Users, vault docs, analytics, quota reset, due-reminder dispatch |

## Demo Videos (`demo-video-v2/` & `demo-video/`)

Two reproducible 1080p launch cuts are authored with **HyperFrames**, **Sarvam Bulbul v3** (`en-IN`, speaker `shubh`) narration, frame-aligned SFX, and 2× DPR captures of the live Caretaker Portal:

- **Primary cut — [demo-video-v2/](demo-video-v2/) (*"5 mg, Never 50."*, 39.2 s, 1080p @ 30 fps):** Kinetic slot-machine dosage match-cut, trimmed live cinema clips, real Caretaker Portal verification click + teal iris burst, single-container colour-flood safety proof, mechanical split-flap `08:30 IST` clock, and performed liquid-fill end card.
- **Alternate cut — [demo-video/](demo-video/) (*"One Prescription, Two Phones"*, 45.2 s, 1080p @ 30 fps):** Editorial stills + full Caretaker Portal walkthrough.

```bash
cd demo-video-v2
npx hyperframes preview --background   # interactive preview
npx hyperframes render --quality delivery -o out/call-birbal-surprise.mp4
```

Specs and review notes live in `demo-video-v2/SPEC.md`, `demo-video-v2/REVIEW.md`, `demo-video/STORYLINES.md`, `demo-video/SPEC.md`, and `demo-video/REVIEW.md`.

## Local Development & Verification

```bash
# 1. Install dependencies
uv sync

# 2. Configure environment
cp .env.example .env
# Fill TOOL_API_KEY, ADMIN_API_KEY, PORTAL_PASSCODE, PORTAL_SESSION_SECRET,
# SARVAM_API_KEY, TAVILY_API_KEY (and/or SERPER_API_KEY), and your Sarvam IDs.

# 3. Run unit tests & lint
uv run pytest -v
uv run ruff check birbal_backend tests scripts modal_app.py

# 4. Probe live provider keys before deploying
uv run python -m scripts.smoke_test --probe-providers
```

## Deploy to Modal

```bash
uv run modal setup
./scripts/deploy.sh v1
uv run python -m scripts.seed_demo --base-url https://<your-modal-url>
uv run python -m scripts.smoke_test --base-url https://<your-modal-url>
```

## Sarvam Helper Scripts

Both scripts read `SARVAM_ORG_ID`, `SARVAM_WORKSPACE_ID`, and agent IDs from `.env` and authenticate via your Modal secret (`Sarvam` by default):

```bash
uv run python scripts/setup_sarvam_webhook.py --base-url https://<your-modal-url>
uv run python scripts/deploy_sarvam_agent.py --app-version <committed-version>
```

## License

MIT — see [LICENSE](LICENSE).

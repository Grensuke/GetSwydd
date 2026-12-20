# GetSwydd — End-to-End Demo Script & Judge Q&A Notes (`P2-M7`)

> **Golden Rule for Presenters:** Only demonstrate what is shipped (`P1` + `P2-M1..M5` + `P2-M6a` + `P2-M7`). Do **not** claim AI resume tailoring, AI cover-letter drafting (`P2-M4c` is deferred), automatic application submission, or live Google OAuth email sending (`P2-M6b` is parked; `P2-M6a` uses `"Open in Gmail"`).

---

## 1. Pre-Demo Preparation (Seeded Demo Data & Offline Fallback)

### Option A — Live Local Demo Setup (~5 Minutes Before Presenting)
1. **Start infrastructure & app servers:**
   - Start PostgreSQL (`pgvector`) + Mailpit: `docker compose up -d`
   - Backend API (`backend/`): `.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --loop app.core.loop:selector_loop_factory`
   - Frontend (`frontend/`): `npm run build` then `npm run start -- --port 3000` (clean production CSP build with zero dev recompiles)
2. **Load seeded demo fixtures (or curated ATS jobs) without relying on live external scraping:**
   - Official shared sample postings + Indian student CSV fixtures live cleanly via existing CLI commands (`cd backend`):
     - `python -m app.cli ingest --source manual_csv` *(seeds clean Indian internship/fresher sample roles)* or ensure existing active Greenhouse/Lever/Adzuna dev rows are present.
     - Optional dev notifications sample for a demo account: `python -m app.cli seed-dev-notifications --email <demo-email>` (use `--clear` afterward).
   - Load unpacked Chrome MV3 extension from `extension/.output/chrome-mv3` in `chrome://extensions` (pinned dev ID `lihlbakgodeimfinabijgafiidaiafgl`).
   - Pair the extension via `/settings#extension` using the **8-char one-time pairing code** (`5`-minute TTL).
3. **Zero-Network / Quota-Safe Pre-Flight:**
   - `BAAI/bge-small-en-v1.5` (`384`-d ONNX) runs **100% locally offline** (`local_embedding_local_files_only=True`) — zero Hugging Face calls at runtime.
   - Start local static ATS fixture HTML if demonstrating offline (`backend/tests/fixtures/` or `extension` fixtures) or use a live tab (e.g. a real Greenhouse / Lever / Unstop tab you already loaded in Chrome).

### Option B — Offline Fallback Screenshots (If Wi-Fi or Groq API Drops Live)
Keep these inspected screenshots open in a fallback tab/folder inside the [Brain Artifact Directory](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7) so the demo never stalls:
- **Extension Popup Capture & Autofill:** `p2m5-popup-light.png` / `p2m5-popup-dark.png`, `p2m3-popup-scan-light.png`, `p2m3-popup-saved-light.png`
- **Apply Kit Checklist, Copy & Append-Only Logs:** `p2m4b-job-apply-kit-light-desktop-1280.png`, `p2m4b-settings-light-desktop-1280.png`
- **Gmail Draft, Unverified Warning & SHA-256 Attachment Preview:** `p2m6a-job-gmail-light-desktop-1280.png`
- **Settings Export / Deletion & Dashboard Feed:** `m9-settings-light-desktop-1280.png`, `m9-dashboard-dark-desktop-1280.png`

---

## 2. Live 5–7 Minute Demo Walkthrough

1. **Minute 0:00–1:00 — Honest Landing & Privacy First (`/`, `/privacy`):**
   - Show landing hero & capabilities: emphasize GetSwydd never scraps `LinkedIn`/`Naukri`/`Internshala`, drops Aadhaar/PAN/DOB/gender/caste/photo at parse time (`scrub_pii`), runs Groq with ZDR enabled, and keeps semantic embeddings 100% local (`BAAI/bge-small-en-v1.5`).
2. **Minute 1:00–2:00 — Evidence-Linked Profile (`/profile`):**
   - Show extracted resume profile where every skill/project stays linked to the exact resume evidence snippet (`user_confirmed`), and point out why `contact` links are stripped before any ranking prompt (`build_profile_text()`).
3. **Minute 2:00–3:15 — Hybrid Ranked Feed & Honest Caps (`/dashboard`):**
   - Point out `Greenhouse` / `Lever` career boards alongside `"Jobs by Adzuna"` attribution, matched/missing skill gaps, and the Adzuna sparse-listing score cap (`<= 50.0` with warning flag when a posting snippet is too thin to score confidently).
4. **Minute 3:15–4:15 — Private Student Capture & Actionable Rejection Guidance (`Extension Step 5a` + `/saved`):**
   - On an open Unstop tab, click **Save to GetSwydd** (`activeTab` click-only DOM read -> zero calls to Unstop APIs): show local scan character count & domain *before* clicking `"Send for preview"`, confirm capture (`visibility='private'`, labelled `"Source: Unstop"`).
   - Contrast two filtered openings: e.g. a location mismatch shows **"Update preferences"** (`/settings`), whereas a passed deadline or outside-India listing explains the block **without** showing a misleading `"Update preferences"` link.
5. **Minute 4:15–5:45 — Apply Kit + Review-Gated Chrome Autofill (`Extension Step 5b/5c` + `/jobs/[id]#apply-kit`):**
   - Show `/settings` encrypted fields (`AES-256-GCM` phone, address, custom Q&A — never sent to LLMs) and the scoped token pairing (`7d` Apply TTL, auto-revoked on password reset).
   - Run **Scan & Fill** on a direct Greenhouse/Lever/Unstop form: show Layers 1–2 deterministic matches vs Layer 3 zero-PII semantic suggestions starting **unchecked** (`requires_review=true`), approve and fill DOM inputs, and show the extension **never clicks Submit** — the student submits manually and clicks `"Confirm I submitted"` writing HMAC-logged `extension_autofill_confirmed`.
6. **Minute 5:45–6:30 — `"Open in Gmail"` Draft & Data Rights (`/jobs/[id]#gmail-draft-heading` + `/settings`):**
   - Show `attach_resume=False` default, unverified manually typed recipient warning, SHA-256 locked attachment preview, `"Open in Gmail"` deep-link, and `gmail_send_approved` (`Approved (not sent yet)`, never marked `applied` until user confirms).
   - Finish on `/settings` `"Download my data (JSON)"` and password-verified `"DELETE"` account erasure.

---

## 3. Judge Q&A Cheat Sheet

### Q1: Why didn't you write a backend scraper/fetcher for Unstop, Internshala, or LinkedIn?
- **Answer:** Explicitly forbidden by `docs/sources.md`, `backend/config/source_policy.json` (`PolicyViolationError`), and `ADR-039`/`ADR-045`. Specifically for **Unstop**, our `P2-M0` investigation confirmed its HTML is a bare Angular `<app-root>` shell whose real JSON comes from `/api/v2/public/competition/<id>`. Unstop's live `robots.txt` (`Allow: /api/public/*`, `Disallow: /api/*`) disallows `/api/v2/public/*`. Therefore GetSwydd permanently refuses server fetching and Unstop API calls, supporting Unstop strictly through **student-initiated click capture (`activeTab`)** into private per-student rows (`visibility='private'`).

### Q2: Why does the Chrome extension require manual clicks and skip embedded Greenhouse iframes (`#grnhse_iframe`) on some company websites?
- **Answer:** Least privilege (`ADR-048` / `ADR-050`). `manifest.json` declares **only** `["activeTab", "scripting", "storage"]` with **zero `host_permissions`** and zero background/persistent content scripts. That lets the extension inspect only the active tab when clicked—never reading tabs silently in the background. Because cross-origin `#grnhse_iframe` embeds live under third-party employer domains, Chrome's `activeTab` deliberately restricts cross-origin frame injection without broad `<all_urls>` / host permissions, so those rare embeds remain safely **manual-only** via copy buttons in the Apply Kit panel.

### Q3: Does student PII (phone, address, resume text, custom answers) go to external LLMs when matching form fields or embedding?
- **Answer:** **Never.**
  1. **Embeddings (`$0` local ONNX):** `BAAI/bge-small-en-v1.5` (`384`-d) runs completely locally on CPU via `fastembed`; zero user data goes to Google Gemini (`GEMINI_TIER=free` stays fail-closed).
  2. **Groq (`openai/gpt-oss-20b` with ZDR ON):** Organization-wide Zero Data Retention is enabled, and the Layer 3 form-field semantic matcher sends **only** sanitized DOM field labels/types plus non-PII allowlisted key metadata (`custom_answers.question_label` only) — never decrypted student names, emails, phones, addresses, CGPA, answer texts, or resume bodies (`test_semantic_matcher_zero_pii_leak_guards_and_mandatory_review` verifies this).
  3. **Apply Kit storage & logs:** Sensitive answers are `AES-256-GCM` encrypted with per-user/field AAD (`v1:<b64>`), and approval logs store `HMAC-SHA256` digests rather than plaintext sensitive inputs.

### Q4: How much traffic can this run on the `$0` free tier, and what breaks first if 1,000 students sign up?
- **Answer:** We benchmarked and engineered explicitly around free-tier bounds rather than hiding them:
  - Within Groq's free `200K TPD` pool (`25K` Resume + `45K` Enrich + `80K` Rerank + `20K` Capture + `15K` Apply Semantic Match + `>= 15K` buffer), enforced atomically in Postgres (`llm_daily_budgets` + `llm_budget_reservations`), the ceiling is **`~7–8` active students/day** (`15K` rerank cap/user on `125K` post-reserve pool).
  - Above ~7–8 daily active users, GetSwydd degrades gracefully (deterministic skill + local BGE vector scores still work with `0` Groq tokens) and simply needs a paid Groq tier (keeping ZDR enabled) plus hosted Postgres/domain/real SMTP (`P2-M7` public-launch checklist).

### Q5: Why does Gmail integration stop at `"Open in Gmail"` and `"Approved (not sent yet)"` instead of sending automatically?
- **Answer:** `P2-M6a` proves the full safety pipeline—opt-in attachment (`attach_resume=False` default) bound by live file-byte SHA-256 into the HMAC, CRLF header rejection, cross-job 14-day same-recipient cooldown guard, and unverified recipient warnings—without requiring production Google OAuth verification (`gmail.send` restricted scope review, custom domain, live `/privacy` page). `P2-M6b` (OAuth connect + `messages/send`) is designed (`ADR-051`, ambiguous `sending` lock with zero auto-retry, row-locked token refresh) and intentionally parked for hosted launch.

---

## 4. R5 Multilingual & Accessibility Demo (`Telugu`, `Voice Cues`, `360 px` Mobile)

1. **Switch to Telugu on `/`:** Click **తెలుగు** in the language switcher (`NEXT_LOCALE=te`, `<html lang="te">`). Note self-hosted Noto Sans Telugu fonts with zero CDN requests.
2. **Run Core Flow in Telugu:** Sign in (account `users.ui_language` updates via `PATCH /api/v1/me`), search `"python"` on `/search`, open the role detail on `/jobs/[id]`, trigger the Tailoring Panel (verify the localized `"ఆంగ్లంలో రూపొందించబడింది"` / `"Generated in English"` badge marks English LLM output), and move the application card stage on `/tracker`.
3. **Trigger Voice Alert Cue:** In `/settings`, turn on **Sound and voice alerts** (default off) and click **Test voice**. On `/notifications`, click **వినండి** (*Listen*) on a deadline alert to play the Web Audio chime and `te-IN` voice cue (if no Telugu voice is installed on the device, it falls back cleanly to the chime and displays a localized device-voice note).
4. **Mobile `360 px` Check & Onboarding Replay:** Resize viewport to `360 px` — verify zero horizontal scrolling and `>= 44 px` touch targets across `/dashboard`, `/matches`, `/notifications`, and `/settings`. Click **గైడ్‌ను మళ్లీ చూడండి** (*Replay guide*) to launch the 5-step accessible onboarding modal.

### Voice Verification Environment & Android Voice Data Setup
- **Verified Desktop/Automated Browser:** Windows 11 + Playwright Chromium (v1255) — `speechSynthesis` & `AudioContext` tested deterministically with unit and E2E mocks asserting `utterance.lang` is `te-IN`, `hi-IN`, or `en-IN` and respecting toggle-off. Physical Android device TTS voice check is manual (depends on installed device packs).
- **Installing missing `te-IN` / `hi-IN` voices on Android:** Open **Settings → Accessibility → Text-to-speech output → Google Speech Services (gear icon) → Install voice data**, then download **Telugu (India)** and/or **Hindi (India)** and restart the browser.

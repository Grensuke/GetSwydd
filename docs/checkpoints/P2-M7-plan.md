# Milestone P2-M7 Implementation Plan — Hardening, Security Review, Copy/Docs Sync, Clean-Clone Verification & Demo Readiness

> **Planning Only:** Zero application code, migrations, or extension edits will be written until Hero approves this plan and answers the open decisions in Section 8.

- **Target Branch:** `p2/m7-hardening-release` (to be branched from `main` `f68ba27` / `p2-m6a-approved`)
- **Deferred Feature Register Preserved (Out of Scope for `P2-M7`):**
  - **`P2-M4c` (AI Answer Drafting):** Strictly deferred (zero LLM free-text drafting, zero cover letters).
  - **`P2-M6b` (Google OAuth `gmail.send` Live Send):** Parked on deferred list per Hero (`ENABLE_GMAIL_SEND` stays `false`; design notes preserved in `ADR-051` and `docs/checkpoints/P2-M6a-gmail-drafts.md`, including ambiguous `sending` row lock without auto-retry, row-locked token refresh + local-token cleanup on revoke failure, and OAuth consent verification).

---

## 1. Consolidated Carryovers (M0, M3, M5, M6a & M9)

| Source Milestone | Carryover Item | Planned `P2-M7` Fix |
|---|---|---|
| **M3 (`P2-M3`)** | Show `"Update preferences"` link **only** for rejection reasons preferences can fix; hide for unfixable reasons; link `no_confirmed_profile` to profile review. | Add structured `filter_rejection_action` (`"preferences" \| "profile" \| "none"`) in [capture_reasons.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/jobs/capture_reasons.py) and `CaptureConfirmResponse` / `SavedJobItemPublic`: `"none"` for `deadline_passed`, `inactive_job`, `user_status_applied`, `user_status_dismissed`, `not_india_eligible`; `"profile"` for `no_confirmed_profile` (linking to `/profile`); `"preferences"` for all preference-driven reasons (`location_mismatch`, `stipend_below_min`, etc.). Update [capture-workspace.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/capture-workspace.tsx) and [saved-jobs-workspace.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/saved-jobs-workspace.tsx) + tests. |
| **M3 (`P2-M3`)** | Replace manual extension token copy/paste with a smooth **one-time pairing flow** and **shorter token expiry**. | Add ephemeral 6-character / high-entropy one-time pairing codes (short TTL e.g. `5 minutes`, single-use, stored as SHA-256 hash in a small `extension_pairing_codes` table cleanly added via `0020`, OR in-DB short-lived row, bound to user-selected scopes in `/settings` -> `"Pair extension"` button + `"Connect with pairing code"` in popup calling `/api/v1/extension/pair/exchange` under exact `EXTENSION_ALLOWED_ORIGINS` + `X-Requested-With` checks). Reduce default extension token lifetimes cleanly per Decision #1 (`7d` or `14d` default, `30d` max). Add revocation/replay/expiry/wrong-origin tests. |
| **M3 (`P2-M3`)** | Configure production **`EXTENSION_ALLOWED_ORIGINS`** and Chrome Web Store ID packaging docs/checks. | Document & validate production build path (`GETSWYDD_CHROME_WEBSTORE_BUILD=true`, `VITE_EXTENSION_BUILD_TARGET=production`, pinned dev ID vs Chrome Web Store ID -> `EXTENSION_ALLOWED_ORIGINS`), verify `scripts/check-extension-prod.mjs` or build check refuses localhost dev origins cleanly in prod mode, and keep dev `.env.example` clearly commented. |
| **M0 (`P2-M0`)** | Fix **2 pre-existing landing `/` Axe WCAG 2.2 AA violations** and re-run Lighthouse on `/`. | Inspect exact failing elements in [LandingHero.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(marketing)/LandingHero.tsx), [StudentTimelineSection.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(marketing)/StudentTimelineSection.tsx), [StickyProjectShowcaseSection.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(marketing)/StickyProjectShowcaseSection.tsx), and [JobOrbitSection.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(marketing)/JobOrbitSection.tsx): (1) raise contrast of `.tracking-[0.22em]` eyebrow/step codes and `#183F60/45` timeline markers to `>= 4.5:1`; (2) remove `nested-interactive` (`.scale-[1.04]` / clickable card containing nested buttons/links). Re-run `@axe-core/playwright` on `/` (`0` violations) and Lighthouse mobile audit (`npm run audit:lighthouse`). |
| **M5 (`P2-M5`)** | Document & surface the **Greenhouse `#grnhse_iframe` `activeTab` limitation**. | Verify extension popup (`collectTabFormFrames`), `/settings` extension instructions, and docs clearly state why direct ATS URLs (`boards.greenhouse.io`, `job-boards.greenhouse.io`, `jobs.lever.co`, `unstop.com`) scan & fill directly while cross-origin `<iframe id="grnhse_iframe">` embedded on third-party employer domains stays intentionally **manual-only** under zero-`host_permissions` `activeTab`. |
| **M6a + M9 (`M9` pre-launch checklist on a `$0` free budget)** | Reconcile all remaining M9 production checklist items plus M6a OAuth readiness notes on free tier. | Explicitly audit and verify in `docs/checkpoints/P2-M7-release-readiness.md`: *(a) `GEMINI_TIER=free` semantic gap RESOLVED via `ADR-049` local `BAAI/bge-small-en-v1.5` (`384`-d) + fail-closed `RESUME_SCANNED_NEEDS_OCR`*; *(b) Open pre-launch infra ops kept documented*: per-request CSP nonces (replacing `'unsafe-inline'`), explicit production `connect-src`, upgrading Groq above ~7–8 daily active users (with ZDR ON), real SMTP + SPF/DKIM/DMARC, dedicated `worker.py` + `06:00 IST` heartbeat alert, `ENABLE_DAILY_RETENTION_CLEANUP=false` gate, and `M6a` Google OAuth consent/domain/`/privacy` `gmail.send` checklist (required only if `P2-M6b` is ever enabled). |

---

## 2. Homepage, App Copy & Source Label Sync

Audit every public route (`/`, `/privacy`, `/terms`) and authenticated extension/apply copy so **zero unshipped capabilities are claimed** and **every shipped Phase 2 workflow is accurately described**:

1. **Strict Truthfulness Rules (No Overclaiming):**
   - Explicitly **NO** claim of AI cover letters, AI tailored resumes, AI free-text answer drafting (`P2-M4c` deferred), auto-submission (`extension` never clicks Submit), Unstop scraping (`ADR-045` client-tab click only), or live Gmail OAuth sending (`P2-M6b` deferred; `"Open in Gmail"` + manual approval log in `P2-M6a`).
   - Do **not** claim "legal compliance" or use "TERMS COMPLIANT" wording (`P2-M0` decision preserved).
2. **Accurate Capability & Source Label Updates Across [FeaturesFaqSection.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(marketing)/FeaturesFaqSection.tsx), [StatementCapabilitiesSection.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(marketing)/StatementCapabilitiesSection.tsx), [StudentTimelineSection.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(marketing)/StudentTimelineSection.tsx), [JobOrbitSection.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(marketing)/JobOrbitSection.tsx), and [terms/page.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(marketing)/terms/page.tsx):**
   - **Row / FAQ updates:** Document what actually exists end-to-end:
     - Discovery from **official company career boards (`Greenhouse`, `Lever`) and job APIs (`Jobs by Adzuna`)**, plus **private student-captured listings** (`"Added by you"` / `"Source: Unstop"`) via paste or the `"Save to GetSwydd"` extension (reading only the student's active tab on click; zero scraping of `LinkedIn`, `Naukri`, or `Internshala`).
     - Encrypted **Apply Kit** (reusable personal/portal details encrypted with `AES-256-GCM`, copy-paste checklist, manual **Greenhouse / Lever / Unstop** browser autofill with mandatory student review and zero auto-submit, and zero-OAuth **Email Draft & `"Open in Gmail"`** preparation + append-only approval logs).
   - Inspect visual screenshots of `/`, `/terms`, `/privacy`, `/capture`, `/saved`, `/settings`, and `/jobs/[id]` at `375 / 768 / 1280 px` (light + dark where supported) after edits.

---

## 3. Documentation Audit (`privacy.md`, `sources.md`, `decisions.md`, `README.md`)

1. **`docs/privacy.md`:**
   - Audit complete Phase 1 + Phase 2 data inventory: `users`, `resumes`, `profiles`, `jobs` (`shared` + `private`), `matches`, `notifications`, `extension_tokens` (plus short-lived pairing code), `application_answers` (encrypted fields + key loss/rotation behavior), `applications`, `application_approval_logs` (including `gmail_send_*` events and append-only erasure cascade), and `application_email_dispatches`.
   - Confirm Groq ZDR status, `GEMINI_TIER=free` fail-closed block, local `BAAI/bge-small-en-v1.5` zero-egress embeddings, zero-PII extension semantic matcher boundary, and `P2-M6a` zero-OAuth / `Open in Gmail` boundary (plus `P2-M6b` future OAuth verification requirements).
   - Ensure in-app `/privacy` page ([privacy/page.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(marketing)/privacy/page.tsx)) matches `docs/privacy.md` cleanly.
2. **`docs/sources.md` & `backend/config/source_policy.json`:**
   - Cross-check every entry (`Adzuna India`, `Greenhouse`, `Lever`, `ManualCsvSource`, `Himalayas`, `Remotive`, `Arbeitnow`, `Unstop`, `Internshala`/`LinkedIn`/`Naukri`/`Indeed`) against `source_policy.json` and live code. Verify `Last Verified` dates and ensure Adzuna attribution (`"Jobs by Adzuna"`) + Unstop `ADR-045` rules match code verbatim.
3. **`docs/decisions.md`:**
   - Record `ADR-052` covering `P2-M7` hardening decisions (extension one-time pairing flow + shorter expiry, structured rejection-reason link actions, landing WCAG contrast/interactive fixes, honest Phase 2 marketing copy policy).
   - Cross-check earlier ADRs (`ADR-001` through `ADR-051`) for zero contradictions.
4. **`README.md` & `docs/phase2-extension-points.md`:**
   - Update setup instructions if env vars or extension pairing commands changed, verify Windows + Linux/macOS quickstart parity, and ensure Phase 2 status table marks `P2-M1..P2-M5` + `P2-M6a` done and `P2-M4c` + `P2-M6b` deferred.

---

## 4. Security Review (Extension, Apply Kit, Encryption Key Handling & CSP)

Execute a dedicated code + automated-test security audit (and patch any findings):

1. **Extension Auth & Permissions:**
   - Verify built `extension/.output/chrome-mv3/manifest.json` (both dev & prod builds) requests **only** `["activeTab", "scripting", "storage"]`, zero `host_permissions`, zero `content_scripts`, zero `eval`, zero remote code, zero `.submit()`/`.requestSubmit()`.
   - Verify pairing flow enforces single-use hash comparison, expiry (`<= 5m`), strict scope allowlist, exact `chrome-extension://<id>` Origin check (`EXTENSION_ALLOWED_ORIGINS`), `X-Requested-With: GetSwydd`, `credentials: "omit"`, and strict separation from cookie auth (`401`/`403` cross-auth matrix).
   - Confirm decrypted PII never hits `chrome.storage.local` or console logs (`Cache-Control: no-store` everywhere).
2. **Apply Kit & Encryption Key Handling ([crypto.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/core/crypto.py), [apply_kit_service.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/services/apply_kit_service.py), [gmail_draft_service.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/services/gmail_draft_service.py)):**
   - Verify `APPLICATION_DATA_ENCRYPTION_KEY` fails closed in `app_env == "production"` when empty/malformed, AAD isolates `(user_id, field_name)`, `APPLICATION_DATA_ENCRYPTION_PREVIOUS_KEYS` rotation decrypts & re-encrypts on save cleanly, key loss populates `undecipherable_fields` gracefully instead of `500`, and `resolve_approval_hmac_key` covers both Apply Kit and Gmail attachment bytes without storing raw sensitive fields in approval logs.
   - Verify all `visible_jobs_filter` paths, CSRF protections, upload/filename sanitization, plain-text XSS escaping, and `gitleaks` full git history check (`0` secrets).

---

## 5. Verification Gate (Clean Fresh Clone + Full CI + Evals + Visual/Lighthouse)

1. **Clean Fresh-Clone Run:**
   - Clone HEAD of `p2/m7-hardening-release` into an isolated temporary sibling directory outside any dirty dev state (or verify `.env.example` copy + clean scratch test DB `getswydd_fresh_test`), run:
     - `python -m pip install -e ".[dev]"` / `uv` parity
     - `alembic upgrade head` + downgrade/upgrade verification
     - `ruff check app tests evals`, `ruff format --check app tests evals`, `mypy app tests evals`
     - **Full backend `pytest -v`** (all unit + Postgres integration tests)
     - **Full offline synthetic eval suite:**
       - `python -m evals.run_eval --mode synthetic --split all`
       - `python -m evals.deadline_eval --mode fake --dataset synthetic --split all`
       - `python -m evals.match_eval --mode local`
       - `python -m evals.autofill_eval --mode fake` and `python -m evals.autofill_eval --mode local`
     - **Frontend clean `npm ci`:** `npm run lint`, `npm run typecheck`, `npx vitest run --maxWorkers=2`, `npm run build`
     - **Extension clean `npm ci`:** `npm test`, dev `wxt build`, and prod-target Web Store `wxt build` dry check
     - **Playwright E2E, Axe & Visual QA** (`/`, `/terms`, `/privacy`, `/capture`, `/saved`, `/settings`, `/jobs/[id]`, extension popup) at `320/375/768/1280 px` light + dark (`0` Axe violations, `0` console errors, `0` overflow) + **Lighthouse mobile audit (`npm run audit:lighthouse`)**
     - **`gitleaks`** scan across full git history (`0` leaks found).

---

## 6. Hackathon / Portfolio Demo Script & Judge Q&A Deliverables

Create `docs/demo-script.md` covering:
1. **5–7 Minute End-to-End Demo Flow** (pre-flight reset checklist -> Landing `/` -> Signup/Profile Evidence Lines -> Hybrid Feed with `"Jobs by Adzuna"` + sparse cap & official Greenhouse/Lever -> Private `"Save to GetSwydd"` capture on a local/Unstop tab showing rejection-reason action -> Settings Apply Kit + Chrome Extension `"Scan & Fill"` with AI suggestion + human review checkbox + zero auto-submit -> Gmail draft + verified attachment SHA-256 + `"Open in Gmail"` -> JSON Export / Erasure guarantees).
2. **Prepared Judge Q&A Notes:** Concise, honest, code-backed answers on:
   - *Why not scrape LinkedIn / Internshala / Unstop API?* (`ADR-039` / `ADR-045` `robots.txt`, `source_policy.json`, user-triggered `activeTab` DOM capture only).
   - *How do you protect student PII when using LLMs?* (`scrub_pii` DPDP drop at parse time, Groq ZDR ON, `GEMINI_TIER=free` fail-closed gate, local `BAAI/bge-small-en-v1.5`, zero-PII semantic field matcher sending only DOM labels + key names, `AES-256-GCM` at rest).
   - *What happens on wrong answers / AI hallucinations / auto-submit mistakes?* (Layer 1/2 deterministic first, zero answer invention, mandatory human approval checkboxes, zero `.submit()`, `gmail_send_approved` != sent, append-only HMAC approval logs).
   - *How does it run for `$0` without paying for vector APIs or OAuth verification yet?* (Local quantized `384`-d ONNX embeddings, shared Groq `200K TPD` atomic Postgres reservation pool, `"Open in Gmail"` zero-OAuth fallback).

---

## 7. Final Merge & Close-Out Criteria (Executed Only After Review)
- All carryovers cleanly resolved and tested; `docs/checkpoints/P2-M7-hardening-release.md` completed with exact command outputs, eval numbers, gitleaks count, fresh-clone evidence, and screenshot links.
- Tag `p2-m7-approved` and merge into `main` ONLY after Hero's explicit approval.

---

## 8. Decisions Needed from Hero Before Building `P2-M7`

Please confirm or choose on these 4 small items so I can start `P2-M7`:

1. **Extension Pairing Flow & Token Expiry Policy:**
   - **Recommendation:** Add a short-lived single-use **6-char pairing code** (`5`-minute expiry, minted in `/settings` with chosen scopes and exchanged once in popup via `POST /api/v1/extension/pair/exchange` -> stores issued token in `chrome.storage.local`), while keeping manual paste as a collapsed fallback. Shorten default token expiry to **14 days** (`extension_token_days = 14`, Apply Kit tokens **7 days** with optional `30d` choice). Does `14d` capture / `7d` (optional `30d`) Apply Kit work, or prefer another window (e.g. `30d` / `14d`)?
2. **Pre-Launch CSP Nonce Hardening Timing:**
   - Moving Next.js `script-src` / `style-src` from `'unsafe-inline'` cleanly requires dynamic middleware nonces (`src/proxy.ts`) which forces dynamic SSR across routes (meaning marketing `/` can no longer be purely statically prerendered and would need testing with GSAP/Tailwind inline styles).
   - **Recommendation:** Keep static pre-rendering + existing M9 hardened headers for local/portfolio deployment while validating `EXTENSION_ALLOWED_ORIGINS` + strict production origin checks, OR implement full per-request nonce CSP right now in `P2-M7` and pay the SSR cost on `/`. Which do you prefer?
3. **Production Hosted Target URL (for Docs & Extension Prod Build Verification):**
   - What placeholder or real production web/API origin string should we document and validate in `GETSWYDD_CHROME_WEBSTORE_BUILD=true` build checks (e.g., `https://app.getswydd.in` / `https://api.getswydd.in`, or another domain you own)?
4. **Fresh-Clone Directory Cleanup:**
   - Confirm I may clone into a temporary sibling path (e.g. `..\GetSwydd-fresh-qa` or `$env:TEMP\getswydd-fresh-qa`), run the full verification matrix against a temporary test DB, and delete the temp clone cleanly afterward.

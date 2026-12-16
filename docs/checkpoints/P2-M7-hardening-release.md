# Milestone P2-M7 Checkpoint — Hardening, Security Review, Clean-Clone QA & Demo Readiness

- **Status:** **READY FOR REVIEW — STOPPED AT CHECKPOINT** (`p2-m7-approved` NOT yet tagged; NOT merged into `main`)
- **Branch:** `p2/m7-hardening-release` (branched from `main` / `p2-m6a-approved` at `f68ba27`)
- **Latest Code Commit Verified in Clean Fresh Clone:** `4514e3c`
- **Branch Commits:**
  - `811b814` — `docs(p2-m7): align marketing copy, privacy/sources/ADRs, and demo script with shipped features`
  - `d3f1442` — `feat(api,db): add 8-char extension pairing with lockout, 14d/7d TTLs, pwd-reset revocation and rejection actions`
  - `2ffa56b` — `feat(extension): add one-time pairing exchange UI and strict production origin checks`
  - `36db5ab` — `feat(frontend): add Settings pairing UI, targeted rejection links, and Playwright Axe checks`
  - `7746f5f` — `docs(p2-m7): fix evals.autofill_eval command reference`
  - `9a8607e` — `test(p2-m7): assert Settings fails closed on wildcard EXTENSION_ALLOWED_ORIGINS`
  - `576f50e` — `fix(extension): run wxt prepare before tsc in typecheck and postinstall`
  - `4514e3c` — `fix(extension): remove shebang from verify-prod-config.mjs for CRLF vitest compatibility`
- **Deferred Feature Register (Out of Scope / Unchanged):**
  - `P2-M4c` (AI free-text application answer drafting) — deferred.
  - `P2-M6b` (Google OAuth `gmail.send` live email send) — parked on deferred list (`ENABLE_GMAIL_SEND=false`; `P2-M6a` "Open in Gmail" + append-only `gmail_send_approved` audit log remains shipped).

---

## Part A — Demo-Ready Status (`P2-M7` Delivers Today)

GetSwydd runs completely on a **$0 free budget** (Docker Postgres 16 + `pgvector` + Mailpit dev inbox + local quantized `BAAI/bge-small-en-v1.5` `384`-d embeddings + Groq primary with ZDR ON + `GEMINI_TIER=free` strictly gated off for real user data).

### A.1 Honest Copy & Documentation Audit

All marketing pages, legal/privacy pages, docs, ADRs, and demo walkthroughs match shipped behavior only — **zero** claims of resume tailoring, cover-letter generation, AI-drafted free-text answers, automatic application submission, Unstop scraping, or live Gmail OAuth sending:

- **Marketing & Legal Copy:** [FeaturesFaqSection.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(marketing)/FeaturesFaqSection.tsx), [StatementCapabilitiesSection.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(marketing)/StatementCapabilitiesSection.tsx), [StudentTimelineSection.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(marketing)/StudentTimelineSection.tsx), [JobOrbitSection.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(marketing)/JobOrbitSection.tsx), [terms/page.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(marketing)/terms/page.tsx), [privacy/page.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(marketing)/privacy/page.tsx).
- **Documentation & Architecture:** [privacy.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/privacy.md), [sources.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/sources.md), [phase2-extension-points.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/phase2-extension-points.md), [decisions.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/decisions.md) (`ADR-052`), [README.md](file:///c:/Users/STARK/Documents/GetSwydd/README.md).
- **Demo Playbook & Judge Q&A:** [demo-script.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/demo-script.md) (seeded demo data flow, offline fallback screenshots, and prepared Q&A on why GetSwydd never scrapes Unstop, `activeTab` cross-origin iframe limits, and free-tier token budgets).

### A.2 Carryovers Resolved in `P2-M7`

| Carryover | Resolution Implemented |
|---|---|
| `M3`: `"Update preferences"` link shown on unfixable rejection reasons | Added structured `filter_rejection_action` (`"preferences" \| "profile" \| "none"`) in [capture_reasons.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/jobs/capture_reasons.py), [capture.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/schemas/capture.py), [match.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/schemas/match.py), [capture-workspace.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/capture-workspace.tsx), and [saved-jobs-workspace.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/saved-jobs-workspace.tsx): `deadline_passed`, `inactive_job`, `user_status_applied`, `user_status_dismissed`, `not_india_eligible` -> `"none"`; `no_confirmed_profile` -> `"profile"` (`/profile`); preference filters (`location_mismatch`, `stipend_below_min`, etc.) -> `"preferences"` (`/dashboard?tab=preferences`). |
| `M3`: Extension manual token copy/paste + long expiry | Replaced manual paste as the default flow with an **8-character single-use pairing code** (`extension_pairing_codes` in migration `0020`, `300s` TTL, **5-attempt lockout -> `429`**) via `POST /api/v1/extension-tokens/pair` -> `POST /api/v1/extension/pair/exchange` ([extension_tokens.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/api/extension_tokens.py), [extension-connection-card.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/extension-connection-card.tsx), [PopupApp.tsx](file:///c:/Users/STARK/Documents/GetSwydd/extension/src/entrypoints/popup/PopupApp.tsx)). Shortened TTLs strictly to **`14 days`** (`capture:write`) and **`7 days`** (`apply:read`/`apply:confirm`; 30d/90d Apply Kit choice removed). Password reset (`reset_password` in [auth_service.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/services/auth_service.py)) now revokes **all** active extension tokens and invalidates pending pairing codes. Manual token entry remains collapsed for fallback only. |
| `M3`: Production `EXTENSION_ALLOWED_ORIGINS` & Web Store config checks | `Settings.assert_production_security()` ([config.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/core/config.py)) validates `EXTENSION_ALLOWED_ORIGINS` strictly against `^chrome-extension://[a-p]{32}$` (failing closed with `ValidationError` on wildcards/non-extension/malformed origins). Added [verify-prod-config.mjs](file:///c:/Users/STARK/Documents/GetSwydd/extension/scripts/verify-prod-config.mjs) (`npm run check:prod`) enforcing `https://`, no `localhost`/loopback, no wildcards, and exact 32-char extension IDs using placeholder origins (`https://api.example.com`, `https://app.example.com`, `chrome-extension://lihlbakgodeimfinabijgafiidaiafgl`). |
| `M0`: 2 landing `/` Axe WCAG 2.2 AA violations | Resolved `nested-interactive` (split button in [JobOrbitSection.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(marketing)/JobOrbitSection.tsx)) and `color-contrast` (removed GSAP initial opacity attenuation, darkened `"Notify Me"` `#1a5c7a` and muted slate labels `#183F60/85`). Re-verified `0` Axe violations on `/`, `/privacy`, `/terms`, `/settings`. |
| `M5`: Greenhouse `#grnhse_iframe` `activeTab` limitation | Documented in [docs/privacy.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/privacy.md), [docs/demo-script.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/demo-script.md), extension UI hints, and [extension-connection-card.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/extension-connection-card.tsx): direct ATS URLs (`boards.greenhouse.io`, `job-boards.greenhouse.io`, `jobs.lever.co`, `unstop.com`) work via zero-`host_permissions` `activeTab`, whereas third-party employer career pages embedding a cross-origin `<iframe id="grnhse_iframe">` stay intentionally **manual-only**. |

---

### A.3 Security Review Summary

1. **Extension Auth, Permissions & Storage:**
   - Built MV3 manifest requests minimal `activeTab`, `scripting`, `storage` permissions (zero `host_permissions`, zero persistent content scripts, zero `eval`, zero `.submit()`).
   - Extension calls send `credentials: "omit"` + `X-Requested-With: GetSwydd`, validated against exact `EXTENSION_ALLOWED_ORIGINS` on backend `/api/v1/extension/*` endpoints. Session cookies cannot authenticate `/api/v1/extension/*`, and extension tokens cannot authenticate cookie routes.
   - `extension_tokens` and `extension_pairing_codes` store SHA-256 hashes at rest. Decrypted Apply Kit answers carry `Cache-Control: no-store`, stay in popup volatile memory only, and are never persisted to `chrome.storage.local`.
2. **Apply Kit & Encryption Key Handling ([crypto.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/core/crypto.py), [apply_kit_service.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/services/apply_kit_service.py), [gmail_draft_service.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/services/gmail_draft_service.py)):**
   - `AES-256-GCM` encryption with `(user_id, field_name)` AAD isolation; fails closed in production when `APPLICATION_DATA_ENCRYPTION_KEY` is missing/malformed.
   - Key rotation via `APPLICATION_DATA_ENCRYPTION_PREVIOUS_KEYS` decrypts legacy ciphertexts and re-encrypts with the current key on write. Key loss surfaces `undecipherable_fields` cleanly instead of `500`.
   - `application_approval_logs` uses append-only triggers (permitting `DELETE` cascade only on user account erasure) and `HMAC-SHA256` digests covering Apply Kit answers and Gmail attachment byte hashes (`content_sha256`).
3. **Scoping & Secret Scanning:**
   - All job queries reuse `visible_jobs_filter` (`shared` OR `private` owned by `user_id`), preserving cross-user IDOR isolation and dedupe non-leakage.
   - Full-history `gitleaks` check (`zricethezav/gitleaks:v8.21.2 --log-opts="--all" --redact`): **`171 commits scanned`, `0` leaks found (`GITLEAKS_EXIT=0`)**.
4. **Current CSP & Remaining XSS Exposure ([next.config.ts](file:///c:/Users/STARK/Documents/GetSwydd/frontend/next.config.ts)):**
   - **Exact emitted headers (`NODE_ENV === "production"`):**
     - `Content-Security-Policy`:
       `default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'` *(dev adds `'unsafe-eval'` to `script-src` for Next.js HMR only)*
     - `X-Content-Type-Options: nosniff`
     - `X-Frame-Options: DENY`
     - `Referrer-Policy: strict-origin-when-cross-origin`
     - `Permissions-Policy: camera=(), microphone=(), geolocation=()`
   - **Remaining exposure & mitigations:** `'unsafe-inline'` in production `script-src` and `style-src` means that *if* an XSS injection sink existed in app code, inline scripts would not be blocked by CSP alone. Mitigations in force today: zero `dangerouslySetInnerHTML`, React JSX auto-escaping across all scraped/LLM/captured fields, plain-text URL scheme filtering, `httpOnly` + `SameSite=Lax` auth cookies, `X-Requested-With: GetSwydd` CSRF check on mutations, and extension `credentials: "omit"`. Per-request nonces are tracked on Part B below.

---

### A.4 Clean Fresh-Clone Verification Results (Commit `4514e3c`)

Executed in a clean isolated temporary clone of `p2/m7-hardening-release` (`4514e3c`) using **only `.env.example`**, offline cached `BAAI/bge-small-en-v1.5`, and an isolated Postgres DB `getswydd_fresh_test` (never touching Hero's dev DB or backups). Clone and test DB were deleted afterward (`FRESH_CLONE_ALL_PASSED=True`, `FRESH_CLONE_EXISTS_AFTER_CLEANUP=False`):

| Check | Command | Observed Result |
|---|---|---|
| Extension Prod Config Guard | `npm run check:prod` (`VITE_GETSWYDD_API_URL=https://api.example.com`, `VITE_GETSWYDD_APP_URL=https://app.example.com`, `EXTENSION_ALLOWED_ORIGINS=chrome-extension://lihlbakgodeimfinabijgafiidaiafgl`) | `{"ok":true}` |
| Extension Typecheck, Tests & Build | `npm run typecheck` (`wxt prepare && tsc --noEmit`), `npm test`, `npm run build` | **2/2 files (19/19 tests) passed**, built `291.52 kB` |
| Frontend Lint, Typecheck, Unit & Build | `npm run lint`, `npm run typecheck`, `npx vitest run --maxWorkers=2`, `npm run build` | **14/14 files (63/63 tests) passed**, `20/20` routes built, 0 lint/TS errors |
| Backend DB Migrations | `alembic upgrade head` | Clean `0001` -> `0020_p2_m7_extension_pairing` |
| Backend Lint, Format & Typecheck | `ruff check app tests evals`, `ruff format --check app tests evals`, `mypy app tests` | `All checks passed!`, `217 files already formatted`, `0` issues in `199` files |
| Offline Eval 1 — Resume (`run_eval`) | `python -m evals.run_eval --mode synthetic --split all` | **16/16** cases, Contact **100.0%**, Post-filter **P=0.988 / R=1.000**, **0** leaks |
| Offline Eval 2 — Deadlines (`deadline_eval`) | `python -m evals.deadline_eval --mode fake --dataset synthetic --split all` | **48/48 (100.0%)**, Precision/Recall **100.0%** (`22/22`), **0/26** false deadlines, **7/7** low-confidence |
| Offline Eval 3 — Matching (`match_eval`) | `python -m evals.match_eval --mode local` (`HF_HUB_OFFLINE=1`) | `BAAI/bge-small-en-v1.5` (`384`-d): **144/144 (100.0%)**, `margin=90.99` |
| Offline Eval 4 — Autofill Fake | `python -m evals.autofill_eval --mode fake` | 34 forms (58 fields): Det **F1=0.816** (`P=1.000, R=0.689`), Hybrid **F1=0.989** (`P=1.000, R=0.978`), **0** spills/invented/review violations |
| Offline Eval 5 — Autofill Local | `python -m evals.autofill_eval --mode local` | 34 forms (58 fields): Det **F1=0.816**, Hybrid **F1=1.000** (`45/45 TP, 0 FP, 0 FN, 13 TN`), **0** spills/invented/review violations |
| Backend Full Pytest (Unit + Postgres Integration) | `pytest -q` (`TEST_DATABASE_URL=.../getswydd_fresh_test`) | **265 passed**, `0 failed` (`440.62s`) |
| Full git-history secret scan | `gitleaks detect --source="/repo" --log-opts="--all" --redact` | **171 commits scanned, 0 leaks found** |

*(Two fresh-clone regressions were caught and fixed during this gate: `9a8607e` updated the legacy P2-M3 unit test expecting old silent wildcard ignore to assert `ValidationError`, `576f50e` added `wxt prepare` before `tsc --noEmit`, and `4514e3c` removed the shebang from `verify-prod-config.mjs` that broke Vite on CRLF checkouts.)*

### A.5 Visual QA, Axe & Lighthouse (Verified on `http://localhost:3000` at `320/375/768/1280` Light + Dark)

- **Playwright Visual & Axe (`tests/visual/p2-m5-autofill.spec.ts` + `tests/visual/p2-m7-hardening.spec.ts`):** **`2 passed (51.2s)`**, `0` WCAG 2.2 AA Axe violations on `/`, `/privacy`, `/terms`, `/settings`, `0` horizontal overflow at `320/375/768/1280 px`, `0` console errors. Screenshots inspected across 18 `p2m7-*.png` artifacts (`p2m7-home-timeline-light-*`, `p2m7-home-orbit-light-*`, `p2m7-privacy-{light,dark}-*`, `p2m7-settings-ext-{light,dark}-*`).
- **Lighthouse Mobile (`npm run audit:lighthouse` on production Next.js server):**
  - `/login`: Perf **98**, A11y **100**, Best Practices **96**, `CLS=0.0000`, `LCP=1222ms`
  - `/dashboard`: Perf **98**, A11y **98**, Best Practices **100**, `CLS=0.0000`, `LCP=844ms`
  - `/`: Perf **44** (`LCP=8332ms`, `TBT=6230ms` under headless `--disable-gpu` SwiftShader CPU shader rendering of Three.js hero shaders), A11y **100**, Best Practices **96**, `CLS=0.0000`

---

## Part B — Public-Launch-Ready Checklist (Hosted Production Prerequisites)

The items below remain **open** on the `$0` local/demo setup and **must** be completed before opening GetSwydd to public student traffic (see also [M9-release-readiness.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/checkpoints/M9-release-readiness.md)):

1. **Public Domain, Reverse Proxy & TLS Termination:** Point real domains (replacing placeholder `https://app.example.com` / `https://api.example.com`), configure `ALLOWED_ORIGINS`, `COOKIE_SECURE=true`, and `TRUSTED_PROXY_IPS` behind HTTPS termination, and add `connect-src` for the deployed API origin if served cross-origin.
2. **Per-Request CSP Nonces:** Replace `'unsafe-inline'` in `script-src` / `style-src` ([next.config.ts](file:///c:/Users/STARK/Documents/GetSwydd/frontend/next.config.ts)) with per-request nonces generated in [proxy.ts](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/proxy.ts) once behind hosted dynamic rendering.
3. **Production Extension Origins & Web Store Packaging:** Publish the Chrome extension, obtain its 32-character `[a-p]` Web Store ID, build with `npm run build:webstore` (`npm run check:prod` passing), and set `EXTENSION_ALLOWED_ORIGINS=chrome-extension://<webstore-id>` (with zero dev IDs or wildcards).
4. **Real Transactional SMTP + Authentication:** Replace Mailpit with a real SMTP provider configured with verified **SPF**, **DKIM**, and **DMARC** records for verification, password-reset, and digest emails.
5. **Groq Paid Tier & Free-Tier Capacity Limit:** Free-tier Groq caps at **`200,000` total tokens/day** (~`~7–8` daily active users at full parse/enrichment/rerank/capture/autofill allocations; see `ADR-033` & `ADR-047`). Upgrade Groq (keeping **Zero Data Retention** enabled) before exceeding ~7–8 active users/day. Keep `GEMINI_TIER=free` blocked for user data or upgrade `GEMINI_TIER=paid` only if multimodal scanned-PDF OCR is desired (local `BAAI/bge-small-en-v1.5` already handles all embeddings at `$0`).
6. **Always-On Worker & Monitoring:** Deploy `python -m app.worker` (running daily ingestion, enrichment, matching, and `06:00 IST` digest dispatch) on an always-on process manager with a dead-man / heartbeat alert on missed `06:00 IST` runs.
7. **Secrets & Retention Operations:** Generate distinct production `JWT_SECRET`, `APPLICATION_DATA_ENCRYPTION_KEY`, and `APPLICATION_APPROVAL_HMAC_KEY` with documented off-box secret backups; keep `ENABLE_DAILY_RETENTION_CLEANUP=false` until cleanup dry-run output is explicitly signed off for production.
8. **Optional Google OAuth Verification (Only if `P2-M6b` Is Ever Unparked):** Custom domain verification, Google OAuth consent screen review for restricted `gmail.send` scope, and CASA / security assessment (`P2-M6a` "Open in Gmail" needs none of this).

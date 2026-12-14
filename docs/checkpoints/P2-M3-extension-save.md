# Milestone P2-M3 Checkpoint — Chrome MV3 Extension 5a ("Save to GetSwydd")

**Branch:** `p2/m3-extension-save` (branched from `main` `478ff41`)  
**Status:** **PENDING HERO APPROVAL** — Backend (`206/206` pytest, `16/16` eval, `ruff` + `mypy` clean on `171` source files), Frontend (`56/56` vitest, `eslint` + `tsc` + `20/20` routes build), Extension (`tsc` + `7/7` vitest + `wxt build` `.output/chrome-mv3`), and Playwright local-fixture E2E/Axe (`12/12` captures) all green. *(Not tagged `p2-m3-approved` and not merged yet.)*

---

## 1. What Was Built

1. **Carry-Forward Closure from P2-M2 (`apply_url = null` Verification):**
   - Added [test_persisted_inapp_notifications_handle_null_apply_url_http_roundtrip](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/integration/test_p2_m2_capture_idor.py) exercising real persisted rule evaluation (`run_notification_rules`), dispatcher (`NotificationDispatcher.dispatch_due`), and `GET /api/v1/notifications` HTTP roundtrip with `apply_url=None`.
   - Added frontend Vitest assertions for `apply_url: null` on `<NotificationsCenter />` ([m8-notifications.test.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/tests/unit/m8-notifications.test.tsx)) and `<SavedJobsWorkspace />` ([p2-m2-capture.test.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/tests/unit/p2-m2-capture.test.tsx)).

2. **Migration `0015` & Scoped `extension_tokens` Auth:**
   - Added reversible migration [0015_p2_m3_extension_tokens.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/alembic/versions/0015_p2_m3_extension_tokens.py) and [ExtensionToken](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/db/models/user.py) (`token_prefix`, SHA-256 `token_hash` unique index, `scopes` CHECK `capture:write`, `expires_at` 90d TTL, `last_used_at`, `revoked_at`, `ON DELETE CASCADE`), explicit cascade deletion in [account_repo.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/db/repositories/account_repo.py), and CRUD/service in [extension_token_repo.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/db/repositories/extension_token_repo.py), [extension_token_service.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/services/extension_token_service.py), and [schemas/extension.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/schemas/extension.py).
   - **Strict Cookie vs Extension Bearer Separation:**
     - Cookie + `require_csrf` web routes [extension_tokens.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/api/extension_tokens.py) (`GET/POST /api/v1/extension-tokens`, `DELETE /api/v1/extension-tokens/{token_id}` — `404` on IDOR, max `5` active tokens) accept browser session cookies only (`get_current_user` returns `401` on Bearer extension tokens).
     - Dedicated extension capture routes [extension_captures.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/api/extension_captures.py) (`GET /api/v1/extension/captures/status`, `POST /api/v1/extension/captures/preview`, `POST /api/v1/extension/captures`) accept strictly scoped `Authorization: Bearer gsw_ext_...` via `get_extension_capture_auth` ([deps.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/api/deps.py)), completely ignoring session cookies (`401` on cookies alone, `403` on missing `capture:write` scope).
     - Delegates directly into P2-M2 `CaptureService` (`30/day` preview counter, `10/day` save cap, `20K` Groq token budget, refused-platform gate, zero-LLM confirm, `auto_save=False` scoped cleanly without bookmark toggles).

3. **Pinned Dev Extension ID & Exact Origin / CSRF Boundary:**
   - Dev unpacked builds pin deterministic non-secret SPKI `"key"` in [wxt.config.ts](file:///c:/Users/STARK/Documents/GetSwydd/extension/wxt.config.ts), producing Chrome extension ID `lihlbakgodeimfinabijgafiidaiafgl` (`chrome-extension://lihlbakgodeimfinabijgafiidaiafgl`).
   - Production builds set `EXTENSION_ALLOWED_ORIGINS` ([config.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/core/config.py), [.env.example](file:///c:/Users/STARK/Documents/GetSwydd/.env.example)) to the exact `chrome-extension://<web-store-id>` assigned by Chrome Web Store (`GETSWYDD_CHROME_WEBSTORE_BUILD=true` omits `"key"`). When `APP_ENV == "production"` and `EXTENSION_ALLOWED_ORIGINS` is unset, `extension_allowed_origins` fails closed (`[]`) with no wildcards.
   - Added `require_extension_csrf_and_origin` ([security.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/core/security.py)) requiring `X-Requested-With: GetSwydd` and exact match in `extension_allowed_origins` (`403 EXTENSION_ORIGIN_REJECTED` on web origins or mismatched extension IDs), while web `require_csrf` continues rejecting `chrome-extension://` origins (`403 CSRF_ORIGIN_REJECTED`), and `CORSMiddleware` ([main.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/main.py)) explicitly admits `extension_allowed_origins` + `Authorization`.

4. **Frontend `/settings` Token UI & Accessibility Fixes:**
   - Regenerated [api.d.ts](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/types/api.d.ts) and exported types in [api-client.ts](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/lib/api-client.ts).
   - Added `<ExtensionConnectionCard />` ([extension-connection-card.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/extension-connection-card.tsx)) to [settings/page.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(app)/settings/page.tsx) with device label input, one-time plaintext token reveal + clipboard copy, active/revoked list, and instant `"Disconnect & revoke"` control.
   - Added optional semantic heading level `as?: "h2" | "h3" | "h4"` on [card.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/ui/card.tsx) and aligned `/settings` headings (`h1 -> h2 -> h3`) across [preferences-form.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/preferences-form.tsx), `extension-connection-card.tsx`, and [settings-form.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/settings-form.tsx) alongside WCAG 2.5.3 `aria-label` parity.

5. **Chrome MV3 Extension (`extension/`, WXT `0.21.5` + React 19):**
   - Built [wxt.config.ts](file:///c:/Users/STARK/Documents/GetSwydd/extension/wxt.config.ts) requesting strictly `["activeTab", "scripting", "storage"]` (no `host_permissions`, no `content_scripts`, CSP `script-src 'self'; object-src 'self'`), bundled icons in `extension/public/icon/{16,32,48,128}.png`, and minimal SW [background.ts](file:///c:/Users/STARK/Documents/GetSwydd/extension/src/entrypoints/background.ts).
   - Implemented localhost-only dev URL check (`localhost` / `127.0.0.1` only; arbitrary `https://` rejected) vs locked build-time production API URL ([server-url.ts](file:///c:/Users/STARK/Documents/GetSwydd/extension/src/lib/server-url.ts)), URL policy guard blocking `internshala`/`naukri`/`linkedin`/`chrome://` ([policy.ts](file:///c:/Users/STARK/Documents/GetSwydd/extension/src/lib/policy.ts)), on-click DOM reader preferring selection then `<main>`/`article`/`body` capped at `15,000` chars ([dom-extract.ts](file:///c:/Users/STARK/Documents/GetSwydd/extension/src/lib/dom-extract.ts)), `chrome.storage.local` persistence ([storage.ts](file:///c:/Users/STARK/Documents/GetSwydd/extension/src/lib/storage.ts)), `credentials: "omit"` API client ([api.ts](file:///c:/Users/STARK/Documents/GetSwydd/extension/src/lib/api.ts)), and two-step consent UI ([PopupApp.tsx](file:///c:/Users/STARK/Documents/GetSwydd/extension/src/entrypoints/popup/PopupApp.tsx)): **"Scan this page"** (zero network calls; shows domain + char count + excerpt) -> **"Send for preview"** -> edit -> **"Save to GetSwydd"** -> **"Open in GetSwydd"**.

6. **Documentation:**
   - Recorded `ADR-048` in [docs/decisions.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/decisions.md), WXT `0.21.5` verification in [docs/research.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/research.md), extension data flows in [docs/privacy.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/privacy.md), and `extension_tokens` in [docs/data-model.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/data-model.md).

---

## 2. What Was Tested (Real Results)

- **Backend CI & Eval (`.\.venv\Scripts\`):**
  - `ruff check app tests`: **`All checks passed!`**
  - `ruff format --check app tests`: **`171 files already formatted`**
  - `mypy app tests`: **`Success: no issues found in 171 source files`**
  - `pytest -v` (full unit + Postgres integration suite): **`206 passed, 0 failed`** (`4` pre-existing `httpx` cookie warnings) in **`335.41s (0:05:35)`**. Includes [test_p2_m3_extension_unit.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/unit/test_p2_m3_extension_unit.py) (`3` tests) and [test_p2_m3_extension.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/integration/test_p2_m3_extension.py) (`3` integration tests: `0015` upgrade/downgrade cycle, full isolation/origin/CSRF/IDOR/revoke lifecycle, max active cap/expiry/`DELETE /me` cascade) plus `test_persisted_inapp_notifications_handle_null_apply_url_http_roundtrip`.
  - `python -m evals.run_eval --mode synthetic --split all`: **`16/16` cases passed** (`0` leaks).
- **Frontend CI (`cd frontend`):**
  - `npm run lint`: **`0` errors**
  - `npm run typecheck`: TypeScript & `next typegen` clean (`0` errors)
  - `npm test`: **`11 passed (11)`, `56 passed (56)`** (adds [p2-m3-settings-extension.test.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/tests/unit/p2-m3-settings-extension.test.tsx) + carry-forward null-link checks)
  - `npm run build`: **`20/20`** routes compiled cleanly.
- **Extension CI & Manifest/Bundle Audit (`cd extension`):**
  - `npm run typecheck`: **`0` errors**
  - `npm test` ([extension.test.tsx](file:///c:/Users/STARK/Documents/GetSwydd/extension/tests/extension.test.tsx)): **`1 passed (1)`, `7 passed (7)`** — verifies dev localhost-only vs locked production URLs, prod UI hiding server URL field, DOM extractor (`selection` > `main` > `15k` cap), local refused-platform blocking, built `manifest.json` minimal permissions + zero listing-site URLs/`eval`, **zero `fetch` calls on `"Scan this page"`**, and `429` / revoked `401` handling.
  - `npm run build` (`wxt build`): **`253.26 kB`** built cleanly into `.output/chrome-mv3/`.
- **Playwright Local-Fixture Chrome MV3 E2E & Axe QA (`verify_p2m3_ui.mjs`, offline `https://jobs-fixture.example/...` via Playwright route + real FastAPI + Next + Postgres + `chromium.launchPersistentContext`):**
  - Confirmed pinned extension ID **`lihlbakgodeimfinabijgafiidaiafgl`**, real DOM extraction on local fixture HTML, Settings token minting, popup Connect (`chrome.storage.local`), `"Scan this page"`, `"Send for preview"`, `"Save to GetSwydd"`, `/jobs/<id>` load, Settings `"Disconnect & revoke"`, and post-revoke `401`.
  - **`12/12` captures** (`p2m3-settings` at `375`/`768`/`1280` px light+dark + `p2m3-popup-{connect,scan,edit,saved}` at `390` px): **`0` Axe violations**, **`0` overflow** (incl. `320px`), **`0` unexpected console errors**.

---

## 3. Manual Unpacked Demo Path & Production ID Setup

- **Local Unpacked Demo (for Hero on a real Unstop tab):**
  1. Run `cd extension && npm run build` (outputs `.output/chrome-mv3/` with pinned dev ID `lihlbakgodeimfinabijgafiidaiafgl`).
  2. Open `chrome://extensions`, enable **Developer mode**, click **Load unpacked**, and select `c:\Users\STARK\Documents\GetSwydd\extension\.output\chrome-mv3`.
  3. Sign in at `http://localhost:3000/settings`, click **Create extension token**, paste it into the extension popup, browse an Unstop opportunity, click **Scan this page** -> **Send for preview** -> **Save to GetSwydd**.
- **Production Deployment / Chrome Web Store (`EXTENSION_ALLOWED_ORIGINS`):**
  - Build with `VITE_EXTENSION_BUILD_TARGET=production VITE_GETSWYDD_API_URL=https://<api-origin> VITE_GETSWYDD_APP_URL=https://<app-origin> GETSWYDD_CHROME_WEBSTORE_BUILD=true npm run build` (omits the dev `"key"` and locks API URL at build time).
  - Set backend `EXTENSION_ALLOWED_ORIGINS=chrome-extension://<chrome-web-store-assigned-32-char-id>` in production environment configuration.

---

## 4. Not Verified / Known Limits & P2-M4 Dependencies

- **Real Unstop Tab Interactive Toolbar Click:** Tested end-to-end in Playwright against an offline local fixture page (`chrome.tabs`/`chrome.scripting` stubbed only inside the Playwright test harness because Chromium headless Playwright cannot natively click the native browser toolbar action icon to grant `activeTab`). Live interactive browser-toolbar demo on `https://unstop.com` will be run manually by Hero in Chrome.
- **Chrome Web Store Listing Assets:** Deferred to `P2-M5`/`P2-M7`.
- **`P2-M4` Gate Reminder (`ADR-044`):** Apply Kit remains blocked until Hero confirms Groq ZDR + `GEMINI_TIER=paid` (or approved local embeddings).

---

## 5. Screenshots Captured (Brain Artifact Directory)

- `/settings` (`6`): `p2m3-settings-{light,dark}-{mobile-375,tablet-768,desktop-1280}.png`
- Extension popup (`6`): `p2m3-popup-connect-{light,dark}.png`, `p2m3-popup-scan-light.png`, `p2m3-popup-edit-{light,dark}.png`, `p2m3-popup-saved-light.png`

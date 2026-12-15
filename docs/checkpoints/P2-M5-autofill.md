# Milestone P2-M5 Checkpoint — Chrome MV3 Extension Autofill (`5b`/`5c`) with Deterministic-First + Zero-PII AI Semantic Field Matching

**Branch:** `p2/m5-extension-autofill` (branched from `main` `518421f`)  
**Status:** **APPROVED (`p2-m5-approved`)** — Verified manually by Hero in Chrome on live **Greenhouse**, **Lever**, and **Unstop** application pages (Scan, AI-assisted suggestions, student-approved filling, and application confirmation) and fast-forward merged into `main`. `P2-M4c` (AI answer drafting) remains deferred.

---

## 1. What Was Built

### 1.1 Scoped Extension Tokens & Atomic 15K Token Budget Ledger (`0018_p2_m5_extension_apply`)
- **Migration ([0018_p2_m5_extension_apply.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/alembic/versions/0018_p2_m5_extension_apply.py)):**
  - Expands `extension_tokens.scopes` check constraint (`ck_extension_tokens_scopes`) to permit `['capture:write', 'apply:read', 'apply:confirm']` (reversible downgrade safely truncates/normalizes back to `['capture:write']`).
  - Adds `reserved_tokens` and `spent_tokens` to `llm_daily_budgets` plus `reserved_tokens` and `actual_tokens` to `llm_budget_reservations` for atomic cross-worker token reservations (`PostgresDailyBudgetStore` in [rate_limit.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/llm/rate_limit.py)).
- **Least-Privilege Token Defaults & Opt-In Expiry ([extension.py schemas](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/schemas/extension.py), [extension_token_service.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/services/extension_token_service.py), [deps.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/api/deps.py)):**
  - New tokens default strictly to `["capture:write"]` with a `90`-day lifetime (`extension_token_days`).
  - Opting into `apply:read` / `apply:confirm` defaults expiry to `30` days (`extension_apply_token_days`, optional `90` days).
  - `/api/v1/extension/status` accepts any valid non-revoked, non-expired extension token; `/api/v1/extension/captures/*` enforces `capture:write`; `/api/v1/extension/apply-kit/resolve`, `payload`, and `semantic-match` enforce `apply:read`; `/api/v1/extension/apply-kit/confirm-submitted` enforces `apply:confirm`. Cookies are never accepted on `/api/v1/extension/*` and extension tokens remain rejected (`401`) on web routes.

### 1.2 Supported Hosts, Zero-PII Layer 3 Semantic Matcher & Apply Kit API
- **Host Policy ([host_policy.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/apply_kit/host_policy.py)):**
  - Enforces Greenhouse (`boards.greenhouse.io`, `job-boards.greenhouse.io`, `boards.eu.greenhouse.io`, `job-boards.eu.greenhouse.io`, plus detected verified `#grnhse_iframe` embed origins), Lever (`jobs.lever.co`, `jobs.eu.lever.co`), Unstop (`unstop.com`/`www.unstop.com` `/jobs/*`, `/internships/*`, `/competitions/*` rendered DOM only — zero Unstop API calls), and `127.0.0.1` / `localhost` **exclusively when `app_env != "production"`**. Generic HTTPS pages without a verified Greenhouse embed and scraped targets (`linkedin`, `naukri`, `internshala`) fail closed (`403 UNSUPPORTED_AUTOFILL_SITE`).
- **Zero-PII Semantic Field Matcher ([semantic_matcher.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/apply_kit/semantic_matcher.py), [apply_field_match_v1.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/llm/prompts/apply_field_match_v1.py)):**
  - Deterministic pre-filter blocks `<input type="file">`, DPDP-protected prompts (`DOB`, `gender`, `caste`, `religion`, `Aadhaar`, `PAN`, `passport`, `photo`), and unstored third-party/compensation prompts (`Expected CTC`, referrer/supervisor contact) as `manual_only`.
  - Residual fields send **only** sanitized form metadata wrapped in `<UNTRUSTED_FORM_FIELD>` + non-PII allowlisted key metadata (`custom_answers.question_label` only) — **zero** decrypted user values (`full_name`, `email`, `phone`, `mailing_address`, URLs, CGPA, `custom_answers.answer_text`, resume text) leave the backend.
  - Uses Groq `openai/gpt-oss-20b` under confirmed Zero Data Retention (`disable_fallback=True` guarantees `GEMINI_TIER=free` is never called as an outage fallback; enforced atomically via the `15,000 TPD` `groq:apply_match` + `groq` ledger). Also supports zero-egress local embeddings (`apply_semantic_match_provider="local"`, `BAAI/bge-small-en-v1.5`).
  - Forces `requires_review=True` on every AI/local suggestion and rejects type-incompatible or non-allowlisted outputs.
- **Extension Apply Kit Endpoints ([extension_apply_kit.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/api/extension_apply_kit.py), [extension_apply_service.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/services/extension_apply_service.py)):**
  - `GET /api/v1/extension/status`
  - `GET /api/v1/extension/apply-kit/resolve` (non-PII job readiness check via `visible_jobs_filter(user_id)`)
  - `POST /api/v1/extension/apply-kit/payload` (`Cache-Control: no-store`, volatile RAM only, `include_sensitive_contact` opt-in)
  - `POST /api/v1/extension/apply-kit/semantic-match`
  - `POST /api/v1/extension/apply-kit/confirm-submitted` (strictly requires existing saved `job_id` -> `404 JOB_NOT_SAVED_REQUIRED` otherwise; appends `extension_autofill_confirmed` HMAC log in `application_approval_logs` and sets `applications.status = 'submitted'` / `user_job_status.status = 'applied'`).

### 1.3 Chrome MV3 Extension (`Save opening` 5a + `Autofill Apply Kit` 5b/5c)
- **Zero Extra Permissions ([manifest](file:///c:/Users/STARK/Documents/GetSwydd/extension/.output/chrome-mv3/manifest.json)):** Keeps `["activeTab", "scripting", "storage"]`, zero `host_permissions`, and zero persistent `content_scripts`.
- **Browser Modules & Popup UI ([policy.ts](file:///c:/Users/STARK/Documents/GetSwydd/extension/src/lib/policy.ts), [form-dom.ts](file:///c:/Users/STARK/Documents/GetSwydd/extension/src/lib/form-dom.ts), [field-matcher.ts](file:///c:/Users/STARK/Documents/GetSwydd/extension/src/lib/field-matcher.ts), [storage.ts](file:///c:/Users/STARK/Documents/GetSwydd/extension/src/lib/storage.ts), [api.ts](file:///c:/Users/STARK/Documents/GetSwydd/extension/src/lib/api.ts), [PopupApp.tsx](file:///c:/Users/STARK/Documents/GetSwydd/extension/src/entrypoints/popup/PopupApp.tsx)):**
  - Layer 1 site adapters + Layer 2 HTML `autocomplete`/accessible-label matchers run inside the popup before any API call (`0` LLM tokens).
  - Decrypted answers stay strictly in React component state (never persisted in `chrome.storage.local`); cleared on disconnect/401/unmount.
  - Every AI suggestion displays an `"AI suggestion — review required (N%)"` badge and starts **unchecked** (`approved=false`); sensitive (`phone`, `mailing_address`), legal/work-auth/relocation, and `custom_qa:*` answers also start unchecked.
  - Cross-origin inaccessible frames are flagged cleanly as `"Manual only"`.
  - DOM injection (`writeFormFieldsSelfContained`) uses native value setters + `input`/`change`/`blur` events and **never** calls `.submit()`, `.requestSubmit()`, or clicks submit buttons.
  - If an opening is not yet tracked (`job_matched=false`), `Confirm I submitted` stays disabled with `"Save this job first"` routing cleanly back to `Save opening` (Step 5a).

### 1.4 Web Frontend Settings Token Scope & Lifetime UI
- Regenerated typed client definitions in [api.d.ts](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/types/api.d.ts).
- Updated [&lt;ExtensionConnectionCard /&gt;](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/extension-connection-card.tsx) with capture-only default (`capture:write`, `90d`), explicit Apply Kit opt-in checkbox (`apply:read` & `apply:confirm`, `30d` default / `90d` selector), and scope badge metadata on active tokens.
- Documented `ADR-050` in [decisions.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/decisions.md), threat model/disclosures in [privacy.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/privacy.md), and `0018` schema changes in [data-model.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/data-model.md).

---

## 2. 34-Fixture Autofill Evaluation Metrics (`backend/evals/autofill_eval.py`)

Evaluated across **34 local HTML fixtures** (`58` labeled visible controls + hidden/honeypot/disabled/readonly traps) in [backend/tests/fixtures/autofill_forms/](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/fixtures/autofill_forms/manifest.json), reporting Deterministic-Only vs Full Hybrid separately (`--mode fake` and real cached `BAAI/bge-small-en-v1.5` `--mode local`):

| Configuration | TP / FP / FN / TN | Precision | Recall | F1 | Wrong-Type Spills | Sensitive PII Spills | Invented Answers | Mandatory Review Violations |
| --- | --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Deterministic-Only Baseline (Layer 1+2)** | `31 / 0 / 14 / 13` | `1.000` | `0.689` | `0.816` | `0` | `0` | `0` | `0` |
| **Full Hybrid (`--mode fake`, Groq schema path)** | `44 / 0 / 1 / 13` | `1.000` | `0.978` | `0.989` | `0` | `0` | `0` | `0` |
| **Full Hybrid (`--mode local`, cached `BAAI/bge-small-en-v1.5`)** | `45 / 0 / 0 / 13` | `1.000` | `1.000` | `1.000` | `0` | `0` | `0` | `0` |

*(Target gates: Full Hybrid F1 `>= 0.950`, `0` wrong-type spills, `0` sensitive PII spills including `_SpyRouter`/`_SpyLocalEmbedder` canary checks, `0` invented answers, `0` mandatory review violations.)*

---

## 3. Verification Executed (Actual Final Results)

### Backend Lint, Types, Migrations, Unit + Postgres Integration Tests & Evals
- `backend\.venv\Scripts\python.exe -m ruff check app tests evals`: **`All checks passed!`**
- `backend\.venv\Scripts\python.exe -m ruff format --check app tests evals`: **`211 files already formatted`**
- `backend\.venv\Scripts\python.exe -m mypy app tests evals`: **`Success: no issues found in 203 source files`**
- `backend\.venv\Scripts\python.exe -m pytest -v` (full baseline at `8be4399`): **`251 passed, 4 warnings in 485.91s (0:08:05)`** (`0` failed, `0` skipped); followed after final hardening commit `435128c` by `13 passed in 15.83s` across `test_p2_m4a_local_embedder.py` + `test_p2_m5_extension_apply_unit.py` + `test_p2_m5_extension_apply.py`, including:
  - [test_p2_m5_extension_apply_unit.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/unit/test_p2_m5_extension_apply_unit.py) (`4` unit tests: host allowlist + dev localhost vs prod block, zero-PII prompt leak guard & adversarial prompt injection & mandatory `requires_review`, `GEMINI_TIER=free` block + atomic budget exhaustion/429 graceful degradation, zero-egress local `BAAI/bge-small-en-v1.5` alternative).
  - [test_p2_m5_extension_apply.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/integration/test_p2_m5_extension_apply.py) (`3` Postgres integration tests: reversible `0018` upgrade/downgrade, strict `capture:write` / `apply:read` / `apply:confirm` scope matrix + `30d`/`90d` defaults + cookie/bearer isolation + `Cache-Control: no-store`, atomic `15,000` Postgres token reservation, and full cross-user IDOR + `JOB_NOT_SAVED_REQUIRED` `404` gate + `confirm-submitted` HITL HMAC log).
- `backend\.venv\Scripts\python.exe -m evals.run_eval --mode synthetic --split all`: **`16/16` cases**, Post-filter P/R `0.988 / 1.000`, `0` leaks.
- `backend\.venv\Scripts\python.exe -m evals.match_eval --mode fake`: **`144/144 (100.0%)`**, margin `80.53`, `0` hallucinations.
- `backend\.venv\Scripts\python.exe -m evals.autofill_eval --mode fake` & `--mode local`: both passed cleanly (`F1 = 0.989` fake, `1.000` local, `0` spills/violations).

### Extension Typecheck, Unit Suite (Incl. 34 Fixtures & Bundle Check) & Build
- `cd extension && npm run typecheck`: **`tsc --noEmit` clean (`0` errors)**
- `cd extension && npm test`: **`17 passed (2 test files)`** ([extension.test.tsx](file:///c:/Users/STARK/Documents/GetSwydd/extension/tests/extension.test.tsx) `8/8`, [autofill.test.tsx](file:///c:/Users/STARK/Documents/GetSwydd/extension/tests/autofill.test.tsx) `9/9` — covers policy restrictions, zero `host_permissions`/`content_scripts`/`.submit()`/`.requestSubmit()`, all 34 JS DOM fixtures, forced `requiresReview=true`/`approved=false`, scope gate, volatile storage hygiene, `JOB_NOT_SAVED_REQUIRED` UI gate, `confirm-submitted` `ai_approved_keys`, and embedded cross-origin `#grnhse_iframe` manual-only fallback).
- `cd extension && npm run build`: **`wxt build` clean (`290.24 kB` total, `manifest.json` `permissions == ["activeTab", "scripting", "storage"]`)**.

### Frontend Lint, Types, Unit Tests, Production Build & Playwright E2E + Visual/Axe QA
- `cd frontend && npm run lint`: **`0` warnings / `0` errors**
- `cd frontend && npm run typecheck`: **`next typegen && tsc --noEmit` clean (`0` errors)**
- `cd frontend && npx vitest run --maxWorkers=2`: **`12/12 test files, 61/61 tests passed`** (default worker concurrency on Windows hit two transient `5000ms` timeouts under heavy parallel CPU load before running cleanly at `--maxWorkers=2`).
- `cd frontend && npm run build`: **Next.js 16.4.6 production build succeeded**.
- `cd frontend && npx playwright test tests/visual/p2-m5-autofill.spec.ts` (against live uvicorn `--loop app.core.loop:selector_loop_factory` + `next start` + local `127.0.0.1` HTTP Greenhouse fixture & built extension popup): **`1 passed (31.7s)`**, `0` console/page errors, `0` Axe WCAG 2.2 AA violations, `0` horizontal overflow (`320 / 375 / 768 / 1280 px`), verified `JOB_NOT_SAVED_REQUIRED` `404` before save -> Step 5a capture -> DOM autofill with zero submit -> `confirm-submitted` -> approval log rendered on `/jobs/[id]`.

---

## 4. Visual QA Screenshots (Inspected)
All captured in [artifacts](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7):
- [p2m5-settings-light-mobile-375.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/p2m5-settings-light-mobile-375.png), [p2m5-settings-dark-mobile-375.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/p2m5-settings-dark-mobile-375.png)
- [p2m5-settings-light-tablet-768.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/p2m5-settings-light-tablet-768.png), [p2m5-settings-dark-tablet-768.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/p2m5-settings-dark-tablet-768.png)
- [p2m5-settings-light-desktop-1280.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/p2m5-settings-light-desktop-1280.png), [p2m5-settings-dark-desktop-1280.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/p2m5-settings-dark-desktop-1280.png)
- [p2m5-popup-light.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/p2m5-popup-light.png), [p2m5-popup-dark.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/p2m5-popup-dark.png)

*(Catch fixed during visual inspection: unclipped `.gs-field-item .gs-badge` wrapping on long `"AI suggestion — review required (89%)"` badges and `320 px` `<select>` width overflow in `ExtensionConnectionCard`.)*

---

## 5. Pre-Manual-Test Verification & Hero Manual Chrome Results
1. **Live Groq Non-PII Synthetic Semantic-Match Run:** Ran 1 live `openai/gpt-oss-20b` call via `ApplySemanticMatcher` (`fields`: repo paraphrase `url`, incompatible `GitHub profile URL` `date`, unrelated `text`; strictly synthetic metadata, zero student PII):
   - Returned `f_repo -> github_url` (`confidence=0.95`, `requires_review=True`), rejected `f_wrong_type` via `policy_guard` (`input type 'date' is incompatible`), left `f_unrelated` `unmatched`, and settled Postgres `llm_daily_budgets` + `llm_budget_reservations` (`groq:apply_match`: `2,687 -> 4,793`, `groq`: `13,689 -> 15,795`, `+2,106` actual tokens on `reserved=2,318`).
   - Org-level Groq ZDR was previously confirmed ON by Hero; `LLMRouter(..., disable_fallback=True)` blocks `GEMINI_TIER=free`.
2. **Offline Local BGE-Small Verification:** Changed `local_embedding_local_files_only` default to **`True`** in [config.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/core/config.py) and [.env.example](file:///c:/Users/STARK/Documents/GetSwydd/.env.example) so runtime fails closed (`LLMUpstreamError`) instead of attempting silent HuggingFace downloads if the pinned snapshot is absent. Verified pinned snapshot `Qdrant/bge-small-en-v1.5-onnx-Q@aa8f8b060edb00e03bfdd08813a2949946c8ba55` runs end-to-end with `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, and non-localhost `socket.create_connection` blocked (`f_repo -> github_url`, `confidence=0.827`, `requires_review=True`, `0` network calls).
3. **Greenhouse Cross-Origin Iframe Limitations & Audit Fix:**
   - **Scannable & Fillable (`activeTab`):** Direct Greenhouse pages (`boards.greenhouse.io`, `job-boards.greenhouse.io`, `.eu.` hosts, and same-origin subframes), Lever (`jobs.lever.co`, `jobs.eu.lever.co`), Unstop (`/jobs/*`, `/internships/*`, `/competitions/*` rendered DOM), and dev localhost fixtures (`app_env != "production"`).
   - **Manual-Only:** Cross-origin `#grnhse_iframe` embeds hosted on third-party employer career domains (e.g., `careers.employer.example`) and third-party widget/CAPTCHA iframes cannot be scripted without `host_permissions` and stay **Manual only**. Hardened `collectTabFormFrames` in [PopupApp.tsx](file:///c:/Users/STARK/Documents/GetSwydd/extension/src/entrypoints/popup/PopupApp.tsx) with a top-frame fallback if `allFrames: true` raises, and added explicit user guidance when `0` top-frame fields exist alongside inaccessible cross-origin frames.
4. **Expanded Scope & Cookie Isolation Matrix:** Expanded `test_extension_apply_scopes_expiry_isolation_payload_and_confirm_flow` in [test_p2_m5_extension_apply.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/integration/test_p2_m5_extension_apply.py) (`13/13` focused tests passed after hardening: `6` in `test_p2_m4a_local_embedder.py`, `4` in `test_p2_m5_extension_apply_unit.py`, `3` in `test_p2_m5_extension_apply.py`) covering capture-only token `403` across all 4 Apply Kit endpoints and Apply Kit token `401` across 6 web routes (`GET /apply-answers`, `GET /me`, `GET /jobs/{id}`, `GET /matches`, `GET /extension-tokens`, `POST /captures`).
5. **Hero Manual Chrome Verification (Approved):** Tested the unpacked build (`extension/.output/chrome-mv3`, `permissions: ["activeTab", "scripting", "storage"]`) on real **Greenhouse**, **Lever**, and **Unstop** application pages in Chrome. Verified form scanning, AI-assisted semantic suggestions with mandatory human review checkboxes, approved DOM autofill without auto-submission, and `Confirm I submitted` writing to `application_approval_logs`.

---

## 6. Commits & Next Milestone Dependencies
- **Included Commits on `p2/m5-extension-autofill`:**
  - `4bfa739` — `docs(p2-m5): lock approved P2-M5 autofill & AI semantic matching plan`
  - `b43d6e2` — `feat(db): add 0018 migration for apply extension scopes and token budget ledger`
  - `ddf3657` — `feat(api): add zero-PII semantic matcher, host policy, and extension Apply Kit endpoints`
  - `e8edc99` — `feat(extension): add Greenhouse/Lever/Unstop DOM autofill with mandatory AI review`
  - `8be4399` — `feat(frontend,evals,docs): add Apply Kit token scopes UI, 34-fixture eval, E2E QA, and P2-M5 checkpoint`
  - `435128c` — `fix(p2-m5): fail closed on offline BGE cache, harden cross-origin iframe UX, and expand scope tests`
  - Final checkpoint approval documentation commit (`docs(p2-m5): record manual Chrome verification and mark approved`) tagged `p2-m5-approved`.
- **Deferred Scope Respected:** `P2-M4c` (AI answer drafting), automatic application submission, background scraping, cross-origin host permissions, and Chrome Web Store publishing remain out of scope for `P2-M5`.
- **Next Milestone:** `P2-M6` (optional Gmail send with explicit per-email approval) or `P2-M7` (hardening & release readiness).

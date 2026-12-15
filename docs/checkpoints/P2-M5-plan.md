# Milestone P2-M5 Implementation Plan — Chrome MV3 Extension Autofill with Deterministic-First + AI-Assisted Semantic Field Matching (5b/5c)

**Status:** **APPROVED (`p2/m5-extension-autofill`) — Proceeding incrementally with locked decisions below.**  
**Predecessor:** `P2-M4b` Approved (`p2-m4b-approved` at `518421f`; `P2-M4c` AI answer drafting remains **deferred**)  
**Privacy & Architecture Basis:** `ADR-033`, `ADR-043`, `ADR-045` (zero Unstop API calls / active-tab DOM only), `ADR-048` (WXT MV3 + `activeTab`/`scripting`/`storage` + exact origin/CSRF boundary), and `ADR-049` (Groq ZDR enabled; `GEMINI_TIER=free` blocked for real user data; zero PII sent to AI models).

---

## 1. Hybrid Matching Architecture: Deterministic First + AI-Assisted Semantic Fallback

P2-M5 pairs deterministic form-adapter speed with bounded AI semantic understanding for unfamiliar or paraphrased application prompts, **never inventing answers** and **never sending decrypted PII values to any model**.

### 1.1 Layer 1 & Layer 2: Deterministic Adapters & Rules (Always First Pass — Zero LLM)
Runs completely locally in the Chrome extension (`extension/src/lib/field-matcher.ts`):
1. **Layer 1 — Canonical Site Adapters (`Greenhouse`, `Lever`, `Unstop`):**
   - **Lever (`jobs.lever.co/*/*/apply`, `252` active dev jobs):** Canonical attributes (`input[name="name"]`, `input[name="email"]`, `input[name="phone"]`, `input[name="org"]`, `input[name="urls[LinkedIn]"]`, `input[name="urls[GitHub]"]`, `input[name="urls[Portfolio]"]`, `input[name="location"]`, `.application-question`).
   - **Greenhouse (`job-boards.greenhouse.io`, `job-boards.eu.greenhouse.io`, `boards.greenhouse.io` — `140` direct dev jobs — plus embedded `#grnhse_iframe` boards on company career sites like Stripe, MongoDB, HighRadius, Okta, Rubrik, Databricks):** Canonical `#first_name`, `#last_name` *(deterministically split from `full_name`)*, `#email`, `#phone`, location controls, social/link fields, and numeric CGPA/notice prompts.
   - **Unstop (`unstop.com/jobs/*`, `unstop.com/internships/*` rendered apply/registration modals):** On-click rendered DOM scan only (`<mat-form-field>`, visible `label`, `aria-label`, `placeholder`) with **zero** extra requests to Unstop APIs (`ADR-045`).
2. **Layer 2 — Deterministic Accessible-Label & Synonym Matcher:**
   - Normalizes `<label for>`, enclosing `<label>`, `aria-labelledby`, `aria-label`, question headings, `placeholder`, `name`, `id`, and `autocomplete` against exact synonym dictionaries for standard Apply Kit keys (`full_name`, `first_name`, `last_name`, `email`, `phone`, `city`, `postal_code`, `mailing_address`, `cgpa_scale_10`, `notice_period_days`, `earliest_join_date`, `willing_to_relocate`, `work_authorization`, `linkedin_url`, `github_url`, `portfolio_url`, `education_summary`).
   - **Custom widgets & file inputs:** `<input type="file">` (Resume PDF/DOCX) is never automated cleanly in MV3 without risking file-picker UX breakage — marked `manual_required ("Upload resume PDF manually")`. Unsupported custom comboboxes (e.g. React-Select without a native input/select) are marked `manual_required` rather than corrupted.

### 1.2 Layer 3: AI-Assisted Semantic Field Matching (Residual Unmatched Fields Only)
When Layer 1 + Layer 2 leave **unmatched** or **low-confidence** visible form fields (e.g., paraphrased labels like *"Link to code repositories"*, *"Earliest date you could start our 6-month internship"*, *"Aggregate score on a 10-point scale"*, or open-ended portal prompts that map to one of the student's saved `custom_answers`), the popup offers an explicit **"Suggest mappings with AI"** / semantic match escalation for **ONLY those residual fields**:

- **Zero-PII Request Boundary (`POST /api/v1/extension/apply-kit/semantic-match`, scope `apply:read`):**
  - **Sent cleanly to backend + AI prompt:**
    1. Only sanitized **form control metadata**: opaque `field_id`, normalized `label`, short `surrounding_question_text` (`<= 400` chars, wrapped inside `<UNTRUSTED_FORM_FIELD>` delimiters), `placeholder`, `input_type` (`text | email | tel | url | number | date | select | textarea | radio`), `select_options` labels (capped), and `required` flag.
    2. **Allowlisted key metadata ONLY (NO values):** A compact catalog describing which keys exist in this student's confirmed profile / `application_answers` (e.g., `github_url: "Student's GitHub profile link"`, `notice_period_days: "Available notice period in days"`, `phone: "Contact phone number [sensitive]"`, plus each configured `custom_qa:<id>` represented **strictly by its saved `question_label` prompt**, NEVER its `answer_text`).
  - **Explicitly NEVER sent to AI:** Decrypted `phone`, `mailing_address`, `email`, `full_name`, URLs, CGPA value, `custom_answers.answer_text`, saved notes, or raw resume text.
- **No Invented Answers Policy:**
  - The AI model runs in **mapping classification mode only** (strict JSON Schema `response_format` via Groq `openai/gpt-oss-20b`), choosing strictly between an existing key in the provided allowlist (`suggested_key`) OR `"UNMATCHED"` (`null`).
  - **Post-generation server validation:** Any `suggested_key` not present in the request's allowlist, or failing **deterministic type compatibility** (e.g. trying to map `phone`/`mailing_address` to `type="email"`/`type="url"`, or text into `type="number"`), is deterministically discarded (`UNMATCHED`) before returning to the popup.
  - **AI never generates or infers answer text** (consistent with `P2-M4c` being deferred).
- **Structured Suggestion Output & Mandatory Manual Review Policy:**
  Each AI-matched field returned to the extension contains:
  ```json
  {
    "field_id": "q_104",
    "suggested_key": "github_url",
    "match_source": "ai_semantic",
    "confidence": 0.91,
    "explanation": "Field asks for public coding repository links, matching your saved GitHub URL.",
    "requires_review": true
  }
  ```
  - **Hard Server Review Enforcement (`requires_review` cannot be weakened by LLM output):**
    - **All AI-suggested mappings** require explicit student approval (`requires_review = true`, rendered unchecked or gated by per-row approval toggle + plain-text `explanation` + confidence indicator) **before any value is written into the page DOM**.
    - **High-risk & sensitive fields ALWAYS require explicit review** (even if deterministic or high confidence): `phone`, `mailing_address`, **legal / work-authorization / visa / sponsorship / relocation prompts**, **custom free-text Q&A (`custom_qa:*`) & `<textarea>` answers**, and **uncertain matches** (`confidence < 0.85` -> either downgraded to `UNMATCHED` if `< 0.70` or flagged `low confidence — verify`).
    - **Forbidden / DPDP & Unsupported Prompts (`UNMATCHED` -> `manual_required`):** Prompts asking for DPDP-prohibited fields (`date of birth`, `age`, `gender`, `religion`, `caste`, `marital status`, `nationality`, `Aadhaar`, `PAN`, `passport`, `photo`) or unstored data (`current/expected CTC`, `supervisor phone`, `referrer email`, `cover essay` when no matching saved Q&A exists) are classified cleanly as **`manual_required`** — never guessed or autofilled.

---

## 2. Extension Answers Access, Scopes, Endpoints & Threat Model

### 2.1 Expanded Scoped Bearer Tokens (Migration `0018_p2_m5_extension_apply_scopes`)
- Expand `ck_extension_tokens_scopes` ([user.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/db/models/user.py#L143-L146)) from `['capture:write']` to allow:
  - `capture:write` *(P2-M3 Save to GetSwydd)*
  - `apply:read` *(read Apply Kit resolve/payload + invoke zero-PII semantic field matcher)*
  - `apply:confirm` *(record human-confirmed submission in `application_approval_logs`)*
- **Strict Boundary Guarantees:**
  - `capture:write`-only tokens return `403 EXTENSION_SCOPE_DENIED` on all `/api/v1/extension/apply-kit/*` routes.
  - Extension Bearer tokens (`gsw_ext_*`) remain strictly rejected (`401`) on all web routes (`/api/v1/me/*`, `/api/v1/apply-answers`, `/api/v1/jobs/*`, `/api/v1/resumes/*`, `/api/v1/notifications/*`).
  - Session cookies remain ignored (`401`) on `/api/v1/extension/*`, and every `/api/v1/extension/*` endpoint enforces `require_extension_csrf_and_origin` (`X-Requested-With: GetSwydd`, exact `EXTENSION_ALLOWED_ORIGINS` / `DEV_EXTENSION_ORIGIN`, `credentials: "omit"`).

### 2.2 Extension Apply Kit Endpoints (`/api/v1/extension/apply-kit/*`, All `Cache-Control: no-store`)
1. `GET /api/v1/extension/apply-kit/resolve?tab_url=<url>` *(scope: `apply:read`)*:
   - Matches active tab URL statically (zero HTTP fetch) against `visible_jobs_filter(user_id)` jobs (`apply_url` canonical match), returning `job_id`, `job_title`, `company`, existing `application.status`, and readiness metadata (**zero decrypted PII**).
2. `POST /api/v1/extension/apply-kit/payload` *(scope: `apply:read`, rate-limited `60/hour`)*:
   - Rejects refused platforms (`linkedin`, `naukri`, `internshala`) and non-public/non-HTTPS URLs (except localhost fixtures in dev/test).
   - Returns **strictly allowlisted** ready-to-fill values: confirmed `full_name`, `email`, `education_summary`, `city`, `postal_code`, `work_authorization`, `work_authorization_note`, `notice_period_days`, `earliest_join_date`, `willing_to_relocate`, `cgpa_scale_10`, `linkedin_url`, `github_url`, `portfolio_url`, plus **only when `include_sensitive_contact = true` and Consent v3 exists**: decrypted `phone`, `mailing_address`, and `custom_answers`.
   - **Never readable by any extension endpoint:** `password_hash`, auth/refresh tokens, hashed `extension_tokens`, uploaded resume binaries or raw `resumes.extracted_text`, matches, notifications, or other users' records.
3. `POST /api/v1/extension/apply-kit/semantic-match` *(scope: `apply:read`, rate-limited e.g. `20/hour`, daily global Groq pool cap)*:
   - Accepts **only** unmatched field labels/types/options (`max 25` fields per request, `max 400` chars/field, zero user PII values).
   - Checks deterministic `(site_host, field_signature, schema_version)` cache first, enforces Groq budget & ZDR privacy gate, calls Groq strict JSON Schema classifier (or approved local fallback when configured), validates output allowlist + type compatibility, sets mandatory `requires_review` rules, and returns structured suggestions (`0` PII stored or logged).
4. `POST /api/v1/extension/apply-kit/confirm-submitted` *(scope: `apply:confirm`)*:
   - Requires `{ confirmed_review: true, explicit_consent_version: "2026-12-15-v3", target_url, filled_keys, ai_approved_keys, ... }`.
   - Records `approved -> submitted` and appends immutable `'extension_autofill_confirmed'` in `application_approval_logs` (`0017`) with keyed `payload_hmac_sha256` and syncs `user_job_status = 'applied'`.

### 2.3 Threat Model: Decrypted `phone` and `mailing_address` in the Extension
| Threat | Impact | Mitigations in P2-M5 |
|---|---|---|
| **T1: Compromise of `gsw_ext_*` token in `chrome.storage.local`** | Unauthorized calls to `/apply-kit/payload`. | Scope isolation (`capture:write` returns `403`); configurable shorter TTL (`30d` / `90d`); instant revocation in Settings; strict `CHROME_EXTENSION://<id>` origin validation; locked production `apiBaseUrl` (`ADR-048`). |
| **T2: Decrypted PII persisted in browser caches / disk** | Plaintext `phone` / `mailing_address` readable from extension disk storage. | Decrypted `/payload` response stays **strictly in React popup volatile memory** while the popup is open; **never** written to `chrome.storage.local`, `chrome.storage.session`, `localStorage`, or IndexedDB; backend emits `Cache-Control: no-store`. |
| **T3: Host-page JS / XSS reading DOM `<input>.value` after autofill** | Target webpage scripts read injected `phone` or `mailing_address`. | Injection happens **only on explicit student click**; student sees exact host origin + per-field checklist with opt-out toggle for `phone` / `mailing_address` before writing; refused/insecure hosts are blocked; no value is injected without approval. |
| **T4: Prompt injection via adversarial webpage form labels into AI matcher** | Hostile `<label>` tries to trick LLM into mapping sensitive `phone`/`address` into a public comment box. | (1) Decrypted PII values are **never sent** to the AI; (2) form labels wrapped in untrusted `<UNTRUSTED_FORM_FIELD>` delimiters; (3) post-LLM deterministic guards enforce type compatibility, force `requires_review = true` on all AI matches & sensitive fields, and discard non-allowlisted keys. |
| **T5: Hidden honeypot inputs or cross-origin spoofed iframes** | Hidden inputs or unexpected subframes silently capture `phone` / `address`. | Scanner excludes `type="hidden"`, `display: none`, `visibility: hidden`, zero-rect/offscreen honeypots, `disabled`, and `readonly` fields; popup displays each frame's `window.location.origin` prominently when `frameOrigin !== topOrigin`. |

---

## 3. AI Provider Privacy Configuration, Budget & Local-Model Alternative

### 3.1 Provider Privacy Gate Compliance (`ADR-033`, `ADR-049`)
- **Primary Provider — Groq (`openai/gpt-oss-20b`, strict JSON Schema):**
  - **Approved because:** (1) Hero confirmed **Groq Zero Data Retention (ZDR) is ON** (`2026-12-15`, `ADR-049`); AND (2) **zero decrypted student PII (`phone`, `mailing_address`, `email`, `full_name`, `custom_answers.answer_text`) is included** in `/semantic-match` prompts — only webpage form labels + key schema metadata + saved `question_label` descriptions.
  - **Guardrail:** Verify Settings / config asserts no `application_answers` secret fields can reach any LLM client (enforced by dedicated regression test, carrying forward `ADR-049` Condition a/b pattern).
- **Gemini (`GEMINI_TIER=free`) Remains Strictly Blocked:**
  - `LLMRouter` for `/semantic-match` sets **`fallback = None`** while `GEMINI_TIER=free` (never falling back to free-tier Gemini for real users). If Groq is unavailable, rate-limited, or budget-capped, `/semantic-match` degrades gracefully (`ai_unavailable_reason` surfaced; residual fields remain **`manual_required`**) while Layer 1 + Layer 2 deterministic autofill continues working 100% locally.
- **Groq Free-Tier Budget (`15,000 TPD` reassigned from deferred `P2-M4c`):**
  - Because `P2-M4c` (AI drafts) is deferred, `P2-M5` reuses that **`15,000 TPD`** slot inside the `200,000 TPD` free ceiling (`25K` Resume + `45K` Enrich + `80K` Rerank + `20K` Capture + **`15K` Semantic Field Match** + `>= 15K` Safety Buffer).
  - Calling Groq **only** for residual unmatched fields (`<= 25` fields/call, `~500–900` total tokens/call) supports ~15–25 escalated form fills/day on the free tier, plus `(site_host, field_signature, schema_version)` caching makes repeat opens free.

### 3.2 Approved Local-Model Alternative (Zero External API Calls)
- Document and support a clean config option (`APPLY_SEMANTIC_MATCH_PROVIDER=groq | local | disabled`, default `groq` when ZDR active, selectable `local`):
  - **`local` mode** uses the already-bundled **`BAAI/bge-small-en-v1.5`** ONNX embedder (`fastembed==0.10.0`, MIT, SHA-pinned, `$0` API spend, **zero network traffic**) to compute cosine similarity between normalized form field label/question text and canonical field descriptions + student `custom_answers.question_label`.
  - Runs in `~10–30 ms` on Hero's CPU for a page's residual fields, passes deterministic type compatibility + `requires_review = true` identically, and keeps `UNMATCHED` above a strict similarity margin when ambiguous — slightly less flexible on complex multi-clause paraphrased questions than `gpt-oss-20b`, but completely zero-dependency if Groq quota runs out or for offline/strict zero-egress preference.

---

## 4. Zero `host_permissions` (`activeTab` + `scripting` On-Click) & Mandatory Human Submit

- **Manifest Permissions Unchanged ([wxt.config.ts](file:///c:/Users/STARK/Documents/GetSwydd/extension/wxt.config.ts)):** Strictly `["activeTab", "scripting", "storage"]`, zero `host_permissions`, zero persistent `content_scripts`, strict CSP (`script-src 'self'; object-src 'self';`).
- **Step-by-Step User-Driven Execution:**
  1. Student opens an ATS application page (or Unstop modal) and clicks the extension icon -> Chrome grants temporary `activeTab` to that tab cleanly.
  2. **Click 1 — `"Scan form fields"`:** Calls `chrome.scripting.executeScript({ target: { tabId, allFrames: true }, func: detectFormFieldsSelfContained })`, collecting visible form schema metadata only (`0` DOM writes).
  3. **Local Layer 1+2 Match (+ Optional Residual AI Escalation):** Matches canonical & synonymous fields locally, then calls `/semantic-match` ONLY if residual fields remain (`>= 1` unmatched text/url/select/textarea inputs).
  4. **Mandatory Review Preview (`Pre-Fill Gate`):** Shows every match in two clear groups:
     - **Verified Deterministic Matches** (e.g., `First Name`, `Email`, `GitHub` — checked, editable, sensitive `Phone`/`Address` clearly badged with opt-out toggle).
     - **AI Semantic Suggestions & High-Risk / Legal Fields (`Review Required`)** (unchecked or explicitly requiring student approval click, showing AI `explanation`, `confidence`, and exact source key value from local popup RAM).
     - **Manual-Only Items** (Resume PDF file upload, unmapped/uncertain fields, DPDP-blocked prompts).
  5. **Click 2 — `"Fill N approved fields"`:** Injects ONLY student-approved values via `chrome.scripting.executeScript({ target: { tabId, frameIds: [...] }, func: writeFormFieldsSelfContained, args: [approvedWrites] })` using React/Angular-compatible native property setters + `input`/`change`/`blur` events.
  6. **Student Submits & Logs (`0017` `application_approval_logs`):** Extension **never** invokes `.submit()` or clicks Submit buttons. Student finishes resume upload + final review directly in the ATS tab, clicks Submit themselves, and clicks **`"Confirm I submitted"`** in the extension popup -> `/confirm-submitted` writes **`event_type = 'extension_autofill_confirmed'`** with keyed `payload_hmac_sha256` and sets `user_job_status = 'applied'`.

---

## 5. Tests, Separate Deterministic vs AI Evals & Done-When Criteria

1. **Backend Unit & Postgres Integration Tests:**
   - `0018` reversible upgrade/downgrade cycle on `getswydd_test`.
   - Token scope matrix (`capture:write`-only denied `403` on `/extension/apply-kit/*`; `apply:read`-only denied `403` on `/confirm-submitted`; `apply:*` denied `401` on all web routes).
   - Privacy & threat-model regression tests: assert zero decrypted PII (`phone`, `mailing_address`, `email`, `full_name`, `custom_answers.answer_text`) appears in any `/semantic-match` LLM call/prompt; verify `GEMINI_TIER=free` never receives semantic-match calls; verify AI non-allowlist key or type mismatch is rejected cleanly; verify `Cache-Control: no-store`; verify prompt-injection form labels cannot bypass `requires_review` or inject sensitive fields unexpectedly; verify `extension_autofill_confirmed` HMAC log & `visible_jobs_filter` IDOR isolation.
2. **Extension Unit & Manifest Audit (`extension/`):**
   - `wxt build` output `manifest.json` test: exact `permissions: ["activeTab", "scripting", "storage"]`, zero `host_permissions`, zero `content_scripts`.
   - Static & runtime assertions: DOM injector has zero `.submit(` / `requestSubmit` / submit-button clicks; `chrome.storage.local` never receives decrypted `phone`, `mailing_address`, or `custom_answers`; hidden/honeypot inputs ignored; AI suggestions cannot auto-fill until student explicitly approves them in UI; high-risk/legal fields force `requires_review = true`.
3. **Field-Matching Eval Harness (`>= 30` Local HTML Fixtures, Separate Metrics):**
   - **`>= 30` offline HTML fixtures** covering:
     - Standard Greenhouse (classic + React + embedded `grnhse_iframe`), Lever (`/apply`), and Unstop modal forms
     - Unfamiliar labels & paraphrased questions (*"Where can we inspect your code?"*, *"Notice required in calendar days"*, *"University GPA on 10-pt scale"*)
     - Custom Q&A template prompts matching `custom_answers.question_label`
     - Misleading fields (*"Referrer Email"*, *"Manager Phone"*, *"Company Website"*, *"Previous Employer Address"*)
     - High-risk legal/work-auth prompts & DPDP-forbidden prompts (*"Date of Birth"*, *"Gender"*, *"Aadhaar"*)
     - Adversarial prompt-injection & hidden-honeypot traps + wrong-`<input type>` mismatches
   - **Mandatory Separate Reporting:**
     1. **Deterministic-Only Baseline (`Layer 1 + Layer 2`)**: precision, recall, F1, unmatched rate, spill count.
     2. **Full Hybrid (`Layer 1+2 + Layer 3 AI Semantic Fallback` — offline `fake` + replayed/local BGE comparison)**: overall F1, incremental AI rescue precision/recall, high-risk `requires_review` enforcement (`100%`), wrong-type/sensitive PII spills, invented answers count.
   - **Hard Pass Criteria:** **`>= 95.0%` overall field-matching F1**, **`0` wrong-type or sensitive PII (`phone` / `mailing_address`) spills**, and **`0` invented answers**.
4. **Playwright E2E Against Local Fixture Server (Zero Live Site Calls):**
   - Hosts static Greenhouse/Lever/Unstop-like HTML fixture pages on `127.0.0.1`: detects fields -> triggers semantic fallback on unfamiliar label -> verifies AI suggestion stays blocked until explicitly approved -> fills approved inputs -> asserts form was **not submitted** -> triggers `"Confirm I submitted"` -> verifies `'extension_autofill_confirmed'` HMAC log + `'applied'` status in backend API.
5. **Visual/A11y QA & Manual Demo:**
   - Playwright + `@axe-core/playwright` (`375 / 768 / 1280` light & dark, `0` violations) on updated Settings scope UI and extension popup states (`Scan`, `Pre-fill Review + AI Suggestions`, `Manual Items`, `Filled`, `Confirm Submitted`, `Refused Site`).
   - Manual verification by Hero on real Greenhouse/Lever/Unstop application tabs cleanly before tagging `p2-m5-approved`.

---

## 6. Three Product Decisions — Locked by Hero (`2026-12-15`)

1. **Supported-host restrictions — LOCKED (`Greenhouse`, `Lever`, `Unstop` only):**
   - Restrict Scan & Fill strictly to **Greenhouse** (`boards.greenhouse.io`, `job-boards.greenhouse.io`, `job-boards.eu.greenhouse.io`, plus detected verified Greenhouse embedded forms/iframes), **Lever** (`jobs.lever.co`, `jobs.eu.lever.co`), and **Unstop** (`unstop.com` `/jobs/*`, `/internships/*` rendered DOM only, zero Unstop API calls).
   - Generic arbitrary HTTPS form filling is **disabled** in `P2-M5`. Local `127.0.0.1` / `localhost` test fixtures are allowed only in non-production (`APP_ENV != "production"`) dev/test runs. Unsupported or inaccessible cross-origin frames remain manual-only with zero extra browser permissions.
2. **Requirement to save a job before confirming submission — LOCKED (`Job Must Exist`):**
   - Require the job to already exist and be visible in GetSwydd (`visible_jobs_filter(user_id)`) before `confirm-submitted` records an application submission.
   - If `resolve` returns `job_id = null`, the extension prompts the student to save it using Step 5a (`capture:write`) before continuing; `confirm-submitted` never auto-creates job records.
3. **Extension token permissions & expiry — LOCKED:**
   - Default newly minted tokens to **`["capture:write"]` only** with **`90`-day** default expiry.
   - Require explicit opt-in checkboxes for **`apply:read`** and **`apply:confirm`**; Apply Kit-enabled tokens default to **`30`-day** expiry with an optional **`90`-day** choice.
   - Preserve immediate revocation (`DELETE /api/v1/extension-tokens/{id}`), max active token limit (`5`), strict extension/web auth separation, and shared PostgreSQL `15,000` TPD reservation & usage accounting (`llm_daily_budgets` + `llm_budget_reservations` + `llm_calls`).

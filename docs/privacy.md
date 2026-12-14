# GetSwydd — Privacy, Data Inventory & Third-Party LLM Disclosures

> **Design Basis:** Engineered with India's Digital Personal Data Protection (DPDP) Act 2023 principles in mind (explicit consent, purpose limitation, data minimization, right to export & erasure). This document records technical controls and open legal questions; **it is not legal advice and does not claim formal legal compliance.**

Last Updated: **2026-12-14**

---

## 1. Data Inventory (What We Collect, Why, & Retention)

| Data Category | Examples | Purpose | Storage Location | Retention |
|---|---|---|---|---|
| Account & Auth | Email, Argon2id password hash, full name, timezone, `consent_version`, `consent_at` | Authentication, verification emails, timezone-aware digests, consent audit | PostgreSQL `users`, `auth_tokens` | Until account deletion (`DELETE /api/v1/me`) |
| Resume Files | Uploaded PDF / DOCX (max 5 MB), SHA-256, random UUID `storage_key` (unmodified binary) | Text extraction & re-parsing | Private `StorageBackend` volume (never web root) | Automated purge for unconfirmed inactive resumes & draft profiles older than `UNCONFIRMED_RESUME_RETENTION_DAYS=30` (`cleanup-retention`, daily hook gated behind `ENABLE_DAILY_RETENTION_CLEANUP`); active/confirmed kept until replaced or account deletion |
| Extracted Resume Text | Raw text extracted from PDF/DOCX (`resumes.extracted_text`) with Verhoeff-validated Aadhaar, 16-digit Aadhaar VID, PAN, and keyword-anchored passport numbers masked | Structured parsing & re-parsing without re-reading binaries | PostgreSQL `resumes` | Unconfirmed resumes purge after 30 days via `cleanup-retention`; confirmed resumes stay until deleted by user or account deletion |
| Extracted Hyperlinks | Embedded `http`/`https` URLs (`resumes.extracted_links`), capped at 30 links (`<= 300` chars each), with `label` and `is_contact` flag (`linkedin`, personal websites, social URLs). `mailto:` / `javascript:` / `file:` schemes are dropped | Preserving project/repo/demo links (`GitHub`, `Live Demo`) during initial parsing; excluding `is_contact` links from matching/ranking | PostgreSQL `resumes` (`extracted_links` JSONB) | Stored until the resume is deleted or account deletion; **URLs are never logged** (redacted by `scrub_pii`) |
| Extracted Profile & Skills | Structured education/experience/projects (`profile_json`), normalized skills + evidence snippets (`profile_skills`), identity-stripped `profile_text`, and optional 1536-dim embedding | Matching & ranking against jobs without exposing identity or contact fields | PostgreSQL `profiles`, `profile_skills` | Until replaced/deleted by user or account deletion (`DELETE /api/v1/me`) |
| Preferences & Actions | Desired roles, locations, remote flag, min stipend/salary, grad year, notification settings, saved/applied/dismissed status | Filtering, ranking, reminder rules | PostgreSQL `preferences`, `user_job_status`, `notifications` | Stale unsaved/unapplied `matches` and read/terminal `notifications` older than `OLD_MATCH_RETENTION_DAYS=90` purge via `cleanup-retention` (`user_job_status` saved/applied rows & associated matches preserved until account deletion) |
| Student-Captured Postings *(P2-M2 / P2-M3)* | Plain-text opening details pasted by the student or scanned on click from the active browser tab via the MV3 extension (title, company, location, optional `apply_url`, deadline `deadline_source='user_provided'`, extracted skills) | Private skill/preference matching & deadline tracking solely for the owning student (`visibility='private'`, `owner_user_id=user.id`) | PostgreSQL `jobs` (cascade-deleted on `users` deletion; preview rate-limit counted via `audit_events` without storing raw preview text) | Until deleted by the student (`DELETE /api/v1/captures/{id}`), expired after confirmed `deadline` (`ADR-027`), or account deletion (`DELETE /api/v1/me`). **Included in `GET /api/v1/me/export` (`captured_jobs`).** |
| Scoped Extension Tokens *(P2-M3)* | User-chosen device label (`name`), non-secret prefix (`gsw_ext_...`), `SHA-256` hash (`token_hash`), `capture:write` scope, expiry & `last_used_at` | Authenticating Chrome MV3 extension capture calls without exposing browser session cookies | PostgreSQL `extension_tokens` (hash only); plaintext token kept solely in browser `chrome.storage.local` until revoked or disconnected | Until student revokes in Settings (`DELETE /api/v1/extension-tokens/{id}`), `90`-day expiry, or account deletion (`DELETE /api/v1/me`). **Excluded from `GET /api/v1/me/export`.** |
| Operational Telemetry | `llm_calls` (provider, model, tokens, latency, success), `llm_daily_budgets`, `llm_budget_reservations`, `pipeline_runs`, `audit_events` (`capture_preview`, `capture_confirm`, `capture_delete` — IDs/event names only) | Cross-worker budget reservation, daily capture rate limiting (`30` previews / `10` confirms per day), cost/quota monitoring, debugging | PostgreSQL, structured JSON logs | **Zero PII:** never logs resume text, pasted capture text, filenames, email, phone, URLs, or names |

### Explicitly Forbidden Fields & Sanitization Boundary
- GetSwydd **never retains** in structured profiles: date of birth, age, gender, religion, caste, marital status, nationality, photo, parents' details, or any government ID number (Aadhaar, Aadhaar VID, PAN, passport, voter ID, driving licence).
- At text-extraction time (M2/M3), deterministic scrubbers mask Verhoeff-validated 12-digit Aadhaar numbers, 16-digit Aadhaar VIDs, case-insensitive PAN patterns (excluding URL paths/domains), and keyword-anchored passport numbers in `resumes.extracted_text`. **This masking applies to `extracted_text` only; the original uploaded PDF/DOCX binary file is stored unmodified inside private `StorageBackend`, and other raw extracted text remains in `resumes.extracted_text` until deleted.**
- Post-LLM sanitization (`sanitize_resume_profile` in M3) deterministically scrubs DPDP forbidden personal fields, inline emails/phones, national IDs, and contact URLs across **every** persisted free-text field in `profile_json` and `profile_skills`: `contact.full_name`, `contact.location`, `summary`, `education` (`institution`, `degree`, `field_of_study`, `grade`), `experience` (`company`, `role`, `summary`, `skills_used`), `projects` (`name`, `description`, `tech`), `skills[].name`, `skills[].evidence`, `certifications`, `achievements`, `languages_spoken`, and `target_roles_suggested`. Date-lookalike or unprefixed 12-digit ID numbers accidentally returned in `contact.phone` are also cleared, and URLs are accepted only in their verified `contact` vs `project` category.
- `build_profile_text()` (used for vector embeddings and matching prompts) additionally strips candidate identity and contact strings (`contact.full_name` and name tokens unless matching an extracted skill token, `contact.email`, `contact.phone`, `contact.location` header / postal PIN / street address patterns, and all `contact.links` URLs) from every section while preserving legitimate employer and institution names/cities.

---

## 2. Third-Party LLM Processing Disclosures

GetSwydd sends resume and profile data to external LLM APIs strictly for parsing, normalization, embedding, and match explanation. **Contact blocks (`email`, `phone`, `links` — including `mailto:`, LinkedIn, personal websites, and social profile URLs) are omitted from all matching and ranking calls** — only the initial resume parse step sees resume text and `is_contact` links. **Application telemetry and structured logs never record extracted URLs (`scrub_pii` redacts URL keys and inline URLs).**

### 2.1 Primary Provider: Groq (`console.groq.com`)
- **Role:** Primary structured extraction (`ResumeProfile`, `JobEnrichment`, `CaptureLLMExtraction` for student-pasted third-party job postings), skill normalization fallback, and match judging (`MatchJudgement`).
- **Capture Boundary (`P2-M2` / `P2-M3`):** Before sending student-pasted or extension-scanned text to Groq (`capture_extract_v1`), email addresses, phone numbers, and HTML are scrubbed and wrapped in untrusted `<UNTRUSTED_JOB_POSTING>` delimiters. Preview rate limits count via `audit_events` without saving raw preview text. Confirmed capture rows remain strictly `visibility='private'` and scoped by `visible_jobs_filter(user_id)`.
- **Chrome MV3 Extension Boundary (`P2-M3`):** The *"Save to GetSwydd"* extension requests only `activeTab`, `scripting`, and `storage` (zero host permissions, zero persistent content scripts). On explicit click, it reads only the student's current selection or visible main page text locally (`max 15,000` chars) and displays the site domain, character count, and short excerpt **before** sending anything to GetSwydd's `/api/v1/extension/captures/*` APIs via an explicit second click. It never issues background requests or requests to Unstop or any listing platform, and never transmits or accesses web session cookies (`credentials: "omit"`).
- **Contractual Status (Verified 2026-12-02):**
  - Under Groq's **Services Agreement** and **Data Processing Addendum (DPA)** (https://groq.com/services-agreement/ | https://console.groq.com/docs/your-data): Groq acts as a **data processor**; the customer retains IP ownership of all inputs and outputs; and **Groq does not train its AI models on customer data, inputs, or outputs**.
  - By default, Groq does not retain standard inference prompts/completions after returning the response, **except** inputs and outputs may be temporarily logged for **up to 30 days** when necessary for system reliability troubleshooting or abuse monitoring.
  - **Zero Data Retention (ZDR) — Resolved:** Per Groq documentation, Zero Data Retention (disabling the 30-day logging window) is self-serve under GroqCloud Console -> **Data Controls** for all customers. Enable ZDR in GroqCloud Console **before** processing any real external student data.

### 2.2 Fallback & Embeddings Provider: Google Gemini (`ai.google.dev`)
- **Role:**
  1. **Embeddings:** `gemini-embedding-001` (`1536` dims) for profile and job semantic vectors (Groq does not provide embeddings).
  2. **Multimodal Scanned-PDF Fallback:** Gemini multimodal PDF parsing when `pdfplumber` yields garbled/empty text on scanned PDFs (wired in M3 behind `MultimodalExtractor` + `GEMINI_TIER`).
  3. **Chat Fallback:** `gemini-3.5-flash-lite` / `gemini-3.8-flash` only on Groq `429` (after backoff), `5xx`, timeout, or model outage.
- **Privacy Difference by Tier (`GEMINI_TIER`):**
  - **`GEMINI_TIER=free` (AI Studio Free Tier):** Prompts and responses **may be reviewed by human reviewers and used by Google to improve products** (outside UK/EEA/CH).
  - **`GEMINI_TIER=paid` (Linked Billing Account):** Prompts and responses are not used by Google to improve its models/products under Paid Services terms.
- **Technical Safeguard Enforced in Code:**
  - While `GEMINI_TIER=free`, `GeminiClient` **refuses** (and the LLM router will **not** fall back on) **any request tied to a real user's data** — including embeddings, multimodal PDF extraction (`LLMPrivacyContext`), and fallback chat calls. Only synthetic fixtures (`is_synthetic=True`, internal test/eval runners only) or backend-resolved owner-dev accounts (`OWNER_USER_EMAILS`, strictly disabled when `APP_ENV=production`) may hit free-tier Gemini.
  - **P2-M2 Student Capture Context (`ADR-047`):** Because pasted job-posting text is scrubbed third-party opening text (not student PII), embeddings when permitted run under `JOB_PUBLIC_PRIVACY_CTX`; while `GEMINI_TIER=free` prevents non-owner embeddings, unembedded `user_capture` openings remain directly visible and scoreable in the owner's feed (`ADR-035` isolation bypassed for `user_capture`).
  - Before any real external student uses GetSwydd, `GEMINI_TIER` must be upgraded to `paid` (or embeddings switched to an approved local CPU-friendly open-source embedding model evaluated in M3).

---

## 3. Active Signup Consent Notice (`consent_version = "2026-12-01-v2"`)

> **Plain-language checkbox copy shown at `/signup`:**
>
> *"I agree to GetSwydd extracting my skills, education, projects, and work experience from my uploaded resume to match me with internships and jobs. I understand that my resume text is processed via third-party AI APIs (**Groq** for parsing/matching, and **Google Gemini** for embeddings, scanned PDFs, and fallback processing), while my contact details are excluded from job-matching prompts. GetSwydd never stores government IDs, date of birth, gender, religion, or photos. Unconfirmed resumes expire after 30 days, inactive matches and notifications expire after 90 days, and confirmed profiles stay until deleted. You can export your data as JSON or delete your account anytime from Settings."*

---

## 4. User Rights & Self-Serve Controls (Implemented in M9)

- **Portability Export (`GET /api/v1/me/export` & Settings button):** Returns a downloadable JSON bundle (`getswydd-export-<date>.json`) of `user`, `preferences`, `resumes` (`extracted_text`/`links`, omitting `storage_key`), `profiles`/`profile_skills` (omitting vectors), `captured_jobs` (student-added private openings), `job_statuses`, `matches`, and `notifications` — strictly excluding `password_hash`, lockout counters, and tokens (`Cache-Control: no-store`).
- **Right to Erasure (`DELETE /api/v1/me` & Settings Danger Zone & `DELETE /api/v1/captures/{id}`):** Requires **both** current password re-authentication (Argon2id check) and explicit `"DELETE"` confirmation (rate-limited at `5/15m`) for full account erasure, deleting user and all dependent DB records (including private `jobs` owned via `owner_user_id ON DELETE CASCADE`), unlinking stored binaries from `StorageBackend`, clearing auth cookies, and logging only a non-PII `account_deleted` event. Individual captured openings can also be removed anytime via `DELETE /api/v1/captures/{id}`.
- **Scanner-Safe Email Unsubscribe (RFC 8058):** `POST /api/v1/notifications/unsubscribe` verifies a signed stateless HS256 JWT (`90d` TTL) and disables the `"email"` channel while leaving `"inapp"` notifications enabled. `GET /api/v1/notifications/unsubscribe` and `/unsubscribe` render a confirmation button without mutating state so automated link scanners cannot accidentally unsubscribe users.

---

## 5. Open Legal & Operational Items (Before Public Launch)

1. Enable **Zero Data Retention (ZDR)** in GroqCloud Console -> Data Controls (self-serve for all customers) before any external student data reaches Groq.
2. Upgrade Google AI Studio project to a billing-linked Paid Tier (`GEMINI_TIER=paid`) — or switch embeddings to an approved local open-source model evaluated in M3 — before any real external user data goes to Gemini (while `GEMINI_TIER=free`, profile embeddings and scanned-PDF fallback are blocked for non-owner accounts).
3. Enable `ENABLE_DAILY_RETENTION_CLEANUP=true` after operator dry-run review of `python -m app.cli cleanup-retention --dry-run`.
4. Review DPDP Act 2023 applicability (Grievance Officer contact email, age verification/18+ attestation for Indian college students, and formal Terms of Service / Privacy Policy review) prior to any public deployment beyond personal/portfolio testing.

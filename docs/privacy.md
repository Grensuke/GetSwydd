# GetSwydd — Privacy, Data Inventory & Third-Party LLM Disclosures

> **Design Basis:** Engineered with India's Digital Personal Data Protection (DPDP) Act 2023 principles in mind (explicit consent, purpose limitation, data minimization, right to export & erasure). This document records technical controls and open legal questions; **it is not legal advice and does not claim formal legal compliance.**

Last Updated: **2026-12-03**

---

## 1. Data Inventory (What We Collect, Why, & Retention)

| Data Category | Examples | Purpose | Storage Location | Retention |
|---|---|---|---|---|
| Account & Auth | Email, Argon2id password hash, full name, timezone, `consent_version`, `consent_at` | Authentication, verification emails, timezone-aware digests, consent audit | PostgreSQL `users`, `auth_tokens` | Until account deletion (`DELETE /api/v1/me`) |
| Resume Files | Uploaded PDF / DOCX (max 5 MB), SHA-256, random UUID `storage_key` (unmodified binary) | Text extraction & re-parsing | Private `StorageBackend` volume (never web root) | Automated purge for unconfirmed/unparsed resumes after `UNCONFIRMED_RESUME_RETENTION_DAYS=30` is **planned for M9, not yet implemented**; active/confirmed kept until deleted by user or account deletion |
| Extracted Resume Text | Raw text extracted from PDF/DOCX (`resumes.extracted_text`) with Verhoeff-validated Aadhaar, 16-digit Aadhaar VID, PAN, and keyword-anchored passport numbers masked | Structured parsing & re-parsing without re-reading binaries | PostgreSQL `resumes` | Other raw extracted text is stored in `resumes.extracted_text` until deleted by user or account deletion (automated 30-day unconfirmed retention purge is **planned for M9, not yet implemented**) |
| Extracted Hyperlinks | Embedded `http`/`https` URLs (`resumes.extracted_links`), capped at 30 links (`<= 300` chars each), with `label` and `is_contact` flag (`linkedin`, personal websites, social URLs). `mailto:` / `javascript:` / `file:` schemes are dropped | Preserving project/repo/demo links (`GitHub`, `Live Demo`) during initial parsing; excluding `is_contact` links from matching/ranking | PostgreSQL `resumes` (`extracted_links` JSONB) | Stored until the resume is deleted or account deletion; **URLs are never logged** (redacted by `scrub_pii`) |
| Extracted Profile & Skills | Structured education/experience/projects (`profile_json`), normalized skills + evidence snippets (`profile_skills`), identity-stripped `profile_text`, and optional 1536-dim embedding | Matching & ranking against jobs without exposing identity or contact fields | PostgreSQL `profiles`, `profile_skills` | Until replaced/deleted by user or account deletion |
| Preferences & Actions | Desired roles, locations, remote flag, min stipend/salary, grad year, notification settings, saved/applied/dismissed status | Filtering, ranking, reminder rules | PostgreSQL `preferences`, `user_job_status`, `notifications` | Until account deletion (automated `OLD_MATCH_RETENTION_DAYS=90` cleanup for stale matches/notifications is **planned for M9, not yet implemented**) |
| Operational Telemetry | `llm_calls` (provider, model, tokens, latency, success), `llm_daily_budgets`, `llm_budget_reservations`, `pipeline_runs`, `audit_events` (IDs/event names only) | Cross-worker budget reservation, cost/quota monitoring, debugging | PostgreSQL, structured JSON logs | **Zero PII:** never logs resume text, filenames, email, phone, URLs, or names |

### Explicitly Forbidden Fields & Sanitization Boundary
- GetSwydd **never retains** in structured profiles: date of birth, age, gender, religion, caste, marital status, nationality, photo, parents' details, or any government ID number (Aadhaar, Aadhaar VID, PAN, passport, voter ID, driving licence).
- At text-extraction time (M2/M3), deterministic scrubbers mask Verhoeff-validated 12-digit Aadhaar numbers, 16-digit Aadhaar VIDs, case-insensitive PAN patterns (excluding URL paths/domains), and keyword-anchored passport numbers in `resumes.extracted_text`. **This masking applies to `extracted_text` only; the original uploaded PDF/DOCX binary file is stored unmodified inside private `StorageBackend`, and other raw extracted text remains in `resumes.extracted_text` until deleted.**
- Post-LLM sanitization (`sanitize_resume_profile` in M3) deterministically scrubs DPDP forbidden personal fields, inline emails/phones, national IDs, and contact URLs across **every** persisted free-text field in `profile_json` and `profile_skills`: `contact.full_name`, `contact.location`, `summary`, `education` (`institution`, `degree`, `field_of_study`, `grade`), `experience` (`company`, `role`, `summary`, `skills_used`), `projects` (`name`, `description`, `tech`), `skills[].name`, `skills[].evidence`, `certifications`, `achievements`, `languages_spoken`, and `target_roles_suggested`. Date-lookalike or unprefixed 12-digit ID numbers accidentally returned in `contact.phone` are also cleared, and URLs are accepted only in their verified `contact` vs `project` category.
- `build_profile_text()` (used for vector embeddings and matching prompts) additionally strips candidate identity and contact strings (`contact.full_name` and name tokens unless matching an extracted skill token, `contact.email`, `contact.phone`, `contact.location` header / postal PIN / street address patterns, and all `contact.links` URLs) from every section while preserving legitimate employer and institution names/cities.

---

## 2. Third-Party LLM Processing Disclosures

GetSwydd sends resume and profile data to external LLM APIs strictly for parsing, normalization, embedding, and match explanation. **Contact blocks (`email`, `phone`, `links` — including `mailto:`, LinkedIn, personal websites, and social profile URLs) are omitted from all matching and ranking calls** — only the initial resume parse step sees resume text and `is_contact` links. **Application telemetry and structured logs never record extracted URLs (`scrub_pii` redacts URL keys and inline URLs).**

### 2.1 Primary Provider: Groq (`console.groq.com`)
- **Role:** Primary structured extraction (`ResumeProfile`, `JobEnrichment`), skill normalization fallback, and match judging (`MatchJudgement`).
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
  - **M3 Evaluation Rule for Friends' Resumes:** Until `GEMINI_TIER=paid`, any resume in `data/private/` that is not Hero's own or synthetic goes through **Groq only** (extraction evaluations), with **zero Gemini calls and zero embeddings**.
  - Before any real external student uses GetSwydd, `GEMINI_TIER` must be upgraded to `paid` (or embeddings switched to an approved local CPU-friendly open-source embedding model evaluated in M3).

---

## 3. Active Signup Consent Notice (`consent_version = "2026-12-01-v2"`)

> **Plain-language checkbox copy shown at `/signup`:**
>
> *"I agree to GetSwydd extracting my skills, education, projects, and work experience from my uploaded resume to match me with internships and jobs. I understand that my resume text is processed via third-party AI APIs (**Groq** for parsing/matching, and **Google Gemini** for embeddings, scanned PDFs, and fallback processing), while my contact details are excluded from job-matching prompts. GetSwydd never stores government IDs, date of birth, gender, religion, or photos. Unconfirmed resumes are kept for up to 30 days, inactive matches and notifications for up to 90 days, and confirmed profiles until deleted. Note: this pre-M9 build is for owner/development testing only (no external users); self-serve JSON export and account deletion will be added in M9 (until then, contact the operator for deletion)."*

---

## 4. Open Legal & Operational Items (Before Public Launch)

1. Enable **Zero Data Retention (ZDR)** in GroqCloud Console -> Data Controls (self-serve for all customers) before any external student data reaches Groq.
2. Upgrade Google AI Studio project to a billing-linked Paid Tier (`GEMINI_TIER=paid`) — or switch embeddings to an approved local open-source model evaluated in M3 — before any real external user data (including friends' resumes if embedded) goes to Gemini.
3. Implement `GET /api/v1/me/export` and `DELETE /api/v1/me` in M9 before opening beyond owner/development testing.
4. Review DPDP Act 2023 applicability (Grievance Officer contact email, age verification/18+ attestation for Indian college students, and formal Terms of Service / Privacy Policy review) prior to any public deployment beyond personal/portfolio testing.

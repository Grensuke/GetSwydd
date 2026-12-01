# GetSwydd — Privacy, Data Inventory & Third-Party LLM Disclosures

> **Design Basis:** Engineered with India's Digital Personal Data Protection (DPDP) Act 2023 principles in mind (explicit consent, purpose limitation, data minimization, right to export & erasure). This document records technical controls and open legal questions; **it is not legal advice and does not claim formal legal compliance.**

Last Updated: **2026-11-30**

---

## 1. Data Inventory (What We Collect, Why, & Retention)

| Data Category | Examples | Purpose | Storage Location | Retention |
|---|---|---|---|---|
| Account & Auth | Email, Argon2id password hash, full name, timezone, `consent_version`, `consent_at` | Authentication, verification emails, timezone-aware digests, consent audit | PostgreSQL `users`, `auth_tokens` | Until account deletion (`DELETE /api/v1/me`) |
| Resume Files | Uploaded PDF / DOCX (max 5 MB), SHA-256, random UUID `storage_key` | Text extraction & re-parsing | Private `StorageBackend` volume (never web root) | Unconfirmed resumes purged after **30 days** (`UNCONFIRMED_RESUME_RETENTION_DAYS=30`); active/confirmed kept until deleted by user or account deletion |
| Extracted Profile & Skills | Extracted text, structured education/experience/projects, normalized skills + evidence snippets, 1536-dim profile embedding | Matching & ranking against jobs | PostgreSQL `profiles`, `profile_skills` | Until replaced/deleted by user or account deletion |
| Preferences & Actions | Desired roles, locations, remote flag, min stipend/salary, grad year, notification settings, saved/applied/dismissed status | Filtering, ranking, reminder rules | PostgreSQL `preferences`, `user_job_status`, `notifications` | Inactive matches & old notifications purged after **90 days** (`OLD_MATCH_RETENTION_DAYS=90`); preferences kept until account deletion |
| Operational Telemetry | `llm_calls` (provider, model, tokens, latency, success), `pipeline_runs`, `audit_events` (IDs/event names only) | Cost/quota monitoring, debugging | PostgreSQL, structured JSON logs | **Zero PII:** never logs resume text, email, phone, or names |

### Explicitly Forbidden Fields (Dropped at Parse Time)
GetSwydd **never extracts or stores**: date of birth, age, gender, religion, caste, marital status, nationality, photo, parents' details, or any government ID number (Aadhaar, PAN, passport, etc.). A deterministic scrubber strips these keys/patterns after parsing and is verified by unit tests.

---

## 2. Third-Party LLM Processing Disclosures

GetSwydd sends resume and profile data to external LLM APIs strictly for parsing, normalization, embedding, and match explanation. **Contact blocks (`email`, `phone`, `links`) are omitted from all matching and ranking calls** — only the initial resume parse step sees raw resume text.

### 2.1 Primary Provider: Groq (`console.groq.com`)
- **Role:** Primary structured extraction (`ResumeProfile`, `JobEnrichment`), skill normalization fallback, and match judging (`MatchJudgement`).
- **Contractual Status (Verified 2026-11-30):**
  - Under Groq's **Services Agreement** and **Data Processing Addendum (DPA)** (https://groq.com/services-agreement/ | https://console.groq.com/docs/your-data): Groq acts as a **data processor**; the customer retains IP ownership of all inputs and outputs; and **Groq does not train its AI models on customer data, inputs, or outputs**.
  - By default, Groq does not retain standard inference prompts/completions after returning the response, **except** inputs and outputs may be temporarily logged for **up to 30 days** when necessary for system reliability troubleshooting or abuse monitoring (and Batch API / Fine-Tuning features store files if used — GetSwydd uses neither).
  - **Zero Data Retention (ZDR):** Can be enabled in GroqCloud Console -> **Data Controls** to disable even the 30-day reliability/abuse logging window.
- **Pre-Production Action Required:** Hero should enable **Zero Data Retention (ZDR)** in GroqCloud Console -> Data Controls **before** sending any real student/user resumes through Groq. *(Open console check: confirm in GroqCloud Console whether ZDR toggle is available on the Free plan or requires Developer/Pay-as-you-go tier.)*

### 2.2 Fallback & Embeddings Provider: Google Gemini (`ai.google.dev`)
- **Role:**
  1. **Embeddings:** `gemini-embedding-001` (`1536` dims) for profile and job semantic vectors (Groq does not provide embeddings).
  2. **Multimodal Scanned-PDF Fallback:** Gemini multimodal PDF parsing when `pdfplumber` yields garbled/empty text on scanned PDFs (Groq vision models accept images only, not raw PDFs).
  3. **Chat Fallback:** `gemini-3.5-flash-lite` / `gemini-3.8-flash` only on Groq `429` (after backoff), `5xx`, timeout, or model outage.
- **Privacy Difference by Tier (`GEMINI_TIER`):**
  - **`GEMINI_TIER=free` (AI Studio Free Tier):** Prompts and responses **may be reviewed by human reviewers and used by Google to improve products** (outside UK/EEA/CH).
  - **`GEMINI_TIER=paid` (Linked Billing Account):** Prompts and responses are not used by Google to improve its models/products under Paid Services terms.
- **Technical Safeguard Enforced in Code:**
  - While `GEMINI_TIER=free`, `GeminiClient` **refuses** (and the LLM router will **not** fall back on) **any request tied to a real user's data** — including embeddings, multimodal PDF extraction, and fallback chat calls. Only synthetic fixtures (`is_synthetic=True`) or explicitly flagged owner-dev requests (`is_owner_dev=True`) may hit free-tier Gemini.
  - **M3 Evaluation Rule for Friends' Resumes:** Until `GEMINI_TIER=paid`, any resume in `data/private/` that is not Hero's own or synthetic goes through **Groq only** (extraction evaluations), with **zero Gemini calls and zero embeddings**.
  - Before any real external student uses GetSwydd, `GEMINI_TIER` must be upgraded to `paid` (or embeddings switched to an approved local CPU-friendly open-source embedding model evaluated in M3).

---

## 3. Signup Consent Notice (`consent_version = "2026-12-01-v2"`)

> **Plain-language checkbox copy shown at `/signup`:**
>
> *"I agree to GetSwydd extracting my skills, education, projects, and work experience from my uploaded resume to match me with internships and jobs. I understand that my resume text is processed via third-party AI APIs (**Groq** for parsing/matching, and **Google Gemini** for embeddings, scanned PDFs, and fallback processing), while my contact details are excluded from job-matching prompts. GetSwydd never stores government IDs, date of birth, gender, religion, or photos. Unconfirmed resumes are kept for up to 30 days, inactive matches and notifications for up to 90 days, and confirmed profiles until deleted. Note: this pre-M9 build is for owner/development testing only (no external users); self-serve JSON export and account deletion will be added in M9 (until then, contact the operator for deletion)."*

---

## 4. Open Legal & Operational Questions (Before Public Launch)

1. Confirm in GroqCloud Console whether **Zero Data Retention (ZDR)** is selectable on the Free Plan or requires switching to the Developer (Pay-as-you-go) plan.
2. Upgrade Google AI Studio project to a billing-linked Paid Tier (`GEMINI_TIER=paid`) — or switch embeddings to an approved local open-source model evaluated in M3 — before any real external user data (including friends' resumes if embedded) goes to Gemini.
3. Review DPDP Act 2023 applicability (Grievance Officer contact email, age verification/18+ attestation for Indian college students, and formal Terms of Service / Privacy Policy review) prior to any public deployment beyond personal/portfolio testing.

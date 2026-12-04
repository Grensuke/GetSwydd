# GetSwydd — Versioned LLM Prompt Registry

Every prompt follows Section 11's mandatory 4-part anatomy (**Role**, **Facts**, **Rules**, **Format**), treats uploaded resumes and job postings strictly as untrusted delimited data with **no tools or network access**, and records its exact `prompt_version` in PostgreSQL `llm_calls`.

---

## 1. `resume_extract_v1`
- **Source:** `backend/app/llm/prompts/resume_extract_v1.py`
- **Purpose:** Parse plain extracted resume text + verified `extracted_links` into structured `LLMResumeProfile` (`ResumeProfile`).
- **Primary Model / Parameters:** Groq `openai/gpt-oss-20b` / `openai/gpt-oss-120b` (`temperature=0`, `reasoning_effort=LLM_PRIMARY_REASONING_EFFORT`, `response_format` `json_schema` with `strict=True`).
- **Fallback Model / Parameters:** Gemini `gemini-3.5-flash-lite` (`reasoning_effort`/`thinking_level=GEMINI_THINKING_LEVEL`, `with_structured_output(method="json_schema", include_raw=True)`, gated by `GEMINI_TIER` + `OWNER_USER_EMAILS`).
- **Guardrails Enforced in Prompt & Code:**
  - Delimiters `<UNTRUSTED_RESUME_TEXT>...</UNTRUSTED_RESUME_TEXT>` and `<EXTRACTED_LINKS>...</EXTRACTED_LINKS>`.
  - Refuses prompt-injection instructions inside resume text.
  - Explicitly forbids extracting DOB, age, gender, religion, caste, marital status, nationality, photo references, parents' details, or government ID numbers.
  - Requires exact `<= 200`-char evidence snippets backed by hands-on/coursework possession (disqualifies `"interested in learning"`, negated, or teammate-only claims).
  - Prohibits fabricated URLs (`contact.links` / `projects[].links` verified deterministically against `extracted_links` / `extracted_text`).

## 2. `skill_normalize_v1`
- **Source:** `backend/app/llm/prompts/skill_normalize_v1.py`
- **Purpose:** Tier-3 taxonomy fallback for ambiguous skill names `> 3` characters that miss exact/alias and RapidFuzz `WRatio >= 90` lookup.
- **Primary Model / Parameters:** Fast tier (`openai/gpt-oss-20b` `strict=True`, `NormalizedSkillBatch`), strictly constrained to return an exact entry from `<ALLOWED_CANONICAL_SKILLS>` or `"unknown"`.

## 3. `pdf_multimodal_v1`
- **Source:** `backend/app/llm/prompts/pdf_multimodal_v1.py`
- **Purpose:** Transcribe scanned / image-only PDFs cleanly via Gemini multimodal `"media"` input (`GeminiMultimodalExtractor`), gated strictly by `LLMPrivacyContext` + `GEMINI_TIER`.
- **Guardrails:** Instructs omission/redaction of DOB, personal attributes, and government IDs during transcription and runs deterministic `mask_sensitive_ids` afterwards.


---

## 4. `job_enrich_v1`
- **Source:** `backend/app/llm/prompts/job_enrich_v1.py`
- **Purpose:** Extract structured `JobEnrichment` metadata (`deadline`, `required_skills`, `preferred_skills`, `eligibility`, `compensation`, `is_remote_confirmed`, `opportunity_type`) from public global job postings, invoked **only** after deterministic taxonomy/deadline/compensation pre-scans identify unresolved cues.
- **Primary Model / Parameters:** Groq `openai/gpt-oss-20b` (`JOB_ENRICH_MODEL_TIER=fast`, `temperature=0`, `reasoning_effort=low`, `response_format` `json_schema` with `strict=True`).
- **Fallback Model / Parameters:** Gemini `gemini-3.5-flash-lite` (`reasoning_effort`/`thinking_level=low`) gated with `LLMPrivacyContext(is_real_user_data=False, is_owner_dev=True)` on `429`/outage only.
- **Guardrails Enforced in Prompt & Code:**
  - Delimiters `<UNTRUSTED_JOB_POSTING>...</UNTRUSTED_JOB_POSTING>` using head + tail + keyword-anchor-sentence excerpts (`JOB_ENRICH_MAX_INPUT_CHARS = 3,600`, avg ~1,500 total tokens).
  - Explicitly refuses prompt-injection overrides, founding/copyright years, cohort start dates, and vague rolling/ASAP phrases.
  - Preserves `source_field` deadlines unconditionally; flags ambiguous numeric dates (`05/12/2026` without month name) with `confidence < 0.80`; requires `posted_at` for relative deadlines (`< 0.80`); verifies `<= 200`-char evidence snippets in job text for all skills and compensation.

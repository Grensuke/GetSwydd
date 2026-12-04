# Milestone M6 Checkpoint — Job Enrichment & Embeddings

**Branch:** `feat/m6-job-enrichment` (branched from `main` after M5 merge / `m5-approved`)
**Status:** **M6 is approved only for false-deadline safety; deadline recall is unproven until Set 2 is run.** Wait for Hero's confirmation of `data/private/deadline_labels.json` before running the live false-deadline eval, and **do not tag `m6-approved` yet**.

---

## 1. What Was Built

- **Database Schema & Migration (`0010_jobs_enrichment`, `app/db/models/job.py`, `app/db/repositories/job_repo.py`):**
  - Added `preferred_skills` (`TEXT[]`), `enrichment_content_hash`, `enriched_at`, `enrichment_model`, `enrichment_prompt_version`, `enrichment_attempts` (`>= 0`, max `3`), `enrichment_error` (redacted), `embedding_content_hash`, and `embedding_dim` (`> 0`) plus partial/composite index `ix_jobs_active_enrichment` on `jobs`.
  - Updated `JobRepository.upsert_job` so unchanged `content_hash` rows preserve `llm_extracted` expired status safely across daily ingests, while any `content_hash` change reverses prior expiry (`is_active = TRUE, deactivation_reason = NULL`) and clears `preferred_skills`, `enrichment_*`, `enrichment_attempts`, and `embedding_*` cleanly for fresh re-enrichment.
  - Added M6 repository methods (`list_jobs_pending_enrichment`, `save_job_enrichment_result`, `record_job_enrichment_error`, `list_jobs_pending_embedding`, `save_job_embeddings_batch`, `list_jobs_for_labeling_sheet`, `get_provider_daily_tokens`).

- **Rate-Limiter, Groq Schema & Privacy Semantics (`app/llm/base.py`, `app/llm/rate_limit.py`, `app/llm/groq_client.py`, `app/llm/gemini_client.py`):**
  - Added `rate_limit_max_wait_seconds` on `LLMCallContext` (`15.0s` default for interactive HTTP calls; `70.0s` for M6 background batch enrichment & embedding) and multi-item `request_count` accounting inside `ProviderRateLimiter.acquire` so batched Gemini embeddings accurately track RPM & TPM against `100 RPM / 30,000 TPM`.
  - Mapped Groq HTTP 400 `json_validate_failed` responses directly to `LLMValidationError` and allowed `list[str] | None` on `JobEligibility` list fields (`allowed_degrees`, `allowed_branches`) cleanly under `to_strict_json_schema()`.
  - Global job enrichment & embeddings use `LLMPrivacyContext(is_real_user_data=False, is_owner_dev=False)` (`is_owner_dev` is never needed for public job postings even in `production` with `GEMINI_TIER=free`).

- **Deterministic-First Pipeline & Verification (`app/schemas/job_enrichment.py`, `app/llm/prompts/job_enrich_v1.py`, `app/jobs/deadlines.py`, `app/jobs/enrich.py`, `app/jobs/embedder.py`):**
  - **`DeterministicSkillMatcher`:** Pre-compiles one taxonomy-wide regex matcher per run (`<= 3`-char boundary protection, Required vs Preferred separation, negated clause rejection).
  - **Strict Deadline Verification (`deadlines.py`):** Requires both a verified `evidence` snippet AND a literal `deadline_raw_text` match (matching calendar day and month tokens inside posting text) before accepting an `explicit_date`; auto-expiry runs strictly when literal/source text matches AND `confidence >= 0.80`; ambiguous numeric dates like `05/12/2026` without month names cap `<= 0.65`; relative expressions require known `posted_at` (`<= 0.75`); founding/copyright/cohort-start/rolling/injection traps reject to `None`.
  - **Uncertain Eligibility Guard:** Ambiguous or generic eligibility terms (`"Any"`, `"all"`, uncertain graduation ranges/CGPA) stay `None` / unset cleanly and never act as hard exclusion filters.
  - **Compensation Override:** Explicitly stated compensation with verbatim evidence overrides M5 ML-estimated `is_estimated = TRUE` amounts (`is_estimated -> FALSE`) without performing cross-period conversion.
  - **Matching Embedding Parity (`app/jobs/embedder.py` & `app/resume/embedder.py`):** Both profile and job embeddings use matching `EMBEDDING_TASK_TYPE = "RETRIEVAL_DOCUMENT"`, `embedding_model` (`gemini-embedding-001`), `embedding_dim` (`1536`), and client-side L2 normalization (`||v|| == 1.0`). Jobs persist `embedding`, `embedding_model`, `embedding_dim`, and `embedding_content_hash` together in `plan_token_spaced_batches` (`<= 2,500`-char text, batch size `<= 20`, token cap `<= 10,000`).

- **Service Orchestration, TPD Reporting & Eval Harness (`app/services/job_enrichment_service.py`, `app/cli.py`, `evals/deadline_eval.py`, `evals/gold_set/synthetic_jobs.py`):**
  - Enforces dedicated `pipeline:enrich` session advisory lock, `llm_run_scope`, `JOB_ENRICH_MAX_LLM_TOKENS_PER_RUN = 50_000`, `JOB_ENRICH_MAX_ATTEMPTS = 3`, live UTC-day `groq_tpd_report` (`used_today / limit / remaining_after`) on `enrich` & `--dry-run`, and live USD cost reporting.
  - Added 48-case synthetic eval set + `export-sheet` CLI (`data/private/deadline_labeling_sheet.json`), reporting overall accuracy, recall, precision, false-deadline rate, and wrongly expired count separately.

- **M4 Security & Performance Fix (`app/resume/sanitizer.py`, `app/schemas/profile.py`, `app/services/profile_service.py`, `app/core/upload_limit.py`):**
  - Fixed quadratic backtracking in `_INLINE_EMAIL_RE` (`(?<![A-Za-z0-9._%+-])` lookbehind, `{1,64}`/`{1,253}` bounds, `@` short-circuit — cutting 80 KB `scrub_narrative_text` runtime from `~23s` to `< 0.09s`), added explicit `max_length` constraints on every text field and list in `ProfileUpdateRequest`, and added pre-parse `256 KB` (`MAX_PROFILE_UPDATE_BYTES = 262144`) `413` body protection on `PUT /api/v1/profile`.

---

## 2. Shared 200K TPD Groq Budget & Paid-Tier Plan

- **Free-Tier Allocation (`200,000 TPD` org ceiling with `30,000 TPD` buffer):**
  - **M3 Resume Parsing:** `~25,000 TPD` (~6 new/reparsed student resumes/day).
  - **M6 Job Enrichment (`JOB_ENRICH_MAX_LLM_TOKENS_PER_RUN = 50_000`, `JOB_ENRICH_MAX_JOBS_PER_RUN = 50`):** Typical `~35,000–48,000 TPD`; worst-case hard cap `50,000 TPD`.
  - **M7 Match Re-Ranking (`MATCH_RERANK_TOP_N = 10`):** `~95,000 TPD` (~75–80 candidate re-ranks/day).
  - **Safety Buffer:** **`30,000 TPD`** unallocated reserve for retries and bursts (`25K + 50K + 95K + 30K = 200K`).
  - `python -m app.cli enrich` prints `groq_tpd_report used_today=X/200000 (...) run_est_or_used=Y remaining_after=Z` on every run and stores the metrics in `pipeline_runs.stats_json`.
- **Groq Developer (Paid-Tier) Upgrade Plan:**
  - Upgrading the Groq organization plan raises rate limits to **`1,000 RPM / 250,000 TPM`** with pay-as-you-go TPD (`$0.075 / $0.30` per 1M `openai/gpt-oss-20b` tokens, roughly `$0.15` per 1,000 enriched postings).
  - Configuration changes needed in `.env` when upgrading: raise `GROQ_RPM_LIMIT=1000`, `GROQ_TPM_LIMIT=250000`, `JOB_ENRICH_MAX_JOBS_PER_RUN=250`, `JOB_ENRICH_MAX_LLM_TOKENS_PER_RUN=500000`, `JOB_ENRICH_CONCURRENCY=4`, and `MATCH_RERANK_TOP_N=30`. Zero code changes required.

---

## 3. What Was Tested (Actual Results)

- **Lint & Typecheck:**
  - `.venv\Scripts\ruff.exe format --check app tests evals` → `120 files already formatted`
  - `.venv\Scripts\ruff.exe check app tests evals` → `All checks passed!`
  - `.venv\Scripts\mypy.exe app tests evals` → `Success: no issues found in 120 source files`
- **Full Backend Test Suite (`.venv\Scripts\pytest.exe -v`):**
  - **93 passed, 0 failed** (`4` pre-existing `httpx` cookie deprecation warnings) in `379.61s`:
    - [test_m6_job_enrichment_unit.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/unit/test_m6_job_enrichment_unit.py) (`7` tests): strict schema, head+tail+anchor footer preservation, `source_field` preservation, numeric-date `< 0.80` ambiguity, literal deadline day/month verification, uncertain/null eligibility, `is_owner_dev=False` privacy parity, `RETRIEVAL_DOCUMENT` + unit L2 normalization parity, `is_estimated` comp override, 200-job token-spaced embedding without 429s, and 48-case synthetic eval gate.
    - [test_m6_job_enrichment.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/integration/test_m6_job_enrichment.py) (`3` tests): reversible `0010` cycle, idempotency / max-3 retries / redacted errors / reversible expiry / `pipeline:enrich` lock / CLI `--dry-run` + `groq_tpd_report`, and end-to-end 200-job PostgreSQL `1536`-dim embedding run without 429s.
    - [test_m4_profile_preferences.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/integration/test_m4_profile_preferences.py) (`6` tests): added `test_put_profile_rejects_3mb_and_oversized_fields_with_linear_sanitizer` verifying `O(n)` `< 0.09s` sanitizer performance on adversarial 80 KB inputs, `< 1s` `413` rejection on 3 MB `PUT /api/v1/profile`, and `422` enforcement on oversized fields and lists.
- **48-Case Deadline Eval Suite (`.venv\Scripts\python.exe -m evals.deadline_eval --mode fake --split all`):**
  - **Overall Exact Accuracy:** **100.0%** (`48/48`) | **Recall:** **100.0%** (`26/26`) | **Precision:** **100.0%** (`26/26`) | **False-Deadline Rate:** **0.0%** (`0/22`) | **Wrongly Expired Jobs:** `0`
  - **Important Caveat:** Passing `--mode fake` at `48/48` validates deterministic verification rules, traps, and `FakeLLMClient` plumbing **only** — it is **not** evidence of real Groq (`openai/gpt-oss-20b`) extraction quality on unseen postings.
- **Live Dev Pipeline Checks:**
  - `.venv\Scripts\python.exe -m app.cli enrich --limit 3 --embed-limit 5`: 3 live Groq `openai/gpt-oss-20b` `200 OK` calls + 5 Gemini `gemini-embedding-001` embeddings (`llm_tokens=6949`, `embed_tokens=3560`, `est_cost_usd=$0.001230`, `errors=0`).
  - `.venv\Scripts\python.exe -m app.cli enrich --dry-run`: `candidates_enrich=50 det=6 llm=44 candidates_embed=200 llm_tokens=69728 embed_tokens=140642 est_cost_usd=$0.028900 errors=0` paired with `groq_tpd_report used_today=11267/200000 (5.6%) run_est_or_used=69728 remaining_after=119005`.

---

## 4. Blocking Gate Before Tagging `m6-approved`
1. **Set 1 — False-Deadline Safety Eval (`data/private/deadline_labels.json`):**
   - Browser inspection of all 50 exported postings found **49** `page_status = "ok"`, **1** `page_status = "page_unavailable"` (`55941d14-d2f8-4ecd-a820-1b6d13bcf24d`, Coinbase `"Sorry, not found"` — exclude from scoring), **0** `login_required`, **0** with deadlines, and **0** `must_be_low_confidence = true`.
   - DB `deadline_source` baseline (`459` total rows / all `50` labeled rows): `source_field = 0`, `llm_extracted = 0`, `none = 459`. Deterministic scanner (`scan_deadline_cues`) flagged **3/50** cues (**1/50** strong anchor `"due date"` on invoices; `0` actual application deadlines).
   - Once Hero confirms the labels, run the live eval **once** (`--max-cost-usd 0.25`) strictly as a **FALSE-DEADLINE test** reporting invented deadlines, wrongly expired jobs, and any job where the pipeline returned a deadline (not `"accuracy >= 85%"`, since Set 1 contains zero positive deadlines).
2. **Set 2 — Real Deadline Recall Eval (20–30 postings, unblocked after Set 1):**
   - **M6 is approved only for false-deadline safety; deadline recall is unproven until Set 2 is run.**
   - Build and hand-verify a second labeled set of **20–30 postings that actually contain deadlines** (including ambiguous numeric/relative formats) from allowed sources before tagging `m6-approved`.

---

## 5. What Milestone M7 Depends On
- Active enriched postings in `jobs` (`is_active = TRUE`, canonical `required_skills` & `preferred_skills`, conservative nullable `eligibility_json`, literal verified `deadline` + `deadline_confidence`, and unit-normalized `1536`-dim `gemini-embedding-001` embeddings) paired with confirmed active `profiles` (`RETRIEVAL_DOCUMENT`, unit L2 norm) and `preferences`.
- **M5/M7 ingestion follow-up:** Postings whose `apply_url` returns HTTP 404 or a soft not-found page (such as Coinbase `55941d14-d2f8-4ecd-a820-1b6d13bcf24d` showing `"Sorry, not found"`) should be deactivated by ingestion so M7 matching and apply buttons do not surface dead postings.

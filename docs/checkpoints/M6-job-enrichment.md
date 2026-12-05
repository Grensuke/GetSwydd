# Milestone M6 Checkpoint — Job Enrichment & Embeddings

**Branch:** `feat/m6-job-enrichment` (branched from `main` after M5 merge / `m5-approved`)
**Status:** **APPROVED (`m6-approved`):** Post-fix live Set 2 passed at **`100.0%` (`26/26` exact accuracy, `18/18` recall, `18/18` precision, `0` wrongly expired)** and post-fix live Set 1 passed at **`0/49` false deadlines (`0.0%`, `0` wrongly expired, `Precision/Recall: N/A`)**.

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
  - **Strict Deadline Verification (`deadlines.py` & `job_enrich_v1.py`):** Requires both a verified `evidence` snippet AND a literal `deadline_raw_text` match co-located in the **same sentence/field** (`_FIELD_HEADER_SPLIT_RE` splits flattened metadata headers cleanly and `_has_empty_or_intervening_field_gap` prevents empty labels such as `Closing Date: Hybrid Worker` from capturing subsequent `Date:` fields); rejects non-application contexts (`invoices`, `payment`, `billing`, `project`, `interview`, `test`, `joining`, `internship-period`, `published in`, `reapply`/`reply` windows); honors explicit `(MM/DD/YYYY)` / `(DD/MM/YYYY)` labels and deterministically converts explicit `UTC`/`GMT`/`Z` deadline timestamps to IST (`Asia/Kolkata`); refuses to guess ambiguous slash/numeric dates without format labels (`deadline=None`, `deadline_review_required=True`, preserving `unverified_deadline_candidate`); preserves explicit employer deadlines older than aggregator `posted_at` while setting `chronology_anomaly=True` (`deadline_review_required=True`); removes artificial upward confidence floors so weak model predictions never cross `0.80` auto-expiry.
  - **Uncertain Eligibility Guard:** Ambiguous or generic eligibility terms (`"Any"`, `"all"`, uncertain graduation ranges/CGPA) stay `None` / unset cleanly and never act as hard exclusion filters.
  - **Compensation Override:** Explicitly stated compensation with verbatim evidence overrides M5 ML-estimated `is_estimated = TRUE` amounts (`is_estimated -> FALSE`) without performing cross-period conversion.
  - **Asymmetric Retrieval Embeddings (`app/jobs/embedder.py` & `app/resume/embedder.py`):** Student profiles embed with `PROFILE_EMBEDDING_TASK_TYPE = "RETRIEVAL_QUERY"` (`app/resume/embedder.py`) while indexed job postings embed with `EMBEDDING_TASK_TYPE = "RETRIEVAL_DOCUMENT"` (`app/jobs/embedder.py`), sharing `gemini-embedding-001`, `embedding_dim = 1536`, and client-side L2 unit normalization (`||v|| == 1.0`). Jobs persist `embedding`, `embedding_model`, `embedding_dim`, and `embedding_content_hash` in `plan_token_spaced_batches` (`<= 2,500`-char text, batch size `<= 20`, token cap `<= 10,000`). **M7 Pre-Matching Rebuild Requirement:** In the local dev DB, **19 of 20 `profiles`** already carry non-null `embedding` vectors generated with the legacy `RETRIEVAL_DOCUMENT` task type (`15 of 459 jobs` already use `RETRIEVAL_DOCUMENT`); those legacy profile embeddings must be cleared/re-embedded with `RETRIEVAL_QUERY` (no bulk re-embed executed here) via pre-M7 migration/rebuild before vector similarity matching runs.

- **Service Orchestration, Token Reservations & Eval Harness (`app/services/job_enrichment_service.py`, `app/cli.py`, `evals/deadline_eval.py`, `evals/gold_set/synthetic_jobs.py`):**
  - Enforces dedicated `pipeline:enrich` session advisory lock, `llm_run_scope`, `RunTokenBudget` + `_BudgetedLLMClient` (`JOB_ENRICH_MAX_LLM_TOKENS_PER_RUN = 50_000` reserving `estimated_input + max_output + estimated_reasoning` before every primary & fallback call under `asyncio.Lock`, blocking calls before start when over budget, reconciling actual tokens, and releasing unused reservations on failure), `JOB_ENRICH_MAX_ATTEMPTS = 3`, live UTC-day `groq_tpd_report`, and live USD cost reporting.
  - Added 48-case synthetic eval set (`--dataset synthetic`), dedicated negative-only Set 1 mode (`--dataset set1` via `evaluate_set1_false_deadlines()` excluding `page_status == "page_unavailable"`, keeping `not_checked`/`unknown` included, requiring `human_verified = true`, reporting `Precision: N/A` / `Recall: N/A`, and omitting `>= 85%` gate), and `export-sheet` (`build_labeling_row`) exporting distinct `apply_url` & `original_listing_url` (`raw_json["hostedUrl"]` on Lever; `None` on Greenhouse without guessing), separate `job_status` (`active` / `inactive`) vs `page_status` (`"not_checked"` by default, preserving manually recorded labels and never inferring `page_unavailable` from `jobs.is_active`), `url_status`, `human_verified: false`, and canonical `notes`.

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

- **Post-Fix Lint, Typecheck & Focused M3 + M6 Tests:**
  - `.venv\Scripts\ruff.exe format --check` & `ruff check` on all modified rate-limit, client, deadline, prompt, eval, and test files -> `All checks passed!`
  - `.venv\Scripts\mypy.exe app tests evals` -> `Success: no issues found in 120 source files`
  - `.venv\Scripts\pytest.exe -v tests/unit/test_m3_pipeline.py tests/unit/test_m6_job_enrichment_unit.py tests/integration/test_m6_job_enrichment.py` -> **33 passed, 0 failed** in `30.10s` (`17` M3 provider/rate-limit tests including Groq `Retry-After` / `"Please try again in 19.44s"` & `1h30m` fail-fast, schema token estimation, >70s reset wait handling, Gemini `503`/`429`/timeout bounded backoff vs immediate `400`/`403` fail, and simulated Groq `429` -> Gemini `LLMRouter` routing; `12` M6 unit tests; `4` PostgreSQL M6 integration tests).
- **Focused Earlier Suites (prior to final rate-limit/Set 2 fixes):**
  - `.venv\Scripts\pytest.exe -q tests/unit/test_m5_ingestion_unit.py` -> **13 passed, 0 failed**; full `.venv\Scripts\pytest.exe -v` historical baseline -> **93 passed, 0 failed** (`379.61s`).
- **48-Case Synthetic Deadline Eval (`--mode fake --dataset synthetic --split all`, covered via `test_48_case_synthetic_deadline_eval_meets_targets`):**
  - **Overall Exact Accuracy:** **100.0%** (`48/48`) | **Recall:** **100.0%** (`18/18` positive explicit/relative) | **Precision:** **100.0%** (`18/18`) | **False-Deadline Rate:** **0.0%** (`0/30` null/ambiguous/trap, after aligning 4 ambiguous numeric cases with the non-guessing null rule) | **Wrongly Expired Jobs:** `0`
  - **Important Caveat:** Passing `--mode fake` at `48/48` validates deterministic verification rules, traps, and `FakeLLMClient` plumbing **only** — it is **not** evidence of real Groq (`openai/gpt-oss-20b`) extraction quality on unseen postings.
- **Set 1 False-Deadline Safety Evaluation (`data/private/deadline_labels.json`, 49 verified `ok` + 1 excluded `page_unavailable`):**
  - **Completed Pre-Fix Live Run (saved in [set1_false_deadline_results.md](file:///c:/Users/STARK/Documents/GetSwydd/backend/evals/m6/set1_false_deadline_results.md)):** **`0`** false deadlines (**`0.0%` `0/49`**), **`0`** high-confidence false deadlines, **`0`** wrongly expired jobs, `Precision: N/A`, `Recall: N/A`, `116,994` tokens (`2,387.6` avg/call).
  - **Completed Post-Fix Offline Check (`--mode fake --dataset set1`):** **`0/49`** false deadlines (`42,458` tokens).
  - **Failed / Incomplete Prior Attempts (Not Counted):** Attempt #1 (UTC `2026-12-04`, `$0.038985` Groq TPD + Gemini `503`) and Attempt #2 (UTC `2026-12-05`, `$0.008637` Groq before TPM/70s cutoff + unretried Gemini `503`).
  - **Completed Post-Fix Final Live Run (saved in [set1_false_deadline_results_postfix.md](file:///c:/Users/STARK/Documents/GetSwydd/backend/evals/m6/set1_false_deadline_results_postfix.md)):**
    - **Evaluated Cases:** **`49`** | **Excluded (`page_unavailable`):** **`1`** (`55941d14-d2f8-4ecd-a820-1b6d13bcf24d`)
    - **False Deadlines:** **`0`** | **False-Deadline Rate:** **`0.0%` (`0/49`)**
    - **High-Confidence False Deadlines:** **`0`** | **Wrongly Expired Jobs:** **`0`**
    - **Deadline Precision:** **`N/A`** | **Deadline Recall:** **`N/A`**
    - **Tokens & Live Provider Spend:** **`88,707`** total tokens (`1,810.3` avg/call); Groq primary spent **`$0.001287`** before rolling-24h TPD fast-fail routed remaining calls cleanly to Gemini fallback (`gemini-3.5-flash-lite`, **`$0.012585`** spent) = **`$0.013872`** combined run spend vs **`$0.25`** cap (~5.5% of cap).
- **Live Set 2 Real-Deadline Evaluation (`.venv\Scripts\python.exe -m evals.deadline_eval --mode live --dataset set2 --max-cost-usd 0.25 --out-report evals/m6/set2_recall_results.md`, saved to [set2_recall_results.md](file:///c:/Users/STARK/Documents/GetSwydd/backend/evals/m6/set2_recall_results.md)):**
  - **Baseline Run (before Set 2 fixes):** **`76.9%` (`20/26`)** exact accuracy | **`83.3%` (`15/18`)** recall | **`78.9%` (`15/19`)** precision | `3` false positives (`2` HSBC `0.95` header traps -> `2` wrongly expired jobs, `1` Cisco `12/08/2026` at `0.65`) | `2` false negatives (`Marsh`, `Job Nexus` `rejected_date_before_posting`) | `1` UTC->IST error (`World Bank` `2026-12-17` instead of `2026-12-18`) | `$0.005418` (`47,491` tokens).
  - **Post-Fix Run (final verified code):**
    - **Evaluated Cases:** **26** browser-inspected & manually verified (`human_verified = true`) `adzuna_in` postings (`18` explicit deadlines, `8` null/ambiguous/trap cases, `6` `must_be_low_confidence = true`, `0` unavailable excluded).
    - **Overall Exact Accuracy (target >= 85%):** **`100.0%` (`26/26`)**
    - **Deadline Recall:** **`100.0%` (`18/18`)** | **Deadline Precision:** **`100.0%` (`18/18`)**
    - **False Positives:** **`0`** | **False Negatives:** **`0`** | **Date-Normalization Errors:** **`0`**
    - **False-Deadline Rate (non-null on null/trap):** **`0.0%` (`0/8`)**
    - **Low-Confidence Handling:** **`6/6`** compliant (`0` high-confidence trap violations) | **Wrongly Expired Jobs:** **`0`** | **Forbidden Skill Leaks:** **`0`**
    - **Live Token Usage & Spend:** **`26/26`** `groq:openai/gpt-oss-20b` calls succeeded; **`45,248`** input + **`8,704`** output = **`53,952`** total tokens (`2,075.1` avg/case); **`$0.006006`** estimated spend vs **`$0.25`** cap (~2.4% of cap).
- **Git Privacy Audit (`data/private/deadline_labels.json` & `data/private/deadline_set2_labels.json`):**
  - Verified `.gitignore` line 30 excludes `data/private/`, `git ls-files data/` is empty, and `git log --all --stat -- "data/private/*" "*deadline_label*"` has `0` commits — full `description_text` payloads have never been committed to Git. [spot_check.md](file:///c:/Users/STARK/Documents/GetSwydd/backend/evals/m6/spot_check.md) omits full `description_text` (`<= 200`-char snippets only).
- **Live Dev Pipeline Checks:**
  - `.venv\Scripts\python.exe -m app.cli enrich --limit 3 --embed-limit 5`: 3 live Groq `openai/gpt-oss-20b` `200 OK` calls + 5 Gemini `gemini-embedding-001` embeddings (`llm_tokens=6949`, `embed_tokens=3560`, `est_cost_usd=$0.001230`, `errors=0`).
  - `.venv\Scripts\python.exe -m app.cli enrich --dry-run`: `candidates_enrich=50 det=6 llm=44 candidates_embed=200 llm_tokens=69728 embed_tokens=140642 est_cost_usd=$0.028900 errors=0` paired with `groq_tpd_report used_today=11267/200000 (5.6%) run_est_or_used=69728 remaining_after=119005`.

---

## 4. Verification & Final Gate Before Tagging `m6-approved`
1. **Set 2 — Real Deadline Recall Eval (`data/private/deadline_set2_labels.json`) — PASSED (`100.0%` `26/26`):**
   - Full post-fix live report saved to [set2_recall_results.md](file:///c:/Users/STARK/Documents/GetSwydd/backend/evals/m6/set2_recall_results.md): **`18/18` recall**, **`18/18` precision**, **`0` false positives**, **`0` false negatives**, **`0` date-normalization errors**, **`6/6` low-confidence compliance**, and **`0` wrongly expired jobs** (`$0.006006` spend).
   - Fixed all 4 root causes identified in the initial `76.9%` Set 2 run: empty flattened deadline header guards (`HSBC`), `posted_at` chronology anomaly preservation (`Marsh McLennan`, `Job Nexus`), explicit `(MM/DD/YYYY)` + deterministic `UTC -> IST` timestamp rollover (`World Bank`), and null+review handling for ambiguous numeric dates (`Cisco 12/08/2026`).
2. **Set 1 — Post-Fix False-Deadline Safety Regression (`data/private/deadline_labels.json`) — PASSED (`0/49`):**
   - Final post-fix live evaluation completed cleanly across all **`49`** verified postings (`1` `page_unavailable` excluded; full report in [set1_false_deadline_results_postfix.md](file:///c:/Users/STARK/Documents/GetSwydd/backend/evals/m6/set1_false_deadline_results_postfix.md)): **`0` false deadlines (`0.0%`)**, **`0` high-confidence false deadlines**, **`0` wrongly expired jobs**, `Precision: N/A`, `Recall: N/A`, **`$0.013872`** combined spend (`$0.001287` Groq + `$0.012585` Gemini `gemini-3.5-flash-lite` fallback after Groq's rolling 24h TPD window filled). All M6 verification gates passed and approved by Hero (`m6-approved`).

---

## 5. What Milestone M7 Depends On
- **Pre-M7 Profile Embedding Rebuild (required before matching):** Regenerate the **19 legacy `profiles.embedding`** rows currently stored under `RETRIEVAL_DOCUMENT` using `PROFILE_EMBEDDING_TASK_TYPE = "RETRIEVAL_QUERY"` (`gemini-embedding-001`, `1536` dims, L2 norm = 1.0) so query embeddings match the `15` (and upcoming) `jobs.embedding` rows (`RETRIEVAL_DOCUMENT`).
- Active enriched postings in `jobs` (`is_active = TRUE`, canonical `required_skills` & `preferred_skills`, conservative nullable `eligibility_json`, literal verified `deadline` + `deadline_confidence`, and unit-normalized `1536`-dim `gemini-embedding-001` embeddings) paired with confirmed active `profiles` (`RETRIEVAL_QUERY`, unit L2 norm) and `preferences`.
- **M5/M7 ingestion follow-up:** Postings whose `apply_url` returns HTTP 404 or a soft not-found page (such as Coinbase `55941d14-d2f8-4ecd-a820-1b6d13bcf24d` showing `"Sorry, not found"`) should be deactivated by ingestion so M7 matching and apply buttons do not surface dead postings.

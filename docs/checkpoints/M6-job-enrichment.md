# Milestone M6 Checkpoint — Job Enrichment & Embeddings

**Branch:** `feat/m6-job-enrichment` (branched from `main` after M5 merge / `m5-approved`)
**Status:** Ready for Hero's M6 review, optional 50-posting hand-label eval, and approval before starting Milestone M7.

---

## 1. What Was Built

- **Database Schema & Migration (`0010_jobs_enrichment`, `app/db/models/job.py`, `app/db/repositories/job_repo.py`):**
  - Added `preferred_skills` (`TEXT[]`), `enrichment_content_hash`, `enriched_at`, `enrichment_model`, `enrichment_prompt_version`, `enrichment_attempts` (`>= 0`, max `3`), `enrichment_error` (redacted), `embedding_content_hash`, and `embedding_dim` (`> 0`) plus partial/composite index `ix_jobs_active_enrichment` on `jobs`.
  - Updated `JobRepository.upsert_job` so unchanged `content_hash` rows preserve `llm_extracted` expired status safely across daily ingests, while any `content_hash` change reverses prior expiry (`is_active = TRUE, deactivation_reason = NULL`) and clears `preferred_skills`, `enrichment_*`, `enrichment_attempts`, and `embedding_*` cleanly for fresh re-enrichment.
  - Added M6 repository methods (`list_jobs_pending_enrichment`, `save_job_enrichment_result`, `record_job_enrichment_error`, `list_jobs_pending_embedding`, `save_job_embeddings_batch`, `list_jobs_for_labeling_sheet`).

- **Rate-Limiter & Groq Schema Fixes (`app/llm/base.py`, `app/llm/rate_limit.py`, `app/llm/groq_client.py`, `app/llm/gemini_client.py`):**
  - Added `rate_limit_max_wait_seconds` on `LLMCallContext` (`15.0s` default for interactive HTTP calls; `70.0s` for M6 background batch enrichment & embedding) and multi-item `request_count` accounting inside `ProviderRateLimiter.acquire` so batched Gemini embeddings accurately track RPM & TPM against `100 RPM / 30,000 TPM`.
  - Mapped Groq HTTP 400 `json_validate_failed` responses directly to `LLMValidationError` (avoiding 3 redundant blind retries before `LLMRouter` error-feedback retry / fallback), and allowed `list[str] | None` on `JobEligibility` list fields (`allowed_degrees`, `allowed_branches`) cleanly under `to_strict_json_schema()`.

- **Deterministic-First Pipeline & Verification (`app/schemas/job_enrichment.py`, `app/llm/prompts/job_enrich_v1.py`, `app/jobs/deadlines.py`, `app/jobs/enrich.py`, `app/jobs/embedder.py`):**
  - **`DeterministicSkillMatcher`:** Pre-compiles one taxonomy-wide regex matcher per run (exact boundary protection for `len <= 3` tokens like `C`/`R`/`Go`, section-aware Required vs Preferred separation, negated clause rejection) before considering an LLM call.
  - **Deadline Scanner & Verifier (`deadlines.py`):** Pre-scans postings for deadline anchors/date cues; skips LLM calls when `deadline_source = 'source_field'` or zero deadline/comp/eligibility cues exist (`0` tokens); preserves `source_field` deadlines unconditionally; preserves head + tail + anchor-sentence excerpts (`JOB_ENRICH_MAX_INPUT_CHARS = 3,600`) so footer deadlines never truncate; caps ambiguous numeric slash/dash dates like `05/12/2026` cleanly at `<= 0.65` confidence (`< 0.80`); rejects missing-`posted_at` relative deadlines, founding/copyright years, cohort start dates, rolling/ASAP phrases, and prompt injections; applies reversible IST deadline expiry when `deadline_confidence >= 0.80`.
  - **Compensation Override:** Explicitly stated compensation backed by verbatim evidence overrides M5 ML-estimated `is_estimated = TRUE` amounts and resets `is_estimated = FALSE` without performing cross-period conversion.
  - **Token-Spaced Batch Embeddings (`embedder.py`):** Builds compact `<= 2,500`-char `job_text` (~700 tokens << `gemini-embedding-001`'s `2,048`-token cap) and groups jobs via `plan_token_spaced_batches` (`JOB_EMBED_BATCH_SIZE = 20`, `JOB_EMBED_BATCH_MAX_TOKENS = 10_000`) under `LLMPrivacyContext(is_real_user_data=False, is_owner_dev=True)`.

- **Service Orchestration, CLI & Eval Harness (`app/services/job_enrichment_service.py`, `app/cli.py`, `evals/deadline_eval.py`, `evals/gold_set/synthetic_jobs.py`):**
  - `JobEnrichmentService` enforces dedicated `pipeline:enrich` session advisory lock, `llm_run_scope`, shared `200K TPD` Groq budget caps (`JOB_ENRICH_MAX_JOBS_PER_RUN = 50`, `JOB_ENRICH_MAX_LLM_TOKENS_PER_RUN = 75_000`), per-job commit isolation, poison-pill max 3 retry tracking (`enrichment_attempts`), and live USD cost reporting.
  - Added `python -m app.cli enrich` (supporting `--limit`, `--embed-limit`, `--skip-embed`, `--embed-only`, `--job-id`, `--dry-run`) via `selector_loop_factory`.
  - Created 48-case synthetic gold set (`22` `real_deadline`, `16` `ambiguous_or_trap`, `10` `none`) reporting overall accuracy, recall, precision, and false-deadline rates separately, plus `export-sheet` exporting 50 real ingested jobs to `data/private/deadline_labeling_sheet.json`.

---

## 2. Decisions & Verified Docs
- **`docs/research.md` Section 7:** Cited official Gemini embeddings/rate-limits (`ai.google.dev/gemini-api/docs/embeddings`, `.../rate-limits`) and Groq `openai/gpt-oss-20b` (`console.groq.com/docs/models`, `.../rate-limits`) docs (verified 200 OK `2026-12-04`) plus shared daily `200K TPD` allocation across M3 (`~30K`), M6 (`<= 75K` worst-case), and M7 (`>= 95K` headroom).
- **`ADR-032` (`docs/decisions.md`):** Recorded M6 schema tracking, deterministic-first gating, head+tail+anchor truncation, ambiguous numeric-date `< 0.80` cap, reversible expiry on content hash changes, `is_estimated` explicit-compensation override, retry limits, and token-spaced 200-job embedding rules.
- **`docs/prompts.md` & `docs/data-model.md`:** Documented `job_enrich_v1` prompt rules and `0010_jobs_enrichment` DDL.

---

## 3. What Was Tested (Actual Results)
- **Lint & Typecheck:**
  - `.venv\Scripts\ruff.exe format --check app tests evals` → `120 files already formatted`
  - `.venv\Scripts\ruff.exe check app tests evals` → `All checks passed!`
  - `.venv\Scripts\mypy.exe app tests evals` → `Success: no issues found in 120 source files`
- **Full Backend Test Suite (`.venv\Scripts\pytest.exe -v`):**
  - **91 passed, 0 failed** (`4` pre-existing `httpx` cookie deprecation warnings) in `410.42s`, including:
    - 6 new M6 unit tests ([test_m6_job_enrichment_unit.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/unit/test_m6_job_enrichment_unit.py)): strict schema, head+tail+anchor footer preservation, `source_field` preservation, `< 0.80` numeric dates, trap rejection, deterministic 0-token bypass, `is_estimated` override, 200-job token-spaced rate-enforced embedding without 429s, and 48-case eval targets.
    - 3 new M6 PostgreSQL integration tests ([test_m6_job_enrichment.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/integration/test_m6_job_enrichment.py)): reversible `0010_jobs_enrichment` cycle, idempotency / retry-3 cap / redacted errors / reversible expiry / `pipeline:enrich` lock / CLI `enrich --dry-run`, and end-to-end 200-job PostgreSQL `1536`-dim pgvector embedding run without 429s.
- **48-Case Deadline Eval Suite (`.venv\Scripts\python.exe -m evals.deadline_eval --mode fake --split all`):**
  - **Overall Exact Accuracy:** **100.0%** (`48/48`)
  - **Deadline Recall:** **100.0%** (`26/26`)
  - **Deadline Precision:** **100.0%** (`26/26`)
  - **False-Deadline Rate:** **0.0%** (`0/22`)
  - **High-Confidence Ambiguity/Trap Violations:** `0` | **Forbidden/Injected Skill Leaks:** `0`
- **Live Dev Pipeline Checks:**
  - `.venv\Scripts\alembic.exe upgrade head`: cleanly applied `0010_jobs_enrichment`.
  - `.venv\Scripts\python.exe -m app.cli enrich --limit 3 --embed-limit 5`: 3 live Groq `openai/gpt-oss-20b` `HTTP 200 OK` enrichment calls + 1 batched Gemini `gemini-embedding-001` `1536`-dim embedding call (`llm_tokens=6949`, `embed_tokens=3560`, `est_cost_usd=$0.001230`, `errors=0`).
  - `.venv\Scripts\python.exe -m app.cli enrich --dry-run`: `candidates_enrich=50 det=6 llm=44 candidates_embed=200 llm_tokens=66560 embed_tokens=140642 est_cost_usd=$0.028662 errors=0` (~1,513 tokens/LLM job, zero DB writes).
  - Exported 50 active ingested postings to `data/private/deadline_labeling_sheet.json` (gitignored).

---

## 4. Known Issues & Open Follow-Ups
1. **Owner 50-Posting Hand-Label Eval (`Section 21`):** Fill `expected_deadline` / `must_be_low_confidence` inside `data/private/deadline_labeling_sheet.json`, save as `data/private/deadline_labels.json`, and run:
   ```powershell
   cd backend
   .venv\Scripts\python.exe -m evals.deadline_eval --mode live --include-private --max-cost-usd 0.25
   ```
   to score live Groq accuracy against the `>= 85%` Section 3 target on your real postings.
2. **Real-Resume Eval (`data/private/`):** Still pending Hero's real resume files from M3/M4.

---

## 5. What Milestone M7 Depends On
- Active enriched postings in `jobs` (`is_active = TRUE`, canonical `required_skills` & `preferred_skills`, `eligibility_json`, `deadline` + `deadline_confidence`, and unit-normalized `1536`-dim pgvector `embedding`s) paired with confirmed active student `profiles` + `preferences` from M4 ready for deterministic hard-filtering, hybrid `skill_overlap + semantic` candidate scoring, and Groq `MatchJudgement` re-ranking (`MATCH_RERANK_TOP_N = 10`).

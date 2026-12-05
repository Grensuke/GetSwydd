# Milestone M5 Checkpoint — Job Ingestion Pipeline

**Branch:** `feat/m5-job-ingestion`
**Status:** **Approved (`m5-approved`)** — M5 job ingestion verified; merged to `main` and tagged `m5-approved`.

---

## 1. What Was Built

- **Database Schema & Migrations (`0008_jobs_ingestion` + `0009_jobs_m5_review_fixes`, `app/db/models/job.py`, `app/db/repositories/job_repo.py`):**
  - `job_sources`: one row per board/site (`adzuna_in`, `manual_csv`, `greenhouse:<slug>`, `lever:<slug>`), storing adapter `kind`, `enabled`, `purged_at`, `consecutive_drop_count`, `last_success_at`, redacted `last_error`, and per-board `config_json`.
  - `jobs`: shared opportunities table with `UNIQUE (source_id, external_id)`, non-unique `ix_jobs_canonical_key` (`company|opportunity_type|title|location|country`), `location` + `location_raw` + `country` + `is_remote`, `posted_at`, `deadline` + `deadline_source` + `deadline_confidence`, native `stipend_*` / `salary_*` + `currency` + `compensation_period` + `is_estimated`, `description_truncated`, `deactivation_reason` (`stale | expired | superseded`) enforced by `ck_jobs_active_no_deactivation_reason`, capped `raw_json` (`<= 16 KB`), `content_hash`, and `Vector(1536)` with HNSW index (`m=16, ef_construction=64`).
  - `pipeline_runs`: run audit log capturing `status` (`running | success | partial_success | failed | skipped_locked`) and redacted per-source `stats_json`.
- **Source Lifecycle, Purge Lock & Configuration Sync:**
  - `sync_configured_sources` updates `enabled`/config values on existing rows, automatically retires boards removed from `backend/config/job_boards.json` (`enabled=FALSE`, `_retired=true`), blocks accidental mass retirement (`>= 2` active sources exceeding `JOB_SOURCE_RETIRE_MAX_RATIO = 0.50` or `100%` of multiple active sources) with a `mass_source_retire_blocked` warning unless `--force-retire-sources` is supplied, and keeps purged sources (`purged_at IS NOT NULL`) locked disabled across syncs and `--source` targeting until explicitly unlocked via `python -m app.cli enable-source`.
- **Job Location Parsing, Timezones, Caps & Dedupe (`app/core/locations.py`, `app/jobs/normalize.py`):**
  - Preserved strict `normalize_city_name()` for M4 preference validation and added `parse_job_location()` for multi-part ATS location strings with India/APAC remote eligibility gating.
  - `parse_deadline_date()` converts timezone-aware timestamps to `Asia/Kolkata` before extracting `date` while preserving date-only strings verbatim.
  - Added clean word-boundary description truncation at `JOB_MAX_DESCRIPTION_CHARS = 30,000` (`jobs.description_truncated`), configurable seniority title pre-filter, universal `http`/`https`-only `apply_url` validation across all sources, `raw_json` body stripping + `16 KB` cap, timestamp-invariant `content_hash`, and `opportunity_type`+`country`-aware `canonical_key`.
- **Resilience, Shared Host Rate Limiting & Retry Budget (`app/jobs/http.py`):**
  - `HostRateLimiterRegistry` shares one `HostRateLimiter` per hostname across all adapters in a run (so all 30 Greenhouse boards share `boards-api.greenhouse.io` pacing and all 8 Lever sites share `api.lever.co` pacing).
  - `RequestBudget` counts every actual HTTP attempt (including retries) against `ADZUNA_MAX_CALLS_PER_RUN` before issuing network requests.
  - Credential redaction (`app_key`, `app_id`, `api_key`, `token`, `secret`) and per-board `SourceCircuitBreaker` with exponential jitter backoff.
- **Source Adapters (`app/jobs/sources/`):**
  - `AdzunaSource`: `jobs/in/search/{page}` with `what`/`where`, `max_days_old`, retry-counted `RequestBudget`, `created -> posted_at`, `salary_is_predicted -> is_estimated`, `"Jobs by Adzuna"` attribution, and `fetch_complete=False` on paginated truncation.
  - `GreenhouseSource`: per-board feed strictly mapping `first_published -> posted_at` (never `updated_at`) and structured `application_deadline`, with bounded `GET /jobs/{id}` detail fallback (`GREENHOUSE_MAX_DETAIL_FETCHES_PER_BOARD=15`) when `first_published` is omitted from a list item.
  - `LeverSource`: per-site feed mapping `createdAt` (epoch ms), `country`, `workplaceType` (`onsite`/`on-site`/`remote`/`hybrid`), and real `salaryRange.interval` values (`per-year-salary`, `per-month-salary`, `per-hour-salary`, `per-hour-wage`).
  - `ManualCsvSource`: CSV import deriving deterministic SHA-256 `external_id` from `company|title|apply_url` when blank.
- **Orchestrator, Stale Recovery, Locking & CLI (`app/db/locks.py`, `app/services/job_ingestion_service.py`, `app/cli.py`):**
  - Dedicated `AUTOCOMMIT` session-level `pg_try_advisory_lock` held across the full run and unlocked in `finally`, running via `asyncio.run(..., loop_factory=selector_loop_factory)`.
  - Per-source transactions with per-job `BEGIN NESTED` savepoints; cross-source `FOR UPDATE` richness + fixed source-priority dedupe (`greenhouse > lever > manual_csv > adzuna`) preventing superseded flip-flops; empty/`>50%`-drop stale guard (`suspicious_empty_feed`) with consecutive-run confirmation (`JOB_STALE_CONSECUTIVE_DROP_CONFIRMATIONS=2`) and audited `--force-stale-sweep` override; conservative 14-day sliding stale sweep for error-free paginated Adzuna feeds (blocked if `adzuna_call_budget_reached` aborts mid-query) while cleanly advancing `adzuna_in.last_success_at` and reporting `status="success"` on error-free paginated runs; verified/high-confidence IST deadline expiry; `ingest --dry-run` (rollback + Adzuna quota notice), `purge-source`, and `enable-source`.

---

## 2. Decisions Recorded (`docs/decisions.md`)
- **`ADR-023`–`ADR-029`:** Non-unique `canonical_key`, cross-source tie-breaking & `deactivation_reason`, structured location + India/APAC remote gate, session advisory lock + `selector_loop_factory`, per-source isolation + redaction + `raw_json` cap, completeness & IST expiry rules, M7 compensation comparison contract, per-board `job_sources` rows, CSV deterministic keys, `--dry-run` rollback, and planned M7/M8 `ON DELETE CASCADE` compatibility.
- **`ADR-030`:** M5 code-review refinements covering board retirements & purge locks (`enable-source`), shared hostname rate limiters (`HostRateLimiterRegistry`), retry-counted HTTP `RequestBudget`, consecutive-confirmation + `--force-stale-sweep` drop recovery + sliding Adzuna 14-day stale aging, IST deadline timezone conversion, `per-*-salary` Lever mappings, `30,000`-char word-boundary description truncation, Greenhouse `/jobs/{id}` detail fallback, and `opportunity_type` + `country` in `canonical_key`.
- **`ADR-031`:** Clean paginated Adzuna `status="success"` & `last_success_at` semantics, `adzuna_call_budget_reached` stale-sweep block, and `JOB_SOURCE_RETIRE_MAX_RATIO = 0.50` / `--force-retire-sources` mass source retirement safeguard.

---

## 3. What Was Tested (Actual Results)

- **Backend Lint & Typecheck (`ruff format --check app tests evals`, `ruff check app tests evals`, `mypy app tests evals`):**
  - `110 files already formatted` (`110 files left unchanged`), `All checks passed!`, `Success: no issues found in 110 source files`.
- **Full Backend Test Suite (`pytest -v`):**
  - **82 passed, 0 failed** (`4` pre-existing `httpx` cookie deprecation warnings) in `177.69s`, including 20 M5 unit (`tests/unit/test_m5_ingestion_unit.py`) and PostgreSQL integration (`tests/integration/test_m5_job_ingestion.py`) tests covering:
    - Reversible Alembic `0008_jobs_ingestion` and `0009_jobs_m5_review_fixes` upgrade/downgrade/upgrade cycle.
    - Board add/disable/retire sync, mass source retirement protection (`>50%` guard + `--force-retire-sources`), `purge-source` auto-disable lock, and explicit `enable-source` unlock.
    - Shared hostname rate limiting (`HostRateLimiterRegistry`) across boards and retry-counted `RequestBudget`.
    - Timezone-aware UTC-to-IST deadline boundary conversion vs date-only preservation.
    - Lever `per-year-salary`, `per-month-salary`, `per-hour-wage` intervals and Greenhouse `/jobs/{id}` detail fallback.
    - Clean word-boundary description truncation (`description_truncated`) and `canonical_key` separation across `opportunity_type` (internship vs full-time) and `country`.
    - Stale-job recovery after 2 consecutive confirmations, audited `--force-stale-sweep` override on 0-job drops, sliding 14-day stale cleanup + `status="success"` / `last_success_at` updates on clean paginated Adzuna runs, and blocking stale sweeps on `adzuna_call_budget_reached`.
    - Idempotent re-fetch, multi-requisition same-source rows, cross-source richness/`superseded` non-flip-flop, savepoints, secret redaction across logs/`last_error`/`stats_json`, circuit breaker, advisory lock contention/exception release, blank-CSV idempotency, CLI `--dry-run` rollback, and `selector_loop_factory`.
- **Dev Migration & Live Dry-Run Check:**
  - `.venv\Scripts\alembic.exe upgrade head`: cleanly applied `0008_jobs_ingestion -> 0009_jobs_m5_review_fixes`.
  - `.venv\Scripts\python.exe -m app.cli ingest --source all --dry-run`: **`status=success`**, fetched **8,133** jobs across **39** configured sources (`adzuna_in`, `30` Greenhouse, `8` Lever), filtered to **658** valid India/APAC non-senior postings with **`record_errors=0, errors=0`**, `[REDACTED_URL]` logs, and zero rows written to PostgreSQL.

---

## 4. Known Issues & Open Follow-Ups
1. **Optional Slug Trimming:** All 38 ATS company boards returned HTTP 200 cleanly; low-yield boards can be removed in [backend/config/job_boards.json](file:///c:/Users/STARK/Documents/GetSwydd/backend/config/job_boards.json) and will automatically retire in `job_sources` on the next `ingest`.
2. **Real-Resume Calibration (carried forward from M3/M4):** `data/private/` gold-set eval against live Groq remains pending private resume files.
3. **Dead Apply-Page Deactivation (M5/M7 follow-up):** Postings whose `apply_url` returns HTTP 404 or a soft not-found page (observed during M6 Set 1 labeling on Coinbase `55941d14-d2f8-4ecd-a820-1b6d13bcf24d`: `"Sorry, not found"`) should be deactivated by ingestion before M7 surfaces them as active opportunities.

---

## 5. What Milestone M6 Depends On
- Active normalized postings in `jobs` (`is_active = TRUE` with `embedding IS NULL` and `content_hash` change tracking) ready for M6 `JobEnrichment` structured extraction, skill taxonomy linking, high-confidence deadline parsing, and `gemini-embedding-001` (`1536`-dim) vector generation.
- Merged `feat/m5-job-ingestion` into `main`, tagged `m5-approved`, and proceeded to Milestone M6 (Job Enrichment).

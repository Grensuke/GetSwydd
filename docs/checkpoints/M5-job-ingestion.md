# Milestone M5 Checkpoint — Job Ingestion Pipeline

**Branch:** `feat/m5-job-ingestion`
**Status:** Ready for Hero's M5 review and approval before starting Milestone M6.

---

## 1. What Was Built

- **Database Schema & Migration (`0008_jobs_ingestion`, `app/db/models/job.py`, `app/db/repositories/job_repo.py`):**
  - `job_sources`: one row per board/site (`adzuna_in`, `manual_csv`, `greenhouse:<slug>`, `lever:<slug>`), storing adapter `kind`, `enabled`, `last_success_at`, redacted `last_error`, and per-board `config_json`.
  - `jobs`: shared opportunities table with `UNIQUE (source_id, external_id)`, non-unique `ix_jobs_canonical_key`, `location` + `location_raw` + `country` + `is_remote`, `posted_at`, `deadline` + `deadline_source` + `deadline_confidence`, native `stipend_*` / `salary_*` + `currency` + `compensation_period` + `is_estimated`, `deactivation_reason` (`stale | expired | superseded`) enforced by `ck_jobs_active_no_deactivation_reason`, capped `raw_json` (`<= 16 KB`), `content_hash`, and `Vector(1536)` with HNSW index (`m=16, ef_construction=64`).
  - `pipeline_runs`: run audit log capturing `status` (`running | success | partial_success | failed | skipped_locked`) and redacted per-source `stats_json`.
- **Job Location Parsing & Geo Gate (`app/core/locations.py`):**
  - Preserved strict `normalize_city_name()` for M4 preference validation and added `parse_job_location()` to split multi-part ATS location strings (`"Bengaluru, Karnataka, India"`, `"Whitefield, Bangalore"`, `"Bengaluru-VTP, India"`, `"Hyderabad / Remote"`), detect Indian hubs/states and non-India markers (`"Indianapolis, IN"`, `"San Francisco, CA"`), and gate plain/US-only `"Remote"` postings when `require_india_or_apac_eligible=True`.
- **Resilience, Hygiene, Normalization & Dedupe (`app/jobs/`):**
  - `html_clean.py`: dependency-free HTML/entity cleaner (handles double-escaped Greenhouse HTML, drops `<script>`/`<style>`).
  - `http.py`: credential redaction (`app_key`, `app_id`, `api_key`, `token`, `secret`), per-host pacing (`HostRateLimiter`), exponential backoff with jitter + `Retry-After`, and per-board `SourceCircuitBreaker`.
  - `normalize.py` & `dedupe.py`: universal `http`/`https`-only `apply_url` validation across all sources, configurable seniority title pre-filter (`Staff`/`Principal`/`Senior`/`Lead`/`Director`, preserving internships), `raw_json` body stripping + redaction + `16 KB` cap, and timestamp-invariant `content_hash`.
- **Source Adapters (`app/jobs/sources/`):**
  - `AdzunaSource`: `jobs/in/search/{page}` with `what`/`where`, `max_days_old`, `ADZUNA_MAX_CALLS_PER_RUN`, `created -> posted_at`, `salary_is_predicted -> is_estimated`, `"Jobs by Adzuna"` attribution, and `fetch_complete=False` on paginated truncation.
  - `GreenhouseSource`: per-board feed strictly mapping `first_published -> posted_at` (never `updated_at`) and structured `application_deadline`.
  - `LeverSource`: per-site feed mapping `createdAt` (epoch ms), `country`, `workplaceType` (`onsite`/`on-site`/`remote`/`hybrid`), and `salaryRange`.
  - `ManualCsvSource`: CSV import deriving deterministic SHA-256 `external_id` from `company|title|apply_url` when blank.
- **Orchestrator, Locking & CLI (`app/db/locks.py`, `app/services/job_ingestion_service.py`, `app/cli.py`, `backend/config/job_boards.json`):**
  - Dedicated `AUTOCOMMIT` session-level `pg_try_advisory_lock` held across the full run and unlocked in `finally`, running via `asyncio.run(..., loop_factory=selector_loop_factory)`.
  - Per-source transactions with per-job `BEGIN NESTED` savepoints; cross-source `FOR UPDATE` richness + fixed source-priority dedupe (`greenhouse > lever > manual_csv > adzuna`) preventing superseded flip-flops; empty/`>50%`-drop stale guard (`suspicious_empty_feed`); verified/high-confidence IST deadline expiry; `ingest --dry-run` (rollback + Adzuna quota notice) and `purge-source` CLI commands.

---

## 2. Decisions Recorded (`docs/decisions.md`)
- **`ADR-023`:** Non-unique `canonical_key` index (same-source multi-requisition postings stay separate), fixed source-priority tie-breaking, `deactivation_reason`, and no flip-flop rules.
- **`ADR-024`:** Structured ATS job-location parser + India/APAC remote eligibility gate protecting M6 Groq budget.
- **`ADR-025`:** Session-level dedicated advisory lock (`pg_try_advisory_lock`) + Windows `SelectorEventLoop` CLI.
- **`ADR-026`:** Per-source transactions/savepoints, circuit breaker, credential redaction across logs/DB, universal `apply_url` validation, and `raw_json` 16 KB cap.
- **`ADR-027`:** Completeness-guarded stale sweeps (`3` days ATS default, `14` days/`null` Adzuna) and IST verified/high-confidence expiry.
- **`ADR-028`:** Native compensation storage + M7 `round()` INR comparison contract, source-true `posted_at`, timestamp-free `content_hash`, and seniority pre-filter.
- **`ADR-029`:** Per-board `job_sources` rows, empty/collapse stale guard (`suspicious_empty_feed`), deterministic blank-CSV keys, `--dry-run` rollback + Adzuna quota notice, and planned `ON DELETE CASCADE` compatibility on M7/M8 foreign keys for `purge-source`.

---

## 3. What Was Tested (Actual Results)

- **Backend Lint & Typecheck (`ruff format --check app tests evals`, `ruff check app tests evals`, `mypy app tests evals`):**
  - `110 files already formatted` (`110 files left unchanged`), `All checks passed!`, `Success: no issues found in 110 source files`.
- **Full Backend Test Suite (`pytest -v`):**
  - **75 passed, 0 failed** (`4` pre-existing `httpx` cookie deprecation warnings) in `159.79s`, including 13 new M5 unit (`tests/unit/test_m5_ingestion_unit.py`) and PostgreSQL integration (`tests/integration/test_m5_job_ingestion.py`) tests covering:
    - Reversible Alembic `0008_jobs_ingestion` upgrade/downgrade/upgrade cycle (`ix_jobs_canonical_key` non-unique, HNSW index, constraints).
    - Multi-part ATS location strings, US-only `"Remote"` rejection, seniority pre-filter, safe HTML cleanup, `16 KB` `raw_json` cap, secret redaction in errors/logs/`last_error`/`stats_json`, and universal `apply_url` checks.
    - Same-source multi-requisition rows preserved; cross-source richness + source-priority tie breaking; `superseded` non-reactivation; `stale`/`expired` reappearance reactivation; stable `content_hash` across timestamps vs embedding clear on content updates.
    - Savepoint record error isolation, per-board circuit breaker, suspicious empty/`>50%`-drop stale protection, Adzuna pagination truncation completeness guard, dedicated advisory lock contention/exception release, `ManualCsvSource` blank `external_id` idempotency, CLI `--dry-run` rollback, and `purge-source` cleanup under `selector_loop_factory`.
- **Live Pipeline Dry-Run & Dev Migration Check:**
  - `.venv\Scripts\alembic.exe upgrade head`: cleanly applied `0007_preferences_table -> 0008_jobs_ingestion`.
  - `.venv\Scripts\python.exe -m app.cli ingest --source all --dry-run` (all `39` configured sources: `adzuna_in` + `30` Greenhouse boards + `8` Lever sites): `fetched=8133, inserted=658, record_errors=0, errors=0` (`status=partial_success` expected because paginated Adzuna sets `fetch_complete=False`), zero Adzuna URL secrets logged (`[REDACTED_URL]`), and zero rows written to PostgreSQL.

---

## 4. Known Issues & Open Follow-Ups
1. **Optional Slug Trimming:** All 38 ATS company slugs returned HTTP 200 cleanly; after running a first persisted `ingest` if desired, any company boards with zero India/APAC entry-level postings can be trimmed in [backend/config/job_boards.json](file:///c:/Users/STARK/Documents/GetSwydd/backend/config/job_boards.json).
2. **Real-Resume Calibration (carried forward from M3/M4):** `data/private/` gold-set eval against live Groq remains pending private resume files.

---

## 5. What Milestone M6 Depends On
- Active normalized postings in `jobs` (`is_active = TRUE` with `embedding IS NULL` and `content_hash` change tracking) ready for M6 `JobEnrichment` structured extraction, skill taxonomy linking, high-confidence deadline parsing, and `gemini-embedding-001` (`1536`-dim) vector generation.
- Ready for Hero's explicit M5 approval (and PR merge / `m5-approved` tag) before starting Milestone M6.

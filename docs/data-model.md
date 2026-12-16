# GetSwydd — Data Model (PostgreSQL 16 + pgvector)

> Kept strictly in sync with Alembic migrations (`backend/alembic/versions/`).

---

## Baseline Extensions (`0001_baseline_extensions`)
- `pgcrypto` (for `gen_random_uuid()`)
- `vector` (`pgvector` extension for `Vector(1536)` columns & HNSW cosine indexes)

---

## Milestone M1 Auth & Audit Tables (`0002_auth_tables`)

### `users`
- `id` `UUID PRIMARY KEY DEFAULT gen_random_uuid()`
- `email` `VARCHAR(320) NOT NULL` (unique case-insensitive index `uq_users_email_lower` on `LOWER(email)`)
- `password_hash` `TEXT NOT NULL` (Argon2id via `pwdlib[argon2]`)
- `full_name` `VARCHAR(160) NOT NULL`
- `timezone` `VARCHAR(64) NOT NULL DEFAULT 'Asia/Kolkata'`
- `email_verified` `BOOLEAN NOT NULL DEFAULT FALSE`
- `consent_version` `VARCHAR(32) NOT NULL`
- `consent_at` `TIMESTAMPTZ NOT NULL`
- `is_active` `BOOLEAN NOT NULL DEFAULT TRUE` (indexed `ix_users_active`)
- `failed_logins` `INTEGER NOT NULL DEFAULT 0`
- `locked_until` `TIMESTAMPTZ NULL`
- `created_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
- `updated_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
- *(Note: `deleted_at` omitted intentionally; `DELETE /api/v1/me` performs hard cascade deletion per ADR-007.)*

### `auth_tokens`
- `id` `UUID PRIMARY KEY DEFAULT gen_random_uuid()`
- `user_id` `UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE`
- `family_id` `UUID NULL` (groups rotating refresh tokens for replay detection + 15s grace window; indexed `ix_auth_tokens_family`)
- `kind` `VARCHAR(32) NOT NULL CHECK (kind IN ('verify_email', 'reset_password', 'refresh'))`
- `token_hash` `CHAR(64) NOT NULL` (SHA-256 hex of raw opaque token; unique index `uq_auth_tokens_hash`)
- `expires_at` `TIMESTAMPTZ NOT NULL` (indexed `ix_auth_tokens_expires`)
- `used_at` `TIMESTAMPTZ NULL`
- `revoked_at` `TIMESTAMPTZ NULL`
- `created_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
- Composite index: `ix_auth_tokens_user_kind (user_id, kind)`

### `audit_events`
- `id` `UUID PRIMARY KEY DEFAULT gen_random_uuid()`
- `user_id` `UUID NULL REFERENCES users(id) ON DELETE SET NULL`
- `event` `VARCHAR(64) NOT NULL` (`signup`, `login`, `login_failed`, `refresh_replay`, `verify_email`, `resend_verification`, `forgot_password`, `reset_password`, `logout`, `profile_update`, `capture_preview`, `capture_confirm`, `capture_delete`, `extension_token_created`, `extension_token_revoked`, `account_deleted`)
- `meta_json` `JSONB NOT NULL DEFAULT '{}'::jsonb` (IDs/counts only, never PII or pasted text)
- `created_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
- Indexes: `ix_audit_events_user_created (user_id, created_at DESC)`, `ix_audit_events_event (event, created_at DESC)`, `ix_audit_events_user_event_created (user_id, event, created_at)` *(`0014_p2_m2_student_capture`)*

### `extension_tokens` (`0015_p2_m3_extension_tokens`)
- `id` `UUID PRIMARY KEY DEFAULT gen_random_uuid()`
- `user_id` `UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE`
- `name` `VARCHAR(80) NOT NULL DEFAULT 'Chrome Extension'`
- `token_prefix` `VARCHAR(16) NOT NULL` *(non-secret display prefix `gsw_ext_...`)*
- `token_hash` `VARCHAR(64) NOT NULL` *(SHA-256 hex digest; unique index `uq_extension_tokens_hash`)*
- `scopes` `TEXT[] NOT NULL DEFAULT '{capture:write}'::text[]` (`ck_extension_tokens_scopes`: `CHECK (cardinality(scopes) >= 1 AND scopes <@ ARRAY['capture:write']::text[])`)
- `expires_at` `TIMESTAMPTZ NOT NULL`
- `last_used_at` `TIMESTAMPTZ NULL`
- `revoked_at` `TIMESTAMPTZ NULL`
- `created_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
- Indexes: `uq_extension_tokens_hash` (`UNIQUE` on `token_hash`), `ix_extension_tokens_user_active (user_id, revoked_at, expires_at)`

---

## Milestone M2 Resumes Table (`0003_resumes_table`)

### `resumes`
- `id` `UUID PRIMARY KEY DEFAULT gen_random_uuid()`
- `user_id` `UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE`
- `original_filename` `VARCHAR(255) NOT NULL` (sanitized basename for display only)
- `mime_type` `VARCHAR(128) NOT NULL` (normalized from validated extension/magic bytes)
- `storage_key` `VARCHAR(255) NOT NULL UNIQUE` (`resumes/<uuid4>.pdf|docx`, never user filename)
- `file_sha256` `VARCHAR(64) NOT NULL`
- `size_bytes` `INTEGER NOT NULL CHECK (size_bytes > 0)`
- `extracted_text` `TEXT NULL` (Verhoeff-validated Aadhaar, 16-digit VID, PAN, and keyword-anchored Passport masked before write; accepted HTTP/HTTPS labels may include inline `(url)` context; capped at `MAX_EXTRACTED_CHARS`)
- `extracted_links` `JSONB NULL` *(array of `{"url": str, "label": str | null, "is_contact": bool}` — `0004_resumes_extracted_links`; `http`/`https` only, `<= 300` chars each, max `30` unique links in order; LinkedIn/personal-site/social links tagged `is_contact=true` and excluded alongside `mailto:` from matching/ranking prompts; never logged)*
- `extraction_method` `VARCHAR(32) NULL CHECK (extraction_method IN ('pdfplumber', 'docx', 'multimodal'))`
- `status` `VARCHAR(32) NOT NULL DEFAULT 'uploaded' CHECK (status IN ('uploaded', 'parsing', 'parsed', 'needs_review', 'confirmed', 'failed'))`
- `error_code` `VARCHAR(64) NULL` (`RESUME_ENCRYPTED`, `RESUME_CORRUPT`, `RESUME_SCANNED_NEEDS_OCR`, `RESUME_TOO_LITTLE_TEXT`, `RESUME_TOO_MANY_PAGES`, `RESUME_EXTRACTION_TIMEOUT`, `RESUME_INTERRUPTED`, `RESUME_EXTRACT_ERROR`)
- `error_message` `TEXT NULL`
- `parse_generation_id` `UUID NULL` *(new nonce stamped at upload / `reparse` queue for idempotent M3 profile generation)*
- `version_number` `INTEGER NOT NULL DEFAULT 1 CHECK (version_number >= 1)`
- `is_active` `BOOLEAN NOT NULL DEFAULT FALSE` *(transitions to `TRUE` only after extraction succeeds, atomically deactivating any prior active resume for that user)*
- `uploaded_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
- `updated_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
- Unique indexes / constraints:
  - `uq_resumes_user_sha256` on `(user_id, file_sha256)`
  - `uq_resumes_user_version` on `(user_id, version_number)`
  - Partial unique index `uq_resumes_one_active_per_user` on `(user_id) WHERE is_active = TRUE`
  - Query index `ix_resumes_user_uploaded` on `(user_id, uploaded_at)` *(queries apply explicit `ORDER BY uploaded_at DESC, version_number DESC`)*

---

## Milestone M3 Profile, Taxonomy & Telemetry Tables (`0005_profiles_skills_llm_calls`)

### `skills`
- `id` `UUID PRIMARY KEY DEFAULT gen_random_uuid()`
- `canonical_name` `VARCHAR(128) NOT NULL UNIQUE`
- `category` `VARCHAR(32) NOT NULL CHECK (category IN ('language', 'framework', 'database', 'tool', 'cloud', 'concept', 'soft_skill', 'other'))`
- `aliases` `TEXT[] NOT NULL DEFAULT '{}'::text[]` *(GIN index `ix_skills_aliases_gin`)*
- `created_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`

### `profiles`
- `id` `UUID PRIMARY KEY DEFAULT gen_random_uuid()`
- `user_id` `UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE`
- `resume_id` `UUID NOT NULL REFERENCES resumes(id) ON DELETE RESTRICT` *(protects confirmed profiles; `DELETE /api/v1/resumes/{id}` returns `409 RESUME_HAS_CONFIRMED_PROFILE` when a confirmed profile references it, or removes unconfirmed drafts first; M9 `DELETE /api/v1/me` must delete `profiles` before `resumes`/`users`)*
- `version_number` `INTEGER NOT NULL CHECK (version_number >= 1)` *(monotonically allocated per user under `pg_advisory_xact_lock('profile:<user_id>')`)*
- `generation_key` `VARCHAR(128) NOT NULL` *(idempotency key `{resume_id}:{parse_generation_id}:{prompt_version}:{model}`)*
- `profile_json` `JSONB NOT NULL` *(validated `ResumeProfile`; zero forbidden personal fields)*
- `profile_text` `TEXT NOT NULL` *(compact non-contact summary/skills/roles/projects used for embeddings and matching; omits `contact` and `is_contact` links)*
- `embedding` `vector(1536) NULL` *(L2-normalized `gemini-embedding-001` vector when permitted by `GEMINI_TIER`)*
- `embedding_model` `VARCHAR(64) NULL`
- `embedding_dim` `INTEGER NULL CHECK (embedding_dim IS NULL OR embedding_dim > 0)`
- `confirmed_by_user` `BOOLEAN NOT NULL DEFAULT FALSE` *(M3 drafts always start `FALSE` + `is_active=FALSE`; M4 confirm activates atomically)*
- `confirmed_at` `TIMESTAMPTZ NULL`
- `is_active` `BOOLEAN NOT NULL DEFAULT FALSE`
- `created_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
- `updated_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
- Indexes / Constraints:
  - `ck_profiles_active_requires_confirmed`: `CHECK (NOT is_active OR confirmed_by_user)` (enforces at PostgreSQL level that an unconfirmed draft can never be active)
  - `uq_profiles_user_version` on `(user_id, version_number)`
  - `uq_profiles_user_generation_key` on `(user_id, generation_key)`
  - Partial unique `uq_profiles_one_active_per_user` on `(user_id) WHERE is_active = TRUE`
  - `ix_profiles_user_created` on `(user_id, created_at)`
  - `ix_profiles_resume_id` on `(resume_id)`
  - HNSW `ix_profiles_embedding_hnsw` `USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64)`
- **Draft vs Active API Retrieval for M4:**
  - `GET /api/v1/profile`: returns the active confirmed profile when present, or the newest draft if no active profile exists yet (never hides confirmed matching data).
  - `GET /api/v1/profile/draft`: returns the authenticated user's newest pending unconfirmed draft (`confirmed_by_user = FALSE`, `is_active = FALSE`, strictly newer than active if active exists) without activating it (`404 PROFILE_DRAFT_NOT_FOUND` if none exists).
  - `GET /api/v1/profile/state`: returns `{ "active": ProfilePublic | null, "draft": ProfilePublic | null }` distinctly for M4 review UI without modifying confirmation state.
  - `ProfileRepository.activate_confirmed_profile(user_id, profile_id)` (repository primitive ready for M4): atomically deactivates prior active rows and activates a confirmed profile under `pg_advisory_xact_lock('profile:<user_id>')`, rejecting unconfirmed profiles (`409 PROFILE_UNCONFIRMED`).

### `profile_skills`
- `id` `UUID PRIMARY KEY DEFAULT gen_random_uuid()`
- `profile_id` `UUID NOT NULL REFERENCES profiles(id) ON DELETE CASCADE`
- `skill_id` `UUID NULL REFERENCES skills(id) ON DELETE SET NULL` *(nullable for unknown/unmapped skills)*
- `raw_name` `VARCHAR(128) NOT NULL`
- `normalized_name` `VARCHAR(128) NULL`
- `category` `VARCHAR(32) NOT NULL`
- `evidence` `VARCHAR(200) NOT NULL` *(exact <=200-char verified resume snippet, or `"Added by candidate during profile review"` for student-added skills)*
- `source` `VARCHAR(16) NOT NULL CHECK (source IN ('explicit', 'inferred'))`
- `confidence` `DOUBLE PRECISION NOT NULL CHECK (confidence >= 0.0 AND confidence <= 1.0)`
- `user_confirmed` `BOOLEAN NOT NULL DEFAULT FALSE` *(denotes that the student individually accepted, edited, or added this specific skill during M4 review; `POST /profile/confirm` never blanket-sets it across unreviewed skills)*
- `created_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
- Indexes: `ix_profile_skills_profile (profile_id)`, `ix_profile_skills_skill (skill_id)`

---

## Milestone M4 Preferences Table (`0007_preferences_table`)

### `preferences`
- `id` `UUID PRIMARY KEY DEFAULT gen_random_uuid()`
- `user_id` `UUID NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE`
- `opportunity_types` `TEXT[] NOT NULL DEFAULT '{internship,job}'::text[]` (`CHECK (cardinality(opportunity_types) >= 1 AND opportunity_types <@ ARRAY['internship', 'job']::text[])`)
- `desired_roles` `TEXT[] NOT NULL DEFAULT '{}'::text[]`
- `locations` `TEXT[] NOT NULL DEFAULT '{}'::text[]` *(canonicalized city names via `normalize_city_list`, e.g. `Bangalore -> Bengaluru`)*
- `remote_ok` `BOOLEAN NOT NULL DEFAULT TRUE`
- `min_stipend_inr` `INTEGER NULL CHECK (min_stipend_inr IS NULL OR min_stipend_inr >= 0)`
- `min_salary_inr` `INTEGER NULL CHECK (min_salary_inr IS NULL OR min_salary_inr >= 0)`
- `graduation_year` `INTEGER NULL CHECK (graduation_year IS NULL OR (graduation_year >= 2000 AND graduation_year <= 2045))`
- `notification_channels` `TEXT[] NOT NULL DEFAULT '{inapp,email}'::text[]` (`CHECK (notification_channels <@ ARRAY['inapp', 'email']::text[])`)
- `digest_time_local` `TIME NOT NULL DEFAULT '08:00:00'::time`
- `deadline_reminder_days` `INTEGER[] NOT NULL DEFAULT '{3,1}'::integer[]` (`CHECK (deadline_reminder_days <@ ARRAY[1, 2, 3, 5, 7]::integer[])`)
- `quiet_hours_start` `TIME NULL`
- `quiet_hours_end` `TIME NULL` (`CHECK ((quiet_hours_start IS NULL) = (quiet_hours_end IS NULL))`)
- `created_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
- `updated_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`

### `llm_calls`
- `id` `UUID PRIMARY KEY DEFAULT gen_random_uuid()`
- `purpose` `VARCHAR(64) NOT NULL`
- `provider` `VARCHAR(32) NOT NULL`
- `model` `VARCHAR(96) NOT NULL`
- `prompt_version` `VARCHAR(32) NOT NULL`
- `input_tokens` `INTEGER NOT NULL DEFAULT 0`
- `output_tokens` `INTEGER NOT NULL DEFAULT 0`
- `latency_ms` `INTEGER NOT NULL DEFAULT 0`
- `estimated_cost_usd` `NUMERIC(10, 6) NOT NULL DEFAULT 0`
- `success` `BOOLEAN NOT NULL`
- `error_type` `VARCHAR(64) NULL`
- `created_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
- Indexes: `ix_llm_calls_created (created_at)`, `ix_llm_calls_purpose_created (purpose, created_at)`, `ix_llm_calls_provider_created (provider, created_at)`

### `llm_daily_budgets` (`0006_llm_daily_budgets`)
- `utc_day` `DATE NOT NULL` *(composite PK with `provider`)*
- `provider` `VARCHAR(32) NOT NULL`
- `reserved_usd` `NUMERIC(12, 6) NOT NULL DEFAULT 0 CHECK (reserved_usd >= 0)` *(sum of live in-flight reservations locked with `SELECT ... FOR UPDATE` across workers)*
- `spent_usd` `NUMERIC(12, 6) NOT NULL DEFAULT 0 CHECK (spent_usd >= 0)` *(settled actual provider spend)*
- `updated_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`

### `llm_budget_reservations` (`0006_llm_daily_budgets`)
- `id` `UUID PRIMARY KEY DEFAULT gen_random_uuid()`
- `utc_day` `DATE NOT NULL`
- `provider` `VARCHAR(32) NOT NULL`
- `reserved_usd` `NUMERIC(12, 6) NOT NULL CHECK (reserved_usd >= 0)`
- `actual_usd` `NUMERIC(12, 6) NULL CHECK (actual_usd IS NULL OR actual_usd >= 0)`
- `status` `VARCHAR(16) NOT NULL CHECK (status IN ('reserved', 'settled', 'released'))`
- `created_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
- `settled_at` `TIMESTAMPTZ NULL`
- `expires_at` `TIMESTAMPTZ NOT NULL` *(leases older than TTL are automatically released back into headroom on subsequent `reserve` calls)*
- Index: `ix_llm_budget_reservations_day_prov_status (utc_day, provider, status, expires_at)`

---

## Milestone M5 Job Ingestion, P2-M1 Source Policy & P2-M2 Student Capture Tables (`0008_jobs_ingestion`, `0013_p2_m1_source_policy_origin`, `0014_p2_m2_student_capture`)

### `job_sources`
*(One row per board/feed/capture channel, e.g. `greenhouse:stripe`, `lever:paytm`, `adzuna_in`, `manual_csv`, `user_capture`; `kind` identifies the adapter/channel.)*
- `id` `UUID PRIMARY KEY DEFAULT gen_random_uuid()`
- `name` `VARCHAR(128) NOT NULL UNIQUE`
- `kind` `VARCHAR(32) NOT NULL CHECK (kind IN ('adzuna', 'greenhouse', 'lever', 'manual_csv', 'user_capture'))` *(`'user_capture'` added in `0013`; never scheduled/stale-swept)*
- `base_url` `VARCHAR(500) NOT NULL`
- `enabled` `BOOLEAN NOT NULL DEFAULT TRUE`
- `last_success_at` `TIMESTAMPTZ NULL`
- `last_error` `TEXT NULL` *(credential-redacted)*
- `config_json` `JSONB NOT NULL DEFAULT '{}'::jsonb` *(per-source `stale_days`, geo/seniority filter overrides, query/board params)*
- `purged_at` `TIMESTAMPTZ NULL` *(set when `purge-source` runs; keeps `enabled=FALSE` across config syncs until explicitly re-enabled via `enable-source`)*
- `consecutive_drop_count` `INTEGER NOT NULL DEFAULT 0 CHECK (consecutive_drop_count >= 0)` *(counts consecutive >50% drops prior to stale sweep recovery)*
- `created_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
- `updated_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
- Index: `ix_job_sources_kind_enabled (kind, enabled)`

### `jobs`
- `id` `UUID PRIMARY KEY DEFAULT gen_random_uuid()`
- `source_id` `UUID NOT NULL REFERENCES job_sources(id) ON DELETE RESTRICT`
- `external_id` `VARCHAR(255) NOT NULL` *(stringified provider ID, or SHA-256 of `company|title|apply_url` when blank in `manual_csv`)*
- `canonical_key` `VARCHAR(64) NOT NULL` *(SHA-256 hex of normalized `company|opportunity_type|title|location|country`; plain non-unique index for cross-source dedupe only)*
- `title` `VARCHAR(300) NOT NULL`
- `company` `VARCHAR(200) NOT NULL`
- `location` `VARCHAR(120) NULL` *(canonical Indian city via `app.core.locations`, or `NULL` for region/remote-only)*
- `location_raw` `VARCHAR(255) NOT NULL DEFAULT ''`
- `country` `VARCHAR(80) NULL`
- `is_remote` `BOOLEAN NOT NULL DEFAULT FALSE`
- `opportunity_type` `VARCHAR(16) NOT NULL CHECK (opportunity_type IN ('internship', 'job'))`
- `description_text` `TEXT NOT NULL` *(safely HTML-stripped plain text, cleanly capped at `JOB_MAX_DESCRIPTION_CHARS`)*
- `description_truncated` `BOOLEAN NOT NULL DEFAULT FALSE` *(`0009_jobs_m5_review_fixes`)*
- `apply_url` `VARCHAR(1000) NULL` *(`http`/`https` SSRF-validated across all sources; nullable as of `0014_p2_m2_student_capture` for student-captured postings without a link)*
- `source_attribution` `VARCHAR(255) NULL` *(legacy attribution field, e.g. `"Jobs by Adzuna"`)*
- `origin` `VARCHAR(32) NOT NULL DEFAULT 'official_api' CHECK (origin IN ('official_api', 'user_capture', 'manual_csv'))` *(`0013_p2_m1_source_policy_origin`)*
- `source_label` `VARCHAR(120) NULL` *(`0013_p2_m1_source_policy_origin`; UI attribution for Adzuna and `user_capture` platforms such as `"Source: Unstop"` or `"Added by you"`)*
- `visibility` `VARCHAR(16) NOT NULL DEFAULT 'shared'` (`ck_jobs_visibility`: `CHECK (visibility IN ('shared', 'private'))`, *`0014_p2_m2_student_capture`*)
- `owner_user_id` `UUID NULL REFERENCES users(id) ON DELETE CASCADE` (`ck_jobs_private_owner`: `CHECK (visibility <> 'private' OR owner_user_id IS NOT NULL)`, *`0014_p2_m2_student_capture`*)
- `posted_at` `TIMESTAMPTZ NULL` *(strictly original publish date; never Greenhouse `updated_at`)*
- `deadline` `DATE NULL`
- `deadline_source` `VARCHAR(16) NOT NULL DEFAULT 'none' CHECK (deadline_source IN ('source_field', 'llm_extracted', 'user_provided', 'none'))` *(`'user_provided'` added in `0014_p2_m2_student_capture`)*
- `deadline_confidence` `DOUBLE PRECISION NULL CHECK (deadline_confidence IS NULL OR (deadline_confidence >= 0.0 AND deadline_confidence <= 1.0))`
- `stipend_min` `INTEGER NULL CHECK (stipend_min IS NULL OR stipend_min >= 0)`
- `stipend_max` `INTEGER NULL CHECK (stipend_max IS NULL OR stipend_max >= 0)`
- `salary_min` `INTEGER NULL CHECK (salary_min IS NULL OR salary_min >= 0)`
- `salary_max` `INTEGER NULL CHECK (salary_max IS NULL OR salary_max >= 0)`
- `currency` `VARCHAR(8) NULL`
- `compensation_period` `VARCHAR(16) NOT NULL DEFAULT 'unknown' CHECK (compensation_period IN ('monthly', 'annual', 'hourly', 'unknown'))`
- `is_estimated` `BOOLEAN NOT NULL DEFAULT FALSE` *(e.g. Adzuna `salary_is_predicted`)*
- `required_skills` `TEXT[] NOT NULL DEFAULT '{}'::text[]` *(populated in M6)*
- `preferred_skills` `TEXT[] NOT NULL DEFAULT '{}'::text[]` *(`0010_jobs_enrichment`)*
- `eligibility_json` `JSONB NOT NULL DEFAULT '{}'::jsonb` *(populated in M6)*
- `raw_json` `JSONB NOT NULL DEFAULT '{}'::jsonb` *(body stripped, credential-redacted, capped `<= 16 KB`)*
- `content_hash` `VARCHAR(64) NOT NULL` *(SHA-256 of normalized meaningful fields; excludes volatile timestamps)*
- `enrichment_content_hash` `VARCHAR(64) NULL` *(`0010_jobs_enrichment`; tracks hash at last clean enrichment)*
- `enriched_at` `TIMESTAMPTZ NULL` *(`0010_jobs_enrichment`)*
- `enrichment_model` `VARCHAR(96) NULL` *(`0010_jobs_enrichment`)*
- `enrichment_prompt_version` `VARCHAR(32) NULL` *(`0010_jobs_enrichment`)*
- `enrichment_attempts` `INTEGER NOT NULL DEFAULT 0 CHECK (enrichment_attempts >= 0)` *(`0010_jobs_enrichment`; max 3 before manual/content-change reset)*
- `enrichment_error` `TEXT NULL` *(`0010_jobs_enrichment`; credential-redacted last failure)*
- `embedding` `vector(384) NULL` *(local `BAAI/bge-small-en-v1.5` since `0016`; pre-`0016` Gemini vectors archived in `embedding_legacy_1536`)*
- `embedding_model` `VARCHAR(96) NULL`
- `embedding_content_hash` `VARCHAR(64) NULL` *(`0010_jobs_enrichment`)*
- `embedding_dim` `INTEGER NULL CHECK (embedding_dim IS NULL OR embedding_dim > 0)` *(`0010_jobs_enrichment`)*
- `first_seen_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
- `last_seen_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
- `is_active` `BOOLEAN NOT NULL DEFAULT TRUE`
- `deactivation_reason` `VARCHAR(32) NULL CHECK (deactivation_reason IS NULL OR deactivation_reason IN ('stale', 'expired', 'superseded'))`
- `created_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
- `updated_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
- Constraints & Indexes:
  - `uq_jobs_source_external` `UNIQUE (source_id, external_id)`
  - `ck_jobs_active_no_deactivation_reason` `CHECK (NOT is_active OR deactivation_reason IS NULL)`
  - `ix_jobs_canonical_key` on `(canonical_key)` *(non-unique)*
  - `ix_jobs_deadline` on `(deadline)`
  - `ix_jobs_active_last_seen` on `(is_active, last_seen_at)`
  - `ix_jobs_active_enrichment` on `(is_active, enrichment_content_hash, enrichment_attempts)` *(`0010_jobs_enrichment`)*
  - `ix_jobs_visibility_active` on `(visibility, is_active)` *(`0014_p2_m2_student_capture`)*
  - `ix_jobs_owner_active` partial index on `(owner_user_id, is_active) WHERE owner_user_id IS NOT NULL` *(`0014_p2_m2_student_capture`)*
  - HNSW `ix_jobs_embedding_hnsw` `USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64)`
- *Planned M7/M8 FK compatibility:* `matches.job_id` and `user_job_status.job_id` will reference `jobs(id) ON DELETE CASCADE`, and `notifications.job_id` `ON DELETE SET NULL`, enabling clean `purge-source` cleanup.

### `pipeline_runs`
- `id` `UUID PRIMARY KEY DEFAULT gen_random_uuid()`
- `kind` `VARCHAR(32) NOT NULL` *(e.g. `'ingest'`)*
- `started_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
- `finished_at` `TIMESTAMPTZ NULL`
- `status` `VARCHAR(32) NOT NULL CHECK (status IN ('running', 'success', 'partial_success', 'failed', 'skipped_locked'))`
- `stats_json` `JSONB NOT NULL DEFAULT '{}'::jsonb` *(per-source fetched/filtered/inserted/updated/unchanged/deduped/deactivated/errors/warnings; credential-redacted)*
- `created_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
- Index: `ix_pipeline_runs_kind_started (kind, started_at DESC)`

### `match_runs` (`0011_m7_matching_tables`)
- `id` `UUID PRIMARY KEY DEFAULT gen_random_uuid()`
- `user_id` `UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE`
- `profile_id` `UUID NULL REFERENCES profiles(id) ON DELETE CASCADE`
- `trigger` `VARCHAR(32) NOT NULL CHECK (trigger IN ('manual_refresh', 'profile_confirm', 'daily_cron', 'cli', 'eval'))`
- `status` `VARCHAR(32) NOT NULL CHECK (status IN ('queued', 'running', 'success', 'partial_success', 'failed', 'skipped_locked'))`
- `total_candidates` `INTEGER NOT NULL DEFAULT 0`
- `passed_filter` `INTEGER NOT NULL DEFAULT 0`
- `unembedded_isolated_count` `INTEGER NOT NULL DEFAULT 0`
- `reranked_count` `INTEGER NOT NULL DEFAULT 0`
- `llm_tokens_used` `INTEGER NOT NULL DEFAULT 0`
- `llm_unavailable_reason` `VARCHAR(160) NULL`
- `error_code` `VARCHAR(64) NULL` *(e.g. `MATCH_RUN_INTERRUPTED` recovered on startup)*
- `error_message` `TEXT NULL`
- `started_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`, `finished_at` `TIMESTAMPTZ NULL`
- `created_at` / `updated_at` `TIMESTAMPTZ`
- Indexes: `ix_match_runs_user_started (user_id, started_at)`, `ix_match_runs_status_started (status, started_at)`

### `matches` (`0011_m7_matching_tables`)
- `id` `UUID PRIMARY KEY DEFAULT gen_random_uuid()`
- `user_id` `UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE`
- `profile_id` `UUID NOT NULL REFERENCES profiles(id) ON DELETE CASCADE`
- `job_id` `UUID NOT NULL REFERENCES jobs(id) ON DELETE CASCADE`
- `run_id` `UUID NULL REFERENCES match_runs(id) ON DELETE SET NULL`
- `skill_overlap_score` `DOUBLE PRECISION NOT NULL CHECK (0..100)`
- `semantic_score` `DOUBLE PRECISION NULL CHECK (NULL OR 0..100)`
- `candidate_score` `DOUBLE PRECISION NOT NULL CHECK (0..100)`
- `llm_fit_score` `DOUBLE PRECISION NULL CHECK (NULL OR 0..100)`
- `final_score` `DOUBLE PRECISION NOT NULL CHECK (0..100)`
- `llm_reranked` `BOOLEAN NOT NULL DEFAULT FALSE`
- `llm_unavailable_reason` `VARCHAR(160) NULL`
- `matched_skills` `TEXT[] NOT NULL DEFAULT '{}'`
- `missing_skills` `TEXT[] NOT NULL DEFAULT '{}'`
- `reasons` `TEXT[] NOT NULL DEFAULT '{}'`
- `red_flags` `TEXT[] NOT NULL DEFAULT '{}'`
- `priority` `VARCHAR(16) NOT NULL CHECK (priority IN ('apply_soon', 'good_fit', 'ok'))`
- `rerank_cache_key` `VARCHAR(255) NULL`
- `rerank_provider` `VARCHAR(32) NULL`, `rerank_model` `VARCHAR(96) NULL`
- `created_at` / `updated_at` `TIMESTAMPTZ`
- Constraints & Indexes: `uq_matches_profile_job UNIQUE (profile_id, job_id)`, `ix_matches_user_profile_rank`, `ix_matches_job_id`, `ix_matches_cache_key`

### `user_job_status` (`0011_m7_matching_tables`)
- `user_id` `UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE`
- `job_id` `UUID NOT NULL REFERENCES jobs(id) ON DELETE CASCADE`
- `status` `VARCHAR(16) NOT NULL DEFAULT 'new' CHECK (status IN ('new', 'saved', 'dismissed', 'applied'))`
- `created_at` / `updated_at` `TIMESTAMPTZ`
- Primary Key: `(user_id, job_id)`
- Index: `ix_user_job_status_user_state_updated (user_id, status, updated_at)`

---

## Milestone M8 Notifications & Baseline Schema (`0012_m8_notifications_table`)

### `users` *(column extension in `0012`)*
- `notification_baseline_at` `TIMESTAMPTZ NULL` *(set on a user's first notification evaluation run to suppress historical pre-M8 match email floods; matches created `<= notification_baseline_at` do not emit `new_strong_match` alerts)*

### `notifications` (`0012_m8_notifications_table`)
- `id` `UUID PRIMARY KEY DEFAULT gen_random_uuid()`
- `user_id` `UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE`
- `job_id` `UUID NULL REFERENCES jobs(id) ON DELETE SET NULL` *(nullable for `daily_digest`, preserved across `purge-source` cleanup per `ADR-029`)*
- `kind` `VARCHAR(32) NOT NULL CHECK (kind IN ('new_strong_match', 'deadline_reminder', 'daily_digest', 'saved_nudge'))`
- `channel` `VARCHAR(16) NOT NULL CHECK (channel IN ('inapp', 'email'))`
- `dedupe_key` `VARCHAR(255) NOT NULL`
- `payload_json` `JSONB NOT NULL DEFAULT '{}'::jsonb` *(escaped non-PII summary fields: title, company, opportunity_type, location/remote, final_score, priority, matched_skills, concise reasons, verified deadline date, safe `apply_url`, or bounded digest items)*
- `status` `VARCHAR(16) NOT NULL CHECK (status IN ('pending', 'sent', 'failed', 'skipped'))`
- `attempts` `INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0)`
- `scheduled_for` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
- `next_retry_at` `TIMESTAMPTZ NULL`
- `sent_at` `TIMESTAMPTZ NULL`
- `error` `TEXT NULL` *(credential-redacted error type/message; zero PII)*
- `read_at` `TIMESTAMPTZ NULL`
- `created_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
- `updated_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
- Constraints & Indexes:
  - `uq_notifications_dedupe_key` `UNIQUE (dedupe_key)`
  - `ix_notifications_user_inapp` on `(user_id, channel, created_at DESC)`
  - `ix_notifications_user_unread` partial index on `(user_id, read_at) WHERE channel = 'inapp' AND status = 'sent'`
  - `ix_notifications_pending_due` partial index on `(status, scheduled_for, next_retry_at) WHERE status = 'pending'`

---

## Milestone P2-M4a / P2-M4b Local Vector Migration & Apply Kit Schema (`0016`–`0017`)

### `0016_p2_m4_local_embedding_dim` (`jobs` & `profiles`)
- Migrates active `embedding` column on both `jobs` and `profiles` from `VECTOR(1536)` to `VECTOR(384)` (`BAAI/bge-small-en-v1.5`, MIT) with recreated `HNSW (m=16, ef_construction=64, vector_cosine_ops)` indexes.
- Archives pre-migration `1536`-d Gemini vectors in unindexed `embedding_legacy_1536` + legacy metadata (`embedding_legacy_model`, `embedding_legacy_dim`, `embedding_legacy_content_hash`) so `alembic downgrade` restores `1536`-d vectors without API re-calls.

### `application_answers` (`0017_p2_m4b_apply_kit`)
- `id` `UUID PRIMARY KEY DEFAULT gen_random_uuid()`
- `user_id` `UUID NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE`
- Encrypted sensitive columns (AES-256-GCM `v1:<b64>`, AAD `user:<user_id>:field:<name>`): `phone_encrypted TEXT NULL`, `mailing_address_encrypted TEXT NULL`, `custom_answers_encrypted TEXT NULL` *(bounded up to 30 reusable Q&A objects; **never** sent to any LLM or embedding model)*
- Canonical non-DPDP-forbidden fields: `city VARCHAR(120)`, `postal_code VARCHAR(16)`, `work_authorization VARCHAR(64)` (`india_authorized | requires_sponsorship | other_note`), `work_authorization_note VARCHAR(200)`, `notice_period_days INTEGER CHECK (0..365)`, `earliest_join_date DATE`, `willing_to_relocate BOOLEAN`, `cgpa_scale_10 NUMERIC(4,2) CHECK (0..10)`, `linkedin_url`, `github_url`, `portfolio_url`
- Consent & timestamps: `consent_version VARCHAR(64)`, `consent_at TIMESTAMPTZ`, `last_confirmed_at TIMESTAMPTZ`, `created_at`, `updated_at`

### `applications` (`0017_p2_m4b_apply_kit`)
- `id` `UUID PRIMARY KEY`, `user_id` `UUID REFERENCES users(id) ON DELETE CASCADE`, `job_id` `UUID REFERENCES jobs(id) ON DELETE CASCADE`, `UNIQUE (user_id, job_id)`
- `profile_id` / `resume_id` `UUID NULL ON DELETE SET NULL`, `status` (`draft | awaiting_approval | approved | submitted | confirmed | failed | cancelled`), `provider_kind` (`guided_form | automated_ats`), `target_apply_url TEXT NULL`, `answers_snapshot_json JSONB`, `approved_at`, `submitted_at`, `cancelled_at`

### `application_approval_logs` (`0017_p2_m4b_apply_kit`)
- `id` `UUID PRIMARY KEY`, `application_id` `UUID REFERENCES applications(id) ON DELETE CASCADE`, `user_id` `UUID REFERENCES users(id) ON DELETE CASCADE`
- `event_type VARCHAR(48) CHECK IN ('manual_applied_confirmation', 'manual_applied_undone', 'extension_autofill_confirmed', 'gmail_send_approved')`
- `profile_id` / `resume_id` `UUID NULL ON DELETE SET NULL`, `target_apply_url TEXT NULL`, `payload_hmac_sha256 VARCHAR(64)`, `explicit_consent_version VARCHAR(64)`, `note VARCHAR(300)`, `approved_at TIMESTAMPTZ DEFAULT NOW()`
- **Append-Only DB Guard:** `trg_application_approval_logs_append_only` (`BEFORE UPDATE OR DELETE`) rejects all `UPDATE`s and rejects `DELETE`s unless `trg_users_erasure_cascade` / `AccountRepository.delete_user_cascade` marks the transaction for `user_id` erasure.

---

## Milestone P2-M5 Extension Apply Kit Scopes & Token Budget Reservation (`0018_p2_m5_extension_apply`)

### `extension_tokens` *(scope constraint widened in `0018`)*
- `ck_extension_tokens_scopes` expands allowed scopes from `ARRAY['capture:write']` to `['capture:write', 'apply:read', 'apply:confirm']` (`scopes <@ ARRAY['capture:write', 'apply:read', 'apply:confirm']::varchar[] AND cardinality(scopes) >= 1`).
- Service-layer policy (`extension_token_service.py`): capture-only tokens default to `90` days; Apply Kit-enabled tokens (`apply:read` / `apply:confirm`) default to `30` days (optional `90`).

### `llm_daily_budgets` & `llm_budget_reservations` *(token ledger extension in `0018`)*
- `llm_daily_budgets`: adds `reserved_tokens INTEGER NOT NULL DEFAULT 0` and `spent_tokens INTEGER NOT NULL DEFAULT 0` (`>= 0`) for cross-worker atomic reservation/settlement on named feature token pools (starting with `groq:apply_match` capped at `15,000` TPD alongside global `groq`).
- `llm_budget_reservations`: adds `reserved_tokens INTEGER NOT NULL DEFAULT 0` and `actual_tokens INTEGER NULL` (`>= 0`).

---

## Milestone P2-M6a Email Draft & Dispatch Schema (`0019_p2_m6a_gmail_drafts`)

### `application_approval_logs` *(CHECK constraint widened in `0019`)*
- Expands `ck_app_approval_logs_event_type` to `('manual_applied_confirmation', 'manual_applied_undone', 'extension_autofill_confirmed', 'gmail_send_approved', 'gmail_send_succeeded', 'gmail_send_failed')` so draft approval stays distinct from actual send success/failure.

### `application_email_dispatches` (`0019_p2_m6a_gmail_drafts`)
- `id` `UUID PRIMARY KEY DEFAULT gen_random_uuid()`, `application_id` `UUID REFERENCES applications(id) ON DELETE CASCADE`, `user_id` `UUID REFERENCES users(id) ON DELETE CASCADE`, `job_id` `UUID REFERENCES jobs(id) ON DELETE CASCADE`, `UNIQUE (user_id, job_id)`
- Normalized recipient & safety metadata: `recipient_email_norm VARCHAR(320)`, `recipient_domain VARCHAR(255)`, `recipient_source VARCHAR(24)` (`apply_url_mailto | manual_typed`), `recipient_unverified BOOLEAN DEFAULT TRUE`
- Frozen payload & attachment integrity: `subject VARCHAR(250)`, `body_text TEXT`, `payload_hmac_sha256 VARCHAR(64)`, `attachment_resume_id UUID NULL ON DELETE SET NULL`, `attachment_filename VARCHAR(255) NULL`, `attachment_sha256 VARCHAR(64) NULL`, `attachment_size_bytes INTEGER NULL`
- Delivery / ambiguous-state tracking (`P2-M6a`/`M6b`): `status VARCHAR(24)` (`prepared | approved | sending | sent | failed | unknown`), `gmail_message_id VARCHAR(128) NULL`, `gmail_thread_id VARCHAR(128) NULL`, `error_code VARCHAR(64) NULL`, `error_message VARCHAR(300) NULL`, `approved_at`, `send_started_at`, `sent_at`, `created_at`, `updated_at`
- Indexes: `uq_app_email_dispatches_user_job (user_id, job_id)`, `ix_app_email_dispatches_recipient_cooldown (user_id, recipient_email_norm, created_at)`


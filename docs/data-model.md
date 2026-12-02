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
- `event` `VARCHAR(64) NOT NULL` (`signup`, `login`, `login_failed`, `refresh_replay`, `verify_email`, `resend_verification`, `forgot_password`, `reset_password`, `logout`, `profile_update`)
- `meta_json` `JSONB NOT NULL DEFAULT '{}'::jsonb` (IDs/counts only, never PII)
- `created_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
- Indexes: `ix_audit_events_user_created (user_id, created_at DESC)`, `ix_audit_events_event (event, created_at DESC)`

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
- `version_number` `INTEGER NOT NULL DEFAULT 1 CHECK (version_number >= 1)`
- `is_active` `BOOLEAN NOT NULL DEFAULT FALSE` *(transitions to `TRUE` only after extraction succeeds, atomically deactivating any prior active resume for that user)*
- `uploaded_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
- `updated_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
- Unique indexes / constraints:
  - `uq_resumes_user_sha256` on `(user_id, file_sha256)`
  - `uq_resumes_user_version` on `(user_id, version_number)`
  - Partial unique index `uq_resumes_one_active_per_user` on `(user_id) WHERE is_active = TRUE`
  - Query index `ix_resumes_user_uploaded` on `(user_id, uploaded_at)` *(queries apply explicit `ORDER BY uploaded_at DESC, version_number DESC`)*

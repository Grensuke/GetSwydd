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

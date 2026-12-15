# Milestone P2-M4b Checkpoint — Local Vector Migration (`0016`), Encrypted Answers Store, Apply Kit Checklist & Append-Only Approval Logs (`0017`)

**Branch:** `p2/m4b-apply-kit` (branched from `main` `7fbf79a`, tagged `p2-m4a-approved`)  
**Status:** **APPROVED (`p2-m4b-approved`)** — Verified manually by Hero after testing; `P2-M4c` moved to deferred list; next milestone is `P2-M5` (Chrome extension 5b/5c autofill).  
**AI / LLM Usage in P2-M4b:** **Zero LLM calls** (all Apply Kit workflows, copy checklists, custom Q&A templates, and approval logs are 100% deterministic; `P2-M4c` AI free-text drafts are deferred).

---

## 1. What Was Built

### 1.1 Pre-0016 Database Backup & Lossless Vector Migration (`0016_p2_m4_local_embedding_dim`)
- **Pre-0016 Binary Backup (`pg_dump`):** Taken before `0016` was applied on dev PostgreSQL (`getswydd`), verified with `pg_restore --list` (`142` TOC entries), saved at gitignored path [getswydd_dev_pre_0016_20261215.dump](file:///c:/Users/STARK/Documents/GetSwydd/backend/storage/backups/getswydd_dev_pre_0016_20261215.dump) (`5,874,803` bytes).
- **Lossless Migration ([0016_p2_m4_local_embedding_dim.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/alembic/versions/0016_p2_m4_local_embedding_dim.py)):**
  - Archives existing `1536`-d Gemini vectors and metadata on `jobs` & `profiles` into non-indexed `embedding_legacy_1536`, `embedding_legacy_model`, `embedding_legacy_dim`, and `embedding_legacy_content_hash`.
  - Replaces `jobs.embedding` & `profiles.embedding` (`HNSW vector_cosine_ops`, `m=16, ef_construction=64`) with `Vector(384)` for `BAAI/bge-small-en-v1.5` (`MIT`, pinned SHA `aa8f8b060edb00e03bfdd08813a2949946c8ba55`).
  - `alembic downgrade` cleanly restores the archived `1536`-d vectors and metadata without Gemini API calls (proven by `test_alembic_0016_lossless_downgrade_preserves_legacy_1536_vectors`).
- **Config, Embedder Cache & Calibration:**
  - Updated [config.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/core/config.py), [local_embedder.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/llm/local_embedder.py) (thread-safe ONNX session reuse across batches), [job.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/db/models/job.py), [profile.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/db/models/profile.py), [profile_embedding_rebuild.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/services/profile_embedding_rebuild.py), and [rate_limit.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/llm/rate_limit.py) (`$0` cost).
  - Extended LOPO calibration grid in [match_eval.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/evals/match_eval.py) and locked **`MATCH_SEMANTIC_FLOOR=0.45`**, **`MATCH_SEMANTIC_CEIL=0.80`**.
  - Dev DB re-embedded locally (`0` LLM tokens): `514/795` eligible active jobs and `10/10` active profiles now carry `384`-d `BAAI/bge-small-en-v1.5` embeddings; `519` legacy Gemini vectors remain safely archived in `embedding_legacy_1536`.
  - Recorded **`ADR-049`** in [decisions.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/decisions.md).

### 1.2 Apply Kit Schema, Field-Level AES-256-GCM Encryption & Append-Only Audit Guard (`0017_p2_m4b_apply_kit`)
- **Crypto & Key Management ([crypto.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/core/crypto.py)):**
  - Added `cryptography` in [pyproject.toml](file:///c:/Users/STARK/Documents/GetSwydd/backend/pyproject.toml) / `uv.lock`.
  - `AES-256-GCM` AEAD (`v1:<b64(12B_nonce + ciphertext_and_tag)>`) with per-row/per-field associated data (`user:<user_id>:field:<field_name>`) protecting `phone_encrypted`, `mailing_address_encrypted`, and `custom_answers_encrypted`.
  - Supports multi-key rotation via `APPLICATION_DATA_ENCRYPTION_PREVIOUS_KEYS` and fails safely per field via `undecipherable_fields` without 500 crashes if an old key is lost.
  - Production guard `assert_application_encryption_configured()` fails closed when `APP_ENV=production` lacks a valid 256-bit `APPLICATION_DATA_ENCRYPTION_KEY`.
  - Keyed `HMAC-SHA256` (`compute_canonical_hmac_sha256`, never plain `SHA-256`) covering sensitive + approval fields into `payload_hmac_sha256`.
- **Database Tables & Trigger ([0017_p2_m4b_apply_kit.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/alembic/versions/0017_p2_m4b_apply_kit.py), [application.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/db/models/application.py)):**
  - `application_answers` (unique per user, non-DPDP-forbidden logistics + URLs + AES-256-GCM encrypted fields + `consent_version`/`consent_at`).
  - `applications` (per `(user_id, job_id)` state machine: `draft | awaiting_approval | approved | submitted | confirmed | failed | cancelled`, `guided_form` / `automated_ats`).
  - `application_approval_logs` (`event_type` CHECK including `manual_applied_confirmation` & `manual_applied_undone`, `payload_hmac_sha256`, `explicit_consent_version`, `note`).
  - PostgreSQL triggers `trg_application_approval_logs_append_only` and `trg_users_erasure_cascade` block all `UPDATE` and direct/accidental `DELETE` mutations (including `DELETE FROM applications` cascades) while allowing explicit user erasure (`DELETE /api/v1/me` and `DELETE FROM users`).

### 1.3 Zero-LLM Backend API, Account Export/Delete & Frontend UI
- **API & Service ([apply_kit_service.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/services/apply_kit_service.py), [apply_kit_repo.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/db/repositories/apply_kit_repo.py), [apply_kit.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/api/apply_kit.py), [apply_kit.py schemas](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/schemas/apply_kit.py)):**
  - `GET / PUT /api/v1/apply-answers`
  - `GET / PUT /api/v1/jobs/{job_id}/apply-kit` (scoped by `visible_jobs_filter(user_id)`; custom Q&A templates are never sent to any AI/embedding model)
  - `POST /api/v1/jobs/{job_id}/apply-kit/mark-applied` (records `approved` -> appends `manual_applied_confirmation` HMAC log -> sets `submitted` -> syncs `user_job_status='applied'`)
  - `POST /api/v1/jobs/{job_id}/apply-kit/undo-applied` (appends `manual_applied_undone` HMAC log without mutating prior logs -> reverts to `draft` -> syncs `user_job_status='saved'`)
  - `GET /api/v1/applications`
  - All Apply Kit endpoints strictly require cookie session + `X-Requested-With: GetSwydd` (rejecting Bearer `extension_tokens` with `401`) and emit `Cache-Control: no-store` via both route handlers and middleware ([main.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/main.py)).
- **Portability Export & Deletion ([account_repo.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/db/repositories/account_repo.py), [account_service.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/services/account_service.py), [me.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/api/me.py)):**
  - `GET /api/v1/me/export` includes `application_answers`, `applications`, and `application_approval_logs`.
  - `DELETE /api/v1/me` deletes all Apply Kit rows safely within the erasure-authorized DB transaction.
- **Consent v3 & Frontend UI:**
  - Upgraded active consent version to **`2026-12-15-v3`** (Groq ZDR enabled, local BGE-small embeddings, free Gemini blocked, encrypted zero-AI Apply Kit details) across [config.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/core/config.py), [signup/page.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(auth)/signup/page.tsx), [privacy/page.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(marketing)/privacy/page.tsx), [privacy.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/privacy.md), and [data-model.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/data-model.md).
  - Regenerated typed client types in [api.d.ts](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/types/api.d.ts) and [api-client.ts](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/lib/api-client.ts).
  - Built `<ApplicationAnswersCard />` ([application-answers-card.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/application-answers-card.tsx)) on `/settings#application-answers` ([settings/page.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(app)/settings/page.tsx)) and `<ApplyKitPanel />` ([apply-kit-panel.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/apply-kit-panel.tsx)) on `/jobs/[id]#apply-kit` ([job-detail-view.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/job-detail-view.tsx)), supporting nullable `apply_url`, one-click copy buttons, confirmation review, `"Mark as applied"`, `"Undo mark as applied"`, and append-only approval log timeline.

---

## 2. Quick Answers to Hero's Questions

1. **What is the "sparse cap" giving the Rubrik job `50.0`?**  
   In [scoring.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/matching/scoring.py#L22-L403), `is_sparse_job_listing(job, settings)` matches listings where `looks_truncated` is `True` (`description_truncated` OR trailing `...`/`…` OR `"adzuna"` in `source_attribution`), `len(description_text) <= 550` (`match_sparse_job_min_chars`), and extracted skill count `< 3` (`match_sparse_job_min_skills`). When `True`, `candidate_score` is capped at **`match_sparse_job_max_score = 50.0`** ([config.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/core/config.py#L189)) — intentionally below `strong_match_threshold = 55` from M9 so short Adzuna snippets cannot inflate into `good_fit` or trigger `new_strong_match` emails.
2. **Is the `+150 MB` RSS for `nomic` real?**  
   **Yes.** Two factors explain why `+150.6 MB` differs from the `500–900 MB` estimate in `P2-M4-plan.md`:
   - The plan estimated the unquantized FP32 ONNX graph (`~520 MB`), whereas we benchmarked **`nomic-ai/nomic-embed-text-v1.5-Q`** (`onnx/model_quantized.onnx` INT8, **`131.84 MB` on disk**).
   - Both models ran inside the same Python process after BGE-small had already initialized shared `onnxruntime` DLLs/arenas (`rss_before_mb = 239.0` / `395.4 MB`), so Nomic-Q added `+145.5` to `+150.6 MB` incrementally, bringing total process WorkingSet to **`389.6–540.9 MB`**.

---

## 3. Verification Executed (Actual Final Results)

### Backend Linting, Types, Unit & Postgres Integration Tests, Evals
- `.\.venv\Scripts\python.exe -m ruff check app tests evals`: **`All checks passed!`**
- `.\.venv\Scripts\python.exe -m ruff format --check app tests evals`: **`201 files already formatted`**
- `.\.venv\Scripts\python.exe -m mypy app tests evals`: **`Success: no issues found in 193 source files`**
- `.\.venv\Scripts\python.exe -m alembic -c alembic.ini upgrade head` on fresh `getswydd_test` schema: Clean `0001` -> `0017`.
- `.\.venv\Scripts\python.exe -m pytest -v`: **`244 passed, 4 warnings in 632.48s (0:10:32)`** (`0` failed, `0` skipped — includes `7` new unit tests in [test_p2_m4b_apply_kit_unit.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/unit/test_p2_m4b_apply_kit_unit.py), `3` comprehensive integration tests in [test_p2_m4b_apply_kit.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/integration/test_p2_m4b_apply_kit.py) covering `0017` upgrade/downgrade, DB trigger tamper blocks & user erasure cascades, cross-user IDOR, extension-token `401` block, null `apply_url`, `"Mark as applied"` + `"Undo"`, export & `DELETE /api/v1/me`, and lossless `0016` verification in [test_p2_m4_migration_0016.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/integration/test_p2_m4_migration_0016.py)).
- `.\.venv\Scripts\python.exe -m evals.run_eval --mode synthetic --split all`: **`16/16` cases passed**, Contact `100.0%`, Post-filter P/R `0.988 / 1.000`, Leaks `0`.
- `.\.venv\Scripts\python.exe -m evals.match_eval --mode fake`: **`144/144 (100.0%)`**, margin `80.53`, hallucinations `0`.
- `.\.venv\Scripts\python.exe -m evals.match_eval --mode local --local-model "BAAI/bge-small-en-v1.5"`: **`144/144 (100.0%)`**, margin `90.99` (blended) / `95.64` (det_only), `tuned=(0.45, 0.80, 0.65, 15.0)`.
- Migrated Dev DB (`0017`) Verification: `Spearman = 0.9078`, `Kendall = 0.7464`, `Top-10 Overlap = 8/10 (80.0%)`, `Top-15 Overlap = 15/15 (100.0%)`, `match --user-id ... --skip-llm`: `status=success passed=17 isolated=0`.

### Frontend Lint, Types, Unit Tests, Production Build & Playwright Visual/Axe QA
- `npm run lint`: **`0` warnings / `0` errors**
- `npm run typecheck`: **`next typegen && tsc --noEmit` clean (`0` errors)**
- `npm test`: **`Test Files 12 passed (12), Tests 60 passed (60)`** (including `3` new suites in [p2-m4b-apply-kit.test.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/tests/unit/p2-m4b-apply-kit.test.tsx))
- `npm run build`: **Compiled & static/dynamic route generation succeeded (`20/20` pages)**
- `npx playwright test tests/visual/p2-m4b-apply-kit.spec.ts` ([p2-m4b-apply-kit.spec.ts](file:///c:/Users/STARK/Documents/GetSwydd/frontend/tests/visual/p2-m4b-apply-kit.spec.ts)): **`1 passed`**, **`0` WCAG 2.2 AA Axe violations**, **`0` horizontal overflow at `375 / 768 / 1280 px` and `320 px`**, **`0` console/page errors** across all 24 light + dark screenshots:
  - `/privacy`: `p2m4b-privacy-{light,dark}-{mobile-375,tablet-768,desktop-1280}.png`
  - `/signup`: `p2m4b-signup-{light,dark}-{mobile-375,tablet-768,desktop-1280}.png`
  - `/settings#application-answers`: `p2m4b-settings-{light,dark}-{mobile-375,tablet-768,desktop-1280}.png`
  - `/jobs/[id]#apply-kit` (Applied + Approval Log): `p2m4b-job-apply-kit-{light,dark}-{mobile-375,tablet-768,desktop-1280}.png`

---

## 4. Approval & Deferred Scope (`P2-M4c` Deferred)

- **`P2-M4b` Approved (`p2-m4b-approved`):** Hero manually verified the encrypted Apply Kit answers store, checklist/copy UI, and `"Mark as applied"` / `"Undo"` approval logs and approved merging `p2/m4b-apply-kit` into `main`.
- **Deferred to Backlog (`P2-M4c`):** On-demand Groq free-text answer drafting is **explicitly deferred** (`do not start`); zero AI calls exist in Apply Kit today.
- **Next Milestone:** **`P2-M5` Planning** ([P2-M5-plan.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/checkpoints/P2-M5-plan.md)) — Chrome MV3 extension form autofill (5b/5c) using `activeTab` + on-click injection only.

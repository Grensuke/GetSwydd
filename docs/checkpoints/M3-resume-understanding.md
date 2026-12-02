# Milestone M3 Checkpoint — Resume Understanding, Taxonomy Normalization, Embeddings & Gold-Set Evals

- **Date:** 2026-12-03
- **Branch:** `feat/m3-resume-understanding` (branched from `main` / `m2-approved` at `68365aa`)
- **Status:** Ready for Review (M3 code review fixes completed & verified; awaiting Hero's explicit approval before merging, tagging `m3-approved`, and starting M4)

---

## 1. What Was Built

- **Isolated Extraction Worker & Split Timeouts (`backend/app/resume/`, `backend/app/core/config.py`, `backend/app/db/repositories/resume_repo.py`):**
  - `_extract_subproc.py` + `extract_text.py`: moved PDF/DOCX extraction into killable per-task `subprocess.Popen` children bounded by event-loop `asyncio.Semaphore(EXTRACTION_MAX_WORKERS)` (works cleanly under Windows `SelectorEventLoop`, unlike `asyncio.create_subprocess_exec`). Timeout/cancellation kills only that child process (`RESUME_EXTRACTION_TIMEOUT`) without corrupting shared pools.
  - Replaced single timeout with dedicated settings (`RESUME_LOCAL_EXTRACT_TIMEOUT_SECONDS=15.0`, `RESUME_MULTIMODAL_TIMEOUT_SECONDS=25.0`, `LLM_PARSE_TIMEOUT_SECONDS=30.0`, `EMBEDDING_TIMEOUT_SECONDS=15.0`, `EXTRACTION_MAX_WORKERS=2`, `SKILL_FUZZY_THRESHOLD=90.0`, and token budget caps).
  - Fixed `ResumeRepository.acquire_user_active_lock` serialization for `uq_resumes_one_active_per_user`, added case-insensitive PAN masking preserving URLs, and exported `compute_alpha_ratio()`.
- **Database Schema, Seeded Taxonomy & Deletion/Activation Guards (`0005_profiles_skills_llm_calls.py`, `0006_llm_daily_budgets.py`, `backend/app/db/`, `backend/data/skills_taxonomy.json`):**
  - Added `resumes.parse_generation_id` (`atomic_queue_reparse` rotates UUID on every re-parse).
  - Created `skills` (`334` canonical Indian B.Tech/CS/IT/ECE/data/product skills with `GIN` aliases, seeded idempotently via `python -m app.cli seed-taxonomy`), `profiles` (`Vector(1536)` + HNSW cosine index, `ON DELETE RESTRICT` on `resume_id`, `CHECK (NOT is_active OR confirmed_by_user)`, `UNIQUE (user_id, version_number)`, `UNIQUE (user_id, generation_key)`, partial unique `uq_profiles_one_active_per_user`), `profile_skills` (`evidence VARCHAR(200)`), `llm_calls` telemetry table, and `llm_daily_budgets` + `llm_budget_reservations` (`0006`) for atomic cross-worker daily budget accounting.
  - Updated `ResumeService.delete_resume` so resumes linked to a confirmed profile fail with `409 RESUME_HAS_CONFIRMED_PROFILE`, while unconfirmed draft profiles referencing a deleted resume are cleaned up explicitly first; added `ProfileRepository.activate_confirmed_profile` (rejects unconfirmed profiles with `409 PROFILE_UNCONFIRMED`; atomically swaps confirmed profiles); `ProfileRepository.delete_all_for_user` prepares M9 `DELETE /api/v1/me` deletion ordering.
- **LLM Clients, Privacy Gate, Budgets & Versioned Prompts (`backend/app/llm/`):**
  - `privacy.py`: backend-only `OWNER_USER_EMAILS` (`is_owner_dev` strictly disabled when `APP_ENV=production`) and `assert_gemini_privacy_allowed()` fail-closed gate for non-owner real user data while `GEMINI_TIER=free` across chat fallback, `1536`-dim embeddings, and multimodal OCR.
  - `strict_schema.py`: `to_strict_json_schema()` transforms Pydantic v2 schemas for Groq `gpt-oss` (`strict=True`, `additionalProperties: false`, complete `required`, explicit `list[ContactLinkEntry]`).
  - `rate_limit.py`: pre-call `check_resume_input_token_budget()` (`RESUME_TOO_LARGE_FOR_PARSING` instead of silent truncation), `contextvars.ContextVar` `llm_run_scope()` per-job/per-eval run counters (no lifetime lockouts), and `PostgresDailyBudgetStore` atomic `SELECT ... FOR UPDATE` reservations reconciled exact-once on provider responses, released on network/timeout errors, auto-reclaimed after expired crashes, and fail-closed on DB errors.
  - `groq_client.py`, `gemini_client.py` (using `thinking_level` alias, `"type": "media"` binary PDF blocks, and manual L2 normalization of `1536`-dim MRL `gemini-embedding-001` vectors), `fake_client.py`, `router.py`, and versioned prompts `resume_extract_v1`, `skill_normalize_v1`, `pdf_multimodal_v1` documented in `docs/prompts.md`.
- **Deterministic Post-Filters, Profile Pipeline & APIs (`backend/app/resume/`, `backend/app/services/`, `backend/app/api/profiles.py`):**
  - `date_validator.py`: enforces `YYYY`/`YYYY-MM` formats, `"present"` end-only, and chronological order (`start <= end`).
  - `url_verifier.py`: symmetric classification enforcement (`contact.links` accepts only `is_contact=True` / contact-classified links, `projects[].links` accepts only non-contact project links, dedupes duplicates, drops unknown/unsafe URLs, preserves resume-text evidence fallback strictly per category).
  - `sanitizer.py`: scrubs DPDP forbidden personal fields (DOB, age, gender, religion, caste, marital status, nationality, parents' details, photo refs, Aadhaar/PAN/Passport), emails, phones, and contact URLs across every persisted free-text field including `education` (`institution`, `degree`, `field_of_study`, `grade`), `skills[].evidence`, `summary`, `experience`, `projects`, `certifications`, `achievements`, `languages_spoken`, and `target_roles_suggested` while preserving legitimate institution/employer cities, and clears date/12-digit ID phone lookalikes.
  - `evidence.py`: strictly caps skill `evidence <= 200` chars, recovers hyphenated line breaks cleanly, prevents sentence-boundary bleed into adjacent bullets, and rejects interest/negated/teammate-only/injection claims.
  - `normalizer.py`: three-tier normalization (exact/alias, RapidFuzz `>= 90` ONLY for `len > 3`, LLM fallback) strictly protecting `<= 3`-char skills (`C`, `R`, `Go`, `SQL`) from fuzzy/LLM mismatches.
  - `embedder.py` + `profile_service.py` + `resume_service.py`: strips candidate full name/tokens, email, phone, contact address/PIN codes, and personal URLs from `profile_text`, generates draft-first `Profile` (`confirmed_by_user=FALSE`, `is_active=FALSE`) with monotonic per-user versioning (`pg_advisory_xact_lock('profile:<user_id>')`), `generation_key` idempotency, nullable graceful degradation when embeddings are privacy-gated, and exposes `GET /api/v1/profile`, `GET /api/v1/profile/draft`, `GET /api/v1/profile/state` (`ProfileWorkspaceStatePublic`), and `GET /api/v1/skills/taxonomy`.
- **Frontend Sync (`frontend/`):**
  - Regenerated `src/types/api.d.ts` from OpenAPI, updated `src/lib/resume-labels.ts` and `src/components/onboarding-workspace.tsx` to support `needs_review` (`Ready for review` / `Active · Parsed`), plus friendly copy for `RESUME_TOO_LARGE_FOR_PARSING`, `RESUME_PROFILE_PARSE_ERROR`, `RESUME_OCR_TIMEOUT`, and `RESUME_HAS_CONFIRMED_PROFILE`.
- **Gold-Set Evaluation & Calibration Runner (`backend/evals/`, `Makefile`):**
  - Created `16` diverse anonymous synthetic Indian student cases (`dev`/`calibration`/`held_out` splits), private `data/private/` loader (using anonymous `case_id`s and zero PII in outputs), `MIN_EXTRACTED_ALPHA_RATIO` calibrator (`--calibrate`), quota/cost estimator (`--dry-run`), and `Makefile` `eval` target running pre-filter vs post-filter metrics over the shared `run_profile_extraction_pipeline()`.

---

## 2. What Was Tested & Observed Results

| Check | Command | Result |
|---|---|---|
| Alembic Migration & Taxonomy Seed | `cd backend && .\.venv\Scripts\python.exe -m alembic upgrade head && .\.venv\Scripts\python.exe -m app.cli seed-taxonomy` | **Passed** (`0006_llm_daily_budgets` applied atop `0005_profiles_skills_llm_calls`; `Seeded 334 canonical skills.` idempotently) |
| Backend Lint & Strict Types | `cd backend && .\.venv\Scripts\python.exe -m ruff check app tests evals && .\.venv\Scripts\python.exe -m mypy app tests evals` | **Passed** (`All checks passed!`; `0` issues across `84` source files) |
| Full Backend Unit + Postgres Integration Suite | `cd backend && .\.venv\Scripts\python.exe -m pytest -v` | **Passed** (`53 passed` in `105.21s`, `4` pre-existing `httpx` `cookies=` deprecation warnings): includes all M1/M2 suites plus `tests/unit/test_m3_pipeline.py` (`13/13` including scoped run counters, atomic reservations/reconcile/retry release/fail-closed DB, symmetric URLs, and full `education`/`evidence`/identity scrub) and `tests/integration/test_profile_understanding.py` (`4/4` including real Alembic `upgrade`/`downgrade`/`upgrade` on `0005`/`0006`, `ck_profiles_active_requires_confirmed`, `activate_confirmed_profile` atomic swap, cross-worker Postgres daily budget crash recovery, concurrent uploads, `/profile` + `/profile/draft` + `/profile/state` + IDOR, and `pgvector` HNSW) |
| Offline Gold-Set Eval (16 synthetic cases) | `cd backend && .\.venv\Scripts\python.exe -m evals.run_eval --mode synthetic --split all` | **Passed** (`offline-fake` mode, `16` cases): **Contact accuracy `100.0%`** (target `>= 95%`), **Seniority `100.0%`**, Pre-filter skill **P/R `0.976` / `1.000`** (`1` unsupported injection hit), Post-filter skill **P/R `1.000` / `1.000`** (target `>= 0.90 / >= 0.80`), **Retained unsupported skills `0`**, **DPDP forbidden leaks `0`**, **Contact leaks in `profile_text` `0`**, **Invented URL leaks `0`** |
| Eval Dry-Run Budget & Calibration | `cd backend && .\.venv\Scripts\python.exe -m evals.run_eval --mode synthetic --split all --dry-run` & `--calibrate` | **Passed** (`5394` est. input tokens / `14400` output tokens / `$0.009449` USD across 16 cases; calibration alpha ratio range `0.729 .. 0.814`, median `0.775`, suggested `0.65`) |
| Frontend Lint, Typecheck, Unit Tests & Build | `cd frontend && npm run lint && npm run typecheck && npm test && npm run build` | **Passed** (`eslint` clean, `tsc --noEmit` clean, `4` Vitest files / `24` tests passed, `next build` `19/19` routes + `Proxy`) |
| Playwright E2E, Visual & Axe Gate | `cd frontend && npx playwright test --workers=2` (vs `uvicorn --loop app.core.loop:selector_loop_factory` `LLM_PRIMARY_PROVIDER=fake` + `next dev`) | **Passed** (`26 passed` in `1.1m` across `375 px`, `768 px`, `1280 px` light & dark modes, zero console errors, zero WCAG 2.2 AA Axe violations) |

---

## 3. Decisions & Documentation Synced

- **ADRs recorded in `docs/decisions.md`:** **ADR-017** (isolated per-task `subprocess.Popen` worker & per-stage timeouts), **ADR-018** (draft-first profile lifecycle, monotonic versioning lock, `generation_key` idempotency, `ON DELETE RESTRICT`), **ADR-019** (strict JSON schema transform, pre-call token budget, privacy-gated `OWNER_USER_EMAILS`, deterministic post-filters), **ADR-020** (scoped `ContextVar` run call counters, shared PostgreSQL daily budget reservations, DB active-requires-confirmed invariant, and distinct `/profile/draft` + `/profile/state` endpoints).
- **Updated docs:** `docs/research.md`, `docs/data-model.md`, `docs/privacy.md`, `docs/prompts.md`.

---

## 4. Known Issues & Owner Inputs Pending Before Live Production/Benchmark

1. **Private real-resume calibration & live Groq benchmark (`data/private/`):** `data/private/` is not yet populated in the local workspace, so M3 live-model evals (`--live` against Groq `openai/gpt-oss-120b`/`20b`), real-resume `MIN_EXTRACTED_ALPHA_RATIO` calibration, and checking whether any real resumes exhibit **30/70 sidebar columns** or **DOCX text-box (`w:txbxContent`) gaps** remain unmeasured until Hero drops consenting/personal resumes into `data/private/resumes/` + `data/private/labels.json`. Because real resumes were unavailable, no speculative 30/70 or DOCX text-box parser edits were made.
2. **`FakeLLMClient` vs live model accuracy:** Offline eval (`1.000` P/R) validates deterministic post-filters, schema contracts, taxonomy aliases, and zero-leak guarantees against `FakeLLMClient`; live Groq accuracy still needs `--live --dry-run` followed by `--live` once `data/private/` is supplied.
3. **Google Gemini Free Tier & Groq ZDR:** `GEMINI_TIER=free` intentionally disables embeddings and scanned-PDF OCR for non-owner real students cleanly until billing is upgraded (`GEMINI_TIER=paid`), and Groq ZDR remains a pre-beta console checkbox.

---

## 5. What M4 Depends On

M4 (**Profile Review, Confirmation & Embedding Persistence UI**) builds directly on:
- Draft profiles stored with `confirmed_by_user=FALSE, is_active=FALSE` (`GET /api/v1/profile`), `GET /api/v1/skills/taxonomy`, M4's atomic confirmation transaction (setting `confirmed_by_user=TRUE, is_active=TRUE` while deactivating any prior active profile under `pg_advisory_xact_lock('profile:<user_id>')`), and re-computing `profile_text` + `1536`-dim embedding whenever the student edits their draft.

**Next step:** Awaiting Hero's explicit approval of this M3 checkpoint before merging `feat/m3-resume-understanding` to `main`, tagging `m3-approved`, or starting M4.

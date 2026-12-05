# Milestone M4 Checkpoint — Profile Review, Confirmation, Versioning & Preferences

**Branch:** `feat/m4-profile-review`
**Status:** **Approved (`m4-approved`)** — Gate 1 and Gate 2 verified; merged to `main` and tagged `m4-approved`.

---

## 1. What Was Built

### Backend & Database (Gate 1)
- **Migration & Model (`0007_preferences_table`):** Added PostgreSQL `preferences` table (`user_id` unique cascade FK, `TEXT[]` opportunity types/roles/locations/notification channels, INR compensation floors, `graduation_year`, `digest_time_local`, `deadline_reminder_days`, paired `quiet_hours_start`/`end`) and `Preference` ORM model (`docs/data-model.md` synced).
- **Canonical City Normalization (`app/core/locations.py`):** Maps common Indian city variants (`Bangalore -> Bengaluru`, `Bombay -> Mumbai`, `Gurgaon -> Gurugram`, `Calcutta -> Kolkata`, `New Delhi/NCR -> Delhi NCR`, etc.) and rejects `"remote"`/`"wfh"`/`"anywhere"` in favor of `remote_ok`.
- **Evidence Spans, Deterministic Normalizer & Manual URLs (`app/resume/`):**
  - `find_evidence_span()` computes exact character offsets `(evidence_start, evidence_end, evidence_found)` into `resume.extracted_text` server-side across exact, case-insensitive, whitespace-collapsed, and soft-hyphenated text.
  - `SkillNormalizer.normalize_deterministic()` resolves canonical skills interactively without LLM calls.
  - `verify_profile_urls_detailed(..., allow_manual_https=True)` & `sanitize_resume_profile()` accept student-added `https://` URLs, preserve resume-grounded `http://` links, block unsafe schemes/social links on projects, scrub forbidden DPDP attributes, and emit structured plain-English `warnings`.
- **Profile Edit, Discard, Selective Confirm & Version Sync (`app/api/profiles.py`, `app/services/profile_service.py`):**
  - `PUT /api/v1/profile`: requires `expected_updated_at` (`409 PROFILE_STALE_DRAFT`), updates pending drafts in place or forks a new draft from active confirmed (`409 PROFILE_DRAFT_EXISTS` if a draft already exists), ignores client-supplied `evidence`/`source`/`confidence` on unchanged skills (`id` present), forces edited/added skills to `source="explicit", confidence=1.0`, computes zero embeddings on draft saves, and clears stale embeddings when `profile_text` changes.
  - `DELETE /api/v1/profile/{id}`: hard-deletes any non-active profile version (unconfirmed draft or archived confirmed) along with its `profile_skills`, strictly protects the active profile (`409 PROFILE_CANNOT_DELETE_ACTIVE`, never auto-activating another version), and preserves the original uploaded `Resume` while resetting an orphaned `needs_review` or `confirmed` resume back to `parsed`.
  - `POST /api/v1/profile/confirm`: selectively preserves per-skill `user_confirmed` (never blanket-setting across unreviewed skills), computes embeddings only on confirm (gated by `GEMINI_TIER`), and atomically activates the target profile AND synchronizes `resumes.is_active` onto `target.resume_id`.
  - `GET /api/v1/profile/versions`: returns profile history newest-first with linked resume filenames/versions.
  - `GET/PUT /api/v1/preferences`: pure read defaults when unsaved; atomic `ON CONFLICT DO UPDATE` upsert on save.
  - Added per-user rate limits (`get_user_or_ip_rate_limit_key`) on `PUT /profile`, `POST /profile/confirm`, `DELETE /profile/{id}`, and `PUT /preferences`, plus `ruff format --check app tests` in `.github/workflows/ci.yml`.

### Frontend & Visual QA (Gate 2)
- **Typed Client & Mocks:** Regenerated `frontend/src/types/api.d.ts`, added Zod schemas (`src/lib/schemas/profile.ts`, `preferences.ts`), pure bidirectional mappers (`src/lib/profile-mappers.ts`), and realistic Indian-student mocks (`src/lib/mocks/profile-m4.ts`).
- **Two-Pane Evidence Profile Review (`/profile`):** Sticky desktop `EvidencePane` + mobile bottom `MobileEvidenceSheet` rendering server-verified `<mark>` highlights safely without HTML injection and honest `"Snippet not found in extracted resume text"` fallback; `SkillCombobox` taxonomy autocomplete + custom skills (`skill_id = null`); individual skill accept toggles; `Inferred` & `Custom` badges; Sanitizer `warnings` banner; Draft vs Active banner; Version History modal with per-version `Delete` actions (disabled on the active profile) and a non-nested delete confirmation dialog that keeps UI state intact on failure before refreshing `/api/v1/profile/state` and `/api/v1/profile/versions`.
- **Onboarding Stepper & Parsing Reveal (`/onboarding`):** 5-step onboarding bar (`Upload -> Parsing reveal -> Review & confirm -> Preferences -> Ready`) with staged animated chip reveal respecting `MotionConfig reducedMotion="user"`.
- **Job Preferences & Unsaved-Changes Guards (`/settings`, `/profile`):** Shared `<PreferencesForm />` enforcing city validation + canonical suggestions, `useUnsavedChangesGuard` (`beforeunload` + in-app link intercept modal `UnsavedChangesDialog`) across `/profile` and `/settings`.

---

## 2. Decisions Recorded (`docs/decisions.md`)
- **ADR-021:** Draft-vs-confirmed edit lifecycle, `DELETE /profile/{id}`, manual `https://` + sanitizer `warnings`, selective `profile_skills.user_confirmed` semantics, and atomic `profiles.is_active` <-> `resumes.is_active` synchronization on confirm.
- **ADR-022:** Server-verified skill evidence offsets, pure-read `/preferences` defaults with canonical city aliases, and empirical verification that SQL-level `DELETE FROM users` cascades cleanly with `profiles.resume_id ON DELETE RESTRICT`.

---

## 3. What Was Tested (Actual Results)

- **Backend Lint & Typecheck (`ruff format --check app tests evals`, `ruff check app tests evals`, `mypy app tests evals`):** `92 files already formatted`, `All checks passed!`, `Success: no issues found in 92 source files`.
- **Backend Suite (`pytest -v`):** **62 passed, 0 failed** (`4` pre-existing `httpx` cookie deprecation warnings), including M4 tests in `tests/unit/test_m4_domain.py` and `tests/integration/test_m4_profile_preferences.py` (Alembic `0007` upgrade/downgrade/upgrade, SQL-level user cascade vs direct resume delete block, evidence spans, skill tamper guard, draft fork & non-active version deletion, active-profile delete `409 PROFILE_CANNOT_DELETE_ACTIVE` guard, original `Resume` preservation, `profile_skills` cleanup, IDOR isolation, selective confirm, concurrent `POST /profile/confirm`, version rollback syncing `resumes.is_active`, DPDP scrubbing on `PUT /profile`, per-user `429` limits, pure-read `/preferences`, `"remote"` location rejection).
- **Frontend Static Checks:** `npm run lint` (`0` errors, `0` warnings), `npm run typecheck` (`tsc --noEmit` clean), `npm run build` (`19/19` routes compiled).
- **Frontend Unit Tests (`npm test`):** **5 test files, 31 tests passed** (including active delete protection, `409` error preservation without optimistic removal, and post-delete state/versions refresh).
- **Playwright E2E, Visual QA & Accessibility (`npm run test:ui`):** **27 passed** (`1.1m`) against live FastAPI (`LLM_PRIMARY_PROVIDER=fake`) + PostgreSQL + Next.js dev server across `375px`, `768px`, `1280px` (plus `320px` overflow assertions) in light and dark modes, with `@axe-core/playwright` (`0` WCAG 2.2 AA violations) and zero console/hydration errors, including live `/profile` draft creation and deletion via the Versions modal while `v1` stays active and protected. Screenshots visually inspected for layout, contrast, single-line tabs, baseline alignment, and dark-mode parity.

---

## 4. Known Issues & Open Follow-Ups
1. **Real-Resume Calibration & Live Groq Eval (carried forward from M3 / M4 plan #12):** `data/private/` has not yet been populated with real private resumes; once ready, run `uv run python -m evals.run_eval` against live Groq, calibrate `MIN_EXTRACTED_ALPHA_RATIO`, check sidebar `30/70` layout and DOCX text-box behavior on real resumes, and append those results before production launch.

---

## 5. What Milestone M5 Depends On
- Confirmed active profiles (`profiles.is_active = TRUE AND confirmed_by_user = TRUE`) and persisted `preferences` rows (`opportunity_types`, `desired_roles`, `locations` canonicalized via `app/core/locations.py`, `remote_ok`, INR floors, `graduation_year`) provide the exact user inputs consumed by M5/M7 matching and ranking.
- Merged `feat/m4-profile-review` into `main`, tagged `m4-approved`, and proceeded to Milestone M5 (Job Ingestion).

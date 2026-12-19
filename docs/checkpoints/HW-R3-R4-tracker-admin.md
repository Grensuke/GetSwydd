# Hackathon Tasks R3 & R4 Checkpoint — Application Tracker Kanban, Prep & Analytics + Role-Based Admin Moderation

- **Status:** **APPROVED** (`hw-r3-r4-approved`, pushed on branch for PR merge into `main`; not merged locally)
- **Branch:** `hw/r3-r4-tracker-admin` (branched from `main`; pushed to origin without merging into `main`)
- **Commits on `hw/r3-r4-tracker-admin`:**
  - `4a91b6c` — `docs(r3,r4): record HW-R3-R4 implementation plan and ADR-055/056`
  - `28a08a7` — `feat(db): add migration 0025 and ORM models for R3 tracker/prep and R4 roles/flags`
  - `693418e` — `feat(tracker,prep): add R3 Kanban board, stage history, follow-up reminders, interview prep, and analytics`
  - `654d783` — `feat(rbac,admin): add User.role, require_admin, shared job_flags, zero-PII audit view, and seed-admin CLI`
  - `9878202` — `test(r3,r4): add Postgres integration, RBAC, zero-PII, and rate-limit tests and harden shared flag limiter`
  - `3d56e82` — `feat(frontend): add /tracker Kanban, reminders, interview prep, analytics, flag UI, and /admin console`
  - `56b615d` — `test(visual): add Playwright Axe E2E and tablet navbar polish for R3 /tracker and R4 /admin`
  - `f77464c` — `fix(test): decouple 0019 migration reversibility test from 0025 User.role column`
  - `bf3f04e` — `docs(r3,r4): add HW-R3-R4 tracker and admin checkpoint`
- **Alembic Head:** `0025_r3_r4_tracker_admin` (chains off `0024_hw_r2_literal_alias`; reversible `upgrade` and `downgrade` verified in Postgres integration tests)

---

## 1. What Was Built

### R3 — Application Tracker, Follow-up Reminders, Grounded Interview Prep & Source Analytics

1. **5-Column Kanban Board (`/tracker`):**
   - Exact columns: `Saved`, `Applied`, `Interview`, `Offer`, and `Rejected` (`app-shell.tsx` adds a dedicated **`Tracker`** navigation link while keeping **`Alerts`** as `/notifications`).
   - Supports HTML5 drag-and-drop AND an accessible keyboard/mobile `"Move to"` stage `<select>` on every card calling `PATCH /api/v1/tracker/{job_id}`.
   - **"No reply" derived badge:** Rendered dynamically on `Applied` cards older than `14` days without stage movement (`no_reply_badge === true`), never as a separate Kanban column.
2. **Append-Only Stage History (`application_stage_events`):**
   - Records every transition `(user_id, job_id, from_stage, to_stage, at)`, driving `applied_at`, follow-up reminders, and per-source response analytics.
3. **Configurable Follow-up Reminders:**
   - Options on `Applied` cards: `Off`, `3 days`, `7 days` (default), or `14 days` (`reminder_interval_days` in `{null, 3, 7, 14}`).
   - Emits `application_followup` alerts once per cadence via the existing notification system (respecting quiet hours, daily caps, and idempotent dedupe) and renders cleanly in [notifications-center.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/notifications-center.tsx).
4. **Fact-Grounded Interview Prep (`GET /api/v1/jobs/{job_id}/interview-prep`):**
   - Generates 8–10 role-specific questions tailored to required skills and confirmed student projects/skills with clickable `fact_id` evidence citations ([interview-prep-panel.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/interview-prep-panel.tsx)), available on both the `/tracker` card modal and `/jobs/[id]` ([job-detail-view.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/job-detail-view.tsx)).
   - Uses Groq ZDR with fact-only prompts (zero identity PII, `GEMINI_TIER=free` blocked as fallback), cached per `(profile_id, job_id)` in `interview_preps`, with an offline deterministic per-skill question bank fallback.
5. **Per-Source Response Analytics (`GET /api/v1/tracker/analytics`):**
   - Aggregates `applied_count`, `responses_count` (cards reaching `Interview`, `Offer`, or `Rejected`), and `response_rate_pct` across sources (`Greenhouse`, `Lever`, `Adzuna`, `Unstop capture`, `Manual CSV`), marking groups with `< 5` applications using `"Small sample (<5)"` plus caveat copy in [tracker-workspace.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/tracker-workspace.tsx).
   - Non-production demo seed CLI added: `python -m app.cli seed-tracker-demo --email <synthetic_email> [--clear]`.

### R4 — Role-Based Access Control, Shared-Only Job Flagging & Zero-PII Admin Console

1. **RBAC & Single `/login` Redirect:**
   - Added `users.role` (`candidate` | `admin`, server-controlled default `candidate`), enforced non-settable on user-facing schemas, and added `require_admin` dependency (`401` unauthenticated, `403` for candidates on every `/api/v1/admin/*` route).
   - Single `/login` checks `data?.user?.role === "admin"` when no explicit `?next=` parameter is present and redirects to `/admin` ([login/page.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(auth)/login/page.tsx)); candidates navigating to `/admin` see a restricted access view ([admin-workspace.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/admin-workspace.tsx)).
   - Safe admin seed command added: `python -m app.cli seed-admin [--email ...] [--password ...]` reading `ADMIN_EMAIL` / `ADMIN_PASSWORD` from `.env` (`EmailStr`-validated; rejects weak/default passwords in production; zero hardcoded credentials).
2. **Shared-Only Student Flagging (`POST /api/v1/jobs/{job_id}/flag`):**
   - [FlagJobButton](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/flag-job-button.tsx) renders only when `visibility === "shared"` (`private` captured openings are never exposed to flagging or moderation), enforcing 1 open flag per `(user_id, job_id)` and shared rate limits (`5/minute`, returning `429`).
3. **Zero-PII Admin Console (`/admin`) & Audit Trail:**
   - Displays shared job totals, source counts (keyed uniquely by `${src.source_kind}:${src.source_label}`), recent pipeline runs, shared flag moderation queue (`deactivate_job`, `flag_bad_link`, `dismiss_flag`, `resolve_only`), direct shared-job moderation by UUID, and filterable read-only `GET /api/v1/admin/audit-logs`.
   - Zero student PII (no names, emails, resumes, profiles, answers, or private captures) is returned by any `/admin` endpoint.

---

## 2. Decisions Recorded (`docs/decisions.md`)

- **ADR-055:** R3 5-Stage Kanban Tracker (`Saved`, `Applied`, `Interview`, `Offer`, `Rejected` + derived `>14d` `No reply` badge), append-only `application_stage_events`, single cadence-driven `application_followup` alerts, fact-grounded Interview Prep (`question_bank` fallback + Groq ZDR), and per-source analytics with small-sample caveats.
- **ADR-056:** R4 `User.role` RBAC boundary, single `/login` role redirect, `seed-admin` via `.env`, shared-only `job_flags` with 1-open-per-user-per-job constraint and rate limit, and zero-PII read-only `/admin` moderation + audit logs.

---

## 3. Verification Results (Real Post-Edit Runs)

### Backend CI & Evals (after commit `f77464c`)
- `.\.venv\Scripts\python.exe -m ruff check app tests evals` -> **All checks passed** (`0` issues)
- `.\.venv\Scripts\python.exe -m ruff format --check app tests evals` -> **`263` files already formatted**
- `.\.venv\Scripts\python.exe -m mypy app tests evals` -> **`Success: no issues found in 255 source files`**
- `.\.venv\Scripts\python.exe -m pytest -q` -> **`338 passed, 4 warnings in 541.83s (0:09:01)`** (`0` failed, `0` skipped — includes [test_hw_r3_r4_api.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/integration/test_hw_r3_r4_api.py) covering reversible `0025` migration, full R3 tracker/prep/analytics flow, and R4 RBAC `401`/`403`, rate-limit `429`, zero-PII & audit assertions, plus updated [test_p2_m6a_gmail_drafts.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/integration/test_p2_m6a_gmail_drafts.py))
- `.\.venv\Scripts\python.exe -m evals.search_eval --mode fake` -> **`34/34 (100.0%)`** on every field, **`pii_leaks: 0`**
- `.\.venv\Scripts\python.exe -m evals.tailor_eval --mode fake` -> **`10` reasonable-fit cases: `mean_literal_gain +96.2 pts`, `total_unsupported_skills: 0`, `mean_first_pass_failure_rate: 0.0%`; `3` already-covered cases: `0` unsupported; `3` poor-fit cases: `0` unsupported**

### Frontend CI (after final UI commit `56b615d`)
- `npm run lint` (`eslint`) -> **`0` errors, `0` warnings**
- `npm run typecheck` (`next typegen && tsc --noEmit`) -> **`0` errors**
- `npx vitest run --maxWorkers=2` -> **`18 passed (18)` files, `73 passed (73)` tests** (including [hw-r3-tracker.test.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/tests/unit/hw-r3-tracker.test.tsx) and [hw-r4-admin.test.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/tests/unit/hw-r4-admin.test.tsx))
- `npm run build` (`next build`) -> **`23` routes compiled and built cleanly** (including dynamic `/tracker` and `/admin`)

### Playwright Visual & WCAG 2.2 AA Axe QA (after commit `56b615d`)
- `npx playwright test tests/visual/hw-r3-r4-tracker-admin.spec.ts` -> **`1 passed (50.0s)`**
  - Verified live signup -> seeded `/tracker` (`Saved`, `Applied` with `No reply (>14d)`, `Interview`, `Offer`, `Rejected`) -> Interview prep modal -> reminder selector -> `/jobs/[id]` shared job flagging & interview prep -> candidate blocked on `/admin` -> admin `/login` redirect to `/admin` -> flag moderation (`deactivate_job`) & audit log (`admin_flag_resolved`).
  - **`0` WCAG 2.2 AA Axe violations** (`tabIndex={0}` + `role="region"` added to scrollable tables after initial `scrollable-region-focusable` catch).
  - **`0` horizontal overflow** across `360px`, `768px`, and `1280px` in both light and dark modes (top floating pill breakpoint moved to `lg:` after `768px` tablet header overlap caught during screenshot inspection; `Interview prep` card button set to `whitespace-nowrap`).
  - **`0` console/page errors** (verified duplicate React key `${src.source_kind}:${src.source_label}` fix in `/admin`).
  - **Postgres cleanup check:** `LEFTOVER_SYNTHETIC: users=0, jobs=0`.

- **Captured Screenshots (all visually inspected):**
  - `/tracker`: [hw-r3-tracker-light-mobile-360.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/hw-r3-tracker-light-mobile-360.png), [hw-r3-tracker-light-tablet-768.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/hw-r3-tracker-light-tablet-768.png), [hw-r3-tracker-light-desktop-1280.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/hw-r3-tracker-light-desktop-1280.png), [hw-r3-tracker-dark-mobile-360.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/hw-r3-tracker-dark-mobile-360.png), [hw-r3-tracker-dark-tablet-768.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/hw-r3-tracker-dark-tablet-768.png), [hw-r3-tracker-dark-desktop-1280.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/hw-r3-tracker-dark-desktop-1280.png)
  - `/jobs/[id]` (Flag + Interview Prep): [hw-r4-job-flag-light-mobile-360.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/hw-r4-job-flag-light-mobile-360.png), [hw-r4-job-flag-light-tablet-768.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/hw-r4-job-flag-light-tablet-768.png), [hw-r4-job-flag-light-desktop-1280.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/hw-r4-job-flag-light-desktop-1280.png), [hw-r4-job-flag-dark-mobile-360.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/hw-r4-job-flag-dark-mobile-360.png), [hw-r4-job-flag-dark-tablet-768.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/hw-r4-job-flag-dark-tablet-768.png), [hw-r4-job-flag-dark-desktop-1280.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/hw-r4-job-flag-dark-desktop-1280.png)
  - `/admin`: [hw-r4-admin-light-mobile-360.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/hw-r4-admin-light-mobile-360.png), [hw-r4-admin-light-tablet-768.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/hw-r4-admin-light-tablet-768.png), [hw-r4-admin-light-desktop-1280.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/hw-r4-admin-light-desktop-1280.png), [hw-r4-admin-dark-mobile-360.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/hw-r4-admin-dark-mobile-360.png), [hw-r4-admin-dark-tablet-768.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/hw-r4-admin-dark-tablet-768.png), [hw-r4-admin-dark-desktop-1280.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/hw-r4-admin-dark-desktop-1280.png)

---

## 4. Not Verified Here & Known Notes

- **Live Groq interview-prep generation:** Verified in unit/integration tests using `FakeLLMClient` / question-bank fallback; live Groq ZDR response phrasing was not called against the external API in CI so daily token quota was preserved.
- **`seed-admin` / `seed-tracker-demo` against your chosen demo credentials:** CLI help options and underlying services/repositories were verified; Hero should set `ADMIN_EMAIL` and `ADMIN_PASSWORD` in local `.env` and run `python -m app.cli seed-admin` cleanly when demoing.
- **Uncommitted working-tree `README.md`:** Left untouched per working agreement (`M README.md` predated R3/R4 UI work).

---

## 5. Next Gate

- **APPROVED** (`hw-r3-r4-approved`) — branch `hw/r3-r4-tracker-admin` pushed to `origin` ready for PR merge into `main`.

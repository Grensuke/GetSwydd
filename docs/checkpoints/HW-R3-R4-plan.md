# Hackathon Tasks R3 & R4 Plan — Application Tracker (`R3`) & Role-Based Access / Admin Flagging (`R4`)

- **Status:** **APPROVED WITH CHANGES — IMPLEMENTATION IN PROGRESS**
- **Branch:** `hw/r3-r4-tracker-admin` (branched from `hw/r2-grounded-tailoring` at `fbe1d5f` / `hw-r2-approved`)
- **Standing Rules:** Strictly follow `AGENTS.md` (privacy minimization, zero PII in audit logs or prompts, Groq ZDR only for profile-backed prompts, zero Gemini free fallback, reversible Alembic migration, small conventional commits, synthetic data only).

---

## 1. Approved R3 Design Decisions (Application Tracker Kanban, Reminders, Prep & Analytics)

1. **Five Exact Kanban Columns (`/tracker`):**
   - `Saved` (`saved`), `Applied` (`applied`), `Interview` (`interview`), `Offer` (`offer`), `Rejected` (`rejected`).
   - **`"No reply"` is a derived badge** displayed on `Applied` cards whose latest move to `applied` is older than **14 days** with no further stage movement — **not** a board column.
2. **Own `/tracker` Page & Nav Item:**
   - Dedicated `/tracker` workspace with a **`Tracker`** entry in `AppShell` (`TOP_NAV_ITEMS` and `MOBILE_NAV_ITEMS`).
   - **`Alerts` (`/notifications`)** stays purely the in-app notification inbox with its live unread count badge.
   - Cards support **HTML5/pointer drag-and-drop** across all 5 columns **plus** a keyboard/mobile **`Move to`** selector on every card (`360 px` accessible).
3. **Append-Only Stage History (`application_stage_events`):**
   - Table `application_stage_events(id, user_id, job_id, from_stage, to_stage, at)` with FK cascades on `users.id` and `jobs.id`, indexed `(user_id, job_id, at DESC)`.
   - `applied_at` and follow-up reminder eligibility derive directly from `application_stage_events`.
   - Both `PUT /api/v1/jobs/{job_id}/status` and `PATCH /api/v1/tracker/{job_id}` keep `user_job_status` synchronized and append a `stage_event` plus `AuditEvent("tracker_stage_changed")` (and `mark_applied` audit on transitions into `applied`).
   - Included in `GET /api/v1/me/export` and `DELETE /api/v1/me` erasure cascade.
4. **Follow-Up Reminders (Default `7` Days):**
   - `user_job_status` stores `tracker_stage` (`saved` | `applied` | `interview` | `offer` | `rejected`), `reminder_interval_days` (`NULL` = Off, or `3`, `7`, `14`; defaults to `7` when moved into `Applied`, `NULL` when entering `Interview`/`Offer`/`Rejected`), and `last_reminded_at`.
   - Evaluates a single `application_followup` reminder `reminder_interval_days` (default **7 days**) after moving to `Applied` **only if the card is still in `Applied`**, using an idempotent `dedupe_key` (`followup:{user_id}:{job_id}:{applied_event_id}:{interval}`), honoring user quiet hours, daily notification caps, and verified-email rules.
5. **Fact-Grounded Interview Prep (`GET /api/v1/jobs/{job_id}/interview-prep`):**
   - Generates **8 to 10** role-specific questions from the job's required/preferred skills and the student's **confirmed projects/experience** (every question cites explicit `fact_id`s from `extract_confirmed_facts`, plus a brief prep cue).
   - Uses **Groq ZDR** (`openai/gpt-oss-20b`, zero Gemini free fallback) with fact-only, contact-stripped prompts and dedicated/shared budget accounting (`groq:prep` pool or `prep_daily_llm_tokens`, configurable, defaulting cleanly alongside free-tier bounds), cached in `interview_preps` by `(user_id, job_id, profile_hash, job_hash)`.
   - Deterministic **per-skill & project question bank** (`app/tracker/question_bank.py`) serves as the offline fallback (`FakeLLMClient`, quota exhausted, or `PREP_USE_FAKE_IN_DEV`), still yielding 8–10 fact-cited questions.
   - Surfaced both on each `/tracker` card (expandable prep drawer) and on `/jobs/[id]`.
6. **Per-Source Tracker Analytics (`GET /api/v1/tracker/analytics`):**
   - Aggregates across `Greenhouse`, `Lever`, `Jobs by Adzuna`, `Unstop capture`, and `Manual CSV` (from `job_sources.kind` + `source_label`):
     - `applied_count`: distinct jobs with at least one stage event reaching `applied` (or currently `applied`/`interview`/`offer`/`rejected`).
     - `responses`: distinct jobs whose stage history reached `interview`, `offer`, or `rejected`.
     - `response_rate_pct`: `round((responses / applied_count) * 100, 1)` (or `0.0` when `applied_count == 0`), plus `small_sample: applied_count < 5` warning badge/note.
   - Rendered on `/tracker` as a clean responsive **bar chart + summary table**.
   - Includes a dev-only synthetic seed helper (`python -m app.cli seed-tracker-demo`, strictly disabled in production) so demo environments show realistic numbers across all 5 columns & sources.

---

## 2. Approved R4 Design Decisions (RBAC, Shared-Only Job Flagging & Read-Only Zero-PII Admin Console)

7. **User Role (`candidate` | `admin`) & Safe `seed-admin` CLI:**
   - Add `users.role VARCHAR(16) NOT NULL DEFAULT 'candidate'` (`CHECK (role IN ('candidate', 'admin'))`).
   - Single `/login` authenticates both roles and returns `role` in `UserPublic`; frontend redirects `admin` -> `/admin` and `candidate` -> `/dashboard` (unless safe `?next=...`).
   - Add `ADMIN_EMAIL` / `ADMIN_PASSWORD` in `Settings` + `.env.example` and `python -m app.cli seed-admin`:
     - Validates email against `EmailStr` / Pydantic email validator cleanly (explicit test included).
     - Enforces strong password rules (`>= 12` chars, not placeholder/default like `"changeme"` / `"admin123"` / `"password"`) — strictly refusing weak or default passwords in production (`APP_ENV=production`) and verifying complexity in tests.
     - Records `AuditEvent("admin_role_seeded", meta_json={"target_user_id": ...})`.
8. **Privilege-Escalation Guard:**
   - `role` is **not** exposed on `SignupRequest`, `UpdateMeRequest`, or any candidate-writable schema (`extra="ignore"` or rejected without applying `role`, verified by explicit negative test proving `{"role": "admin"}` leaves `user.role == "candidate"`).
9. **Shared-Only `job_flags` (`POST /api/v1/jobs/{job_id}/flag`):**
   - Candidates may flag **shared** visible jobs (`visibility == 'shared'`). Private captured jobs (`visibility == 'private'`) and invisible jobs are rejected (`400`/`404`, never exposing private captures).
   - Partial unique index `uq_job_flags_open_user_job` on `(job_id, reported_by_user_id) WHERE status = 'open'` enforces **at most one open flag per user per job** (`409` on duplicate).
   - Rate-limited via `slowapi` (`5/minute` per IP/user, returning `429`).
10. **Read-Only `/admin` Console & Comprehensive Zero-PII Audit Log:**
    - `require_admin` dependency (`app/api/deps.py`): unauthenticated -> `401`, `role != 'admin'` -> `403`.
    - Admin endpoints:
      - `GET /api/v1/admin/overview` (source job counts, open/resolved flag counts, recent pipeline run statuses, active candidate count — aggregate counts only, zero PII).
      - `GET /api/v1/admin/flags` (shared flagged jobs with reason enum, anonymized flag count, source label, active/bad-link status — **never** reporter emails/names or student answers/profiles/resumes).
      - `POST /api/v1/admin/flags/{flag_id}/resolve` (actions: `deactivate_job`, `flag_bad_link`, `dismiss_flag`, `resolve_only`, writing `admin_flag_resolved` / `admin_job_deactivated` audit events).
      - `POST /api/v1/admin/jobs/{job_id}/flag` (direct admin flag/deactivation on shared jobs, writing `admin_job_flagged`).
      - `GET /api/v1/admin/audit-logs` (strictly read-only, recent `audit_events` filtered to non-PII `(id, user_id, event, meta_json, created_at)`, covering `login`, `logout`, `resume_upload`, `account_export`, `account_deleted`, `apply_kit_mark_applied`, `tracker_stage_changed`, `flag_created`, `admin_flag_resolved`, `admin_job_flagged`, `admin_job_deactivated`, `admin_role_seeded`).
    - Frontend `/admin` gated strictly to `user.role === 'admin'` (SSR redirect / `403` state for candidates); `AppShell` displays `Admin` nav link only for `admin`.
11. **Required Automated Verification:**
    - Reversible Migration `0025_r3_r4_tracker_admin` (`upgrade` + `downgrade` test).
    - R3 unit/integration tests: 5-column transitions, `"No reply"` `>14d` badge, `7d` default reminder + `Off/3/7/14` cadence + still-in-`Applied` guard + quiet-hours/dedupe, `interview-prep` fact-citation & privacy fence (`Groq ZDR` + zero identity data + offline bank fallback), per-source analytics math & IDOR isolation.
    - R4 security/RBAC tests: `401` unauthenticated, `403` candidate across **every** `/api/v1/admin/*` route, privilege-escalation rejection on signup/`/me`, zero resume/profile/answers/email keys or values in **every** admin response, private-job flag rejection, 1-open-flag-per-user-per-job enforcement, `429` on `/auth/login` and `/jobs/{job_id}/flag`, `seed-admin` email validator + weak-password refusal, and full audit-event coverage assertions.
    - Frontend Vitest + `eslint` + `tsc` + `next build` + Playwright visual & WCAG 2.2 AA Axe checks across `360px` / `768px` / `1280px` (light & dark) on `/tracker`, `/admin`, and `/jobs/[id]`.

---

## 3. Execution Order

1. Commit this plan + `ADR-055` & `ADR-056` in `docs/decisions.md`.
2. Migration `0025` + ORM models (`User.role`, `UserJobStatus` tracker/reminder fields, `ApplicationStageEvent`, `InterviewPrep`, `JobFlag`, `Notification.kind` update) + reversible migration test.
3. R3 backend (`tracker_repo`, `tracker_service`, `question_bank`, `interview_prep_service`, `notifications/rules.py` `application_followup`, `/tracker`, `/tracker/analytics`, `/jobs/{id}/interview-prep`, `seed-tracker-demo`, export & deletion updates) + R3 backend tests.
4. R4 backend (`User.role`, `require_admin`, `seed-admin` CLI, `/jobs/{id}/flag`, `/admin/*` overview/flags/resolve/audit-logs, audit coverage completeness on login/logout/upload/export/delete/apply/stage/flag/admin/seed) + R4 RBAC/zero-PII/429 tests.
5. Frontend (`api.d.ts`, `AppShell` Tracker & Admin nav items, `/tracker` Kanban board + drag/drop + `Move to` + reminders + `"No reply"` badge + Interview Prep modal/drawer + Analytics chart & table, `/jobs/[id]` Interview Prep + Flag button, `/login` role redirect, `/admin` console) + Vitest tests.
6. Full CI (`ruff`, `mypy`, `pytest`, `eslint`, `tsc`, `vitest`, `next build`, Playwright + Axe visual QA) + final checkpoint `docs/checkpoints/HW-R3-R4-tracker-admin.md`, then **STOP**.

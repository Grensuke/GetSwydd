# Milestone M8 Checkpoint — Notifications Engine, Daily Pipeline Scheduler & Notifications Center

**Branch:** `feat/m8-notifications-scheduler` (branched from updated `main` `b441f63` after `m7-approved`)
**Status:** **APPROVED (`m8-approved`)** — Verified sidebar unread badge across soft navigation (`/dashboard` <-> `/notifications`), `130` backend `pytest` tests (`0` Mailpit leaks), `45` frontend Vitest tests, Playwright Visual + Axe QA (`0` violations), live `run-daily`, and Mailpit email previews.

---

## 1. What Was Built

### Prep & M7 Follow-up #1 Fix
- **Dependencies & Docs ([pyproject.toml](file:///c:/Users/STARK/Documents/GetSwydd/backend/pyproject.toml), [research.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/research.md), [decisions.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/decisions.md)):**
  - Pinned and locked `apscheduler==3.11.3` (`apscheduler>=3.11,<4.0`, supports `ZoneInfo`, `AsyncIOScheduler`, `CronTrigger`, `coalesce`, `max_instances`, `misfire_grace_time` per `ADR-001` & `ADR-037`).
  - Documented M8 choices in `ADR-036` and `ADR-037`.
- **Foreign-Qualifier Location Fix ([locations.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/core/locations.py), [filters.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/matching/filters.py)):**
  - Updated `parse_job_location` and `evaluate_job_filters` so explicit foreign qualifiers (e.g. `"Remote (United States)"`, `"Remote, Japan, APAC"` without naming India) mark `india_eligible=False` even when `country="India"` or an `APAC` region tag is present, while preserving pure `Remote - APAC`, `Remote (EMEA / APAC)`, and multi-hub India listings (`"Bengaluru, India / Austin, TX"`, `"Remote, India; Remote, Japan, APAC"`).
  - Re-ran [match_eval.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/evals/match_eval.py) (`--mode fake`): LOPO agreement rose from `137/144` (`95.14%`) to **`144/144` (`100.0%`)**, `margin=80.53`, `0` hallucinations ([match_eval_results.md](file:///c:/Users/STARK/Documents/GetSwydd/backend/evals/m7/match_eval_results.md)).
  - **Dev DB Location Audit (`759` active jobs):** **`1`** active row is now rejected as `india_eligible=False`:
    - `Fivetran — Partner Sales Manager` (`"Remote, Japan, APAC"`, `country="Japan"`)
  - Remaining multi-region / substring matches verified legitimately `india_eligible=True` (`2`):
    - `ID Tech Solutions Pvt Ltd — Quality Assurance Intern` (`"Industrial Complex Dundahera, Gurgaon"`, `"India"`)
    - `GitLab — Manager, SOX PMO` (`"Remote, Canada; Remote, India; Remote, United States"`, `"India"`)

### Gate 1 — Backend Notifications, APScheduler Worker & CLI
- **Database Migration & Settings ([0012_m8_notifications_table.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/alembic/versions/0012_m8_notifications_table.py), [notification.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/db/models/notification.py), [user.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/db/models/user.py), [data-model.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/data-model.md), [config.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/core/config.py)):**
  - Added `users.notification_baseline_at` (`TIMESTAMPTZ NULL`) and `notifications` (`job_id` `ON DELETE SET NULL` per `ADR-029`, unique `dedupe_key`, `attempts`, `next_retry_at`, `scheduled_for`, `sent_at`, `read_at`, partial unread/pending indexes).
  - Aligned `strong_match_threshold=55` and added configurable caps (`notification_max_strong_match_emails_per_day=3`, `notification_max_emails_per_day=4`, `notification_max_strong_match_inapp_per_day=10`, `notification_post_verify_lookback_hours=24`, `notification_enable_saved_nudge=false`, retry & scheduler grace fields).
- **Deterministic Rules, Channels & Dispatcher ([rules.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/notifications/rules.py), [templates.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/notifications/templates.py), [email.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/notifications/channels/email.py), [inapp.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/notifications/channels/inapp.py), [dispatcher.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/notifications/dispatcher.py)):**
  - **`new_strong_match` (`0` LLM calls):** Fires only when `match.priority in ("apply_soon", "good_fit")`, `match.created_at > notification_baseline_at`, and the `job_id` was not already matched for that user prior to baseline (preventing floods across profile edits/re-confirms).
  - **Verification & Caps:** Never creates `email` rows for unverified users; applies a `24h` post-verification lookback; caps individual emails at `3/day` (`4/day` total emails) and `10/day` for individual strong-match `inapp` alerts, routing overflow to `daily_digest` while excluding jobs individually emailed/alerted earlier that local day.
  - **Deadline Reminders & Optional Nudge:** Calendar-date IST/`user.timezone` reminders (`T-3`, `T-1`) skipped for `applied`/`dismissed`, inactive jobs, or low-confidence (`< 0.80`) LLM deadlines. Optional in-app-only `saved_nudge` (`>= 7d` saved without `applied`) is disabled by default (`NOTIFICATION_ENABLE_SAVED_NUDGE=false`).
  - **Quiet Hours, Templates & Backoff:** Defers `email` delivery outside wrap-around or same-day `[quiet_hours_start, quiet_hours_end)` in `user.timezone`; escapes HTML/text fields via `html.escape`; includes `List-Unsubscribe: <{app_url}/settings>`; retries failed SMTP sends via `FOR UPDATE SKIP LOCKED` with exponential backoff (`60s * 2**(attempt-1)` -> `failed` after `3` attempts).
- **REST API, Worker & CLI ([notifications.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/api/notifications.py), [worker.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/scheduler/worker.py), [pipeline.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/scheduler/pipeline.py), [cli.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/cli.py), [Makefile](file:///c:/Users/STARK/Documents/GetSwydd/Makefile)):**
  - Added `GET /api/v1/notifications` (`unread_count`, pagination, `unread_only`), `POST /api/v1/notifications/{id}/read`, and `POST /api/v1/notifications/read-all` with strict `user_id` IDOR isolation and CSRF header enforcement.
  - Upgraded `worker.py` to APScheduler `3.11.3` `AsyncIOScheduler` on `selector_loop_factory` scheduling `daily_pipeline` (`DAILY_RUN_CRON`, `getswydd:daily_pipeline` advisory lock) and `hourly_notification_tick` (`getswydd:notify_tick` advisory lock), plus stale run startup recovery.
  - Added CLI commands `notify` (including `--preview` for Mailpit inspection of all 3 email kinds), `run-daily`, `report --last 7d`, and dev-only `seed-dev-notifications --email <email> [--clear]` (refuses `APP_ENV=production`; tags seeded rows `dev-seed:%` / `is_dev_seed=true`), and wired `make run-daily`.
  - Fixed `p_sess` lifecycle leak inside `MatchService.execute_match_run` ([match_service.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/services/match_service.py)) using `AsyncExitStack` so `llm_calls` session connections commit and close cleanly across rerank loops.
  - Added autouse `_stub_smtp_delivery` fixture in [conftest.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/conftest.py) so `pytest` never floods dev Mailpit with signup/reset test emails.

### Gate 2 — Frontend Notifications Center, Nav Badge & Visual QA
- **Types & Data Layer ([api.d.ts](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/types/api.d.ts), [api-client.ts](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/lib/api-client.ts), [server-auth.ts](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/lib/server-auth.ts), [notification-format.ts](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/lib/notification-format.ts)):**
  - Regenerated TypeScript schema from FastAPI OpenAPI; added `getServerNotifications` SSR loader and timezone-aware `Today` / `Yesterday` day-grouping helpers.
- **UI & Unread Sync ([layout.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(app)/layout.tsx), [app-shell.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/app-shell.tsx), [notifications-center.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/notifications-center.tsx), [page.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(app)/notifications/page.tsx), [loading.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(app)/notifications/loading.tsx)):**
  - Updated [layout.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(app)/layout.tsx) & [app-shell.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/app-shell.tsx) with accessible `"X unread"` badges on Desktop Sidebar and Mobile Bottom Nav, syncing live across soft Next.js App Router navigations via `/api/v1/notifications?limit=1` and `NOTIFICATIONS_UNREAD_EVENT` (covered by Vitest + Playwright soft-navigation tests).
  - Built `/notifications` center supporting `All` / `Unread` tabs, day groupings, explicit `"Unread"` badge + plain-text cards for `new_strong_match`, `deadline_reminder`, `daily_digest`, and `saved_nudge`, safe `http(s)://` links, `job_id = null` closed-listing fallback, `"Mark read"`, `"Mark all read"`, loading skeleton, empty state, and error recovery.

---

## 2. Section 2.7 Test Coverage Map

| Section 2.7 Requirement | Covered By Test(s) |
|---|---|
| M7 Follow-up #1 (`Remote (United States)` + `country='India'`) | `test_parse_job_location_rejects_foreign_remote_despite_india_hint`, `test_parse_job_location_keeps_multi_hub_with_india_city` |
| `new_strong_match` & first-run baseline backlog guard | `test_first_run_baseline_unverified_24h_caps_and_dedupe` |
| Profile re-confirm flood guard & daily `inapp` cap (`10`) | `test_profile_reconfirm_no_flood_inapp_cap_ist_utc_boundary_and_empty_digest` |
| `deadline_reminder` `T-3` & `T-1`, `applied`/`dismissed`/`inactive`/low-conf `<0.80` skipped | `test_deadline_reminders_suppression_purge_and_saved_nudge` |
| IST vs UTC midnight date boundary (`T-3`) | `test_profile_reconfirm_no_flood_inapp_cap_ist_utc_boundary_and_empty_digest` |
| `daily_digest` empty guard & overflow/dedupe against individual emails | `test_first_run_baseline_unverified_24h_caps_and_dedupe`, `test_profile_reconfirm_no_flood_inapp_cap_ist_utc_boundary_and_empty_digest` |
| Quiet hours wrap-around & same-day across `Asia/Kolkata`, `America/Los_Angeles`, `Europe/London` | `test_quiet_hours_wraparound_and_same_day` |
| Unverified user gets `0` emails + post-verify `24h` window | `test_first_run_baseline_unverified_24h_caps_and_dedupe` |
| Daily email caps (`3` strong, `4` total) | `test_first_run_baseline_unverified_24h_caps_and_dedupe`, `test_profile_reconfirm_no_flood_inapp_cap_ist_utc_boundary_and_empty_digest` |
| Optional `saved_nudge` off by default / enabled behavior | `test_deadline_reminders_suppression_purge_and_saved_nudge` |
| Template XSS escaping, safe `http(s)` URL filter, zero PII, `/settings` link | `test_email_templates_escape_xss_and_omit_pii` |
| Dispatcher exponential backoff (`1 -> 2 -> 3 -> failed`) | `test_dispatcher_retry_backoff_and_advisory_lock_and_api_idor` |
| Strict `dedupe_key` idempotency (`0` duplicates) & `purge-source` `ON DELETE SET NULL` | `test_first_run_baseline_unverified_24h_caps_and_dedupe`, `test_deadline_reminders_suppression_purge_and_saved_nudge` |
| Advisory lock `skipped_locked`, stale pipeline sweep, `report`, API CSRF & IDOR | `test_dispatcher_retry_backoff_and_advisory_lock_and_api_idor` |
| Alembic `0012` upgrade/downgrade cycle | `test_alembic_0012_upgrade_downgrade_cycle` |
| APScheduler `3.11.3` trigger registration (`coalesce`, `max_instances`) | `test_build_worker_scheduler_registers_daily_and_hourly_jobs` |

---

## 3. What Was Tested (Final Run Results)

- **Backend CI Parity:**
  - `uv run ruff check app tests evals` -> Passed (`0` errors)
  - `uv run ruff format --check app tests evals` -> Passed (`164` files formatted)
  - `uv run mypy app tests evals` -> Passed (`0` issues in `156` source files)
  - `uv run pytest -v` -> **`130 passed, 0 failed`** (`7` unit tests in [test_m8_notifications_unit.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/unit/test_m8_notifications_unit.py), `6` Postgres integration tests in [test_m8_notifications.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/integration/test_m8_notifications.py), plus full M0–M7 suite), with `0` emails leaked into dev Mailpit.
- **Live `run-daily` Pipeline, CLI, Mailpit & Worker Verification:**
  - `python -m app.cli run-daily` (real dev DB run, `dur=683.9s`, `status=success`, `lock_acquired=True`, `errors=0`):
    - `ingest`: `status=success` (`115.8s`, `49` sources, `9,059` fetched, `34` inserted, `0` error sources).
    - `enrich`: `status=success` (`499.4s`, `55` candidates, `30` enriched [`9` deterministic, `21` LLM], `48,869` Groq tokens, `29` embedded in `2` batches / `5,124` Gemini tokens, `$0.005662` est. USD, `0` errors).
    - `match`: `9/9` active confirmed users succeeded (`4` ran `1` LLM rerank each; verified user `7416c6e7-...` refreshed `12` matches with `4` cached Tier-1 reranks, shifting top rank from `#1 Hevodata (65.6)` -> `#1 GE HealthCare (63.6), #2 Hevodata (61.6), #3 Enterpret (61.38)`).
      - **Hevodata `65.6 -> 61.6` Analysis (Deterministic, NOT LLM instability):** Hevodata received its first LLM enrichment during `run-daily` (`enriched_at=2026-12-06 07:10:58 UTC`, `openai/gpt-oss-20b`), expanding `required_skills` to `10` canonical items without modifying `jobs.content_hash`. Because `rerank_cache_key` keys on `content_hash`, it reused the cached `llm_fit_score=70.0` while `score_candidate_job` recomputed `skill_overlap` (`50.0 -> 40.0`, `candidate_score` `59.0 -> 49.0`), producing `0.4 * 49.0 + 0.6 * 70.0 = 61.6`. *(Note for M9: `rerank_cache_key` uses `jobs.content_hash` rather than `enrichment_content_hash`, so LLM skill enrichment updates retain prior `llm_fit_score` cache hits.)*
    - `notify` & `dispatch`: `notify_queued=0`, `sent=0`, `failed=0` (`notification_baseline_at` initialized on first run for `7416c6e7-...` so existing matches were marked seen with `0` backlog emails).
  - `python -m app.cli seed-dev-notifications` inserted `6` marked `dev-seed:` `inapp` notifications (`3` unread, `3` read) for `7416c6e7-...`.
  - `python -m app.cli notify --preview` sent all 3 sample notification email kinds (`new_strong_match`, `deadline_reminder`, `daily_digest`) to Mailpit (`http://localhost:8025`) with `List-Unsubscribe: <http://localhost:3000/settings>`, escaped HTML/text, and zero PII.
  - `python -m app.cli notify --dry-run`, `run-daily --skip-ingest --skip-enrich --skip-match --dry-run`, and `report --last 7d` ran cleanly against dev Postgres.
  - `app.scheduler.worker` booted under `SelectorEventLoop`, scheduled `daily_pipeline` + `hourly_notification_tick` (`Asia/Kolkata`), and shut down cleanly.
- **Frontend CI Parity & Visual/A11y QA:**
  - `npm run lint` (`eslint`) -> Passed (`0` errors, `0` warnings)
  - `npm run typecheck` (`next typegen && tsc --noEmit`) -> Passed (`0` errors)
  - `npm test` (`vitest run`) -> **`7` test files, `45` tests passed** (including `5` tests in [m8-notifications.test.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/tests/unit/m8-notifications.test.tsx))
  - `npm run build` -> Next.js `16.4.6` compiled `19/19` routes cleanly (`0` errors)
  - Playwright + `@axe-core/playwright` ([m8-notifications.spec.ts](file:///c:/Users/STARK/Documents/GetSwydd/frontend/tests/visual/m8-notifications.spec.ts)): `12` screenshots captured across **`375px`, `768px`, and `1280px`** in **light and dark** modes (empty & populated inbox) + `320px` overflow check + live soft navigation (`/dashboard` <-> `/notifications` unread badge persistence) -> **`0` Axe violations (`wcag2a/aa`, `wcag21aa`, `wcag22aa`)**, **`0` console/hydration errors**, interactive unread badge sync verified across reload.
  - Screenshot artifacts: `m8-notifications-empty-*.png`, `m8-notifications-list-*.png`.

---

## 4. Known Limitations, Notes & M9 Backlog

1. **Known Limitation — Daily Rerank Spends Groq Tokens on Dev/Test Accounts:** `run-daily` and `python -m app.cli match` iterate over all `active` confirmed profiles (`9` users in dev, `8` of which are synthetic/test accounts), spending Groq free-tier tokens (`6,629` tokens across `4` test users in this run) ahead of real student profiles. Consider skipping synthetic test domains (e.g. `@example.edu` / `@example.com`) or adding an explicit `is_test_account` flag in dev/staging.
2. **Known Limitation — Deadline Reminder Scarcity:** `deadline_reminder` (`T-3`, `T-1`) triggers infrequently today because most current ingested Adzuna, Greenhouse, and Lever postings lack explicit `source_field` or high-confidence (`>= 0.80`) deadlines. When curated `manual_csv` campus postings or deadline-bearing feeds are added later, reminders activate automatically without code changes.
3. **M9 Backlog Carried from M7/M8:**
   - **Security, Deletion, Export & Unsubscribe:** `DELETE /api/v1/me` (atomic cascade + storage cleanup), `GET /api/v1/me/export` JSON export, stateless signed RFC 8058 one-click email unsubscribe (`POST /api/v1/notifications/unsubscribe`), IDOR/upload-abuse/rate-limit hardening, retention jobs (`UNCONFIRMED_RESUME_RETENTION_DAYS`, `OLD_MATCH_RETENTION_DAYS`), secret-scanning pre-commit hook, complete `docs/privacy.md` & `docs/phase2-extension-points.md`.
   - **Matching & Enrichment Quality Follow-ups:** Thin Adzuna job descriptions & placeholder scores, LLM score cap/calibration on sparse postings, stricter LLM eligibility claim verification, and keying `rerank_cache_key` on `enrichment_content_hash` (or invalidating on skill changes).
   - **UI Polish & Performance Sweep:** Every-screen polish pass across mobile/desktop light/dark, Lighthouse mobile checks (`>= 90` Performance, `>= 95` Accessibility/Best Practices, `CLS < 0.1`), and clean `make up` / `README.md` verification.

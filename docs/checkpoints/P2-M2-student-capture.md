# Milestone P2-M2 Checkpoint — Student Capture (Paste Text, Private by Default)

**Branch:** `p2/m2-student-capture` (branched from `main` `0651a7a`)  
**Status:** **APPROVED (`p2-m2-approved`)** — Full backend (`199/199` pytest, `16/16` eval, `ruff` + `mypy` clean on `164` source files), frontend (`53/53` vitest, `eslint` + `tsc` + `20/20` routes build), and `24/24` Playwright/`@axe-core/playwright` visual QA captures green. Tagged `p2-m2-approved` and pushed for PR merge into `main`.

---

## 1. What Was Built

1. **Migration `0014` & Model Updates:**
   - Added reversible migration [0014_p2_m2_student_capture_visibility.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/alembic/versions/0014_p2_m2_student_capture_visibility.py) (`revision = "0014_p2_m2_student_capture"`):
     - Adds `jobs.visibility VARCHAR(16) NOT NULL DEFAULT 'shared'` (`ck_jobs_visibility`: `'shared' | 'private'`) and `jobs.owner_user_id UUID NULL REFERENCES users(id) ON DELETE CASCADE` (`ck_jobs_private_owner`: `visibility <> 'private' OR owner_user_id IS NOT NULL`).
     - Makes `jobs.apply_url` nullable (`VARCHAR(1000) NULL`).
     - Extends `ck_jobs_deadline_source` to include `'user_provided'` alongside `'source_field'`, `'llm_extracted'`, and `'none'`.
     - Adds indexes `ix_jobs_visibility_active (visibility, is_active)`, partial `ix_jobs_owner_active (owner_user_id, is_active) WHERE owner_user_id IS NOT NULL`, and `ix_audit_events_user_event_created (user_id, event, created_at)` for rate-limit counting.
   - Removed the dead `"unstop": 30` priority from `SOURCE_PRIORITY` in [jobs/models.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/jobs/models.py) (`greenhouse: 40 > lever: 35 > manual_csv: 25 > adzuna: 10`), updated [test_p2_m1_source_policy_unit.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/unit/test_p2_m1_source_policy_unit.py) (`get_source_priority("unstop") == 0`), and added `"user_provided"` to `DeadlineSource`.

2. **Single Canonical Scoping Function (`visible_jobs_filter`):**
   - Created [job_scope.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/db/repositories/job_scope.py) defining `visible_jobs_filter(user_id)` and `is_job_visible_to_user(job, user_id)` (`visibility = 'shared'` or `visibility = 'private' AND owner_user_id = user_id`).
   - Wired `visible_jobs_filter` across every job query path:
     - [job_repo.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/db/repositories/job_repo.py) (shared dedupe, owner duplicate check, pending enrichment/embedding, labeling sheet, stale sweep / `user_capture` verified-deadline expiry `deactivate_expired_captured_jobs`, ownership-scoped delete)
     - [match_repo.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/db/repositories/match_repo.py) (candidate listing, feed, detail, `user_job_status` mutation returning `404` for other users' private jobs, `list_user_jobs_by_status`, `upsert_single_match`)
     - [notification_repo.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/db/repositories/notification_repo.py) (`load_user_matches`, `load_saved_active_jobs`)
     - [account_repo.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/db/repositories/account_repo.py) (`ExportedAccountRows.captured_jobs` in `GET /api/v1/me/export` + `DELETE /api/v1/me` cascade cleanup)
     - [url_verifier.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/jobs/url_verifier.py) (`visible_jobs_filter(None)` + `origin != 'user_capture'` + `apply_url IS NOT NULL`)
     - [job_ingestion_service.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/services/job_ingestion_service.py) (runs `deactivate_expired_captured_jobs()` while never touching stale sweeps on `user_capture`).

3. **Zero-Fetch Capture Engine, Platform Policy Gate, Quotas & Service (`ADR-047`):**
   - Extended [source_policy.json](file:///c:/Users/STARK/Documents/GetSwydd/backend/config/source_policy.json) and [policy.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/jobs/policy.py) with `domains` + `job_url_path_prefixes`, `match_host`, and `is_kill_switched`.
   - Built [capture.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/jobs/capture.py): strict HTTP/HTTPS + SSRF validation (blocks `localhost`, `.local`, private/loopback/reserved/link-local IPs, credentials), HTML-to-plain-text normalization, email/phone scrubbing, strict refused-platform check on `apply_url` + job-URL-path gate in pasted text (`linkedin.com/jobs/`, `internshala.com/internship/`|`job/`, `naukri.com/job-listings` refused; company social links allowed), `source_label` derivation (`"Source: Unstop"` vs `"Added by you"`), and deterministic extraction.
   - Added untrusted-delimiter prompt [capture_extract_v1.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/llm/prompts/capture_extract_v1.py) (`CaptureLLMExtraction` in [fake_client.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/llm/fake_client.py)).
   - Added settings in [config.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/core/config.py) and [.env.example](file:///c:/Users/STARK/Documents/GetSwydd/.env.example): `CAPTURE_DAILY_USER_LIMIT=10`, `CAPTURE_PREVIEW_DAILY_USER_LIMIT=30`, `CAPTURE_MIN_TEXT_CHARS=80`, `CAPTURE_MAX_TEXT_CHARS=15000`, `CAPTURE_DAILY_LLM_TOKENS=20000`.
   - Built [capture_service.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/services/capture_service.py) and [captures.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/api/captures.py) (`POST /api/v1/captures/preview`, `POST /api/v1/captures/confirm`, `DELETE /api/v1/captures/{job_id}`), wired in [main.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/main.py):
     - Preview enforces `30/day` limit via `audit_events` (`event='capture_preview'`, zero raw text stored) and the `20,000 TPD` rolling 24h Groq budget (falling back cleanly to deterministic extraction when exhausted).
     - Confirm makes **zero chat LLM calls**, enforces `10/day`, detects active shared duplicates (`"This opening is already in GetSwydd."`) and active same-owner private duplicates (`"You already added this opening."`), persists `visibility='private'`, `owner_user_id=user.id`, `deadline_source='user_provided'` (when confirmed), optionally saves initial bookmarked status, embeds under `JOB_PUBLIC_PRIVACY_CTX` when permitted by `GEMINI_TIER`, and scores immediately into the owner's matches without `ADR-035` unembedded hiding (`match_service.py`).
     - Notifications ([rules.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/notifications/rules.py)): skips `new_strong_match` alerts/emails for `origin == 'user_capture'` / `visibility == 'private'`, while retaining trusted `user_provided` deadline reminders and digest inclusion, and handles nullable `apply_url` across templates/emails/exports.

4. **Frontend UI & Generated Types:**
   - Regenerated [api.d.ts](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/types/api.d.ts), exported capture helpers in [api-client.ts](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/lib/api-client.ts), and updated [matches-m7.ts](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/lib/mocks/matches-m7.ts).
   - Built `/capture` ([capture/page.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(app)/capture/page.tsx) & [capture-workspace.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/capture-workspace.tsx)) for paste -> editable preview -> confirm, including duplicate banner link, skills editing, optional link, and daily remaining quota.
   - Updated [matches-dashboard.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/matches-dashboard.tsx), [opportunity-detail-panel.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/opportunity-detail-panel.tsx), [job-detail-view.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/job-detail-view.tsx), and [saved-jobs-workspace.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/saved-jobs-workspace.tsx) with `"Add opening"` navigation, graceful `"No apply link saved"` handling when `apply_url` is `null`, and owner-only `"Delete opening"` controls.

5. **Documentation Updated:**
   - Added `ADR-047` in [docs/decisions.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/decisions.md), updated the `200K TPD` Groq allocation table in [docs/research.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/research.md), updated [docs/privacy.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/privacy.md), [docs/data-model.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/data-model.md), and [docs/sources.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/sources.md).

---

## 2. What Was Tested (Real Results)

- **Migration (`alembic upgrade head`):** Applied `0014_p2_m2_student_capture` cleanly; tested full `upgrade -> downgrade -> upgrade` round-trip in [test_p2_m2_capture_idor.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/integration/test_p2_m2_capture_idor.py).
- **Backend Lint, Formatting & Typecheck:**
  - `.\.venv\Scripts\ruff.exe check app tests`: **`All checks passed!`**
  - `.\.venv\Scripts\ruff.exe format --check app tests`: **`164 files already formatted`**
  - `.\.venv\Scripts\mypy.exe app tests`: **`Success: no issues found in 164 source files`**
- **Full Backend Pytest (`.\.venv\Scripts\pytest.exe -v` — unit + Postgres integration):**
  - **`199 passed, 0 failed`** (`4` pre-existing `httpx` cookie deprecation warnings) in **`542.94s (0:09:02)`**.
  - Includes `29` new tests across [test_p2_m2_capture_unit.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/unit/test_p2_m2_capture_unit.py) and [test_p2_m2_capture_idor.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/integration/test_p2_m2_capture_idor.py) covering: SSRF URL blocking, refused platforms (`apply_url` + job-path regex vs company LinkedIn links allowed), Groq 20K rolling cap fallback, confirm zero-chat-LLM call, cross-user IDOR isolation across match/feed/detail/status/notification/digest/export/dedupe, same-owner duplicate vs shared duplicate UX, `user_provided` deadline reminders & verified-deadline expiry, `new_strong_match` skip for captured jobs, `ADR-035` unembedded feed visibility on `GEMINI_TIER=free`, nullable `apply_url` across templates/export/schemas, and cascade erasure on `DELETE /api/v1/me`.
- **Offline Synthetic Eval (`.\.venv\Scripts\python.exe -m evals.run_eval --mode synthetic --split all`):**
  - **`16/16`** cases passed (**`0` leaks**; post-filter precision `0.988`, recall `1.000`).
- **Frontend CI (`cd frontend`):**
  - `npm run lint`: **`0` errors**
  - `npm run typecheck`: TypeScript & `next typegen` clean (`0` errors)
  - `npm test`: **`10 passed (10)`, `53 passed (53)`** (includes [p2-m2-capture.test.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/tests/unit/p2-m2-capture.test.tsx))
  - `npm run build`: **`20/20`** routes compiled cleanly (`/capture` dynamic route added).
- **Playwright Visual QA & Accessibility (`verify_p2m2_ui.mjs`, `getswydd_test` + `LLM_PRIMARY_PROVIDER=fake`):**
  - **`24` captures** across `/capture`, `/dashboard`, `/jobs/[id]`, and `/saved` at **`375` px, `768` px, and `1280` px** in **light and dark** mode: **`0` console errors**, **`0` horizontal overflow** (including `320px`), **`0` `@axe-core/playwright` WCAG 2.2 AA violations**.
  - Verified end-to-end interactive UI capture preview -> confirm -> immediate feed & detail display (`"Added by you"`, `"No apply link saved"`, `"Closes in 14d · 28 Dec"`, `"Delete opening"`) alongside `"Jobs by Adzuna"` attribution, plus owner delete flow from `/saved`.

### Explicit `apply_url = null` Verification Matrix (Named Tests)
- **Notification In-App (rule evaluation + payload shape):**
  - `test_full_idor_matrix_dedupe_notifications_export_delete_and_expiry` ([test_p2_m2_capture_idor.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/integration/test_p2_m2_capture_idor.py)) — runs `evaluate_user_notifications` (`dry_run=True`) on a private captured job with `apply_url=None` and asserts in-app/email `deadline_reminder` and `daily_digest` drafts are generated without raising and without firing `new_strong_match`.
  - *(Gap queued for `P2-M3` branch start: add a persisted `GET /api/v1/notifications` HTTP integration test with `apply_url=None`, plus `NotificationsCenter` and `SavedJobsWorkspace` unit tests with `apply_url: null` in [m8-notifications.test.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/tests/unit/m8-notifications.test.tsx) / [p2-m2-capture.test.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/tests/unit/p2-m2-capture.test.tsx).)*
- **Notification Email Templates:**
  - `test_email_templates_handle_null_apply_url_cleanly[new_strong_match|deadline_reminder|daily_digest]` ([test_p2_m2_capture_unit.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/unit/test_p2_m2_capture_unit.py)) — renders `render_notification_email` for all three email kinds with `apply_url=None`, verifies `"None"` never appears in text/HTML output, and confirms `/jobs/<id>` fallback links are present.
- **Digests:**
  - `test_full_idor_matrix_dedupe_notifications_export_delete_and_expiry` ([test_p2_m2_capture_idor.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/integration/test_p2_m2_capture_idor.py)) and `test_email_templates_handle_null_apply_url_cleanly[daily_digest]` ([test_p2_m2_capture_unit.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/unit/test_p2_m2_capture_unit.py)).
- **Account Export (`GET /api/v1/me/export`):**
  - `test_full_idor_matrix_dedupe_notifications_export_delete_and_expiry` ([test_p2_m2_capture_idor.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/integration/test_p2_m2_capture_idor.py)) — exports User A's `captured_jobs` row where `apply_url=None` cleanly via `GET /api/v1/me/export`.
- **API Schemas & Endpoints (`Capture` + `Matches`):**
  - `test_validate_capture_apply_url_accepts_public_and_empty` ([test_p2_m2_capture_unit.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/unit/test_p2_m2_capture_unit.py))
  - `test_capture_platform_gate_zero_llm_zero_http_fetch_and_rate_limits` ([test_p2_m2_capture_idor.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/integration/test_p2_m2_capture_idor.py)) (`POST /api/v1/captures` with `"apply_url": None`)
  - `test_capture_budget_caps_and_unembedded_free_tier_feed_visibility` ([test_p2_m2_capture_idor.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/integration/test_p2_m2_capture_idor.py)) (`GET /api/v1/jobs/{id}` returning `apply_url is None`)
- **Frontend Cards & Detail Views:**
  - `"handles null apply_url gracefully and shows Delete opening only for private captures"` ([p2-m2-capture.test.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/tests/unit/p2-m2-capture.test.tsx)) (`CaptureWorkspace`, `OpportunityCard`, `OpportunityDetailPanel`) and Playwright end-to-end visual verification in `verify_p2m2_ui.mjs` (`/dashboard`, `/jobs/[id]`, `/saved` displaying `"No apply link saved"`).

---

## 3. Decisions Made

- **`ADR-047`:** Locked `CAPTURE_DAILY_LLM_TOKENS = 20_000` (`25K + 50K + 95K + 20K + 10K buffer = 200K TPD`), scrubbed third-party posting text embedded under `JOB_PUBLIC_PRIVACY_CTX` while guaranteeing `user_capture` openings never hide under `ADR-035` when unembedded, trusted `user_provided` deadlines (`deadline_source` CHECK extended in `0014`), `30/day` preview counter via `audit_events` (`ix_audit_events_user_event_created`) with zero raw preview text stored, and documented the decision-only boundary for optional community sharing in a later milestone.

---

## 4. Not Verified / Known Limits & P2-M3 Dependencies

- **Real Groq Preview Latency / Live Provider Capture (`offline-fake` tested only):** Capture preview was verified end-to-end in integration tests and Playwright under `LLM_PRIMARY_PROVIDER=fake` (`CaptureLLMExtraction`); live Groq latency/accuracy on arbitrary Unstop copy-paste text will be monitored manually during interactive dev testing.
- **Mobile 375px `p2m2-capture` Step 2 visual check:** Verified clean preview -> confirm & edit forms with zero horizontal overflow at `375px`, `768px`, and `1280px` light/dark; desktop Step 1 initial empty textarea state is covered by Vitest ([p2-m2-capture.test.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/tests/unit/p2-m2-capture.test.tsx)).
- **Extension Sharing Future Boundary (Decision Only):** Optional sharing to public/shared feed remains intentionally unbuilt (`ADR-047`).
- **Pre-existing Landing Axe & Full Lighthouse:** Unchanged (`P2-M7` hardening list).
- **`P2-M3` Dependencies on `P2-M2`:** Chrome MV3 extension `"Save to GetSwydd"` will submit rendered-DOM extracted fields through the `P2-M2` capture contracts (`POST /api/v1/captures/preview` / `confirm`, `visible_jobs_filter`, `visibility='private'`, zero Unstop server/extension API calls).

---

## 5. Screenshots Captured (Brain Artifact Directory)

- `/capture` (`6`): `p2m2-capture-{light,dark}-{mobile-375,tablet-768,desktop-1280}.png`
- `/dashboard` (`6`): `p2m2-dashboard-{light,dark}-{mobile-375,tablet-768,desktop-1280}.png`
- `/jobs/[id]` (`6`): `p2m2-job-detail-{light,dark}-{mobile-375,tablet-768,desktop-1280}.png`
- `/saved` (`6`): `p2m2-saved-{light,dark}-{mobile-375,tablet-768,desktop-1280}.png`

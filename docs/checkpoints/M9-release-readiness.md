# Milestone M9 Checkpoint — Hardening, Privacy Controls, UI Polish & Release Readiness

**Branch:** `feat/m9-hardening-release` (branched from `main` `3784aa7` after `m8-approved`)
**Status:** **APPROVED (`m9-approved`)**

---

## 1. What Was Built

### Gate 1 — Backend Privacy, Security, Retention & Carried Quality Fixes
- **Right to Erasure & Portability ([account_repo.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/db/repositories/account_repo.py), [account_service.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/services/account_service.py), [me.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/api/me.py), [auth.py (schemas)](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/schemas/auth.py)):**
  - `GET /api/v1/me/export` (`10/hour`, `Content-Disposition: attachment`, `Cache-Control: no-store`): exports user profile, preferences, resumes (without `storage_key`), profiles/skills (without vectors), statuses, matches, and notifications, while omitting `password_hash`, lockout counters, and token hashes.
  - `DELETE /api/v1/me` (`require_csrf`, `5/15 minutes` rate limit via `get_user_or_ip_rate_limit_key`): verifies **both** current Argon2 password (`401 INVALID_CREDENTIALS` on wrong password with zero data/cookie changes) **and** `confirmation == "DELETE"`, atomically deletes all user rows (`profiles` before `resumes` due to `ON DELETE RESTRICT`), logs non-PII `account_deleted` event, unlinks stored binaries from `StorageBackend`, and clears auth cookies.
- **Scanner-Safe RFC 8058 One-Click Unsubscribe ([security.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/core/security.py), [notifications.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/api/notifications.py), [notification_service.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/services/notification_service.py), [notification_repo.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/db/repositories/notification_repo.py), [email_service.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/services/email_service.py), [email.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/notifications/channels/email.py), [templates.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/notifications/templates.py)):**
  - Signs stateless HS256 `email_unsubscribe` JWTs (`90d` TTL) and emits `List-Unsubscribe` + `List-Unsubscribe-Post: List-Unsubscribe=One-Click`.
  - `GET /api/v1/notifications/unsubscribe` is strictly **read-only** (renders HTML confirmation form with a POST button so link scanners/prefetchers never mutate preferences).
  - `POST /api/v1/notifications/unsubscribe` verifies the signed token and removes `"email"` from `preferences.notification_channels` while preserving `"inapp"`.
- **Retention Cleanup & Non-Prod Synthetic-User Filter ([retention_service.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/services/retention_service.py), [match_repo.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/db/repositories/match_repo.py), [pipeline.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/scheduler/pipeline.py), [cli.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/cli.py), [config.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/core/config.py)):**
  - Added `python -m app.cli cleanup-retention [--dry-run]` (`UNCONFIRMED_RESUME_RETENTION_DAYS=30`, `OLD_MATCH_RETENTION_DAYS=90`, preserving active/confirmed resumes and `saved`/`applied` items). Daily pipeline auto-cleanup is gated off by default (`enable_daily_retention_cleanup = False`) until operator confirms dry-run output.
  - `run-daily` and `match` skip `MATCH_SKIP_TEST_EMAIL_DOMAINS` (`example.edu,example.com`) when `APP_ENV != "production"`, with `--include-test-users` CLI override.
- **Carried M7/M8 Quality Fixes & API Security Headers ([scoring.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/matching/scoring.py), [rerank.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/matching/rerank.py), [match_service.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/services/match_service.py), [rules.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/notifications/rules.py), [main.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/main.py)):**
  - **Sparse listing cap:** `is_sparse_job_listing` flags truncated/`Jobs by Adzuna` snippets with `<= 550` chars and `< 3` skills, caps score at `match_sparse_job_max_score = 50.0` (`< 55`, priority `"ok"`), surfaces `SPARSE_LISTING_NOTE` in `red_flags`, and excludes sparse listings from `new_strong_match` and digest strong matches.
  - **Enrichment cache invalidation:** `effective_rerank_content_hash` adds enrichment completion state and skills fingerprint so newly enriched jobs (`Hevodata` M8 insight) invalidate stale pre-enrichment `rerank_cache_key` entries cleanly.
  - **Stricter eligibility verification:** `verify_match_judgement` cross-checks batch graduation years, cohort mismatches, experience-year contradictions, and hallucinated CGPA thresholds.
  - **Security headers:** FastAPI attaches `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy`, and `Cache-Control: no-store` on `/api/v1/auth` and `/api/v1/me`.

### Gate 2 — Settings Controls, `/unsubscribe`, CSP & Performance Polish, Lighthouse & Final Docs
- **Frontend UI & Types ([api.d.ts](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/types/api.d.ts), [settings-form.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/settings-form.tsx), [unsubscribe-panel.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/unsubscribe-panel.tsx), [unsubscribe/page.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(marketing)/unsubscribe/page.tsx), [privacy/page.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(marketing)/privacy/page.tsx)):**
  - Regenerated `src/types/api.d.ts` from updated OpenAPI schema.
  - Added `"Download my data (JSON)"` export and `"Delete my account"` Radix dialog (requiring current password + `"DELETE"` text) to `/settings`.
  - Added scanner-safe `/unsubscribe?token=...` route that never mutates on `GET`/mount and triggers `POST /api/v1/notifications/unsubscribe` only on click.
  - Updated copy across `/privacy`, `/signup`, and onboarding text preview cleanly.
- **CSP Tightening & Mobile LCP/Performance Optimization ([next.config.ts](file:///c:/Users/STARK/Documents/GetSwydd/frontend/next.config.ts), [login/page.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(auth)/login/page.tsx), [signup/page.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(auth)/signup/page.tsx), [fit-ring.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/fit-ring.tsx), [providers.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/providers.tsx), [parsing-reveal.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/parsing-reveal.tsx)):**
  - Dropped `'unsafe-eval'` from production `Content-Security-Policy` in `next.config.ts` (`NODE_ENV === "production"`).
  - Removed outer `<Suspense>` skeleton wrappers blocking SSR paint on `/login` and `/signup` (improving `/login` Lighthouse LCP from `6,168ms` / Perf `73` to **`1,080ms` / Perf `95`**) and localized Framer Motion (`MotionConfig`) cleanly to `ParsingReveal` with pure CSS `FitRing`.
- **Phase 1 Documentation ([privacy.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/privacy.md), [phase2-extension-points.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/phase2-extension-points.md), [README.md](file:///c:/Users/STARK/Documents/GetSwydd/README.md), [Makefile](file:///c:/Users/STARK/Documents/GetSwydd/Makefile)):**
  - Completed data inventory + M9 erasure/export/unsubscribe docs in `docs/privacy.md`, full Section 19 HITL Phase 2 specification in `docs/phase2-extension-points.md`, and quickstart + `make ui-check` Lighthouse automation (`scripts/lighthouse-audit.mjs`).

---

## 2. Verification & Audit Results

- **Backend CI Parity:**
  - `ruff check app tests evals`: **passed (`All checks passed!`)**
  - `ruff format --check app tests evals`: **passed (`169 files already formatted`)**
  - `mypy app tests evals`: **passed (`Success: no issues found in 161 source files`)**
  - `alembic upgrade head` (`getswydd_test`): **passed**
  - `pytest -v` (full unit + Postgres integration suite including [test_m9_hardening_unit.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/unit/test_m9_hardening_unit.py) & [test_m9_hardening.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/integration/test_m9_hardening.py)): **`143 passed, 0 failed`** (`271.05s`)
- **Offline Synthetic Evals (after M9 fixes):**
  - `evals.run_eval --mode synthetic --split all`: **`16/16`**, contact **`100.0%`**, post-filter P/R **`0.988 / 1.000`**, **`0`** DPDP/contact/URL leaks
  - `evals.deadline_eval --mode fake --dataset synthetic --split all`: **`48/48` (`100.0%`)**, `0` false deadlines, `7/7` low-confidence compliant
  - `evals.match_eval --mode fake`: **`144/144` (`100.0%`)**, calibrated LOPO margin **`80.53`**, `0` hallucinations
- **Dev DB Checks (`cleanup-retention --dry-run` & Hero Real Match Re-Run):**
  - `cleanup-retention --dry-run`: `resumes=0 files=0 matches=0 notifications=0` (confirmed active resume/profile on `7416c6e7-9c94-4272-bc13-3c60b0120333` intact).
  - Full git history scan (`docker run --rm ... zricethezav/gitleaks:v8.21.2 detect --source="/repo" --log-opts="--all" --redact`): **`118` commits scanned, `0` leaks found**.
  - Clean-checkout fresh clone verification (`git clone` -> `Copy-Item .env.example .env` -> `docker compose up -d` -> fresh `.venv` + `pip install -e . --group dev` -> `alembic upgrade head` -> `ruff`/`mypy`/`pytest` -> `npm ci`/`lint`/`typecheck`/`vitest`/`next build`): **passed** after fixing `setuptools` flat-layout package discovery in [pyproject.toml](file:///c:/Users/STARK/Documents/GetSwydd/backend/pyproject.toml) (`[tool.setuptools.packages.find] include = ["app*"]`) and adding Windows/direct-CLI fallback notes in [README.md](file:///c:/Users/STARK/Documents/GetSwydd/README.md).
  - Re-running `match` for `7416c6e7-9c94-4272-bc13-3c60b0120333` capped **`8/8`** Adzuna jobs in the feed (`GE HealthCare — Intern` dropped **`63.6 -> 39.0`**, ranked `#4` behind `Hevodata`, `Enterpret`, `CloudSEK`).
- **Frontend CI, Playwright Polish Sweep & Lighthouse Mobile (`next start` prod build):**
  - `npm run lint`: **0 errors, 0 warnings**
  - `npm run typecheck`: **0 errors**
  - `npm test`: **`8 test files passed (8)`, `49 tests passed (49)`** ([m9-settings-unsubscribe.test.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/tests/unit/m9-settings-unsubscribe.test.tsx) + all M1–M8 suites)
  - `npm run build`: Next.js `16.4.6` production build compiled all routes cleanly (`19/19` pages)
  - `tests/visual/m9-polish-e2e.spec.ts`: **`2 passed`** across public (`/`, `/login`, `/signup`, `/privacy`, `/unsubscribe`, `/styleguide`) and full authenticated E2E journey (`signup -> upload -> confirm -> dashboard -> Save -> /saved -> /notifications -> /settings export JSON -> wrong/valid DELETE /me -> redirect -> HTTP 401 on cleared session and replayed pre-delete access_token cookie`) at `375px`, `768px`, `1280px` light/dark, `320px` overflow `0`, `@axe-core/playwright` **`0` violations**, **`0` console errors**
  - **Lighthouse Mobile Audit (`npm run audit:lighthouse`):**
    - `landing (/)`: **Perf=`90`, A11y=`100`, BestPractices=`96`, CLS=`0.0000`**, LCP=`1300ms`
    - `login (/login)`: **Perf=`95`, A11y=`100`, BestPractices=`96`, CLS=`0.0000`**, LCP=`1080ms`
    - `dashboard (/dashboard)`: **Perf=`96`, A11y=`98`, BestPractices=`100`, CLS=`0.0000`**, LCP=`857ms`
  - Representative artifacts copied to brain artifacts dir: `m9-settings-light-desktop-1280.png`, `m9-settings-dark-desktop-1280.png`, `m9-settings-light-mobile-375.png`, `m9-unsubscribe-light-desktop-1280.png`, `m9-unsubscribe-dark-mobile-375.png`, `m9-dashboard-dark-desktop-1280.png`.

---

## 3. Pre-Launch Checklist (Before Opening to Real External Users)

1. **CSP Nonce Hardening (`frontend/next.config.ts` / `frontend/src/proxy.ts`):** Production `Content-Security-Policy` currently allows `'unsafe-inline'` for `script-src` and `style-src` (Next.js App Router runtime/Tailwind compatibility). Migrate to per-request nonce-based CSP before public production launch.
2. **Production API Origin in `connect-src`:** Add the explicit production API origin to CSP `connect-src` if frontend and backend deploy on separate origins rather than a same-origin reverse proxy rewrite.
3. **`GEMINI_TIER=paid` for Semantic Matching:** Switch from `GEMINI_TIER=free` (which blocks all real-user Gemini calls including profile embeddings and scanned-PDF fallback) to `GEMINI_TIER=paid`, or switch embeddings to an approved alternative embedding backend.
4. **Groq Paid Tier + Zero Data Retention (ZDR):** Upgrade Groq above ~7–8 active users/day (`125k` post-reserve TPD ÷ `15k`/user daily cap) and verify ZDR is enabled in GroqCloud Console -> Data Controls before real user resumes are processed.
5. **Real SMTP & Domain Authentication:** Replace Mailpit with a real SMTP provider (`SMTP_HOST`, `SMTP_PORT=587` STARTTLS, verified `EMAIL_FROM`) and verify DNS SPF, DKIM, and DMARC records plus RFC 8058 unsubscribe headers.
6. **Always-On Worker & Heartbeat Alert:** Run `python -m app.scheduler.worker` in a dedicated always-on single-replica container with uptime/heartbeat alerting if the `06:00 IST` daily pipeline run misses or stalls.
7. **Retention Cleanup Gate:** Keep `ENABLE_DAILY_RETENTION_CLEANUP=false` (automatic retention purge in `run-daily` disabled) until explicitly approved by Hero.

---

## 4. Known Items & Approval Sign-Off

- **Dev Seed Notifications:** Cleared (`seed-dev-notifications --clear`: `cleared=6 user_id=7416c6e7-9c94-4272-bc13-3c60b0120333`).
- **Auto-Retention Flag:** `ENABLE_DAILY_RETENTION_CLEANUP` remains `false` by default until Hero approves enabling automated daily purges.
- **Phase 1 Complete:** Approved and tagged **`m9-approved`**, merged into `main`.

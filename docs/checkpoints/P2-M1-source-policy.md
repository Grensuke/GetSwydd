# Milestone P2-M1 Checkpoint — Source Policy Registry, Origin Fields & Attribution

**Branch:** `p2/m1-source-policy` (branched from `main` `8e786cf`)  
**Status:** **APPROVED (`p2-m1-approved`)** — Full CI (`170/170` backend pytest, `16/16` eval, `51/51` frontend vitest, `19/19` routes, `18/18` Playwright/Axe captures) green; pushed for PR merge into `main`.

---

## 1. What Was Built

1. **Declarative Platform Source Policy & Enforcement (`ADR-046`):**
   - Added [backend/config/source_policy.json](file:///c:/Users/STARK/Documents/GetSwydd/backend/config/source_policy.json) keyed by platform/source (`adzuna`, `greenhouse`, `lever`, `manual_csv`, `user_capture`, `unstop`, `internshala`, `naukri`, `linkedin`) with `allowed_methods`, `refused_methods` (reason map), declarative `sharing` (`full | minimal_facts | none`), `origin`, `default_source_label`, `terms_url`, `terms_reviewed_on`, and `kill_switch`.
   - Set **Unstop** `allowed_methods: ["user_capture"]` only and explicitly refused `"public_fetch"` *(JS-only Angular CSR shell)* and `"public_api"` *(`/api/v2/public/` falls under `Disallow: /api/*` in `robots.txt`)*. Blocked **Internshala**, **Naukri**, and **LinkedIn** (`allowed_methods: []`).
   - Built typed `SourcePolicy` engine in [backend/app/jobs/policy.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/jobs/policy.py) with fail-closed unlisted-source rejection, method checks, JSON `kill_switch` support, and `SOURCE_POLICY_DISABLED_SOURCES` env kill-switch support ([config.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/core/config.py), [.env.example](file:///c:/Users/STARK/Documents/GetSwydd/.env.example)).
   - Added `PolicyViolationError` (`403 SOURCE_POLICY_VIOLATION`) in [backend/app/core/errors.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/core/errors.py).

2. **Schema Migration `0013` & Model Updates:**
   - Added reversible migration [0013_p2_m1_source_policy_origin.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/alembic/versions/0013_p2_m1_source_policy_origin.py):
     - Widens `job_sources.kind` CHECK to `('adzuna', 'greenhouse', 'lever', 'manual_csv', 'user_capture')` — using generic `'user_capture'` rather than `'unstop'`.
     - Adds `jobs.origin VARCHAR(24)` with CHECK `origin IN ('official_api', 'user_capture', 'manual_csv')` (omitting `'unstop_fetch'`) and index `ix_jobs_origin`.
     - Adds `jobs.source_label VARCHAR(120)` backfilled to `'Jobs by Adzuna'` for `adzuna` rows, `'Added by you'` for `user_capture` rows, and `NULL` for Greenhouse/Lever/`manual_csv` rows.
   - Updated [db/models/job.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/db/models/job.py), [jobs/models.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/jobs/models.py), and [jobs/normalize.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/jobs/normalize.py) (`SOURCE_PRIORITY`: `greenhouse: 40 > lever: 35 > unstop: 30 > manual_csv: 25 > adzuna: 10`).

3. **Pipeline, Adapter & Stale-Sweep Safety:**
   - Enforced `SourcePolicy.require(...)` inside [JobIngestionService](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/services/job_ingestion_service.py) and every adapter (`adzuna.py`, `greenhouse.py`, `lever.py`, `manual_csv.py`). Explicit disallowed targets commit audit telemetry (`pipeline_runs.stats_json["policy_violations"]`) and raise `PolicyViolationError`; `ingest --source all` records violations without aborting healthy sources.
   - Guarded [job_repo.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/db/repositories/job_repo.py) & `JobIngestionService` so `kind = 'user_capture'` sources are never retired by `retire_missing_sources`, never resolved into adapters by `ingest --source all` / daily cron (zero network calls), and never marked stale by `deactivate_stale_for_source` (`Job.origin != 'user_capture'`).
   - Confirmed [unstop_spike.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/scripts/unstop_spike.py) carries the one-off non-re-runnable header comment.

4. **Match API & Minimal UI Attribution:**
   - Exposed `origin` and `source_label` on `MatchJobSummaryPublic` ([schemas/match.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/schemas/match.py), [match_service.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/services/match_service.py)) and regenerated [frontend/src/types/api.d.ts](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/types/api.d.ts).
   - Added [getJobSourceAttribution](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/lib/job-format.ts) and `<SourceAttribution />` ([source-attribution.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/source-attribution.tsx)), wired into [opportunity-card.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/opportunity-card.tsx), [opportunity-detail-panel.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/opportunity-detail-panel.tsx), and [saved-jobs-workspace.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/saved-jobs-workspace.tsx). Renders `"Jobs by Adzuna"` (`https://www.adzuna.in`) and non-official `user_capture` labels (`"Source: Unstop"`, `"Added by you"`) while omitting Greenhouse, Lever, and manual noise.

5. **Documentation Updated:**
   - Recorded `ADR-046` in [docs/decisions.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/decisions.md) and updated [docs/data-model.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/data-model.md) and [docs/sources.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/sources.md).

---

## 2. What Was Tested (Real Results)

- **Migrations:**
  - `alembic upgrade head` -> applied `0013_p2_m1_source_policy_origin` cleanly.
- **Backend Lint, Formatting & Typecheck:**
  - `uv run ruff check app tests`: **`All checks passed!`**
  - `uv run ruff format --check app tests`: **`156` files already formatted**
  - `uv run mypy app tests`: **`Success: no issues found in 156 source files`**
- **Full Backend Test Suite (`pytest -v` — unit + Postgres integration):**
  - **`170 passed, 0 failed`** (`4` pre-existing `httpx` cookie warnings) in **`339.81s`**
  - Includes `19` new unit tests in [test_p2_m1_source_policy_unit.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/unit/test_p2_m1_source_policy_unit.py) and `8` new Postgres integration tests in [test_p2_m1_source_policy.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/integration/test_p2_m1_source_policy.py) covering: Unstop refusing `public_fetch` and `public_api` while allowing `user_capture`; kill switches; `ingest --source all` with `user_capture` making zero network calls; stale sweep leaving `user_capture` untouched; zero regression on existing `manual_csv` behavior; and `origin` / `source_label` match API serialization.
- **Offline Synthetic Eval (`python -m evals.run_eval --mode synthetic --split all`):**
  - **`16/16`** passed (`0` leaks).
- **Frontend CI (`cd frontend`):**
  - `npm run lint`: **`0` errors**
  - `npm run typecheck`: **`0` errors**
  - `npm test`: **`9 test files passed (9)`, `51 tests passed (51)`** (includes [p2-m1-source-attribution.test.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/tests/unit/p2-m1-source-attribution.test.tsx))
  - `npm run build`: **`19/19`** routes compiled cleanly.
- **Playwright Visual QA & Accessibility (`getswydd_test` seeded with Adzuna, Greenhouse, `manual_csv`, and Unstop `user_capture` rows + ephemeral `uvicorn` & `next start`):**
  - **`18` captures** across `/dashboard`, `/jobs/[id]`, and `/saved` at `375`, `768`, and `1280` px in light and dark mode: **`0` console errors**, **`0` horizontal overflow** (including `320px`), **`0` `@axe-core/playwright` WCAG 2.2 AA violations**.
  - Verified `"Jobs by Adzuna"` and `"Source: Unstop"` appear cleanly while `"Greenhouse"`, `"Placement Cell"`, and `"Added manually"` do not render.
  - Captures written in brain artifact directory: `p2m1-dashboard-{light,dark}-{mobile-375,tablet-768,desktop-1280}.png`, `p2m1-job-detail-{light,dark}-{mobile-375,tablet-768,desktop-1280}.png`, `p2m1-saved-{light,dark}-{mobile-375,tablet-768,desktop-1280}.png`.

---

## 3. Decisions Made

- **`ADR-046`:** Chose platform-keyed `backend/config/source_policy.json` decoupled from `job_sources.kind = 'user_capture'`; enforced `origin IN ('official_api', 'user_capture', 'manual_csv')`; kept `sharing` declarative in P2-M1 so existing `manual_csv` listings remain unchanged; kept card UI attribution limited to `"Jobs by Adzuna"` and non-official `user_capture` labels.

---

## 4. Known Issues & P2-M2 Dependencies

- **Declarative `sharing` not yet enforced:** P2-M1 documents `sharing` (`full | minimal_facts | none`) in `source_policy.json` without filtering feeds by owner. **P2-M2** will add `created_by_user_id` ownership and private-by-default isolation for student-captured rows (`user_capture`).
- **Lighthouse audit not re-run in P2-M1:** Visual QA verified `0` Axe violations, `0` console errors, and `0` horizontal overflow across all three changed routes; full Lighthouse rerun stays on the **P2-M7** release hardening checklist (alongside the P2-M0 `/` landing Axe items).
- **`P2-M2` Dependencies on `P2-M1`:** Depends directly on migration `0013` (`jobs.origin = 'user_capture'`, `jobs.source_label`, `job_sources.kind = 'user_capture'`) and `SourcePolicy.require("unstop", "user_capture")` / `SOURCE_PRIORITY["unstop"] = 30`.

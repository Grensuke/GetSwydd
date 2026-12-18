# Hackathon Task R1 Checkpoint — Natural-Language Job Search

- **Status:** **READY FOR REVIEW — STOPPED AT CHECKPOINT**
- **Branch:** `hw/r1-nl-search` (branched from `main` at `5861b35`; not merged)
- **Commits on `hw/r1-nl-search`:**
  - `4862d93` — `docs(r1): record ADR-053 NL search architecture, QUERY_ANON_PRIVACY_CTX, and privacy disclosures`
  - `20d9c81` — `feat(search): add QUERY_ANON_PRIVACY_CTX and deterministic-first NL query parser`
  - `afbbefc` — `feat(api,db): add saved_searches migration 0021, pgvector search engine, and alerts stage`
  - `9198abe` — `feat(frontend): add /search NL chips workspace, saved searches UI, and i18n strings`
  - `5ee2cc7` — `fix(frontend): fit Search nav link cleanly at 360px mobile and 768px tablet`
  - `d8bd0a3` — `test,perf(r1): add 34-case search_eval, 20-user perf benchmark, and Playwright Axe suite`
  - `2823452` — `fix(r1,tests): preserve resolve_privacy_context default purpose and pin digest test clock`
- **Alembic Head:** `0021_hw_r1_saved_searches` (reversible `upgrade` and `downgrade`)

---

## 1. Summary of What Was Built

### A. Deterministic-First NL Query Parser & `QUERY_ANON_PRIVACY_CTX`
- **Modules:** [pii_scrub.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/search/pii_scrub.py), [parser.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/search/parser.py), [privacy.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/llm/privacy.py), [search_parse_v1.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/llm/prompts/search_parse_v1.py), [fake_client.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/llm/fake_client.py), [search.py schemas](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/schemas/search.py).
- **Deterministic Extraction First:** Matches canonical skills from `skills_taxonomy.json`, city aliases/hubs via `app/core/locations.py`, `internship` vs `job` role types, INR pay (`15k`, `15,000/month`, `6 LPA`, `₹20000`), and `remote_only` (`remote`, `wfh`, `work from home`, `onsite`/`on-site`), returning `ParsedQuery` with per-field confidence and `unresolved_spans`.
- **Anonymous LLM Fallback Only for Unresolved Spans:** Scrubs email/phone/URL/Aadhaar/PAN/digits-only PII via `scrub_query_pii()`, caches by normalized query SHA-256 hash (`search_parse_cache_ttl_seconds = 86400`), enforces strict JSON validation and a dedicated daily pool (`search_parse_daily_llm_tokens = 20000`), and falls back gracefully to deterministic filters with a user-visible note if the LLM or budget fails.
- **Strict Privacy Isolation (`ADR-053`):** Added `QUERY_ANON_PRIVACY_CTX` (`is_real_user_data=False`, `is_anonymous_query=True`, `purpose="nl_search_query_anon"`), allowing free-tier Gemini **only** when zero user ID, profile facts, resume text, or unmasked PII are present. All user-scoped flows (`resolve_privacy_context`, `ADR-049`) continue keeping free-tier Gemini blocked and using Groq ZDR only. Updated [decisions.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/decisions.md), [privacy.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/privacy.md), and [research.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/research.md).

### B. Search Engine & API Endpoints
- **Modules:** [engine.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/search/engine.py), [search_service.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/services/search_service.py), [search.py API](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/api/search.py), [search_repo.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/db/repositories/search_repo.py), [scoring.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/matching/scoring.py), [main.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/main.py).
- **Endpoints:** Cookie + CSRF (`X-Requested-With: GetSwydd`) + rate-limited + `visible_jobs_filter` scoping:
  - `POST /api/v1/search/parse` — returns parsed `SearchFilters`, confidence, `unresolved_spans`, and cache/LLM metadata.
  - `POST /api/v1/search` — overrides stored feed preferences for the active query (returning `override_note`), filters active visible India-eligible openings, computes `pgvector` `cosine_distance` in SQL against precomputed `384`-d `BAAI/bge-small-en-v1.5` embeddings (zero LLM calls and zero runtime embedding inference at query time), ranks by existing resume-match score with query relevance tie-break, and renders deterministic reasons.

### C. Saved Searches & Daily Alerts Stage
- **Database & Lifecycle:** [0021_hw_r1_saved_searches.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/alembic/versions/0021_hw_r1_saved_searches.py), [search.py model](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/db/models/search.py), [notification.py model](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/db/models/notification.py), [account_repo.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/db/repositories/account_repo.py), [account_service.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/services/account_service.py).
- **CRUD & Privacy Controls:** `saved_searches` table capped at `10` active/paused searches per user (`422 SAVED_SEARCH_LIMIT_REACHED`), owner-scoped CRUD (`GET/POST /api/v1/saved-searches`, `PATCH/DELETE /api/v1/saved-searches/{search_id}` returning `404` across users), exported under `GET /api/v1/me/export` (`saved_searches`), and deleted cleanly via `DELETE /api/v1/me`.
- **Daily Alerts (Stage 4b):** [alerts.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/search/alerts.py), [pipeline.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/scheduler/pipeline.py), [templates.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/notifications/templates.py). Runs against jobs with `first_seen_at > last_run_at`, creates `saved_search_match` notifications (with unique dedupe key per `(user_id, search_id, job_id, channel)`), respects email verification, quiet hours, and per-user daily caps, and updates `last_run_at` only on live execution.

### D. Frontend `/search` & Isolated Localization Dictionary
- **Modules:** [search/page.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(app)/search/page.tsx), [search-workspace.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/search-workspace.tsx), [search-strings.ts](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/lib/i18n/search-strings.ts), [app-shell.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/app-shell.tsx), [notifications-center.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/notifications-center.tsx), [server-auth.ts](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/lib/server-auth.ts), [api-client.ts](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/lib/api-client.ts), [api.d.ts](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/types/api.d.ts).
- **UI Features:** Natural-language input + example pills, editable filter chips (`Skill`, `Location`, `Min pay`, `Type`, `Workplace`, `Keyword`), manual controls to add/remove city, skill, minimum INR stipend, type, and remote/on-site, preference-override notice, ranked match cards with FitRing %, reasons, skill chips, original `apply_url` button, and a Saved Searches panel (save, run, pause/resume alerts, delete). All new user-facing copy lives in `SEARCH_STRINGS` with zero concatenated sentence fragments for future i18n substitution.

---

## 2. Active Pool, Performance & Evaluation Results

- **Active Job Pool (`getswydd` dev Postgres, `WHERE is_active = true`):**
  - `shared` / `official_api`: **`793`** jobs (`514` with `384`-d embeddings)
  - `private` / `user_capture`: **`2`** jobs (`0` with embeddings)
  - Total active pool: **`795`** jobs (`500+` satisfied); `0` leftover synthetic benchmark/QA users (`r1.perf.%` / `hero.r1.qa.%`).
- **20-Concurrent-User Performance ([perf_search.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/scripts/perf_search.py), `--concurrency 20 --rounds 3`, 60 requests per endpoint):**
  - `active_pool=793`, `errors=0`
  - `/api/v1/search/parse`: **`parse_p50=391.0ms`**, **`parse_p95=5330.6ms`** *(cold/uncached fallback on unresolved `"paying 6 LPA"` token before cache warmup)*
  - `/api/v1/search`: **`search_p50=684.7ms`**, **`search_p95=1188.6ms`** (`1.19s` — passes `< 3s` p95 requirement)
- **Parser Evaluation ([search_eval.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/evals/search_eval.py), `--mode fake`, 34 labeled queries):**
  - `skills`: **`34/34 (100.0%)`**
  - `locations`: **`34/34 (100.0%)`**
  - `opportunity_type`: **`34/34 (100.0%)`**
  - `min_stipend_inr`: **`34/34 (100.0%)`**
  - `remote_only`: **`34/34 (100.0%)`**
  - `pii_leaks`: **`0`**

---

## 3. Full Verification Results

- **Backend CI (after final commit `2823452`):**
  - `.venv\Scripts\python.exe -m ruff check app tests evals scripts` -> **All checks passed**
  - `.venv\Scripts\python.exe -m ruff format --check app tests evals scripts` -> **`233` files already formatted**
  - `.venv\Scripts\python.exe -m mypy app tests evals scripts` -> **`Success: no issues found in 225 source files`**
  - `.venv\Scripts\python.exe -m evals.search_eval --mode fake` -> **`34/34 (100.0%)`** per field, **`pii_leaks: 0`**
  - `.venv\Scripts\python.exe -m pytest -q` -> **`273 passed in 483.82s`** (`0 failed`, `0 skipped`; covers unit parser/privacy tests in [test_hw_r1_search_parser.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/unit/test_hw_r1_search_parser.py) and Postgres integration tests in [test_hw_r1_search_api.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/integration/test_hw_r1_search_api.py) including `0021` upgrade/downgrade cycle, preference override, `429` rate limit, 10-search cap, cross-user IDOR `404`, `/me/export` + `DELETE /me`, and Stage 4b alert dedupe + quiet hours)
- **Frontend CI (after final commit `5ee2cc7`):**
  - `npm run lint` (`eslint`) -> **`0` errors**
  - `npm run typecheck` (`next typegen && tsc --noEmit`) -> **`0` errors**
  - `npx vitest run --maxWorkers=2` -> **`15 passed (15)` files, `64 passed (64)` tests** (including [hw-r1-search.test.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/tests/unit/hw-r1-search.test.tsx))
  - `npm run build` -> **`21/21` routes built cleanly**
- **Playwright Visual & Accessibility QA ([hw-r1-search.spec.ts](file:///c:/Users/STARK/Documents/GetSwydd/frontend/tests/visual/hw-r1-search.spec.ts)):**
  - `npx playwright test tests/visual/hw-r1-search.spec.ts --workers=1 --reporter=line` -> **`1 passed (18.9s)`**
  - Verified **`0` horizontal overflow**, **`0` WCAG 2.2 AA Axe violations**, and **`0` console/page errors** across `360px` mobile, `768px` tablet, and `1280px` desktop in both light and dark modes.
  - Visually inspected screenshots in artifacts directory:
    - `hw-r1-search-light-mobile-360.png`, `hw-r1-search-dark-mobile-360.png`
    - `hw-r1-search-light-tablet-768.png`, `hw-r1-search-dark-tablet-768.png`
    - `hw-r1-search-light-desktop-1280.png`, `hw-r1-search-dark-desktop-1280.png`

---

## 4. Known Notes & Next Gate

- During concurrent load testing (`perf_search.py`), `"React full-time jobs in Hyderabad paying 6 LPA"` leaves the word `"paying"` unresolved after stipend extraction and exercises the anonymous LLM fallback path on cold cache (`parse_p95=5330.6ms`), while repeated queries hit the normalized query hash cache and actual ranked job search (`/api/v1/search`) runs purely on SQL + precomputed embeddings (`search_p95=1188.6ms`).
- Stopped at checkpoint as instructed; awaiting Hero's review before tagging or merging `hw/r1-nl-search` into `main` (and remember to re-check Alembic revision numbering if R2 merges first).

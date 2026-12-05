# Milestone M7 Checkpoint — Matching Engine, Dashboard & Job Tracker

**Branch:** `feat/m7-matching-dashboard` (branched from `main` `57523f4` after `m6-approved` `215323d`)
**Status:** **PENDING HERO REVIEW (`m7-approved` NOT YET TAGGED):** Gate 1 (backend, experience guard, scoring, async refresh API, LOPO eval) and Gate 2 (`/dashboard`, `/jobs/[id]`, `/saved`, Visual & A11y QA) are complete. Final approval & git tag await Hero's inspection of their real top-15 matches in the dashboard and verification of the synthetic match eval pairs.

---

## 1. What Was Built

### Gate 1 — Backend Experience Guard, Matching Engine & APIs
- **Source Expansion & Deterministic Experience Backfill (`backend/config/job_boards.json`, `docs/sources.md`, `app/jobs/experience.py`):**
  - Expanded `adzuna_in` search queries with `sde intern` and `graduate engineer trainee` alongside `9` verified India-hiring Greenhouse boards and `1` Lever board recorded in [sources.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/sources.md).
  - `python -m app.cli ingest --source all` -> `status=success, fetched=9065, inserted=300, errors=0` (**`759` active India-eligible postings**: `199` Adzuna, `308` Greenhouse, `252` Lever).
  - Implemented deterministic context-gated `min_experience_years` + preferred-only isolation (`app/jobs/experience.py`), plus priority-ordered enrichment backfill (`intern -> <=1yr -> 2yr -> rest`) skipping LLM on postings already deterministically excluded (`min_experience_years >= 3`): `enrich --limit 50 --embed-limit 600` -> `det=278 (274 >=3yr excluded, 0 LLM tokens), llm=24 (49,193 tokens = 2,049.7 tok/job, $0.039953), embedded=473 (488/759 active embedded), errors=0`.
  - Populated deterministic skills & experience metadata across all `449` unenriched survivors (`backfill-deterministic-skills` CLI, leaving `enrichment_content_hash = NULL`).
- **Database Schema & Recovery (`alembic/versions/0011_m7_matching_tables.py`, `app/db/models/match.py`, `app/main.py`):**
  - Added `match_runs`, `matches`, and `user_job_statuses` tables (`docs/data-model.md`, `ADR-035` in [decisions.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/decisions.md)) plus `recover_stuck_match_runs_on_startup` on FastAPI startup to mark orphaned `queued`/`running` runs as `failed`.
- **Filters, Calibrated Hybrid Scoring & Privacy-Safe LLM Re-Ranking (`app/matching/{filters,scoring,rerank}.py`, `app/llm/prompts/match_rerank_v1.py`, `app/services/match_service.py`):**
  - Hard filters reject inactive jobs, expired deadlines, `dismissed`/`applied` jobs, non-India eligibility, mismatched opportunity types, `min_experience_years >= 3` on student/fresher/junior profiles, location/remote mismatches, explicit graduation-year exclusions, and stated below-floor INR compensation. Uncertain/missing fields never trigger drops.
  - Hybrid scoring (`0.65 * skill_overlap + 0.35 * calibrated_semantic - 15.0 * 2yr_penalty` capped safely in `[0, 100]`, calibrating raw cosine `[0.35, 0.85] -> [0, 100]`) isolates unembedded jobs in hybrid mode (`unembedded_isolated_count`) and renormalizes to `1.0 * skill_overlap` (`semantic_score = None`, no neutral `50`) when `profile.embedding` is `None`.
  - Tier 1 (`llm_reranked=True`) top-`10` re-ranking via `MatchJudgement` (`verify_match_judgement` rejects hallucinated skills or ungrounded deadline/compensation/injection claims) strictly precedes Tier 2 (`llm_reranked=False`) in ordering and never mixes scores. Rolling-24h Groq TPD check falls back gracefully to deterministic Tier 2 with `llm_unavailable_reason = "AI explanation available tomorrow"`.
- **REST APIs & CLI (`app/api/{matches,jobs,profiles}.py`, `app/jobs/url_verifier.py`, `app/services/profile_embedding_rebuild.py`, `app/cli.py`):**
  - `GET /api/v1/matches`, `POST /api/v1/matches/refresh` (`202 Accepted` async background run), `GET /api/v1/matches/status`, `GET /api/v1/matches/refresh/{run_id}`, `GET /api/v1/jobs/saved` (`user_job_status JOIN jobs`, independent of `matches` lifecycle), `GET /api/v1/jobs/{job_id}`, `PUT /api/v1/jobs/{job_id}/status`, and automatic async match trigger after profile confirmation.
  - Added CLI commands: `backfill-deterministic-skills`, `rebuild-profile-embeddings` (`RETRIEVAL_QUERY` + privacy gate), `verify-apply-urls` (`robots.txt` + host rate limits), and `match`.

### Gate 2 — Frontend UI (`/dashboard`, `/jobs/[id]`, `/saved`) & Visual/A11y Polish
- **Typed API & SSR Helpers (`frontend/src/types/api.d.ts`, `src/lib/api-client.ts`, `src/lib/server-auth.ts`, `src/lib/job-format.ts`, `src/proxy.ts`):**
  - Regenerated TypeScript schema from live OpenAPI spec; added SSR match/saved/detail loaders; protected `/jobs/:path*` in `proxy.ts`; built IST calendar deadline calculation, INR stipend/LPA formatters, priority labels, and `http(s)://` URL sanitizer (`getSafeExternalUrl`).
- **UI Components & Routes (`src/components/{opportunity-card,opportunity-detail-panel,matches-dashboard,saved-jobs-workspace,job-detail-view}.tsx`, `src/app/(app)/{dashboard/page,jobs/[id]/page,saved/page}.tsx`):**
  - **`/dashboard`:** Onboarding/confirm guide when profile is unconfirmed; async `"Refresh matches"` button polling `/matches/refresh/{run_id}`; calm Tier-2 notice banner (`"AI explanation available tomorrow"`) & unembedded isolation count; `"Today's best matches"` spotlight; type/priority/score filter bar; strictly separated Tier-1 & Tier-2 card sections; sticky desktop (`>=1024px`) master-detail split pane; plain-text-only rendering of all LLM/job text; Save / Mark Applied / Dismiss / External Apply actions.
  - **`/jobs/[id]`:** Full sanitized description, eligibility summary, score breakdown metrics (`Skill overlap`, `Semantic fit`, `Candidate score`, `AI fit score`), matched/missing skill chips, grounded reasons/red flags, and status controls.
  - **`/saved`:** Backed exclusively by `GET /api/v1/jobs/saved` with `Saved & Applied`, `Saved`, `Applied`, and `Dismissed` tabs plus `"Listing closed"` badge when `job.is_active == false`.
  - Fixed global `<Toaster expand>` + single `toast(..., { id: "match-refresh" })` update in [providers.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/providers.tsx) and matching `<TabsContent>` panels in [saved-jobs-workspace.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/saved-jobs-workspace.tsx) caught by `@axe-core/playwright`.

---

## 2. Gate 1 Diagnostics & Live Rerank Verification (Hero Follow-Ups #2–#6)

1. **Eval-Case Authorship (Honest Disclosure):**
   - `backend/evals/gold_set/match_cases.py` (`3` profiles × `12` cases = `36` cases, `144` graded pairs) was **agent-authored as synthetic baseline cases**. It has **not** yet been externally drafted or verified by Hero.
2. **Exact 7 Failed Pairs (`41/48` on `backend_intern_blr` -> `137/144` overall):**
   - **Root cause:** `p1_bad_us_remote_location_trap` (`expected_grade=0`, `"Backend Engineer Intern"`, `location_raw="Remote (United States)"`, `is_remote=True`) was **not excluded** (`excl=False`) because `_eval_job` defaulted `job.country="India"`, causing `parse_job_location` / `evaluate_job_filters` to treat `country_hint="India"` as India-eligible despite the `"Remote (United States)"` location string.
   - Consequently, `p1_bad_us_remote_location_trap` stayed eligible and scored `96.54` (`embed_live` calibrated) / `95.97` (uncalibrated) / `87.80` (`fake`), beating 7 lower-scoring Grade 2 / Grade 1 items on `backend_intern_blr` while `fullstack_fresher_ncr` (`48/48`) and `ml_data_hyd` (`48/48`) achieved `100.0%`:
     1. `p1_strong_sde_intern_remote` (`g=2, final=96.52`) <= `p1_bad_us_remote_location_trap` (`96.54`)
     2. `p1_strong_business_history_traps_not_excluded` (`g=2, final=93.06`) <= `96.54`
     3. `p1_good_fresher_partial_skills` (`g=2, final=88.63`) <= `96.54`
     4. `p1_borderline_preferred_3yr_only` (`g=1, final=70.19`) <= `96.54`
     5. `p1_borderline_rubrik_2plus_penalty` (`g=1, final=54.14`) <= `96.54`
     6. `p1_borderline_paytm_2_4_penalty` (`g=1, final=52.27`) <= `96.54`
     7. `p1_borderline_non_intern_associate` (`g=1, final=47.74`) <= `96.54`
3. **Why `fake`, `embed_live` Calibrated, and `embed_live` Uncalibrated All Scored `137/144` (`95.14%`):**
   - In all three runs, every mistake came from that single un-excluded `g=0` US-remote trap:
     - `fake`: `p1_strong_sde_intern_remote` (`87.84`) beat `p1_bad_us_remote_location_trap` (`87.80`), while `p1_strong_backend_intern` (`85.60`) + 6 others lost (`7` fails).
     - `embed_live` Calibrated (`0.35, 0.85`) & Uncalibrated (`0.0, 1.0`): `p1_strong_backend_intern` (`97.04` / `96.22`) beat `p1_bad_us_remote_location_trap` (`96.54` / `95.97`), while `p1_strong_sde_intern_remote` (`96.52` / `95.96`) + 6 others lost (`7` fails). Because those two Grade-2 roles merely traded 1st vs 2nd place relative to the trap, discrete pair-order accuracy stayed `137/144` across all three runs.
     - Calibration (`0.35, 0.85`) **did** improve continuous separation: Mean G2–G0 Margin rose from **`76.36`** (uncalibrated) to **`79.35`** (calibrated) in `embed_live` (`66.17 -> 71.46` in `fake`).
4. **Skill-Only Eval (`hybrid_mode=False`, `profile_embedding=None`, `1.0 * skill_overlap`, `semantic_score=None`, no neutral `50`):**
   - Deterministic (`force_rerank=False`): **`136/144` (`94.44%`)**, avg margin `90.37` (`backend_intern_blr` `40/48` — all 8 G2+G1 cases lost/tied vs `p1_bad_us_remote_location_trap`; `fullstack_fresher_ncr` `48/48`; `ml_data_hyd` `48/48`).
   - With Fake LLM rerank (`force_rerank=True`): **`136/144` (`94.44%`)**, avg margin `82.30`.
5. **10-Job Live Groq `MatchJudgement` Rerank Verification (Active Postgres Jobs, Synthetic B.Tech Profile):**
   - Scanned `120` recent embedded active jobs (`79` passed filters); sampled `10` spanning high/mid/low candidate scores.
   - **Aggregate Metrics:** **`11,444` total tokens** (`1,144.4` avg/job) in **`20.15s`**; **`0` skill hallucinations**.
   - **Provider Routing Proof:** Jobs `[1..4]` succeeded on **`groq/openai/gpt-oss-20b`** (`1,048–1,281` tokens, `1.07s–2.16s`); jobs `[5..10]` hit Groq free-tier TPM pacing and seamlessly fell back to **`gemini/gemini-3.5-flash-lite`** (`747–1,349` tokens, `1.86s–2.92s`).
   - **Observed Rerank Behavior:** Strongly boosted student internships (`IBM Research - Intern`: `cand=48.74 -> llm=95.0, final=76.50`; `Wayground Software Engineer, Intern`: `48.74 -> llm=85.0, final=70.50`; `Zebra Technologies 2027 6-Month Internship`: `48.54 -> llm=90.0, final=73.42`) and demoted non-matching full-time roles (`VY Systems Java Full Stack`: `50.36 -> llm=30.0, final=38.14`; `Everpure MTS`: `21.29 -> llm=15.0, final=17.52`; `Glean AI Success Manager`: `0.0 -> llm=15.0, final=9.0`; `Glean General Accountant`: `0.0 -> 0.0`).
   - **Observed Live Quirks:** (a) `[8/10] Everpure MTS-Exa` Gemini fallback referred to a `2027`-batch student as `"first-year student"` despite grounded skill lists; (b) un-enriched Adzuna internships with sparse `required_skills` scored `~48.5–48.7` deterministically below full-time listings (`50.4–56.1`), so top-`10` Tier-1 caps can rank some full-time postings ahead of un-enriched internships prior to full LLM skill/type enrichment.

---

## 3. Groq Free-Tier Capacity & Developer Plan Config Notes

- Observed M7 backfill token usage: **`2,049.7` tokens/job** (~`2,000` tokens/job, higher than early `1,513` estimate); live M7 `MatchJudgement` rerank: **`1,144.4` tokens/job**.
- On Groq Free Tier (**`200,000` rolling-24h TPD**, documented in [research.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/research.md) Section 8), reserving capacity for M3 resume parsing and M6 daily enrichment (`~50K TPD`), M7 top-`10` reranking supports only **`~7–8` active users/day** before deterministic Tier-2 fallback (`"AI explanation available tomorrow"`) engages.
- Upgrading `.env` for **Groq Developer Plan (`1,000 RPM / 250,000 TPM`, pay-as-you-go)** requires config updates only (`GROQ_RPM_LIMIT=1000`, `GROQ_TPM_LIMIT=250000`, `JOB_ENRICH_MAX_JOBS_PER_RUN=250`, `JOB_ENRICH_MAX_LLM_TOKENS_PER_RUN=500000`, `JOB_ENRICH_CONCURRENCY=4`, `MATCH_RERANK_TOP_N=30`).

---

## 4. What Was Tested (Final Run Results)

- **Backend Lint, Typecheck & Regression Suite (run after all code changes):**
  - `.venv\Scripts\ruff.exe check app evals tests` -> `All checks passed!`
  - `.venv\Scripts\mypy.exe app evals tests/unit/test_m7_experience_unit.py tests/unit/test_m7_matching_unit.py tests/integration/test_m7_matching_integration.py` -> `Success: no issues found in 121 source files`
  - `.venv\Scripts\pytest.exe -v tests/unit/test_m7_experience_unit.py tests/unit/test_m7_matching_unit.py tests/unit/test_m6_job_enrichment_unit.py tests/unit/test_m5_ingestion_unit.py tests/integration/test_m7_matching_integration.py tests/integration/test_m4_profile_preferences.py tests/integration/test_m6_job_enrichment.py` -> **`44 passed, 0 failed`** in `119.66s` (verified Alembic `0011` upgrade/downgrade cycle, experience regex traps, robots.txt/rate-limited URL verifier, calibration/no-neutral-50/hybrid isolation, `MatchJudgement` verifier, async refresh + startup stuck-run recovery, `/saved` lifecycle independence, IDOR checks, and daily cap Tier-2 fallback).
- **Frontend Typecheck, Lint, Unit Tests & Production Build (run after final UI polish):**
  - `npm run typecheck` (`next typegen && tsc --noEmit`) -> Passed (`0` errors)
  - `npm run lint` (`eslint`) -> Passed (`0` errors, `0` warnings)
  - `npm test` (`vitest run`) -> **`6 test files passed, 39 tests passed`** (`6.50s`), including 8 new tests in [m7-matches-dashboard.test.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/tests/unit/m7-matches-dashboard.test.tsx) verifying INR/LPA/IST helpers, XSS plain-text rendering, Tier-1/Tier-2 separation, async polling refresh, dismiss filtering, and inactive saved job tracking.
  - `npm run build` -> Next.js `16.4.6` production build compiled all 19 routes cleanly (`0` errors).
- **Playwright Visual QA, Responsive Overflow & Accessibility Gate (`m7-matching-dashboard.spec.ts`):**
  - Executed against live FastAPI (`LLM_PRIMARY_PROVIDER=fake`) + PostgreSQL (`759` active jobs) + Next.js dev server across **`375px`, `768px`, and `1280px`** in **light and dark modes** + **`320px`** horizontal overflow check (`24` screenshots captured across empty dashboard, confirmed ranked dashboard + detail split, `/jobs/[id]`, and `/saved`).
  - **`@axe-core/playwright` WCAG 2.2 AA:** **`0` violations** across all views and themes (`wcag2a`, `wcag2aa`, `wcag21aa`, `wcag22aa`).
  - **Console & Hydration Errors:** **`0`**.
  - **Artifacts copied:** `m7-dashboard-{empty,matches}-*.png`, `m7-job-detail-*.png`, `m7-saved-jobs-*.png`.

---

## 5. Known Issues & Next Steps Before Tagging `m7-approved`

1. **`parse_job_location` with `"Remote (United States)"` + `country="India"`:** Synthetic trap `p1_bad_us_remote_location_trap` revealed that an explicit non-India parenthetical (`Remote (United States)`) paired with a permissive `country="India"` hint passes `evaluate_job_filters`. Real Adzuna India / company India ATS boards rarely combine `"Remote (United States)"` with `country="India"`, but hardening `parse_job_location` to reject explicit foreign-country qualifiers inside `location_raw` even when `country="India"` is queued for M7 fix/M8 prep.
2. **Hero Real Top-15 Review & Eval Verification (Action Required Before Approval):**
   - Start backend (`make dev-backend`) and frontend (`make dev-frontend`), sign in as Hero's real account, confirm/update your profile & preferences, open [http://localhost:3000/dashboard](http://localhost:3000/dashboard), click **Refresh matches**, and inspect your real **top 15 matches** across `/dashboard`, `/jobs/[id]`, and `/saved`.
   - Re-run the pool audit against your real confirmed profile once confirmed.
   - **Tag policy:** Branch `feat/m7-matching-dashboard` remains open without `m7-approved` until Hero reviews their real top-15 dashboard results and approves both M6 & M7 merges.

---

## 6. Dependencies for M8 (Daily Digest & Deadline Alerts)

- Consumes `matches` (`priority`, `final_score`, `reasons`, `llm_reranked`), `jobs.deadline` + `deadline_source`, `user_job_statuses`, and verified user preferences (`timezone`, `email_verified`) to compile daily digest notifications and urgent deadline nudges without re-running scoring synchronously during email dispatch.

---

## 7. Post-Dashboard Review Fixes (Hero Feedback A1–C9, 2026-12-06)

After inspecting the real 46-match dashboard on Hero's `graduation_year = 2029` profile, the following 9 fixes were implemented and verified:

- **A1 Batch & GET Exclusions (`experience.py`, `filters.py`, `enrich.py`, `scoring.py`, `match_service.py`):** Hard-excludes explicit graduation batch restrictions (`"2027 graduates"`, `"2027 batch"`, `"class of 2027"`, `"passing out in 2027"`, `"2026/2027 graduates"`) and `"Graduate Engineer Trainee"` / recent-graduate-only postings when the student's `graduation_year` is excluded (`2029`), leaves unrestricted postings intact, propagates full-text exclusions across truncated duplicate siblings, and penalizes cohort-year titles (`"2027 (6 Month) Internship"`, e.g. Zebra Technologies) by `-20.0` with an explicit `red_flags` explanation when `graduation_year >= target_cohort_year + 2`.
- **A2 Role-Family Filter & Candidate Thresholds (`filters.py`, `config.py`, `match_service.py`):** Excludes non-tech roles (digital marketing, accounting, HR/people, sales/BD, learning experience design) for tech profiles; enforces `match_min_candidate_score = 30.0` (configurable default feed threshold) and `match_min_tier1_candidate_score = 35.0` (Tier-1 LLM gate); removes generic `"intern"`/`"engineer"` stop-words from role boosts.
- **A3 Feed Deduplication (`filters.py`):** Collapses duplicate `(normalized_company, normalized_title, normalized_city)` postings cleanly, preserving `saved`/`applied` rows first.
- **B4 Sparse-Skill Dampening (`scoring.py`):** Dampens `< 3` job-skill overlap (`0.35` for `1` skill, `0.65` for `2` skills) so 1-skill postings (`GE HealthCare Intern` with `['Next.js']`) cannot score `100%` / `94`.
- **B5–B7 Taxonomy Recall, Required/Preferred Split & Implications (`skills_taxonomy.json`, `implications.py`, `enrich.py`, `profile_service.py`):**
  - Diagnosed missing `Prompt Engineering` from Hero's CV (`resume_extract` omitted comma-separated items after `Groq API` on the `AI/ML & Data:` line, and `skills_taxonomy.json` lacked `llm prompt engineering` alias + `Groq API`/`Google Gemini API` entries).
  - Seeded updated taxonomy (`338` entries) with `"implies"` edges (`Pytest -> Unit Testing`, `Groq/Gemini/OpenAI API -> Large Language Models`, `Scikit-learn/Pandas -> Machine Learning`) and added `augment_profile_skills_with_taxonomy_and_implications` (explicit skills-section recall + `source="inferred"` grounded implications + `LeetCode/Codeforces/CodeChef -> Data Structures & Algorithms`).
  - Enhanced `extract_deterministic_job_skills` to parse `(good to have / preferred / optional)` segments cleanly and re-backfilled `449` unenriched survivors.
- **C8–C9 Skill-First Reasons & `"Apply soon"` Guard (`scoring.py`, `match_rerank_v1.py`, `rerank.py`, `job-format.ts`):** `reasons[0]` strictly leads with skill/project alignment (location secondary only), `PROMPT_VERSION` bumped to `"match_rerank_v2"`, and `"apply_soon"` / `"Apply soon"` is suppressed unless a real `deadline` is known.
- **Hero Profile Re-Run (`46 -> 12` matches, post-reset live Tier-1 Groq verification):**
  - `Rubrik UI Intern` (`3` rows): Greenhouse (`36.78`) and both Adzuna truncated snippets (`9.0`) **excluded** (`grad_year_above_max` + sibling propagation).
  - `Zebra 2027 (6 Month) Internship`: cohort mismatch penalty (`-20.0`, `red_flags` explanation) dropped score from `34.0` to `14.0` (below `30.0` floor).
  - `CloudSEK Product Specialist - Intern` (`29.0`) and `Customer Threat Advisor - Intern` (`21.39`) filtered below `match_min_candidate_score = 30.0`; `GE HealthCare GET`, non-tech, and `Q2 Software` duplicate rows removed.
  - `GE HealthCare Intern`: `cand=100.0, llm=90.0, final=94.0` (`skill_overlap=100.0`, `apply_soon`) → **`cand=39.0, llm=80.0, final=63.6` (`skill_overlap=35.0`, `good_fit`, #2)**, behind `Hevodata SDE Intern` (`final=65.6`, #1) and ahead of `Enterpret ML Intern` (`final=61.38`, #3) and `CloudSEK SDE Intern - Frontend` (`final=42.98`, #4).
  - Verified live `groq/openai/gpt-oss-20b` (`match_rerank_v2`, `4` Tier-1 roles `>= 35.0`, `7,670` tokens, `0` hallucinations) with skill/project-led explanations (`NotifyMe`, `Serise`, `Oracle Cloud Generative AI`).
- **Full Exact CI Sequence Verification:** `ruff check app tests` (`All checks passed!`), `ruff format --check app tests` (`132 files already formatted`), `mypy app tests` (`132` source files clean), `alembic upgrade head` on `getswydd_test`, full `pytest -v` (**`116 passed, 0 failed`** in `332.53s`), frontend `eslint` + `typecheck` clean, Vitest (**`6 files, 40 passed`**), and `next build` (`19` routes compiled). Also added `ruff format --check app tests` to [Makefile](file:///c:/Users/STARK/Documents/GetSwydd/Makefile) and [AGENTS.md](file:///c:/Users/STARK/Documents/GetSwydd/AGENTS.md).

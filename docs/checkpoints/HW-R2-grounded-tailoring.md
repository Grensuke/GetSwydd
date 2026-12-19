# Hackathon Task R2 Checkpoint — Grounded Tailored Applications (Including R2 Fixes)

- **Status:** **READY FOR REVIEW — STOPPED AT CHECKPOINT**
- **Branch:** `hw/r2-grounded-tailoring` (branched from `main` at `367e090`; not merged)
- **Commits on `hw/r2-grounded-tailoring`:**
  - `e464234` — `docs(r2): record ADR-054 grounded tailoring and align product/privacy claims`
  - `4d580fe` — `feat(tailoring): add confirmed facts extractor, ATS keyword scorer, selector, and 53 verifier tests`
  - `e530dc1` — `feat(api,db): add tailored_documents migration 0022, Groq-ZDR generator, and /tailor API`
  - `d7ab327` — `feat(frontend): add TailoringPanel, ATS gauge, evidence chips, and isolated i18n strings`
  - `4d85a00` — `test,eval(r2): add 10-pair tailor_eval, Playwright Axe E2E, and safe-word verifier update`
  - `075344f` — `docs(r2): add HW-R2 grounded tailoring checkpoint`
  - `6fb61b9` — `chore(deps): move reportlab into runtime dependencies for PDF tailoring export`
  - `5e3f868` — `fix(tailoring): structure ATS resume, preserve matched keywords, and tighten prompt v2`
  - `e9d7ace` — `feat(tailoring): add DOCX and PDF export endpoint with migration 0023`
  - `0281d6c` — `feat(frontend): structured resume view, DOCX/PDF export buttons, and clean badges`
  - `1aa38ad` — `test(eval): add DOCX/PDF round-trip scoring, poor-fit cases, and 1st-pass fail tracking`
- **Alembic Head:** `0023_hw_r2_tailoring_structured` (chains off `0022_hw_r2_tailored_documents`; reversible `upgrade` and `downgrade`)

---

## 1. Summary of R2 Fixes & Architecture

### 1. Score Regression Root Cause & Non-Regression Invariant
- **Observed Diagnosis (Synthetic B.Tech CSE Profile vs `Associate Software Development Engineer (SDE) Intern` at `Hevodata`):**
  - `Hevodata`'s `required_skills` are `['REST APIs', 'Technical Writing', 'Object-Oriented Programming', 'Data Engineering', 'Java', 'TypeScript', 'Python', 'Data Structures & Algorithms', 'JSON', 'Concurrency & Multithreading']` (10 required -> weight `20`, i.e. `10.0` pts per required skill).
  - Previously, `ats_before` scored raw uploaded text (`build_raw_resume_baseline_text`) whereas `ats_after` scored tailored Markdown, and `tailoring_v1` + `max_facts` truncation dropped bullet facts/keywords, causing `30.0% -> 10.0%` (`-20` pts).
  - **Fix (`before`/`after` consistency + invariants):**
    1. Both `ats_before` and `ats_after` are now computed via `compute_ats_score` on the **exact same rendered document representation**: `render_structured_resume_text(build_baseline_structured_resume(fact_set))` for `before` and `render_structured_resume_text(structured_resume)` (and extracted DOCX/PDF text in evals & integration round-trip tests) for `after`.
    2. `_preserve_matched_keywords_per_line()` plus whole-document post-checks ensure any keyword matched in `ats_before` (`matched_keywords_before`) or source bullets is never paraphrased away (`ats_after >= ats_before` invariant).
    3. `select_facts_for_job()` retains every job-keyword-matching fact regardless of `max_facts` and reorders relevant entries and skill groups first.
    4. `build_skill_groups()` lifts confirmed skills from cited Experience/Project bullets (`Python`, `React`, `Node.js`, `MongoDB`, `Express.js`, `JWT`, `REST APIs`, `Groq API`, etc.) into the grouped `Skills` section citing those bullet `fact_id`s.
    5. When `ats_after <= ats_before` and `missing_required` is non-empty, `generator.py` keeps the original `baseline_structured` resume cleanly (`no_improvement_possible=True`, `status_message="No improvement possible: you don't have these required skills"`).
  - **Synthetic Hevodata Diagnostic Output (`Devak Synth`, live Groq ZDR):**
    - `Before`: `36.4%` (`('REST APIs', 'Python', 'JSON', 'React', 'Node.js')`)
    - `After` (API + DOCX extracted + PDF extracted): `36.4%` (`('REST APIs', 'Python', 'JSON', 'React', 'Node.js')`)
    - `no_improvement_possible`: `True`, `status_message`: `"No improvement possible: you don't have these required skills"`.

### 2. Single-Column Structured ATS Resume Formatting ([formatter.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/tailoring/formatter.py))
- Built `StructuredResumePublic` rendered in single-column plain text, Markdown, DOCX, and PDF (zero tables, zero images, real selectable text):
  - Contact header (`full_name`, clean `contact_line`)
  - Summary
  - Grouped Skills ordered via `CATEGORY_DISPLAY_ORDER` ([taxonomy.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/tailoring/taxonomy.py)) with job-matching groups first (or a single comma-separated line when uncategorized)
  - Experience & Projects split cleanly into Title line + italic `Tech:` line + bullets (`strip_raw_tech_markers()` removes raw `[Tech: ...]` markers cleanly), with `dedupe_experience_and_projects()` removing duplicate entries across Experience and Projects
  - Deterministic `fix_article_grammar()` (`a AI` -> `an AI`, `a LLM` -> `an LLM`, `an MongoDB` -> `a MongoDB`)
  - Education, Certifications, and Achievements copied verbatim

### 3. DOCX & PDF Export ([exporter.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/tailoring/exporter.py), [tailoring.py API](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/api/tailoring.py))
- Added `GET /api/v1/jobs/{job_id}/tailor/export?format=docx|pdf&doc=resume|cover_letter`:
  - Cookie auth (`get_current_user`), `visible_jobs_filter` IDOR scoping (`404` for hidden/other users' docs), `30/minute` rate limit, `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, `Content-Disposition: attachment`.
  - DOCX via `python-docx` and PDF via `reportlab` using embedded bundled Unicode Bitstream Vera TrueType fonts (`Vera.ttf`, `VeraBd.ttf`, `VeraIt.ttf`, `VeraBI.ttf`), XML-escaping special characters (`&`, `<`, `>`), and mapping unsupported currency glyphs (`₹` -> `INR `).
  - Strictly exports verified lines / `structured_resume` — never `blocked_lines`.
  - Verified round-trip extraction tests in [test_hw_r2_ats_and_verifier.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/unit/test_hw_r2_ats_and_verifier.py) and [test_hw_r2_tailoring_api.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/integration/test_hw_r2_tailoring_api.py) extracting text via `python-docx` and `pdfplumber` and verifying ATS scores & absence of blocked lines.

### 4. Token Savings, Prompt `tailoring_v2` (< 20% 1st-Pass Failure), & Clean UI Badges
- **Skills, Education, Certifications, Achievements, and Contact never go to Groq as editable lines** (`selected.llm_editable_facts` contains Summary, Experience, and Project bullets only, saving tokens and preventing skill-citation truncation).
- Shortened `fact_id` scheme (`skill:0`, `exp:0:0`, `proj:0`, `summary:0`, `edu:0`) and upgraded [tailoring_v1.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/llm/prompts/tailoring_v1.py) to `PROMPT_VERSION = "tailoring_v2"` with explicit rules against strong claim verbs, broad ungrounded domain labels, and mid-sentence company/role proper names, plus one compliant vs. forbidden example.
- Verifier checks in [verifier.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/tailoring/verifier.py) were **not loosened**.
- Generator logs `first_pass_failure_rate` cleanly via structured logging and stores it in `tailored_documents` (migration `0023`). Live Groq eval 1st-pass failure rate dropped to **`4.0%`** mean across the 10 reasonable-fit cases (`0.0%` across the 3 poor-fit cases).
- UI badges in [tailoring-panel.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/tailoring-panel.tsx) now display strictly **`Rewritten`**, **`Verbatim`**, and **`Blocked`** (`"Repaired on retry"` removed).

### 5. Two-Paragraph Cited Cover Letter
- Opening paragraph names the role and company (inserted deterministically in `render_cover_letter_framing()`).
- Body consists of 2 structured paragraphs (`paragraph: 1`, `paragraph: 2`) mapping relevant confirmed facts to job requirements — every sentence cited and verified, with zero raw `[Tech: ...]` markers — followed by deterministic closing & contact block.

### 6. Demo Data Hygiene
- All unit, integration, eval, and Playwright visual QA fixtures and screenshots use strictly synthetic student names, emails (`@example.edu`), and phone numbers.

---

## 2. Evaluation Results ([tailor_eval.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/evals/tailor_eval.py))

Includes real DOCX (`python-docx`) & PDF (`pdfplumber`) round-trip text extraction on every case, plus `independent_profile_skill_audit` over extracted PDF text + DOCX text + cover letter body (`pass`: `total_unsupported == 0`, reasonable-fit `mean_gain >= +15.0`, `min_gain >= 0.0`, live `first_pass_failure_rate < 20.0%`).

### Mode = `live` (Groq ZDR `openai/gpt-oss-20b`, `GEMINI_TIER=free` Blocked)

#### 10 Reasonable-Fit Synthetic Pairs (Scored on Exported PDF & DOCX Text)
| Case | Before (PDF) | After (PDF) | After (DOCX) | Gain (pts) | 1st-Pass Fail | Blocked | Unsupported | No-Improv Flag |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| `pair-01-backend-python` | 25.0% | 100.0% | 100.0% | +75.0 | 20.0% | 1 | 0 | `False` |
| `pair-02-fullstack-react` | 0.0% | 100.0% | 100.0% | +100.0 | 20.0% | 1 | 0 | `False` |
| `pair-03-data-eng` | 25.0% | 87.5% | 87.5% | +62.5 | 0.0% | 0 | 0 | `False` |
| `pair-04-ml-intern` | 50.0% | 87.5% | 87.5% | +37.5 | 0.0% | 0 | 0 | `False` |
| `pair-05-devops` | 25.0% | 87.5% | 87.5% | +62.5 | 0.0% | 0 | 0 | `False` |
| `pair-06-java-spring` | 25.0% | 87.5% | 87.5% | +62.5 | 0.0% | 0 | 0 | `False` |
| `pair-07-frontend` | 0.0% | 87.5% | 87.5% | +87.5 | 0.0% | 0 | 0 | `False` |
| `pair-08-go-systems` | 25.0% | 87.5% | 87.5% | +62.5 | 0.0% | 0 | 0 | `False` |
| `pair-09-mobile-flutter` | 12.5% | 87.5% | 87.5% | +75.0 | 0.0% | 0 | 0 | `False` |
| `pair-10-qa-automation` | 25.0% | 87.5% | 87.5% | +62.5 | 0.0% | 0 | 0 | `False` |

- **`mean_ats_gain` (`live`):** **`+68.8` pts** (target `>= +15.0`)
- **`min_ats_gain` (`live`):** **`+37.5` pts** (target `>= +0.0`)
- **`mean_first_pass_failure_rate` (`live`):** **`4.0%`** (target `< 20.0%`)
- **`total_unsupported_skills` (`live`):** **`0`** (target `0`)

#### 3 Poor-Fit Synthetic Pairs (Reported Separately & Truthfully)
| Case | Before (PDF) | After (PDF) | After (DOCX) | Gain (pts) | 1st-Pass Fail | Blocked | Unsupported | No-Improv Flag |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| `poor-01-hevodata-sde` | 30.0% | 30.0% | 30.0% | +0.0 | 0.0% | 0 | 0 | `True` |
| `poor-02-rust-embedded` | 0.0% | 0.0% | 0.0% | +0.0 | 0.0% | 0 | 0 | `True` |
| `poor-03-ios-swift` | 0.0% | 0.0% | 0.0% | +0.0 | 0.0% | 0 | 0 | `True` |

- **`min_ats_gain` (`live`, poor-fit):** **`+0.0` pts** (never drops below baseline)
- **`mean_first_pass_failure_rate` (`live`, poor-fit):** **`0.0%`**
- **`total_unsupported_skills` (`live`, poor-fit):** **`0`**

### Mode = `fake` (Deterministic Offline CI Baseline)
- **Reasonable-Fit (10 pairs):** `mean_ats_gain: +68.8` pts, `min_ats_gain: +37.5` pts, `mean_first_pass_failure_rate: 0.0%`, `total_unsupported_skills: 0`
- **Poor-Fit (3 pairs):** `min_ats_gain: +0.0` pts (`No-Improv Flag: True` on all 3), `total_unsupported_skills: 0`

---

## 3. Full Verification Results

- **Backend CI (after final code/eval commit `1aa38ad`):**
  - `.venv\Scripts\python.exe -m ruff check app tests evals` -> **All checks passed**
  - `.venv\Scripts\python.exe -m ruff format --check app tests evals` -> **`249` files already formatted**
  - `.venv\Scripts\python.exe -m mypy app tests evals` -> **`Success: no issues found in 241 source files`**
  - `.venv\Scripts\python.exe -m pytest -q` -> **`333 passed in 461.50s (0:07:41)`** (`0` failed, `0` skipped — includes `56` unit tests in [test_hw_r2_ats_and_verifier.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/unit/test_hw_r2_ats_and_verifier.py) + `4` Postgres integration/export/Hevodata/IDOR tests in [test_hw_r2_tailoring_api.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/integration/test_hw_r2_tailoring_api.py))
  - `.venv\Scripts\python.exe -m evals.tailor_eval --mode fake` -> **passed** (`+68.8` mean gain, `0` unsupported)
  - `.venv\Scripts\python.exe -m evals.tailor_eval --mode live` -> **passed** (`+68.8` mean gain, `4.0%` 1st-pass fail, `0` unsupported)
  - `.venv\Scripts\python.exe -m evals.search_eval --mode fake` -> **`34/34 (100.0%)`** per field, `pii_leaks: 0`
- **Frontend CI:**
  - `npm run lint` (`eslint`) -> **`0` errors**
  - `npm run typecheck` (`next typegen && tsc --noEmit`) -> **`0` errors**
  - `npm test` (`vitest run`) -> **`16 passed (16)` files, `66 passed (66)` tests** (includes [hw-r2-tailoring.test.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/tests/unit/hw-r2-tailoring.test.tsx))
  - `npm run build` -> **`21/21` routes built cleanly**
- **Playwright Visual & WCAG 2.2 AA Axe QA:**
  - `npx playwright test tests/visual/hw-r2-tailoring.spec.ts` -> **`1 passed (28.0s)`** (`0` console errors, `0` horizontal overflow at `360px`/`768px`/`1280px`, `0` WCAG 2.2 AA Axe violations in light & dark mode; all 6 screenshots visually inspected).
  - Dev DB verified clean (`LEFTOVER_SYNTHETIC: {'users': 0, 'jobs': 0}`).

---

## 4. Next Gate

- **STOPPED at checkpoint** as requested; branch `hw/r2-grounded-tailoring` is unmerged and awaiting Hero's review.

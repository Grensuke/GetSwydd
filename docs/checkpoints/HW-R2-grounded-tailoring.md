# Hackathon Task R2 Checkpoint — Grounded Tailored Applications (Round 3 Fixes)

- **Status:** **APPROVED (`hw-r2-approved`)**
- **Branch:** `hw/r2-grounded-tailoring` (branched from `main` at `367e090`; approved by Hero and ready for PR merge into `main`)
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
  - `38e4719` — `docs(r2): update HW-R2 checkpoint with fixes, export round-trip, and live eval results`
  - `85ac4f9` — `chore(deps): sync uv.lock for reportlab runtime dependency`
  - `87598a6` — `feat(tailoring): literal/alias ATS scoring, content fixes, traceability, and groq:tailor pool`
  - `063b6f2` — `test(tailoring): verify literal/alias scores, content fixes, traceability, and pool isolation`
  - `f4ce362` — `feat(frontend): keyword coverage UI, newly-matched chips, calc popover, full traceability, and pool banner`
  - `a1b30d9` — `fix(tailoring): collapse wrapped PDF whitespace in ATS/taxonomy matching and preserve trailing periods`
  - `0fe7e46` — `test(evals): add 10 phrased, 3 covered, and 3 poor-fit Round 3 tailoring eval cases`
  - `1eabb99` — `fix(frontend): remove opacity-80 on missing-keyword weight tags for WCAG AA contrast`
  - `8ba14bb` — `docs(r2): update HW-R2 checkpoint with Round 3 diagnosis, score redefinition, and eval tables`
  - `cda6c2c` — `docs(r2): mark checkpoint provisional merge status (not approved yet)`
  - `4b3bf01` — `Merge branch 'hw/r2-grounded-tailoring' (provisional, not yet approved)`
  - `da7b5ac` — `fix(tailoring): scope groq:tailor pool by API key, bypass quota in dev fake mode, and auto-refresh fallback cache`
  - `bd0ee7b` — `feat(frontend): add Upload new resume button to Profile workspace`
- **Alembic Head:** `0024_hw_r2_literal_alias` (chains off `0023_hw_r2_tailoring_structured` -> `0022_hw_r2_tailored_documents`; reversible `upgrade` and `downgrade`)

---

## 1. Round 3 Step 0 — 6-Profile Pre-Fix Diagnosis

Before changing scoring or content generation, 6 synthetic student profiles (covering a PM pivot to frontend, backend aliases, data analytics, full-stack Procon + cryptography, already-covered, and weak fit) were diagnosed end-to-end across **ORIGINAL resume text**, **baseline structured render**, and **tailored export**:

| Synthetic Profile | ORIG (Literal vs Alias) | BASE -> TAIL (Old Single Score) | Root Issues Observed Before Round 3 Fixes |
|---|---|---|---|
| `1-pm-to-frontend` | Literal `[]`; Alias `['JavaScript', 'Tailwind CSS'] (40.0%)` | `60.0% -> 60.0%` | Baseline normalized `"reactjs"` -> `"React"`, giving `0.0` gain; stored summary leaked `"Seeking a product management internship to build impactful fintech products."`; AWS cert duplicated across `Certifications` & `Achievements`; role `Tech:` line leaked `Leadership, Communication` |
| `2-backend-aliases` | Literal `[]` (`py, postgres, k8s`); Alias `60.0%` | `90.0% -> 90.0%` | Alias normalization (`py`, `postgres`, `k8s`) already happened inside `build_baseline_structured_resume()`, so `before` and `after` both scored `90.0%` (`+0.0` pts) |
| `3-data-analytics` | Literal `['Pandas']`; Alias `30.0%` | `70.0% -> 70.0%` | Stored objective `"Looking for a data analyst opportunity."` kept verbatim instead of aligned summary |
| `4-fullstack-procon` | Literal `['React', 'Node.js']` (`60.0%` alias) | `100.0% -> 100.0%` | Cover letter body pasted raw bullet prose (`"In my Procon project, open-source collaboration platform - designed and built real-time workspace using React and MongoDB."`) |
| `5-already-covered` | Alias `100.0%` | `100.0% -> 100.0%` | Needed explicit `"Your resume already covers every keyword the job lists"` explanation instead of opaque `100% -> 100%` |
| `6-weak-fit` | `0.0%` | `0.0% -> 0.0%` | Missing-required UX needed clearer keyword weights and honest refusal message |

**Exact root cause of `0.0` gain:** Prior `ats_before` scored `build_baseline_structured_resume()` (which already canonicalized aliases and lifted skills from bullets) using alias-aware matching, instead of scoring the student's **original uploaded resume text** with **exact literal whole-word/phrase matching**. Consequently, candidates whose uploaded resumes used informal aliases (`py`, `reactjs`, `postgres`, `k8s`, `tailwind`) appeared to gain `+0.0` pts even though a literal ATS keyword scan of their uploaded PDF would miss those exact terms.

---

## 2. Round 3 Architecture & Fixes

### 1. Dual ATS Score Redefinition ([ats_score.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/tailoring/ats_score.py), [generator.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/tailoring/generator.py))
- **`ats_before` vs `ats_after`:** Both scores run `compute_ats_score` on the same job keyword list against real document text:
  - **Before:** original uploaded resume `extracted_text` (or `raw_baseline_text` fallback when no extracted upload exists).
  - **After:** real text extracted from the rendered tailored PDF via `pdfplumber` (and cross-checked on DOCX in evals/integration tests), with wrapped PDF whitespace collapsed cleanly.
- **Two explicit metrics stored & returned (migration `0024_hw_r2_literal_alias`):**
  1. **Primary (`ats_before` / `ats_after`):** **Literal match** — exact case-insensitive whole-word/phrase presence (no taxonomy aliases), modeling what basic ATS keyword filters scan. Required keyword = weight `2`, preferred = weight `1`.
  2. **Secondary (`alias_ats_before` / `alias_ats_after`):** **Alias-aware match** — recognizes canonical taxonomy equivalents (e.g., `Postgres` / `PostgreSQL`).
- **Grounded exact-term alignment & ordering:** `align_text_to_job_terminology()` may express an alias-backed confirmed fact using the job's exact keyword (e.g. `py` -> `Python`, preserving trailing periods via `right_bound`), while `verify_line` still blocks any ungrounded skill, number, date, strong claim verb, or foreign `fact_id`. A new top **`Relevant Skills for This Role`** section lists only fact-supported job-matching skills, and Experience/Project bullets sort by job relevance.
- **Strict invariants & honest status messages:** `ats_after >= ats_before` AND `alias_ats_after >= alias_ats_before`. When no literal or alias gain is possible:
  - All keywords covered -> `"Your resume already covers every keyword the job lists"`
  - Missing required skills -> `"You are missing these required skills; GetSwydd will not add them"`

### 2. Keyword Coverage UI ([tailoring-panel.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/tailoring-panel.tsx), [tailoring-strings.ts](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/lib/i18n/tailoring-strings.ts))
- Replaced bare percent bars with **`"Your resume covers X of Y job keywords"`** before and after, with literal & alias percentages shown as secondary text.
- Added matched chips (green) and **`+ <keyword>`** chips for newly matched terms, plus amber **`Add only if you really have them`** chips labeled `(Required · 2 pts)` / `(Preferred · 1 pt)` with WCAG AA contrast.
- Added a **`How is this calculated?`** disclosure popover explaining required (`2` pts) vs preferred (`1` pt), literal vs alias-aware scoring, and clearly noting it is a transparent keyword proxy rather than a commercial ATS parser.

### 3. Content Fixes (LLM + Deterministic Fallback)
- **Role-aligned Summary ([formatter.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/tailoring/formatter.py)):** Drops stored objective lines (`"Seeking ..."`, `"Looking for ..."`) and rebuilds summary strictly from confirmed facts (education level/year + 2-3 matched fact-supported skills/projects aligned to the role title).
- **Templated Cover Letter ([selector.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/tailoring/selector.py), [fake_client.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/llm/fake_client.py)):** Opening naming role & company; two natural first-person paragraphs mapping matched facts (project name + clean verb clause via `clean_cover_letter_clause()`, never pasting raw `[Tech: ...]` markers or full bullets) plus education; closing & contact; `a/an` grammar normalized.
- **Cross-section Deduplication & Soft-Skill Split ([taxonomy.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/tailoring/taxonomy.py), [formatter.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/tailoring/formatter.py)):** Duplicate certifications/bullets appearing in `Achievements` are dropped via normalized token similarity; `Tech:` shows technical skills only while soft skills (`Leadership`, `Communication`, `Technical Writing`, etc.) render on a separate `Skills used:` (`role_skills_line`) line.
- **Inferred Concept Provenance ([facts.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/tailoring/facts.py)):** Inferred skills (`source == "inferred"`, e.g. `Cryptography` inferred from a project bullet mentioning encryption) carry `source_fact_ids` pointing back to the backing bullet evidence in the drawer.

### 4. Complete Fact Traceability
- Every rendered section now exposes provenance:
  - Block-level **`From your confirmed profile (N facts)`** chips (expandable to inspect `fact_id`, confirmed fact, and resume snippet) on Contact (`contact:0`), `Relevant Skills for This Role`, `Skills`, `Education`, `Certifications`, and `Achievements`.
  - Item-level evidence chips on `Summary`, `Experience` bullets, `Project` bullets, and `Cover Letter` paragraphs, with **`Rewritten`**, **`Verbatim`**, and **`Blocked`** badges only.
- Verified by unit tests ensuring zero rendered lines lack `fact_id` citations.

### 5. Isolated `groq:tailor` Token Pool, Prewarm CLI, & Dev Fake Toggle
- **Isolated reservation ([rate_limit.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/llm/rate_limit.py), [generator.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/tailoring/generator.py)):** Reserved under provider bucket `"groq:tailor"` (separate from shared `"groq"` so search/rerank cannot starve tailoring). API returns `pool_remaining`, `pool_limit`, `pool_exhausted`, and `pool_reset_at_label`.
- **Exhausted Pool Banner:** Shows `"AI rewriting is paused until <reset time>. This draft reorganizes your confirmed facts."` and disables `Regenerate` cleanly rather than looking broken.
- **Cache & CLI ([cli.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/cli.py), [config.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/core/config.py)):** Tailored documents cache by `profile_hash + job_hash`. Added `python -m app.cli tailor-prewarm --user-id ... --job-ids ... [--live]` and `TAILOR_USE_FAKE_IN_DEV=true` (`Settings.tailor_use_fake_in_dev`, default `True`) so dev & Playwright testing never drain Groq quota unless explicitly disabled.

### 6. Synthetic Data Hygiene
- Checked R2 unit tests, integration tests, evals, frontend tests, Playwright specs, and screenshots: all fixture names, `@example.edu` emails, and synthetic `+91` numbers are 100% synthetic.

---

## 3. Extended Evaluation Results ([tailor_eval.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/evals/tailor_eval.py))

Evaluated on exported tailored PDF/DOCX text vs original resume text across **10 reasonable-fit phrased/alias pairs**, **3 already-covered pairs**, and **3 poor-fit pairs**, with `independent_profile_skill_audit` confirming `0` ungrounded skills across exported PDFs, DOCX files, and cover letters.

### Mode = `live` (Groq ZDR `openai/gpt-oss-20b`, `GEMINI_TIER=free` Blocked)

#### 10 Reasonable-Fit Phrased/Alias Synthetic Pairs
| Case | Literal Before | Literal After | Lit Gain | Alias Before->After | Newly Matched | 1st-Pass Fail | Blocked | Unsupported |
|---|---|---|---:|---|---|---:|---:|---:|
| `pair-01-backend-aliases` | 0/5 (0.0%) | 5/5 (100.0%) | +100.0 | 50.0%->100.0% | Python, FastAPI, PostgreSQL, Docker, Redis | 0.0% | 0 | 0 |
| `pair-02-fullstack-aliases` | 0/5 (0.0%) | 5/5 (100.0%) | +100.0 | 62.5%->100.0% | TypeScript, React, Node.js, Next.js, Tailwind CSS | 0.0% | 0 | 0 |
| `pair-03-data-eng-aliases` | 0/5 (0.0%) | 4/5 (87.5%) | +87.5 | 37.5%->87.5% | Python, SQL, Apache Spark, PostgreSQL | 0.0% | 0 | 0 |
| `pair-04-ml-intern-aliases` | 0/5 (0.0%) | 5/5 (100.0%) | +100.0 | 37.5%->100.0% | Python, PyTorch, Machine Learning, Docker, Scikit-learn | 0.0% | 0 | 0 |
| `pair-05-devops-aliases` | 0/5 (0.0%) | 5/5 (100.0%) | +100.0 | 50.0%->100.0% | Docker, Linux, Kubernetes, AWS, Terraform | 0.0% | 0 | 0 |
| `pair-06-security-procon` | 0/5 (0.0%) | 5/5 (100.0%) | +100.0 | 50.0%->100.0% | Cryptography, Node.js, REST APIs, MongoDB, Express.js | 0.0% | 0 | 0 |
| `pair-07-frontend-pm-pivot` | 0/5 (0.0%) | 5/5 (100.0%) | +100.0 | 62.5%->100.0% | React, TypeScript, Tailwind CSS, JavaScript, Redux | 0.0% | 0 | 0 |
| `pair-08-go-systems-aliases` | 0/5 (0.0%) | 5/5 (100.0%) | +100.0 | 50.0%->100.0% | Go, PostgreSQL, Redis, Docker, Linux | 0.0% | 0 | 0 |
| `pair-09-java-spring-aliases` | 1/5 (25.0%) | 5/5 (100.0%) | +75.0 | 25.0%->100.0% | Spring Boot, MySQL, Docker, REST APIs | 0.0% | 0 | 0 |
| `pair-10-qa-automation-aliases` | 0/5 (0.0%) | 5/5 (100.0%) | +100.0 | 25.0%->100.0% | Python, Playwright, SQL, Git, CI/CD | 0.0% | 0 | 0 |

- **`mean_literal_gain` (`live`):** **`+96.2` pts** (target `>= +15.0`)
- **`min_literal_gain` (`live`):** **`+75.0` pts** (target `>= +0.0`)
- **`min_alias_gain` (`live`):** **`+37.5` pts** (target `>= +0.0`)
- **`mean_first_pass_failure_rate` (`live`):** **`0.0%`** (target `< 20.0%`)
- **`total_unsupported_skills` (`live`):** **`0`** (target `0`)

#### 3 Already-Covered & 3 Poor-Fit Synthetic Pairs (`live`)
| Case | Group | Literal Before | Literal After | Lit Gain | Alias Before->After | 1st-Pass Fail | Blocked | Unsupported |
|---|---|---|---:|---:|---|---:|---:|---:|
| `covered-01-python-api` | Already-Covered | 4/4 (100.0%) | 4/4 (100.0%) | +0.0 | 100.0%->100.0% | 0.0% | 0 | 0 |
| `covered-02-react-ui` | Already-Covered | 3/3 (100.0%) | 3/3 (100.0%) | +0.0 | 100.0%->100.0% | 0.0% | 0 | 0 |
| `covered-03-ml-sql` | Already-Covered | 3/3 (100.0%) | 3/3 (100.0%) | +0.0 | 100.0%->100.0% | 0.0% | 0 | 0 |
| `poor-01-hevodata-sde` | Poor-Fit | 3/10 (30.0%) | 3/10 (30.0%) | +0.0 | 30.0%->30.0% | 0.0% | 0 | 0 |
| `poor-02-rust-embedded` | Poor-Fit | 0/6 (0.0%) | 0/6 (0.0%) | +0.0 | 0.0%->0.0% | 0.0% | 0 | 0 |
| `poor-03-ios-swift` | Poor-Fit | 0/5 (0.0%) | 0/5 (0.0%) | +0.0 | 0.0%->0.0% | 0.0% | 0 | 0 |

### Mode = `fake` (Deterministic Offline CI Baseline)
- **Reasonable-Fit (10 pairs):** `mean_literal_gain: +96.2` pts, `min_literal_gain: +75.0` pts, `min_alias_gain: +37.5` pts, `mean_first_pass_failure_rate: 0.0%`, `total_unsupported_skills: 0`
- **Already-Covered (3 pairs):** `min_literal_gain: +0.0` pts, `min_alias_gain: +0.0`, `unsupported: 0`
- **Poor-Fit (3 pairs):** `min_literal_gain: +0.0` pts, `min_alias_gain: +0.0`, `1st_pass_fail: 0.0%`, `unsupported: 0`

---

## 4. Full Verification Results

- **Backend CI (after final backend commit `0fe7e46`):**
  - `.venv\Scripts\python.exe -m ruff check app tests evals` -> **All checks passed**
  - `.venv\Scripts\python.exe -m ruff format --check app tests evals` -> **`249` files already formatted**
  - `.venv\Scripts\python.exe -m mypy app tests evals` -> **`Success: no issues found in 241 source files`**
  - `.venv\Scripts\python.exe -m pytest -q` -> **`335 passed, 4 warnings in 543.06s (0:09:03)`** (`0` failed, `0` skipped — includes `58` unit tests in [test_hw_r2_ats_and_verifier.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/unit/test_hw_r2_ats_and_verifier.py) and `4` Postgres integration/IDOR/export/round-trip tests in [test_hw_r2_tailoring_api.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/integration/test_hw_r2_tailoring_api.py))
  - `.venv\Scripts\python.exe -m evals.tailor_eval --mode fake` -> **passed** (`+96.2` mean literal gain, `0` unsupported)
  - `.venv\Scripts\python.exe -m evals.tailor_eval --mode live` -> **passed** (`+96.2` mean literal gain, `0.0%` 1st-pass fail, `0` unsupported)
  - `.venv\Scripts\python.exe -m evals.search_eval --mode fake` -> **`34/34 (100.0%)`** per field, `pii_leaks: 0`
- **Frontend CI (after final frontend commit `1eabb99`):**
  - `npm run lint` (`eslint`) -> **`0` errors, `0` warnings**
  - `npm run typecheck` (`next typegen && tsc --noEmit`) -> **`0` errors**
  - `npm test` (`vitest run`) -> **`16 passed (16)` files, `66 passed (66)` tests** (includes `2` unit tests in [hw-r2-tailoring.test.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/tests/unit/hw-r2-tailoring.test.tsx))
  - `npm run build` (`next build`) -> **`21/21` routes built cleanly**
- **Playwright Visual & WCAG 2.2 AA Axe QA (after final frontend commit `1eabb99`):**
  - `npx playwright test tests/visual/hw-r2-tailoring.spec.ts` -> **`1 passed (26.5s)`** (`0` WCAG 2.2 AA Axe violations after removing `opacity-80` on weight tags, `0` horizontal overflow at `360px`/`768px`/`1280px` in light & dark mode, `0` console errors; all 6 screenshots visually inspected).
  - Dev DB cleaned & verified: `LEFTOVER_SYNTHETIC: {'users': 0, 'jobs': 0}`.
  - Verified artifacts:
    - [hw-r2-tailoring-light-mobile-360.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/hw-r2-tailoring-light-mobile-360.png)
    - [hw-r2-tailoring-light-tablet-768.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/hw-r2-tailoring-light-tablet-768.png)
    - [hw-r2-tailoring-light-desktop-1280.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/hw-r2-tailoring-light-desktop-1280.png)
    - [hw-r2-tailoring-dark-mobile-360.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/hw-r2-tailoring-dark-mobile-360.png)
    - [hw-r2-tailoring-dark-tablet-768.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/hw-r2-tailoring-dark-tablet-768.png)
    - [hw-r2-tailoring-dark-desktop-1280.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/hw-r2-tailoring-dark-desktop-1280.png)

- **Post-Round-3 Follow-up Verification (`da7b5ac`, `bd0ee7b`):**
  - `ruff check app tests evals`, `ruff format --check app tests evals` (`249` files), `mypy app tests evals` (`241` source files), and `pytest tests/unit/test_hw_r2_ats_and_verifier.py tests/integration/test_hw_r2_tailoring_api.py -v` -> **`62 passed`** (adds key-scoped `groq:tailor:<8hex>` pool, dev fake-mode quota bypass, fallback auto-refresh, and `populate_existing=True` fix).
  - Frontend `eslint`, `tsc --noEmit`, `npx vitest run --maxWorkers=2` (**`16` files / `66` tests**), `npm run build`, and Playwright `/profile` check (`0` WCAG 2.2 AA Axe violations, `0` console errors, `LEFTOVER_PROFILE_QA: 0`).

---

## 5. Next Gate

- **APPROVED** (`hw-r2-approved`) — PR from `hw/r2-grounded-tailoring` into `main` ready for final merge.

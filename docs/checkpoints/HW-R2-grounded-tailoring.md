# Hackathon Task R2 Checkpoint — Grounded Tailored Applications

- **Status:** **READY FOR REVIEW — STOPPED AT CHECKPOINT**
- **Branch:** `hw/r2-grounded-tailoring` (branched from `main` at `367e090`; not merged)
- **Commits on `hw/r2-grounded-tailoring`:**
  - `e464234` — `docs(r2): record ADR-054 grounded tailoring and align product/privacy claims`
  - `4d580fe` — `feat(tailoring): add confirmed facts extractor, ATS keyword scorer, selector, and 53 verifier tests`
  - `e530dc1` — `feat(api,db): add tailored_documents migration 0022, Groq-ZDR generator, and /tailor API`
  - `d7ab327` — `feat(frontend): add TailoringPanel, ATS gauge, evidence chips, and isolated i18n strings`
  - `4d85a00` — `test,eval(r2): add 10-pair tailor_eval, Playwright Axe E2E, and safe-word verifier update`
- **Alembic Head:** `0022_hw_r2_tailored_documents` (reversible `upgrade` and `downgrade`)

---

## 1. Summary of What Was Built ("Model Proposes, Code Verifies")

### Reversal of Earlier "No Tailoring" Policy & Honest Copy Alignment (`ADR-054`)
- Added **ADR-054** in [decisions.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/decisions.md) explicitly reversing the earlier "no resume tailoring / no cover letters" policy strictly behind deterministic citation + line-level verification.
- Updated [privacy.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/privacy.md), [research.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/research.md) (§14), [README.md](file:///c:/Users/STARK/Documents/GetSwydd/README.md), [phase2-extension-points.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/phase2-extension-points.md), [FeaturesFaqSection.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(marketing)/FeaturesFaqSection.tsx), [terms/page.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(marketing)/terms/page.tsx), and [privacy/page.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(marketing)/privacy/page.tsx) so every homepage, legal, and repository claim matches shipped reality.

### A–C. Confirmed Atomic Facts, Deterministic ATS Proxy & Job-to-Fact Selection
- **Taxonomy Alias Engine ([taxonomy.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/tailoring/taxonomy.py)):** Canonicalizes and extracts skills from `data/skills_taxonomy.json` using non-overlapping longest-surface span matching and safe contextual handling for ambiguous short/English tokens (`C`, `R`, `Go`, `next`, `express`, `spring`, `spark`, `make`).
- **Confirmed Facts ([facts.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/tailoring/facts.py)):** `extract_confirmed_facts()` requires `Profile.confirmed_by_user = True` and restricts skills strictly to `ProfileSkill.user_confirmed = True`, splitting confirmed skills, experience bullets, projects, education, certifications, achievements, and summary into stable `fact_id`s with stored evidence (`<= 200` chars). Contact PII (`full_name`, `email`, `phone`, `location`, `links`) is extracted separately into `CandidateContact` and kept strictly out of LLM facts/prompts.
- **Deterministic ATS Keyword Proxy ([ats_score.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/tailoring/ats_score.py)):** `compute_ats_score()` computes the unweighted presence share of required (`weight = 2`) and preferred (`weight = 1`) job keywords in `document_text` using canonical taxonomy aliases (falling back cleanly to extracted description keywords when explicit lists are empty). Explicitly labeled in schema, service, and UI as a deterministic **keyword proxy**, not a commercial ATS parser, with zero score-inflation tuning.
- **Fact Selector ([selector.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/tailoring/selector.py)):** Deterministically prioritizes confirmed facts aligned with job requirements and renders code-only cover letter framing (`render_cover_letter_framing`) and deterministic verbatim fallback drafts.

### D–G. Zero-PII Groq ZDR Generation, Deterministic Verifier (`verify_line`), Caching & API
- **Prompt ([tailoring_v1.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/llm/prompts/tailoring_v1.py)):** Sends only selected confirmed `[fact_id]` entries and sanitized job keywords inside `<UNTRUSTED_JOB_POSTING>`, ignoring untrusted job instructions and omitting candidate identity/contact PII (`full_name`, `email`, `phone`, `location`, `links`) and company cover-letter framing.
- **Verifier ([verifier.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/tailoring/verifier.py)):** `verify_line()` validates non-empty owned citations (`NO_FACT_CITATIONS`, `FACT_NOT_FOUND`, `FACT_WRONG_OWNER`), blocks prompt-injection strings (`PROMPT_INJECTION_ARTIFACT`), rejects any ungrounded taxonomy skill/alias (`UNSUPPORTED_SKILL`), invented number/percentage/year/date (`UNSUPPORTED_NUMBER`, `UNSUPPORTED_PERCENTAGE`, `UNSUPPORTED_YEAR`, `UNSUPPORTED_DATE`), ungrounded proper name (`UNSUPPORTED_PROPER_NAME`), or unsupported strong claim verb (`led`, `managed`, `architected`, `owned`, `spearheaded`, `pioneered`, `directed`, `orchestrated`, or numeric `increased/reduced/... by X%` -> `UNSUPPORTED_STRONG_CLAIM_VERB`).
- **Retry & Fallback ([generator.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/tailoring/generator.py)):** Runs via `LLMRouter(..., disable_fallback=True)` (Groq ZDR only; `GEMINI_TIER=free` blocked) with shared `PostgresDailyBudgetStore` reservation (`groq:tailor` `20,000` TPD + `groq` TPD). Performs at most **one** retry with verifier feedback; any still-failing line enters `blocked_lines` with exact reason codes and is replaced verbatim from its cited confirmed fact or dropped cleanly. Budget exhaustion or Groq errors degrade smoothly to deterministic verbatim generation (`used_fallback=True`).
- **Persistence, API & Privacy Rights:** Migration [0022_hw_r2_tailored_documents.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/alembic/versions/0022_hw_r2_tailored_documents.py), [tailoring.py model](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/db/models/tailoring.py), [tailoring_repo.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/db/repositories/tailoring_repo.py), [tailoring_service.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/services/tailoring_service.py), [tailoring.py API](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/api/tailoring.py) (`GET/POST /api/v1/jobs/{job_id}/tailor` with CSRF, `Cache-Control: no-store`, `visible_jobs_filter` IDOR scoping, `20/minute` rate limit, and `10/day` per-user quota). Included in `GET /api/v1/me/export` (`tailored_documents`) and cascaded cleanly on `DELETE /api/v1/me`.

### H. Frontend `/jobs/[id]` Workspace & Isolated `i18n` Dictionary
- **Components:** [tailoring-panel.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/tailoring-panel.tsx), [job-detail-view.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/job-detail-view.tsx), [tailoring-strings.ts](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/lib/i18n/tailoring-strings.ts) (`TAILORING_STRINGS` with standalone messages and zero concatenated fragments), [api-client.ts](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/lib/api-client.ts), [api.d.ts](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/types/api.d.ts).
- Renders Tailor/Regenerate button, daily quota pill, Before/After ATS proxy bars with `+pts` badge & proxy disclaimer, `"Add only if you really have them"` missing-keywords card, per-line interactive Evidence chips revealing confirmed fact + resume snippet, Blocked-lines audit panel with reason codes/resolutions, templated Cover Letter + cited body sentences, and Copy + `.md` / `.txt` download buttons.

---

## 2. Evaluation Results ([tailor_eval.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/evals/tailor_eval.py) — 10 Synthetic Pairs)

Includes independent post-hoc whole-document taxonomy claim audit (`independent_profile_skill_audit`) against `confirmed_profile_skills` so the verifier never grades itself (`pass`: `total_unsupported == 0` and `mean_gain >= +15.0`).

### Mode = `fake` (Deterministic Offline CI Baseline)
| Case | ATS Before | ATS After | Gain | Blocked Lines | Unsupported Skills |
|---|---:|---:|---:|---:|---:|
| `pair-01-backend-python` | 25.0 | 100.0 | +75.0 | 0 | 0 |
| `pair-02-fullstack-react` | 0.0 | 100.0 | +100.0 | 0 | 0 |
| `pair-03-data-eng` | 25.0 | 87.5 | +62.5 | 0 | 0 |
| `pair-04-ml-intern` | 25.0 | 87.5 | +62.5 | 0 | 0 |
| `pair-05-devops` | 25.0 | 87.5 | +62.5 | 0 | 0 |
| `pair-06-java-spring` | 25.0 | 87.5 | +62.5 | 0 | 0 |
| `pair-07-frontend` | 0.0 | 87.5 | +87.5 | 0 | 0 |
| `pair-08-go-systems` | 0.0 | 87.5 | +87.5 | 0 | 0 |
| `pair-09-mobile-flutter` | 0.0 | 87.5 | +87.5 | 0 | 0 |
| `pair-10-qa-automation` | 25.0 | 87.5 | +62.5 | 0 | 0 |

- **`mean_ats_gain` (`fake`):** **`+75.0` pts** (target `>= +15.0`)
- **`total_unsupported_skills` (`fake`):** **`0`** (target `0`)

### Mode = `live` (Groq ZDR `openai/gpt-oss-20b`, `GEMINI_TIER=free` Blocked)
| Case | ATS Before | ATS After | Gain | Blocked Lines | Unsupported Skills |
|---|---:|---:|---:|---:|---:|
| `pair-01-backend-python` | 25.0 | 100.0 | +75.0 | 1 | 0 |
| `pair-02-fullstack-react` | 0.0 | 100.0 | +100.0 | 0 | 0 |
| `pair-03-data-eng` | 25.0 | 87.5 | +62.5 | 0 | 0 |
| `pair-04-ml-intern` | 25.0 | 87.5 | +62.5 | 0 | 0 |
| `pair-05-devops` | 25.0 | 87.5 | +62.5 | 0 | 0 |
| `pair-06-java-spring` | 25.0 | 87.5 | +62.5 | 0 | 0 |
| `pair-07-frontend` | 0.0 | 87.5 | +87.5 | 0 | 0 |
| `pair-08-go-systems` | 0.0 | 87.5 | +87.5 | 0 | 0 |
| `pair-09-mobile-flutter` | 0.0 | 87.5 | +87.5 | 0 | 0 |
| `pair-10-qa-automation` | 25.0 | 87.5 | +62.5 | 0 | 0 |

- **`mean_ats_gain` (`live`):** **`+75.0` pts** (target `>= +15.0`; verifier caught and handled `1` ungrounded line in `pair-01-backend-python`)
- **`total_unsupported_skills` (`live`):** **`0`** (target `0`)

---

## 3. Full Verification Results

- **Backend CI (after final commit `4d85a00`):**
  - `.venv\Scripts\python.exe -m ruff check app tests evals scripts` -> **All checks passed**
  - `.venv\Scripts\python.exe -m ruff format --check app tests evals scripts` -> **`249` files already formatted**
  - `.venv\Scripts\python.exe -m mypy app tests evals scripts` -> **`Success: no issues found in 241 source files`**
  - `.venv\Scripts\python.exe -m evals.tailor_eval --mode fake` -> **`mean_ats_gain: +75.0`**, **`total_unsupported_skills: 0`**
  - `.venv\Scripts\python.exe -m evals.search_eval --mode fake` -> **`34/34 (100.0%)`** per field, **`pii_leaks: 0`**
  - `.venv\Scripts\python.exe -m pytest -q` -> **`329 passed in 460.79s`** (`0` failed, `0` skipped — includes `53` unit tests in [test_hw_r2_ats_and_verifier.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/unit/test_hw_r2_ats_and_verifier.py) + `3` Postgres integration/privacy/adversarial/IDOR/migration-`0022` tests in [test_hw_r2_tailoring_api.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/integration/test_hw_r2_tailoring_api.py))
- **Frontend CI:**
  - `npm run lint` (`eslint`) -> **`0` errors**
  - `npm run typecheck` (`next typegen && tsc --noEmit`) -> **`0` errors**
  - `npx vitest run --maxWorkers=2` -> **`16 passed (16)` files, `65 passed (65)` tests** (includes [hw-r2-tailoring.test.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/tests/unit/hw-r2-tailoring.test.tsx))
  - `npm run build` -> **`21/21` routes built cleanly**
- **Playwright Visual & WCAG 2.2 AA Axe QA:**
  - `npx playwright test tests/visual/hw-r2-tailoring.spec.ts tests/visual/p2-m7-hardening.spec.ts --workers=1 --reporter=line` -> **`3 passed (1.1m)`**
  - Verified **`0` horizontal overflow**, **`0` WCAG 2.2 AA Axe violations**, and **`0` console/page errors** across `360px` mobile, `768px` tablet, and `1280px` desktop in light & dark mode; dev DB verified clean (`LEFTOVER_SYNTHETIC: {'users': 0, 'jobs': 0}`).
  - Visually inspected all 6 R2 screenshots in artifacts directory:
    - `hw-r2-tailoring-light-mobile-360.png`, `hw-r2-tailoring-dark-mobile-360.png`
    - `hw-r2-tailoring-light-tablet-768.png`, `hw-r2-tailoring-dark-tablet-768.png`
    - `hw-r2-tailoring-light-desktop-1280.png`, `hw-r2-tailoring-dark-desktop-1280.png`

---

## 4. Next Gate

- Stopped at checkpoint as requested; awaiting Hero's review before tagging (`hw-r2-approved`) or merging `hw/r2-grounded-tailoring` into `main`.

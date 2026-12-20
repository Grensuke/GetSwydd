# Checkpoint: HW-R5 — Telugu, Hindi & Accessible Web App

- **Branch:** `hw/r5-i18n-a11y`
- **Date:** `2026-12-20`
- **Status:** Complete & verified (ready for review / native-speaker translation review)

## Short Plan
1. Implement backend `users.ui_language` (`en|te|hi`) and `users.onboarding_completed_at` via reversible Alembic migration `0026_hw_r5_i18n_onboarding`, localized emails, preferences, and export.
2. Add `next-intl` cookie-based (`NEXT_LOCALE`) i18n with zero URL prefix, self-hosted OFL Noto Sans Telugu & Devanagari `.woff2` fonts (`font-src 'self'`), `1379` parity-checked ICU keys across `en`/`te`/`hi`, `qps` pseudo-locale, and `eslint-plugin-i18next` CI rule.
3. Build accessible alert cues (icon + color token + Web Audio API chime + `speechSynthesis` `en-IN`/`te-IN`/`hi-IN` voice cues + `aria-live` announcer) and replayable 5-step first-run onboarding.
4. Fix all hydration, lint, contrast, ARIA, and sidebar clipping issues surfaced by Playwright `@axe-core/playwright`, Telugu E2E, and Mobile Lighthouse audits.
5. Update privacy, review, README, and demo-script docs and commit cleanly.

## Verification Results (Latest Runs)

### Backend
- `.\.venv\Scripts\ruff.exe check app tests` → **All checks passed!**
- `.\.venv\Scripts\ruff.exe format --check app tests` → **245 files already formatted**
- `.\.venv\Scripts\mypy.exe app tests` → **Success: no issues found in 245 source files**
- `.\.venv\Scripts\alembic.exe current` → `0026_hw_r5_i18n_onboarding (head)`
- `.\.venv\Scripts\pytest.exe tests/integration/test_hw_r5_i18n.py -v` → **3 passed in 7.81s** (`test_migration_0026_reversible_roundtrip`, `test_r5_ui_language_preferences_export_and_onboarding`, `test_r5_localized_emails_and_unsubscribe`)

### Frontend
- `npm run i18n:review-export` → **Exported 1379 keys** to `docs/i18n-review-export.csv`
- `intl-messageformat` validation across `en`, `te`, `hi` → **`TOTAL_BAD_ICU: 0`**
- `npm run lint` (includes `eslint-plugin-i18next` `no-literal-string` CI rule) → **0 errors**, 3 pre-existing `react-hooks/exhaustive-deps` warnings in `pool-listings-workspace.tsx`
- `npm run typecheck` → **0 errors**
- `npm test` (Vitest) → **19 passed (19) | 84 passed (84)** in `8.88s`
- `npm run build` → **Compiled successfully** (Next.js 16.4.6 Turbopack, standalone output)

### Playwright (`tests/visual/hw-r5-i18n-a11y.spec.ts`)
- Test 1 — Public & Auth (`/`, `/login`, `/signup`, `/privacy`, `/terms`) × `{en, te, hi}` × `{light, dark}` × `{360, 768, 1280}` → **PASS** (`0` serious/critical Axe, `0` horizontal overflow)
- Test 2 — Core workspace Part A (`/dashboard`, `/matches`, `/search`) × `{en, te, hi}` × `{light, dark}` × `{360, 768, 1280}` → **PASS** (after fixing `OpportunityCard` selected `Apply` dark-mode contrast)
- Test 3 — Workspace Part B (`/saved`, `/tracker`, `/notifications`, `/profile`) × `{en, te, hi}` × `{light, dark}` × `{360, 768, 1280}` → **PASS**
- Test 4 — Workspace Part C (`/settings`, `/capture`, `/onboarding`, `/jobs/[id]`) + 200% zoom × `{en, te, hi}` × `{light, dark}` × `{360, 768, 1280}` → **PASS**
- Test 5 — Pseudo-locale (`qps`) pass + full Telugu E2E flow (switch, login, search, job detail + tailoring badge `"ఆంగ్లంలో రూపొందించబడింది"`, tracker stage move, voice alert cue, replay onboarding) → **PASS**

### Per-Screen × Language Matrix (Mobile Lighthouse & Axe)

| Screen | `en` A11y | `en` Perf | `en` LCP | `en` CLS | `te` A11y | `te` Perf | `te` LCP | `te` CLS | `hi` A11y | `hi` Perf | `hi` LCP | `hi` CLS | Axe Serious/Critical | Overflow (`360px`) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `/` | 100 | 94 | 1063 ms | 0.005 | 100 | 87 | 1210 ms | 0.000 | 100 | 88 | 1211 ms | 0.000 | 0 | 0 |
| `/login` | 100 | 98 | 915 ms | 0.000 | 100 | 97 | 910 ms | 0.000 | 100 | 97 | 912 ms | 0.000 | 0 | 0 |
| `/dashboard` | 100 | 79 | 870 ms | 0.000 | 100 | 80 | 1075 ms | 0.000 | 100 | 80 | 1036 ms | 0.000 | 0 | 0 |
| `/matches` | 100 | 82 | 855 ms | 0.000 | 100 | 82 | 1070 ms | 0.000 | 100 | 80 | 1040 ms | 0.000 | 0 | 0 |
| `/search` | 99 | 85 | 844 ms | 0.000 | 99 | 83 | 1069 ms | 0.000 | 99 | 83 | 1021 ms | 0.000 | 0 | 0 |
| `/notifications` | 99 | 83 | 757 ms | 0.000 | 99 | 80 | 940 ms | 0.000 | 99 | 80 | 987 ms | 0.000 | 0 | 0 |
| `/settings` | 100 | 78 | 870 ms | 0.000 | 100 | 77 | 1120 ms | 0.000 | 100 | 79 | 1065 ms | 0.000 | 0 | 0 |

*Total Lighthouse runs: `21/21`, `BELOW_90 = 0`.* Raw JSON saved to [r5-lighthouse-results.json](file:///c:/Users/Neo/GetSwydd/docs/r5-lighthouse-results.json).

## Fixes Applied During Final Verification
1. **React hydration mismatch on `<h1>`:** Removed imperative `heading.setAttribute("tabindex", "-1")` in [app-shell.tsx](file:///c:/Users/Neo/GetSwydd/frontend/src/components/app-shell.tsx#L135-L143) and added `tabIndex={-1}` directly in JSX across `(app)` headings so SSR and client trees match.
2. **ARIA prohibited attributes:** Added `role="status"` on loading containers and `role="group"` on filter/tier containers (`(app)/loading.tsx`, `(app)/notifications/loading.tsx`, `tailoring-panel.tsx`, `application-answers-card.tsx`, `apply-kit-panel.tsx`, `extension-connection-card.tsx`, `pool-listings-workspace.tsx`).
3. **Desktop sidebar `LanguageSwitcher` clipping:** Added `vertical` mode in [language-switcher.tsx](file:///c:/Users/Neo/GetSwydd/frontend/src/components/language-switcher.tsx) and enabled it on the narrow desktop rail in [app-shell.tsx](file:///c:/Users/Neo/GetSwydd/frontend/src/components/app-shell.tsx#L339-L341) so `EN` / `తెలుగు` / `हिन्दी` fit without clipping.
4. **Glass `<h1>` styling & Indic font stack:** Added `var(--font-noto-telugu), var(--font-noto-devanagari)` fallback and explicit white focus-visible ring inside `.app-glass-canvas` in [globals.css](file:///c:/Users/Neo/GetSwydd/frontend/src/app/globals.css#L280-L300).
5. **Dark-mode button contrast:** Replaced `dark:bg-[#65bed0] dark:text-[#0b1c2c]` flip with high-contrast `bg-[#183F60] text-[#eaf4e6] hover:bg-[#102e47]` on selected `OpportunityCard` Apply buttons in [opportunity-card.tsx](file:///c:/Users/Neo/GetSwydd/frontend/src/components/opportunity-card.tsx#L232-L234).
6. **Pseudo-locale (`qps`) ICU rich-text tags:** Updated [pseudo.ts](file:///c:/Users/Neo/GetSwydd/frontend/src/i18n/pseudo.ts#L60-L108) to preserve `<tag>` / `</tag>` names (`landing.statementRich`, `auth.signupPrivacyRich`, `auth.signupTermsRich`), eliminating `INVALID_MESSAGE` errors.
7. **ESLint `react-hooks/immutability`:** Removed direct `document.documentElement.lang` assignment inside `login/page.tsx` handler (cookie + `router.refresh()` updates `<html lang>` cleanly).

## Documented Exceptions (Stay English)
- Job postings, company names, and user-generated text.
- LLM-written match explanations, tailored resume & cover letter documents/exports (labeled with localized `"Generated in English"` badge when locale != `en`).
- Legal clause bodies on `/privacy` and `/terms` (under localized summary banners).
- Dev-only `/styleguide` page and internal admin audit codes.

## Native-Speaker Translation Review Status
- All `1379` keys in `te.json` and `hi.json` are currently **`Pending native review`** — tracked in [i18n-review.md](file:///c:/Users/Neo/GetSwydd/docs/i18n-review.md) and exported to [i18n-review-export.csv](file:///c:/Users/Neo/GetSwydd/docs/i18n-review-export.csv).

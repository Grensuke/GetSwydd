# Checkpoint — Hackathon Task R5: Telugu, Hindi & Accessible Web App (`hw/r5-i18n-a11y`)

**Branch:** `hw/r5-i18n-a11y` (branched from `main` at `2b4284b`, which already includes R3/R4 PR #20)  
**Date Started:** `2026-12-20`  
**Status:** In Progress

---

## Implementation Plan (Short)

1. **Dependencies, Docs & ADR (`ADR-058`):** Install and verify `next-intl`, `@fontsource/noto-sans-telugu`, `@fontsource/noto-sans-devanagari` (OFL local `.woff2`), and `eslint-plugin-i18next`; record versions/signatures in `docs/research.md`, lock cookie-based App Router i18n architecture + documented English exceptions in `docs/decisions.md`, and draft terminology rules in `docs/i18n-glossary.md`.
2. **Backend Schema, API, Localization & Retention Export (Migration `0026_hw_r5_i18n_onboarding`):**
   - Add `users.ui_language` (`en|te|hi`, `CHECK`, default `'en'`) and `users.onboarding_completed_at` (`TIMESTAMPTZ NULL`) in a reversible Alembic migration (`down_revision = "0025_r3_r4_tracker_admin"`).
   - Expose `ui_language` and `onboarding_completed_at` in `/api/v1/me` (`PATCH` + `GET`), `/api/v1/preferences` (`GET` + `PUT`), `/api/v1/onboarding/complete` or `PATCH /api/v1/me` onboarding state update, and `/api/v1/me/export` (plus deletion cleanup verification in `docs/privacy.md`).
   - Add structured deterministic match reason keys/params alongside localized server-side email rendering (`EmailService`, `render_notification_email` using `user.ui_language`, plus `/unsubscribe` support) and verify in Mailpit/unit tests.
3. **Frontend i18n Infrastructure (`next-intl`), Local Noto Fonts & Pseudo-Locale (`qps`):**
   - Configure `next-intl` with `NEXT_LOCALE` cookie (no URL prefixes), server `getRequestConfig`, and message catalogs `frontend/src/messages/{en,te,hi,qps}.json` (plus `npm run i18n:review-export` CSV generator and `docs/i18n-review.md`).
   - Self-host subsetted Noto Sans Telugu + Noto Sans Devanagari `.woff2` files via `next/font/local` (CSP `font-src 'self'` compliant), set `<html lang>` dynamically + `lang` on language options and English entities inside `te`/`hi`, and tune line-height / `overflow-wrap` / `360px` responsiveness.
   - Add `Intl` India formatters (`en-IN`, `te-IN`, `hi-IN`) for numbers, INR stipend/salary, IST timestamps, and relative dates using Latin numerals (`nu-latn`).
4. **Screen-by-Screen Translation + Exception Labeling:**
   - Migrate existing isolated string dictionaries (`search-strings`, `tailoring-strings`, `tracker-strings`, etc.) into namespaced catalogs and translate landing, login, signup, verify/reset, onboarding, dashboard, pool listings, search, job detail (apply kit, tailoring UI, email draft, interview prep, report flag), saved, tracker, alerts, profile review, preferences & settings, legal notice banners, nav/footer, loading/empty/error states, toasts, and 404/error boundaries (`admin` chrome/labels included or listed in exceptions if needed). Label English-only generated job/tailoring/LLM artifacts `"Generated in English"`.
   - Enforce `eslint-plugin-i18next` `no-literal-string` on converted main screens in ESLint flat config.
5. **Central Alert Cue System (Icons + Color Tokens + Web Audio + `speechSynthesis`) & Replayable 5-Step Onboarding:**
   - Build `lib/alert-cues.ts` (Web Audio oscillator patterns created only after user gesture + `speechSynthesis` in `te-IN`/`hi-IN`/`en-IN` with `voiceschanged`, voice matching, navigation cancel, 160-char cap, fallback note, and `"Test voice"` / `"Listen"` triggers), persisted `"Sound and voice alerts"` toggle (default off) in Settings + header control, live `aria-live` announcer, and rate-limited cue firing on new unread deadline/strong-match polls.
   - Implement the accessible, keyboard-navigable, focus-trapped 5-step replayable onboarding dialog persisted via `users.onboarding_completed_at` with `"Replay onboarding"` in Settings and the user menu.
6. **Accessibility, 360px Mobile & Verification Suite:**
   - Skip link, single `<h1>`, heading hierarchy, focus-to-heading on route navigation, `>= 44px` touch targets, light/dark contrast `>= 4.5:1`, mobile landing hero simplification (`prefers-reduced-motion` + narrow viewport).
   - Add Vitest unit coverage (catalog/placeholder parity, `<= 1.6x` length check, switcher, alert cues/voice/audio, onboarding + replay), Playwright + `@axe-core/playwright` matrix (`{en,te,hi,qps}` × `{light,dark}` × `{360,768,1280}` + full Telugu E2E flow), and Lighthouse mobile audits (`Accessibility >= 90`).
   - Run `ruff`, `mypy`, `pytest`, `eslint`, `tsc`, `vitest`, `next build`, Playwright, and Lighthouse; update `docs/demo-script.md` and finalize results below.

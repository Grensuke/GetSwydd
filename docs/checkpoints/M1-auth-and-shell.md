# Milestone M1 Checkpoint — Auth, Consent, App Shell & Landing Page

**Date:** 2026-12-02
**Branch:** `feat/m1-auth-and-shell`
**Status:** Ready for Review (awaiting Hero's approval before tagging `m1-approved` and starting M2)

---

## 1. What Was Built

- **Documentation, ADRs & CI (`docs/`, `.github/workflows/ci.yml`, `.env.example`):**
  - Updated `docs/decisions.md` with `ADR-012` (email-enumeration vs UX on signup 409 + uniform login error), `ADR-013` (`pyjwt`, `slowapi`, `aiosmtplib`, `tzdata`), and `ADR-014` (`@radix-ui/react-checkbox` + silent session refresh route).
  - Updated `docs/privacy.md` (retention periods: `30` days unconfirmed resumes, `90` days old matches/notifications; `consent_version = "2026-12-01-v2"`; pre-M9 owner/dev testing note).
  - Updated `docs/research.md` (`pyjwt==2.15.1`, `tzdata`), `docs/PROJECT_BRIEF.md` (dropped `users.deleted_at` per ADR-007 hard delete), and created `docs/data-model.md`.
  - Added `pgvector/pgvector:pg16` service (`getswydd_test` database) + Alembic upgrade step to `.github/workflows/ci.yml`.
- **Backend Auth, Consent & Hardening (`backend/`):**
  - `pyproject.toml` + `uv.lock`: added `aiosmtplib`, `pwdlib[argon2]`, `pyjwt`, `slowapi`, and `tzdata`.
  - `app/core/config.py`: production startup guard refusing boot when `APP_ENV=production` and `JWT_SECRET` is default/`<32` chars or `COOKIE_SECURE=false`; M1 auth, grace window (`REFRESH_GRACE_SECONDS=15`), lockout, and `TRUSTED_PROXY_IPS` settings.
  - `app/core/security.py`: Argon2id hashing + constant-time dummy verification (`verify_dummy_password`), HS256 JWT access tokens, SHA-256 hashed opaque tokens, `httpOnly` + `SameSite=Lax` cookies with `refresh_token` scoped to `Path=/api/v1/auth`, and `X-Requested-With: GetSwydd` + `Origin` CSRF validation (`require_csrf`).
  - `app/core/rate_limit.py`: `get_client_ip()` trusting `X-Forwarded-For` only from `TRUSTED_PROXY_IPS` and selecting the rightmost non-trusted hop (resisting left-side header spoofing behind Next.js `rewrites()` + upstream reverse proxies), plus SlowAPI JSON `429` handler.
  - `app/db/models/user.py`, `alembic/versions/0002_auth_tables.py`, `app/db/repositories/user_repo.py`: `users` (no `deleted_at`), `auth_tokens` (`refresh`, `verify_email`, `password_reset` with `family_id` & `used_at`), and `audit_events`.
  - `app/services/email_service.py` & `app/services/auth_service.py`: Mailpit/SMTP background email dispatch (never fails signup on SMTP error), 15s concurrent multi-tab refresh grace window + full `family_id` revocation outside the window, login lockout after 5 failures, and `EmailResendLimiter` tracking initial signup verification sends + resend cooldown (`60s` / `3` per `15m`).
  - `app/api/auth.py` & `app/api/me.py`: `/api/v1/auth/{signup,login,refresh,logout,verify-email,resend-verification,forgot-password,reset-password}` and `GET`/`PATCH /api/v1/me`.
- **Frontend Public, Auth, Silent Refresh & App Shell (`frontend/`):**
  - Generated `src/types/api.d.ts` via `openapi-typescript`; built `src/lib/api-client.ts` (CSRF header injection + single-flight client 401 refresh), `src/lib/redirect.ts` (`sanitizeNextPath` open-redirect validator), `src/lib/jwt.ts`, and `src/lib/server-auth.ts`.
  - `src/proxy.ts` + `src/app/api/v1/auth/session/route.ts`: Next.js 16 `proxy` route guard + dynamic Route Handler that performs silent `POST /api/v1/auth/refresh` on expired `access_token` when `has_session=1`, forwarding `Path=/api/v1/auth` cookies cleanly via `getSetCookie()`.
  - `src/app/(marketing)/`: landing page with fictional Indian company previews (`KaveriPay`, `NimblyAPI`), `/privacy`, and `/terms`.
  - `src/app/(auth)/`: `/signup` (checkbox gating + consent notice v`2026-12-01-v2`), `/login`, `/verify` (strict-mode deduplicated one-time token verification), `/forgot-password`, and `/reset-password`.
  - `src/components/app-shell.tsx`, `src/app/(app)/layout.tsx`, `src/components/settings-form.tsx`, and `(app)` routes (`/dashboard`, `/saved`, `/notifications`, `/profile`, `/onboarding`, `/settings`): `240px` desktop sidebar, `>= 44px` mobile bottom tab bar, persistent unverified-email banner, and working `PATCH /api/v1/me` settings form.

---

## 2. What Was Tested & Observed Results

| Check | Command | Result |
|---|---|---|
| Backing Services & Migration | `docker compose up -d --wait && .\.venv\Scripts\python.exe -m alembic upgrade head` | **Passed** (`postgres` `pgvector/pgvector:pg16` + `mailpit` healthy; `0002_auth_tables` applied; `getswydd_test` DB provisioned) |
| Backend Lint & Types | `cd backend && .\.venv\Scripts\python.exe -m ruff check app tests && .\.venv\Scripts\python.exe -m mypy app tests` | **Passed** (`All checks passed!`; `0` mypy issues across `34` source files) |
| Backend Unit + Postgres Integration | `cd backend && .\.venv\Scripts\python.exe -m pytest -v` | **Passed** (`17 passed` in `3.47s`: `8` unit tests + `4` health tests + `5` end-to-end Postgres auth tests including grace window, replay revocation, lockout, CSRF, verification cooldown) |
| Frontend Lint & Types | `cd frontend && npm run lint && npm run typecheck` | **Passed** (`eslint` clean; `next typegen && tsc --noEmit` clean after all final edits) |
| Frontend Unit Tests | `cd frontend && npm test` | **Passed** (`2` files, `8` tests passed in `13.91s`: `auth-and-redirect.test.tsx` `5/5`, `styleguide-components.test.tsx` `3/3`) |
| Frontend Production Build | `cd frontend && npm run build` | **Passed** (`Next.js 16.4.6 Turbopack`: `19/19` static/dynamic routes + `Proxy` built cleanly) |
| Live Proxy + E2E + Visual + Axe Gate | `cd frontend && npx playwright test --workers=2` (vs live `uvicorn` `:8000` + `next dev` `:3000` + Postgres + Mailpit) | **Passed** (`25 passed` in `45.7s`: full signup -> unverified banner -> `/dashboard` 375/768/1280px light/dark -> silent refresh -> `/settings` `PATCH /api/v1/me` -> Mailpit token verify -> logout -> `?next=//evil.com` open-redirect defense, plus `/`, `/signup`, `/login`, `/styleguide` across all 6 viewport/theme pairs, `0` Axe WCAG 2.2 AA violations, `0` overflow, `0` console errors) |
| Next.js `rewrites()` Proxy `X-Forwarded-For` Check | Inspected `next/dist/server/lib/router-utils/proxy-request.js` + verified `/api/v1/ready` via `:3000` | Verified Next.js `httpxy` sets `x-forwarded-host` and does **not** set `xfwd: true` or overwrite `X-Forwarded-For`; hardened `get_client_ip` to pick the **rightmost** untrusted IP in `X-Forwarded-For` so left-side client spoofing behind an upstream reverse proxy cannot bypass rate limits. |

### Actual Command Outputs

#### Backend (`ruff`, `mypy`, `pytest -v`)
```text
All checks passed!
Success: no issues found in 34 source files
17 passed, 4 warnings in 3.47s
```

#### Frontend (`lint`, `typecheck`, `vitest`, `next build`)
```text
Test Files  2 passed (2)
     Tests  8 passed (8)
✓ Compiled successfully in 5.6s
Route (app): /, /_not-found, /api/v1/auth/session, /dashboard, /forgot-password,
  /icon.svg, /login, /notifications, /onboarding, /privacy, /profile, /reset-password,
  /saved, /settings, /signup, /styleguide, /terms, /verify + Proxy (Middleware)
```

#### Playwright E2E, Visual & Accessibility Gate (`npx playwright test --workers=2`)
```text
25 passed (45.7s)
- auth-e2e.spec.ts: signup, unverified banner, 6x /dashboard screenshots + Axe,
  silent refresh (/api/v1/auth/session), /settings PATCH, Mailpit token verify,
  logout, ?next=//evil.com open-redirect check
- m1-visual.spec.ts: /, /signup, /login x (375, 768, 1280 px) x (light, dark)
- styleguide.spec.ts: /styleguide x (375, 768, 1280 px) x (light, dark)
```

---

## 3. Visual QA Findings Fixed During M1

1. **Unverified banner subtitle contrast (WCAG AA):** Axe flagged `opacity-90` on `--warning-text` over `--warning-soft` (`4.06:1`). Removed `opacity-90` in `frontend/src/components/app-shell.tsx` so contrast meets `>= 4.5:1`.
2. **React Strict Mode one-time verify deduplication:** Double-invoked `useEffect` in `next dev` sent two `POST /api/v1/auth/verify-email` calls for a single token. Added a module-level token promise cache in `frontend/src/app/(auth)/verify/page.tsx` so both mounts share the single request.
3. **Tablet (`768 px`) & Mobile (`375 px`) visual inspection:** Verified screenshots across light and dark modes (`landing-light-mobile-375.png`, `landing-dark-desktop-1280.png`, `signup-light-desktop-1280.png`, `dashboard-light-mobile-375.png`, `dashboard-light-tablet-768.png`, `dashboard-dark-desktop-1280.png`); zero horizontal overflow and readable layout hierarchy.

---

## 4. Decisions Made & Issues / Notes

- **Decisions recorded:** `ADR-012` (signup `409` vs login uniform `401` + timing parity), `ADR-013` (`pyjwt`, `slowapi`, `aiosmtplib`, `tzdata`), `ADR-014` (`@radix-ui/react-checkbox`, `/api/v1/auth/session` silent refresh route), and rightmost-untrusted-hop `X-Forwarded-For` parsing in `app/core/rate_limit.py`.
- **Known issues / non-blocking notes:**
  - `lighthouse` CLI is not installed globally/in `frontend/package.json` on this machine, so Lighthouse scores were not run in M1; Playwright + `@axe-core/playwright` (`0` violations) verified accessibility, layout overflow, and console cleanliness.
  - `tests/integration/test_auth_flow.py` emits 4 `httpx` deprecation warnings (`cookies=` per-request arg); non-blocking, easy cleanup if touched later.
  - Pre-M9 builds remain for owner/dev testing only; self-serve export (`GET /api/v1/me/export`) and hard delete (`DELETE /api/v1/me`) arrive in M9.

---

## 5. What M2 Depends On

M2 (**Resume Upload, Parsing & Editable Profile**) depends on:
- `users` (`id`, `email`, `timezone`) and `get_current_user` auth dependency from M1.
- `(app)` protected workspace routes (`/onboarding`, `/profile`, `/dashboard`) and `AppShell` navigation.
- Groq primary + `GEMINI_TIER=free` privacy gate (`friends' resumes` Groq-only rule per `docs/privacy.md`) configured in `app/core/config.py`.

**Next step:** Awaiting Hero's review and explicit approval before tagging `m1-approved` and starting the M2 implementation plan.

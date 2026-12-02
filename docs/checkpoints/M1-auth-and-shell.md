# Milestone M1 Checkpoint — Auth, Consent, App Shell & Landing Page

**Date:** 2026-12-02
**Branch:** `feat/m1-auth-and-shell`
**Status:** Approved (`m1-approved`)

---

## 1. What Was Built

- **Documentation, ADRs & CI (`docs/`, `.github/workflows/ci.yml`, `.env.example`, `README.md`):**
  - Updated `docs/decisions.md` with `ADR-012` (login timing uniformity vs signup `409`), `ADR-013` (`pyjwt`, `slowapi`, `aiosmtplib`, `tzdata`, and `@radix-ui/react-checkbox`), and `ADR-014` (path-scoped `refresh_token` `/api/v1/auth` + `/api/v1/auth/session` silent refresh).
  - Updated `docs/privacy.md` (retention periods: `30` days unconfirmed resumes, `90` days old matches/notifications; `consent_version = "2026-12-01-v2"`; pre-M9 owner/dev testing note).
  - Updated `docs/research.md` (`pyjwt==2.15.1`, `tzdata`), `docs/PROJECT_BRIEF.md` (dropped `users.deleted_at` per ADR-007 hard delete), and created `docs/data-model.md`.
  - Added `pgvector/pgvector:pg16` service (`getswydd_test` DB) + Alembic upgrade step to `.github/workflows/ci.yml`.
  - Added `infra/postgres/init-test-db.sql` mounted in `docker-compose.yml` to provision `getswydd_test` on fresh Compose volumes, plus `README.md` documentation on test DB isolation and production reverse-proxy `TRUSTED_PROXY_IPS` configuration.
- **Backend Auth, Consent & Hardening (`backend/`):**
  - `pyproject.toml` + `uv.lock`: added `aiosmtplib`, `pwdlib[argon2]`, `pyjwt`, `slowapi`, and `tzdata`.
  - `app/core/config.py`: production startup guard refusing boot when `APP_ENV=production` and `JWT_SECRET` is default/`<32` chars or `COOKIE_SECURE=false`; `TRUSTED_PROXY_IPS` defaults to `""` (empty).
  - `app/core/security.py`: Argon2id hashing + dummy verification (`verify_dummy_password`), HS256 JWT access tokens, SHA-256 hashed opaque tokens, `httpOnly` + `SameSite=Lax` cookies with `refresh_token` scoped to `Path=/api/v1/auth`, and `X-Requested-With: GetSwydd` + `Origin` CSRF validation (`require_csrf`).
  - `app/core/rate_limit.py`: `get_client_ip()` ignores `X-Forwarded-For` unless `TRUSTED_PROXY_IPS` is explicitly configured and selects the rightmost non-trusted hop; SlowAPI JSON `429` handler.
  - `app/db/models/user.py`, `alembic/versions/0002_auth_tables.py`, `app/db/repositories/user_repo.py`, `app/db/session.py`: `users` (no `deleted_at`), `auth_tokens`, `audit_events`, and `validate_test_database_name()` enforcing `*_test` naming before `conftest.py` runs `drop_all()` / auto-creates missing test DBs.
  - `app/services/email_service.py` & `app/services/auth_service.py`: Mailpit/SMTP background email dispatch, `15s` concurrent multi-tab refresh grace window + full `family_id` revocation outside the window, login lockout after `5` failures, and per-email cooldown/window limiting (`resend_email_limiter` on signup + `/auth/resend-verification`, and `forgot_password_limiter` on `/auth/forgot-password`).
  - `app/api/auth.py` & `app/api/me.py`: `/api/v1/auth/{signup,login,refresh,logout,verify-email,resend-verification,forgot-password,reset-password}` and `GET`/`PATCH /api/v1/me`.
- **Frontend Public, Auth, Silent Refresh & App Shell (`frontend/`):**
  - Generated `src/types/api.d.ts` via `openapi-typescript`; built `src/lib/api-client.ts`, `src/lib/redirect.ts` (`sanitizeNextPath`), `src/lib/jwt.ts`, and `src/lib/server-auth.ts` (`getServerSession` distinguishes `401/403` from backend `5xx`/network errors via `temporaryError`).
  - `src/proxy.ts` + `src/app/api/v1/auth/session/route.ts`:
    - `proxy.ts` strips incoming `x-forwarded-for` on `/api/v1/*` unless `TRUST_UPSTREAM_PROXY=true`, guards `(app)` routes, redirects signed-in users from `/login` and `/signup` only, and allows signed-in users to open `/forgot-password` and `/reset-password`.
    - `GET /api/v1/auth/session` clears cookies + redirects to `/login` **only** on `401/403`; on `5xx` or network errors it keeps cookies intact and returns a `503` retryable HTML page.
  - `src/app/(marketing)/`: landing page with fictional companies (`KaveriPay`, `NimblyAPI`), `/privacy`, and `/terms` (both showing `"Draft — not legal advice."`).
  - `src/app/(auth)/`: `/signup` (checkbox gating + consent notice v`2026-12-01-v2`), `/login`, `/verify` (strict-mode deduplicated one-time token verification), `/forgot-password`, and `/reset-password`.
  - `src/components/app-shell.tsx`, `src/components/session-unavailable.tsx`, `src/app/(app)/layout.tsx`, `src/components/settings-form.tsx`, and `(app)` routes (`/dashboard`, `/saved`, `/notifications`, `/profile`, `/onboarding`, `/settings`).

---

## 2. What Was Tested & Observed Results

| Check | Command | Result |
|---|---|---|
| Backing Services & Migration | `docker compose up -d --wait && .\.venv\Scripts\python.exe -m alembic upgrade head` | **Passed** (`postgres` `pgvector/pgvector:pg16` + `mailpit` healthy; `0002_auth_tables` applied; `conftest.py` enforces `*_test` guard and auto-creates missing `*_test` DBs) |
| Backend Lint & Types | `cd backend && .\.venv\Scripts\python.exe -m ruff check app tests && .\.venv\Scripts\python.exe -m mypy app tests` | **Passed** (`All checks passed!`; `0` mypy issues across `34` source files) |
| Backend Unit + Postgres Integration | `cd backend && .\.venv\Scripts\python.exe -m pytest -v` | **Passed** (`18 passed` in `3.54s`: unit tests including `_test` DB guard and `TRUSTED_PROXY_IPS` default-empty/rightmost-hop checks, `4` health tests, and `5` Postgres auth tests including `forgot-password` per-email cooldown `429`) |
| Frontend Lint & Types | `cd frontend && npm run lint && npm run typecheck` | **Passed** (`eslint` clean; `next typegen && tsc --noEmit` clean) |
| Frontend Unit Tests | `cd frontend && npm test` | **Passed** (`3` files, `14` tests passed in `3.17s`: `session-and-proxy.test.tsx` `6/6` covering `401/403` vs `503`/network session route handling, `getServerSession` temporary-error no-loop behavior, signed-in `/reset-password` + `/forgot-password` passthrough, and `x-forwarded-for` stripping; `auth-and-redirect.test.tsx` `5/5`; `styleguide-components.test.tsx` `3/3`) |
| Frontend Production Build | `cd frontend && npm run build` | **Passed** (`Next.js 16.4.6 Turbopack`: `19/19` static/dynamic routes + `Proxy` built cleanly) |
| Live Proxy + E2E + Visual + Axe Gate | `cd frontend && npx playwright test --workers=2` (vs live `uvicorn` `:8000` + `next dev` `:3000` + Postgres + Mailpit) | **Passed** (`25 passed` in `39.8s`: signup, unverified banner, `375/768/1280 px` light/dark `/dashboard`, silent refresh, `/settings` `PATCH`, Mailpit verify, logout, `?next=//evil.com` open-redirect check, signed-in `/reset-password` & `/forgot-password`, `"Draft — not legal advice"` on `/privacy` & `/terms`, `16` spoofed `X-Forwarded-For` attempts hitting `429`, plus `/`, `/signup`, `/login`, `/styleguide` across all `6` viewport/theme pairs with `0` Axe violations, `0` overflow, `0` console errors) |

### Production Proxy Deployment Note (`TRUSTED_PROXY_IPS`)
- In local dev and unproxied deployments (`TRUST_UPSTREAM_PROXY` unset, `TRUSTED_PROXY_IPS=""`), `frontend/src/proxy.ts` strips client-supplied `x-forwarded-for` headers on `/api/v1/*` and FastAPI ignores `X-Forwarded-For` so spoofing cannot bypass rate limits. **Because FastAPI sees Next.js (`127.0.0.1`) as the direct peer, M1 IP-based rate limits (`slowapi`) are shared across all clients until the production proxy setup below is configured.**
- In production behind a reverse proxy (Nginx, Caddy, cloud ALB), configure that edge proxy to **overwrite** incoming `X-Forwarded-For` with `$remote_addr`, set `TRUST_UPSTREAM_PROXY=true` on Next.js, and set `TRUSTED_PROXY_IPS` on FastAPI to include the direct peer IP FastAPI sees (usually `127.0.0.1,::1` where Next.js runs, or the upstream proxy's IP if routing `/api/v1/*` directly) so the forwarded client IP is honored.

---

## 3. Decisions Made & Known Gaps

- **Decisions recorded:** `ADR-012` (signup `409` vs login uniform `401`), `ADR-013` (`pyjwt`, `slowapi`, `aiosmtplib`, `tzdata`, `@radix-ui/react-checkbox`), `ADR-014` (path-scoped `refresh_token` + `/api/v1/auth/session`).
- **Known gaps (tracked for M9):**
  - **Lighthouse audit not run in M1:** `lighthouse` CLI is not installed in this environment, so mobile Performance/Accessibility/Best-Practices Lighthouse scores remain a known M1 gap and must be run across core screens during the **M9** polish & verification pass.
  - **Pre-M9 status:** Self-serve export (`GET /api/v1/me/export`) and hard delete (`DELETE /api/v1/me`) arrive in M9; `/privacy` and `/terms` carry `"Draft — not legal advice."` notices.

---

## 4. What M2 Depends On

M2 (**Resume Upload, Parsing & Editable Profile**) depends on:
- `users` (`id`, `email`, `timezone`) and `get_current_user` auth dependency from M1.
- `(app)` protected workspace routes (`/onboarding`, `/profile`, `/dashboard`) and `AppShell` navigation.
- Groq primary + `GEMINI_TIER=free` privacy gate (`friends' resumes` Groq-only rule per `docs/privacy.md`) configured in `app/core/config.py`.

**Next step:** Merged `feat/m1-auth-and-shell` into `main`, tagged `m1-approved`, and preparing the M2 implementation plan.

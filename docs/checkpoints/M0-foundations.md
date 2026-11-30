# Milestone M0 Checkpoint — Foundations & Design System

**Date:** 2026-12-01
**Branch:** `feat/m0-foundations`
**Status:** Ready for Hero's approval before starting M1

---

## 1. What Was Built

- **Repository & Documentation Skeleton:**
  - `docs/PROJECT_BRIEF.md`, `AGENTS.md`, `.agents/rules/standing-rules.md`
  - `docs/decisions.md` (`ADR-001` through `ADR-010`)
  - `docs/research.md` (verified Groq, Gemini, Python, Next.js 16, APScheduler 3.11, pgvector, Docker & `uv` notes)
  - `docs/sources.md` (evaluated Adzuna, Greenhouse, Lever, Himalayas, Remotive, Arbeitnow, Jooble, Muse, Internshala/Unstop, NCS)
  - `docs/privacy.md` (data inventory, Groq DPA/30-day/ZDR + Gemini free-tier privacy disclosures, draft signup consent notice)
  - `docs/design-system.md` (OKLCH tokens, WCAG 2.2 AA verified contrast ratios, Geist type scale, 4 px spacing grid, motion, component inventory, wordmark spec)
  - `.gitignore`, `.env.example`, `.pre-commit-config.yaml`, `README.md`, `Makefile`, `docker-compose.yml`, `.github/workflows/ci.yml`
- **Backend Foundation (`backend/`):**
  - `pyproject.toml` + `uv.lock` (112 resolved packages, Python 3.13 / `>=3.12,<3.14`)
  - `app/core/config.py` (Pydantic `BaseSettings` with Groq primary, Gemini fallback/embeddings, `GEMINI_TIER=free|paid`, per-provider RPM/TPM/budget caps)
  - `app/core/logging.py` (structured JSON logs + `request_id` contextvar + recursive PII key/email/phone redactor)
  - `app/core/errors.py` (domain exception hierarchy + `{error: {code, message, details}}` handlers)
  - `app/db/base.py`, `app/db/session.py`, `alembic/` (`0001_baseline_extensions.py` enabling `pgcrypto` + `vector`)
  - `app/api/health.py` (`GET /api/v1/health`, `GET /api/v1/ready` checking Postgres + Alembic head)
  - `app/cli.py` (Typer CLI with `check-db` and `info`), `app/scheduler/worker.py` (standby container loop until M8), `backend/Dockerfile`
- **Frontend Foundation (`frontend/`):**
  - Next.js 16.4.6 (App Router, Turbopack, strict TypeScript, `output: "standalone"`), Tailwind CSS v4, `package-lock.json`
  - `next.config.ts` (rewrites `/api/v1/*` -> `BACKEND_INTERNAL_URL`, strict security headers & CSP)
  - `src/styles/tokens.css` & `src/app/globals.css` (OKLCH light & dark tokens, reduced-motion support, focus-visible rings)
  - `src/app/layout.tsx` (`Geist` & `Geist_Mono` via `next/font/google`, `ThemeProvider`, `MotionConfig reducedMotion="user"`, `Sonner`)
  - `BrandWordmark`, `ThemeToggle`, `FitRing`, `DeadlineBadge`, `SkillChip`, `CompanyAvatar`, `EmptyState`, restyled `ui/` primitives (`Button`, `Input`, `Badge`, `Card`, `Skeleton`, `Dialog`, `Tabs`, `Tooltip`)
  - `/styleguide` route rendering tokens, type scale, component states, and seeded Indian student components in light & dark mode

---

## 2. What Was Tested & Observed Results

| Check | Command | Result |
|---|---|---|
| Backend Lint | `backend\.venv\Scripts\ruff.exe check app tests` | **Passed** (0 errors) |
| Backend Typecheck | `backend\.venv\Scripts\mypy.exe app tests` | **Passed** (0 issues across 17 source files) |
| Backend Tests | `backend\.venv\Scripts\pytest.exe -v` | **Passed** (8/8 tests in 0.09s) |
| Frontend Lint | `cd frontend && npm run lint` | **Passed** (0 errors) |
| Frontend Typecheck | `cd frontend && npm run typecheck` | **Passed** (0 errors) |
| Frontend Unit Tests | `cd frontend && npm test` | **Passed** (3/3 Vitest tests) |
| Frontend Build | `cd frontend && npm run build` | **Passed** (Next.js 16.4.6 standalone static prerender) |
| Docker Compose Stack | `docker compose up -d --build` | **Passed** (`postgres` healthy, `mailpit` healthy, `backend` healthy, `worker` running, `frontend` running) |
| Live Health & Ready | `GET :8000/api/v1/health`, `GET :8000/api/v1/ready`, `GET :3000/api/v1/ready` | **Passed** (`{"status":"ready","database":"ok","alembic_revision":"0001_baseline_extensions"}`) |
| Live CLI & pgvector | `docker compose exec -T backend python -m app.cli check-db` | **Passed** (`PostgreSQL reachable. pgvector=True`) |
| Visual & A11y QA Gate | `cd frontend && npm run test:ui` (Playwright + `@axe-core/playwright`) | **Passed** (6/6 across `375px`, `768px`, `1280px` in light & dark mode; 0 horizontal overflow; 0 axe WCAG 2.2 AA violations; 0 console/hydration errors) |

### Visual Walkthrough Captures (Verified in Browser)
- Light Desktop (`1280px`): `frontend/test-results/styleguide-light-desktop-1280.png`
- Dark Desktop (`1280px`): `frontend/test-results/styleguide-dark-desktop-1280.png`
- Light Tablet (`768px`): `frontend/test-results/styleguide-light-tablet-768.png`
- Dark Tablet (`768px`): `frontend/test-results/styleguide-dark-tablet-768.png`
- Light Mobile (`375px`): `frontend/test-results/styleguide-light-mobile-375.png`
- Dark Mobile (`375px`): `frontend/test-results/styleguide-dark-mobile-375.png`

---

## 3. Decisions Made During M0

- All architectural choices documented in `docs/decisions.md` (`ADR-001`–`ADR-010`).
- Adjusted `tenacity` constraint in `backend/pyproject.toml` to `>=8.2.3,<10.0` (required by `google-genai>=3.2.0` dependency `<9.2.0`) and `requires-python = ">=3.12,<3.14"`.
- Aligned `frontend/Dockerfile` and `.github/workflows/ci.yml` to Node 24 so `npm ci` matches `package-lock.json` generated under npm 11.
- Used React 19 `useSyncExternalStore` for theme synchronization in `Providers` to avoid cascading renders and hydration warnings.

---

## 4. Known Issues & Next Milestone Dependencies

- **Known issues:**
  - `alembic` prints a minor `prepend_sys_path` config separator notice during mocked test runs (`backend/tests/integration/test_health.py`). Harmless; will tidy in M1.
  - `uv` is installed inside `backend/.venv` and inside the Docker images; host global `uv` install is optional (`winget install --id=astral-sh.uv -e`).
- **M1 depends on:**
  - Hero's approval of M0 (including `/styleguide`, `docs/design-system.md`, and the draft consent notice wording in `docs/privacy.md`).
  - Once approved, we will tag `m0-approved` and branch `feat/m1-auth-and-shell`.

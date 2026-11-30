# Milestone M0 Checkpoint — Foundations & Design System

**Date:** 2026-12-01
**Branch:** `feat/m0-foundations`
**Status:** Ready for Hero's approval before tagging `m0-approved` and starting M1

---

## 1. What Was Built

- **Repository & Documentation:**
  - `docs/PROJECT_BRIEF.md`, `AGENTS.md`, `.agents/rules/standing-rules.md`
  - `docs/decisions.md` (`ADR-001` through `ADR-011`, including native dev workflow + `MATCH_RERANK_TOP_N`)
  - `docs/research.md` (verified Groq, Gemini, Python, Next.js 16, APScheduler 3.11, pgvector, Docker & `uv` notes)
  - `docs/sources.md` (evaluated Adzuna, Greenhouse, Lever, Himalayas, Remotive, Arbeitnow, Jooble, Muse, Internshala/Unstop, NCS)
  - `docs/privacy.md` (data inventory, Groq DPA/30-day/ZDR + Gemini free-tier privacy disclosures, M3 friends'-resumes Groq-only rule, draft signup consent notice)
  - `docs/design-system.md` (OKLCH tokens, WCAG 2.2 AA verified contrast ratios, Geist type scale, 4 px spacing grid, motion, component inventory, wordmark spec)
  - `.gitignore`, `.env.example`, `.pre-commit-config.yaml`, `README.md`, `Makefile`, `docker-compose.yml` (**`postgres` + `mailpit` only for dev**), `.github/workflows/ci.yml`
- **Backend Foundation (`backend/`):**
  - `pyproject.toml` + `uv.lock` (112 resolved packages, Python 3.13 / `>=3.12,<3.14`)
  - `app/core/config.py` (Pydantic `BaseSettings` loading `.env` / `../.env`, Groq primary + Gemini fallback/embeddings + `GEMINI_TIER` + `MATCH_RERANK_TOP_N=10` + per-provider RPM/TPM/budget caps)
  - `app/core/loop.py` & `app/__init__.py` (Windows `SelectorEventLoop` compatibility for `psycopg` 3 async)
  - `app/core/logging.py` (structured JSON logs + `request_id` contextvar + recursive PII key/email/phone redactor)
  - `app/core/errors.py` (domain exception hierarchy + `{error: {code, message, details}}` handlers)
  - `app/db/base.py`, `app/db/session.py`, `alembic/` (`0001_baseline_extensions.py` enabling `pgcrypto` + `vector`)
  - `app/api/health.py` (`GET /api/v1/health`, `GET /api/v1/ready` checking Postgres + Alembic head)
  - `app/cli.py` (Typer CLI: `serve`, `check-db`, `info`), `app/scheduler/worker.py` (standby loop until M8)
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
| Dev Backing Services | `docker compose up -d` | **Passed** (`postgres` `pgvector/pgvector:pg16` + `mailpit` running; Mailpit UI `200` on `:8025`) |
| Native DB Migration & CLI | `cd backend && alembic upgrade head && python -m app.cli check-db` | **Passed** (`0001_baseline_extensions` applied; `PostgreSQL reachable. pgvector=True`) |
| Native Backend & Next Proxy | `python -m app.cli serve --no-reload` + `npm run dev` | **Passed** (`:8000/api/v1/ready` & `:3000/api/v1/ready` both returned `{"status":"ready","database":"ok","alembic_revision":"0001_baseline_extensions"}`) |
| Backend Lint & Types | `ruff check app tests && mypy app tests` | **Passed** (0 Ruff errors; 0 Mypy issues across 18 source files) |
| Backend Tests | `pytest -v` | **Passed** (8/8 tests in 0.11s) |
| Frontend Lint & Types | `npm run lint && npm run typecheck` | **Passed** (0 ESLint errors; 0 TypeScript errors) |
| Frontend Unit Tests | `npm test` | **Passed** (3/3 Vitest tests) |
| Visual & A11y QA Gate | `npm run test:ui` (Playwright + `@axe-core/playwright` vs `npm run dev`) | **Passed** (6/6 across `375px`, `768px`, `1280px` in light & dark mode; 0 horizontal overflow; 0 WCAG 2.2 AA violations; 0 console/hydration errors) |

### Visual Walkthrough Captures (Verified in Browser)
- Light Desktop (`1280px`): `frontend/test-results/styleguide-light-desktop-1280.png`
- Dark Desktop (`1280px`): `frontend/test-results/styleguide-dark-desktop-1280.png`
- Light Tablet (`768px`): `frontend/test-results/styleguide-light-tablet-768.png`
- Dark Tablet (`768px`): `frontend/test-results/styleguide-dark-tablet-768.png`
- Light Mobile (`375px`): `frontend/test-results/styleguide-light-mobile-375.png`
- Dark Mobile (`375px`): `frontend/test-results/styleguide-dark-mobile-375.png`

---

## 3. Decisions Made During M0

- All architectural choices documented in `docs/decisions.md` (`ADR-001`–`ADR-011`).
- **Windows `SelectorEventLoop` fix:** Added `app/core/loop.py` and `sys.platform == "win32"` policy in `app/__init__.py` & `alembic/env.py` after native Windows testing caught `psycopg` 3's incompatibility with `ProactorEventLoop`.
- **Root `.env` discovery:** Configured `Settings` with `env_file=(".env", "../.env")` so native `uv run` commands executed from `backend/` automatically load the repo-root `.env`.

---

## 4. Known Issues & Next Milestone Dependencies

- **Known issues:**
  - `alembic` prints a minor `prepend_sys_path` config separator notice during mocked test runs (`backend/tests/integration/test_health.py`). Harmless; will tidy in M1.
  - Global `uv` is optional if using `backend\.venv\Scripts\uv.exe`, or install globally via `winget install --id=astral-sh.uv -e`.
- **M1 depends on:**
  - Hero's approval of this M0 checkpoint (including `/styleguide` and the draft consent notice in `docs/privacy.md`).
  - Once approved, we will tag `m0-approved`, branch `feat/m1-auth-and-shell`, and present the detailed M1 plan for approval before writing M1 code.

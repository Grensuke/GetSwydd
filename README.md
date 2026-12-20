# GetSwydd

AI-assisted internship and job discovery workspace built for students in India. Upload your PDF or DOCX resume once; GetSwydd extracts an evidence-verified profile, discovers opportunities from official Greenhouse/Lever career boards and Jobs by Adzuna (plus private student-captured roles via paste or an active-tab Chrome MV3 extension), ranks fit using local CPU embeddings and Groq (`200K` TPD free tier with ZDR, `~7–8` active users/day ceiling), prepares evidence-grounded tailored resumes and cover letters verified line-by-line against your confirmed facts (`HW-R2`), supports natural-language job search with saved-search alerts (`HW-R1`), and includes encrypted Apply Kits, review-gated form autofill, `"Open in Gmail"` drafts, and deadline alerts. GetSwydd never invents experience or auto-submits applications.

### Project Status
- **Status:** **Phase 1 complete, Phase 2 demo-ready + R1 NL Search + R2 Grounded Tailoring** (`p2-m7-approved`, `phase2-demo-ready`, `hw-r1-approved`, `hw-r2-approved`)
- **Deferred List:**
  - **Custom-question open-ended AI Apply Kit drafts (`P2-M4c`)** — strictly deferred (role-grounded resume & cover letter lines shipped in `HW-R2` with deterministic fact verification; arbitrary custom form Q&A answers in Apply Kit Settings remain `0`-AI encrypted templates)
  - **Gmail OAuth send (`P2-M6b`)** — parked (`ENABLE_GMAIL_SEND=false`; zero-OAuth `"Open in Gmail"` draft preparation shipped in `P2-M6a`)
  - **Internshala / Naukri** — blocked by terms (`source_policy.json` refuses server fetch and extension capture)
  - **CSP nonces and launch infrastructure** — per-request nonces, custom HTTPS domain, production SMTP (`SPF`/`DKIM`/`DMARC`), paid Groq above `~7–8` active users/day, Web Store ID, and always-on worker heartbeat (`docs/checkpoints/P2-M7-hardening-release.md` Part B)

---
## Features

### Natural-Language Job Search (`HW-R1`)
Describe what you want in plain English, e.g. *"remote backend internship in Bengaluru, 3 months, stipend above 15k"*, and optionally save the search to get alerts.
1. **Parsing:** a deterministic parser extracts structured filters (role, location, work mode, duration, stipend, etc.) from the query.
2. **Semantic matching:** the remaining intent is matched with `pgvector` similarity search over local CPU embeddings (`BAAI/bge-small-en-v1.5`, `384`-d), so this step has `$0` egress.
3. **LLM fallback:** only when parsing and vector search cannot interpret the query confidently, it falls back to Groq (ZDR enabled).

Common queries stay fast and free; the LLM is used only when needed.

### Grounded Tailored Applications (`HW-R2`)
Generate a tailored resume and cover letter for a specific role using Groq.
- **Grounded:** content is built only from your confirmed facts and the job description, guided by a confirmed-facts extractor and an ATS keyword scorer.
- **Verified:** every generated line is checked deterministically against your confirmed facts, so GetSwydd never invents experience.
- **Exportable:** review the structured resume view and export to `DOCX` or `PDF`.

### Multilingual & Accessible Web App (`HW-R5`)
- **English, Telugu & Hindi (`en` | `te` | `hi`):** Cookie-based (`NEXT_LOCALE`) + account-persisted (`users.ui_language`) language switching via `next-intl` with zero URL prefix, `1379` parity-checked ICU keys across `en`/`te`/`hi`, `npm run i18n:review-export`, dev-only pseudo-locale (`ENABLE_PSEUDO_LOCALE=true`), and self-hosted OFL Noto Sans Telugu & Devanagari `.woff2` fonts (`font-src 'self'`).
- **Accessible Alert Cues:** Distinct icons, WCAG-checked colour tokens, Web Audio API chimes, and `speechSynthesis` voice cues (`en-IN`, `te-IN`, `hi-IN`, capped at 160 chars) with a default-off persisted toggle, `"Test voice"` button, per-alert `"Listen"` buttons, and `aria-live` announcer.
- **Replayable 5-Step Onboarding:** First-run accessible stepper (`users.onboarding_completed_at`) with focus trap, `Escape` close, `"Listen"` button per step, and replay from Settings or sidebar.

---
## Quickstart (5 Minutes)

### Prerequisites
- **Docker** & **Docker Compose** (`postgres` with `pgvector` + `mailpit`)
- **Python 3.12+** & **`uv`** (`winget install --id=astral-sh.uv -e` on Windows, or `curl -LsSf https://astral.sh/uv/install.sh | sh` on macOS/Linux; alternatively use standard `python -m venv`)
- **Node.js 24+** (`npm 11+`, required by `frontend/package-lock.json`; see `.nvmrc`) & **npm**
- **GNU Make** *(optional on Windows — e.g. Git Bash/WSL or `winget install ezwinports.make`; every `make` target has a direct cross-platform CLI equivalent below)*

### 1. Configure Environment & Start Backing Services
```bash
# macOS / Linux / Git Bash:
cp .env.example .env
# Windows PowerShell:
# Copy-Item .env.example .env

docker compose up -d
```
Set your API keys in `.env` (keep `GEMINI_TIER=free` — local `BAAI/bge-small-en-v1.5` `384`-d ONNX handles embeddings with `$0` egress, and Groq Zero Data Retention must stay enabled in GroqCloud Console -> Data Controls; free-tier Groq `200K` TPD capacity supports roughly `7–8` active users/day):
- `GROQ_API_KEY` — Primary LLM provider (GroqCloud with ZDR enabled)
- `GEMINI_API_KEY` — Unused/blocked for real user data while `GEMINI_TIER=free` (`ADR-049`)
- `APPLICATION_DATA_ENCRYPTION_KEY` — 256-bit key (`base64`/`hex`) for Apply Kit `AES-256-GCM` encryption (mandatory when `APP_ENV=production`)

### 2. Migrate & Run Native Dev Processes
```bash
# Terminal 1 — Backend API (from backend/)
uv sync --all-groups          # or: python -m venv .venv && .\.venv\Scripts\python.exe -m pip install -e . --group dev
uv run alembic upgrade head   # or: .\.venv\Scripts\alembic.exe upgrade head
uv run python -m app.cli serve

# Terminal 2 — Worker (from backend/, optional in M0–M7)
uv run python -m app.scheduler.worker

# Terminal 3 — Frontend UI (from frontend/)
npm ci
npm run dev

# Optional — Chrome MV3 Extension ("Save to GetSwydd" & Apply Kit Autofill)
cd extension
npm ci
npm test
npm run build   # Outputs unpacked bundle to extension/.output/chrome-mv3 (load in chrome://extensions)
```

Local URLs:
- **Frontend UI:** http://localhost:3000 (Design Styleguide: http://localhost:3000/styleguide)
- **Backend API & Docs:** http://localhost:8000/api/v1/health | http://localhost:8000/api/v1/ready | http://localhost:8000/api/docs
- **Mailpit Web Inbox:** http://localhost:8025
- **PostgreSQL + pgvector:** `localhost:5432` (`getswydd` / `getswydd`, plus isolated `getswydd_test` DB for tests)

---

## Testing, UI QA & Maintenance

- Integration tests run against `TEST_DATABASE_URL` (default `getswydd_test`), **never** the dev database `getswydd`.
- `docker-compose.yml` creates `getswydd_test` on fresh initialization via `infra/postgres/init-test-db.sql`, and `backend/tests/conftest.py` auto-creates missing `*_test` databases while refusing to run `drop_all()` unless the target database name ends with `_test`.
- Verification commands (from repository root via `make`, or run directly inside `backend/` & `frontend/` if `make` is not installed):
  - `make lint` — Python `ruff check`, `ruff format --check`, `mypy`, plus frontend `eslint` and `tsc`
  - `make test` — Full backend unit + Postgres integration suite (`pytest -v`) and frontend Vitest suite
  - `make ui-check` — Generates PDF/DOCX test fixtures and runs Playwright visual/Axe QA + Lighthouse mobile audit (requires built/running servers; for production CSP & Lighthouse, start `uvicorn` + `next start` or point `PLAYWRIGHT_BASE_URL`)
  - `make eval` — Runs synthetic offline evaluation suite (`run_eval`, `deadline_eval`, `match_eval --mode local`, and `autofill_eval --mode local`)
  - Demo walkthrough & Q&A notes: [Demo Script](docs/demo-script.md)
  - `cd backend && uv run python -m app.cli cleanup-retention --dry-run` — Previews 30-day unconfirmed resume and 90-day stale match cleanup before enabling `ENABLE_DAILY_RETENTION_CLEANUP=true`

---

## Production Proxy & Rate-Limiting Note

- Next.js `rewrites()` does not overwrite `X-Forwarded-For`, so `frontend/src/proxy.ts` strips client-supplied `x-forwarded-for` headers on `/api/v1/*` whenever `TRUST_UPSTREAM_PROXY` is unset/`false`, and FastAPI `TRUSTED_PROXY_IPS` defaults to empty (`""`).
- In production, terminate TLS behind a reverse proxy (Nginx/Caddy/load balancer) that **overwrites** `X-Forwarded-For` with the true peer IP (`proxy_set_header X-Forwarded-For $remote_addr;` in Nginx), set `TRUST_UPSTREAM_PROXY=true` on the Next.js server, and set `TRUSTED_PROXY_IPS` on FastAPI to include the IP address that FastAPI sees as its direct TCP peer (usually `127.0.0.1,::1` where Next.js runs on the same host, or the reverse proxy's internal IP if routing `/api/v1/*` directly to FastAPI), so the forwarded client IP is honored instead of falling back to the proxy's peer address.

---

## Documentation
- [Phase 1 Kickoff Brief](docs/PROJECT_BRIEF.md)
- [Standing Rules](AGENTS.md)
- [Architecture Decisions](docs/decisions.md)
- [Data Model](docs/data-model.md)
- [Prompt Registry](docs/prompts.md)
- [Verified Stack Research](docs/research.md)
- [Job Sources & Compliance](docs/sources.md)
- [Design System](docs/design-system.md)
- [Privacy & Third-Party LLM Disclosures](docs/privacy.md)
- [Phase 2 Extension Points](docs/phase2-extension-points.md)

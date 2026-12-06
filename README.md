# GetSwydd

AI-assisted internship and job discovery platform built for students in India. Upload your resume once; GetSwydd extracts an evidence-verified profile, discovers opportunities from official job APIs, ranks them with plain-English explanations, and notifies you before deadlines slip.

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
Set your API keys in `.env` (keep `GEMINI_TIER=free` for synthetic/owner-only dev; switch to `paid` and enable Zero Data Retention in Groq Data Controls before any real user data is processed):
- `GROQ_API_KEY` — Primary LLM provider (GroqCloud)
- `GEMINI_API_KEY` — Embeddings (`gemini-embedding-001`), multimodal PDF fallback, and outage fallback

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
  - `make eval` — Runs synthetic Phase 1 offline evaluation suite (resume, deadline, and LOPO match evals)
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

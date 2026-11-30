# GetSwydd

AI-assisted internship and job discovery platform built for students in India. Upload your resume once; GetSwydd extracts an evidence-verified profile, discovers opportunities from official job APIs, ranks them with plain-English explanations, and notifies you before deadlines slip.

---

## Quickstart (5 Minutes)

### Prerequisites
- **Docker** & **Docker Compose** (`docker compose version`)
- Optional for running checks outside containers: **Node.js 22+**, **Python 3.12+**, and **`uv`** (`winget install --id=astral-sh.uv -e` on Windows or `curl -LsSf https://astral.sh/uv/install.sh | sh` on macOS/Linux)

### 1. Configure Environment
```bash
cp .env.example .env
```
Set your API keys in `.env` (keep `GEMINI_TIER=free` for synthetic/owner-only dev; switch to `paid` and enable Zero Data Retention in Groq Data Controls before any real user data is processed):
- `GROQ_API_KEY` — Primary LLM provider (GroqCloud)
- `GEMINI_API_KEY` — Embeddings (`gemini-embedding-001`), multimodal PDF fallback, and outage fallback

### 2. Start the Stack
```bash
docker compose up -d --build
```
*(On macOS/Linux/Git Bash with `make`: `make up`.)*

Services:
- **Frontend UI:** http://localhost:3000 (Design Styleguide: http://localhost:3000/styleguide)
- **Backend API & Docs:** http://localhost:8000/api/v1/health | http://localhost:8000/api/v1/ready | http://localhost:8000/api/docs
- **Mailpit Web Inbox:** http://localhost:8025
- **PostgreSQL + pgvector:** `localhost:5432` (`getswydd` / `getswydd`)

---

## Documentation
- [Phase 1 Kickoff Brief](docs/PROJECT_BRIEF.md)
- [Standing Rules](AGENTS.md)
- [Architecture Decisions](docs/decisions.md)
- [Verified Stack Research](docs/research.md)
- [Job Sources & Compliance](docs/sources.md)
- [Design System](docs/design-system.md)
- [Privacy & Third-Party LLM Disclosures](docs/privacy.md)

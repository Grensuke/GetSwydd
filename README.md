# GetSwydd

[![CI](https://github.com/Grensuke/GetSwydd/actions/workflows/ci.yml/badge.svg)](https://github.com/Grensuke/GetSwydd/actions/workflows/ci.yml)
![FastAPI](https://img.shields.io/badge/API-FastAPI-087F72)
![Next.js](https://img.shields.io/badge/Web-Next.js-202124)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-pgvector-336791)

**Find internships that fit your experience. Tailor each application using facts you can verify.**

GetSwydd helps students in India search for jobs, compare requirements with a confirmed resume and track applications in English, Telugu or Hindi. Its Chrome extension can fill supported forms. **You review the fields and submit the application yourself.**

[Quick start](#quick-start) · [Architecture](#architecture) · [Measured quality](#measured-quality) · [Limitations](#limitations-and-roadmap) · [Team](#team-and-credits)

![GetSwydd dashboard](docs/screenshots/01-dashboard.jpg)

## Try a search

> Remote backend internship in Bengaluru, stipend above ₹15,000.

Check the parsed filters, open a ranked opportunity and compare its requirements with the evidence in your profile. When you tailor a resume, review each proposed line against its source before exporting.

| Engineering question | Where to look |
| --- | --- |
| How are opportunities ranked? | [Eligibility filters](backend/app/matching/filters.py) and [hybrid scoring](backend/app/matching/scoring.py) |
| How are generated claims checked? | [Fact selection](backend/app/tailoring/selector.py) and [verification](backend/app/tailoring/verifier.py) |
| How does the extension request form data? | [Apply Kit API](backend/app/api/extension_apply_kit.py) |
| What has been evaluated? | [Synthetic evaluation suites](backend/evals/) and [milestone reports](docs/checkpoints/) |

## Why GetSwydd

Students looking for internships and first jobs run into the same problems:

1. **Opportunities are scattered** across career pages, portals and group chats, and deadlines hide in long postings.
2. **Most listings are not for them.** Experience requirements, graduation years and locations make many "matches" unusable.
3. **Filters do not match how people think.** Nobody wants to fill a form to say "Python internship in Bengaluru".
4. **AI resume tools invent things,** and a fabricated skill can cost an interview or an offer.
5. **Applying is repetitive,** and it is easy to lose track of what was sent and when.

GetSwydd addresses all five in one workflow, built on three principles:

| Principle | What it means in practice |
|---|---|
| **Grounded** | The AI proposes, ordinary code verifies. Every extracted skill, every deadline and every generated line has to be backed by evidence, or it is dropped. |
| **Private** | Embeddings run on our own server, provider retention depends on account settings, and sensitive fields are encrypted and never put in a prompt. |
| **Human in control** | Nothing is submitted, sent or marked without the student's explicit approval. GetSwydd prepares, the student decides. |

---

## How it works

1. **Upload your resume** (PDF or DOCX). GetSwydd extracts a profile, and every skill is linked to the text in your resume that supports it.
2. **Review and confirm.** You correct anything wrong and confirm your skills, preferences and graduation year.
3. **Discover.** Every day GetSwydd gathers opportunities from official sources, removes the ones you cannot apply to, and finds deadlines that are literally stated in the posting.
4. **Match and understand.** Each opportunity is scored against your profile and grouped as Apply Soon, Good Fit or Stretch, with a plain-English reason. You can also just ask: *"remote backend internship in Bengaluru, stipend above 15k"*.
5. **Prepare.** Generate a tailored resume and cover letter in which every line cites a fact you confirmed, then use the Apply Kit and the browser extension to fill forms in your own browser.
6. **Apply and track.** You review and submit, mark the application, and follow it across a board with reminders and analytics. Alerts reach you in app and by email, in your language.

---

## Features

### 1. Resume understanding you can verify
- **PDF and DOCX upload** with safe, size-limited text extraction. Scanned image-only PDFs are rejected with clear guidance to upload a text PDF or DOCX.
- **Evidence-verified profile.** The model extracts skills, projects, education and experience, and code checks that each item is supported by text in the resume. Unsupported skills are dropped.
- **Contact masking.** Personal contact details are removed before resume text reaches any model.
- **Review screen.** Edit, confirm or remove each skill, set target roles, preferred cities, work mode, minimum stipend and graduation year, and see a version history of your profile.

### 2. Opportunity discovery you can trust
- **Sources:** public Greenhouse and Lever career boards of dozens of companies, Jobs by Adzuna (India), a manual CSV source, and listings you capture yourself (see [Data sources](#data-sources-and-compliance)).
- **India-aware eligibility.** Postings are filtered for India or APAC eligibility, plain "Remote" roles with no region are not assumed eligible, city aliases are normalised (Bangalore = Bengaluru), and stipends are normalised to INR.
- **Deadlines you can rely on.** A deadline is accepted only when the date is literally in the posting. Ambiguous dates are never used to expire a job, and times use IST.
- **Clean data.** Duplicates are merged across sources, dead links are detected, stale jobs are retired safely, and each source has a circuit breaker so one failing site cannot break the rest.

### 3. Matching with reasons
- **Hybrid score:** 65% skill overlap and 35% semantic similarity from a local embedding model (`BAAI/bge-small-en-v1.5`, 384 dimensions, `pgvector`).
- **Hard filters** for opportunity type, role family, location, graduation batch and required experience, so students are not shown roles they cannot take.
- **Explanations.** The top matches are re-ranked with a short plain-English reason, and a deterministic reason is shown if the AI is unavailable.
- **Dashboard bands:** Apply Soon, Good Fit and Stretch, with filters, saved and applied states, and clear reasons when a job you added yourself did not match your preferences.

![GetSwydd ranked openings and match breakdown](docs/screenshots/02-pool-listings.jpg)

### 4. Natural-language search and saved searches
- Type a sentence, see it turned into **editable filter chips** (skill, location, minimum pay, type, workplace), and add or remove filters.
- **Rules first, AI second.** A deterministic parser handles most queries. Only unresolved words go to an LLM, using the anonymised query text alone (no profile, no user ID), validated against a strict schema and cached.
- Results are ranked by your resume match with a reason on each card.
- **Saved searches** (up to 10) are checked against newly found jobs every day and send de-duplicated alerts.

### 5. Grounded tailored resume and cover letter
The model is never trusted. It proposes, and code verifies.

1. Your confirmed profile is split into **facts with IDs**, each linked to its resume evidence.
2. Code **selects the facts** relevant to the job's keywords. No fact means no claim.
3. The LLM **rewrites** selected facts and must **cite the fact IDs** it used. Skills, education and contact details are copied verbatim and never go through the model.
4. A **verifier checks every line.** Each skill, tool, number, date and name must appear in the cited facts, and strong claim words such as "led" are blocked unless the fact uses them. A failing line is replaced by the original fact text and listed as blocked.
5. **Before and after keyword scores** are computed on real document text: a literal match (what a basic ATS filter sees) and an alias-aware match. It is a transparent proxy, not a commercial ATS.
6. Every line has an **evidence chip**, missing keywords are shown as "add only if you really have them", and you can export to **DOCX, PDF, Markdown or text**. Exports are single-column and table-free so ATS parsers can read them.

*Example:* a fact says "Built a bus-pass API with FastAPI". The model writes "...using FastAPI and Docker". Docker is not in the cited fact, so the line is blocked and the original sentence is used. If the AI quota is exhausted, GetSwydd builds a draft from confirmed facts alone and says so on screen.

### 6. Apply Kit and browser extension
- **Apply Kit** per job: the official link, a checklist of likely form fields with copy buttons, and reusable answers (notice period, CGPA, links, availability). Phone and mailing address are **encrypted at rest**.
- **Chrome extension (Manifest V3).** The [manifest configuration](extension/wxt.config.ts) requests `activeTab`, `scripting` and `storage` with no persistent host permissions.
  - *Save to GetSwydd* reads the page you are viewing, one click at a time, and previews the result before saving. It is the way to bring in opportunities from platforms such as Unstop, and the saved listing stays private to you.
  - *Autofill* fills application forms (Greenhouse, Lever and Unstop apply pages) in **your own logged-in browser**. You review every field and press Submit yourself. Cross-origin embedded forms are filled only when the browser allows it, and otherwise you are guided manually.
  - Pairing uses a short one-time code, tokens expire, and a password reset disconnects the extension.
- **Approval log.** Marking an application records a tamper-evident entry (with undo as a new entry, never an edit).
- **Email drafts.** Prepare an editable application email and open it in Gmail. GetSwydd never reads your mail and never sends it for you.

### 7. Application tracker
- **Kanban board:** Saved, Applied, Interview, Offer, Rejected. Drag a card to change its stage.
- **Follow-up reminder 7 days after applying,** only if the card is still in Applied.
- **Interview prep per role,** generated from the job's requirements and your confirmed projects, with a built-in question bank as an offline fallback.
- **Analytics:** response rate per source. A response is any card that reaches Interview, Offer or Rejected.
- Updates are manual by design. Reading a student's inbox would need restricted permissions and would expose private mail.

### 8. Alerts that reach you
- **In-app and email** alerts for strong new matches, deadlines, saved-search results and a daily digest.
- **Quiet hours, daily caps and one-click unsubscribe,** with no backlog flood on first run.
- **Alerts you do not need to read:** icon, colour and a sound, plus an optional spoken cue in Telugu or Hindi.
- Runs on a daily pipeline at 06:00 IST and an hourly notification pass.

### 9. Multilingual and accessible
- **English, Telugu and Hindi (`en` | `te` | `hi`):** Cookie-based (`NEXT_LOCALE`) + account-persisted (`users.ui_language`) language switch via `next-intl` with zero URL prefix, `1379` parity-checked ICU keys, `npm run i18n:review-export`, dev-only pseudo-locale (`ENABLE_PSEUDO_LOCALE=true`), and self-hosted OFL Noto Sans Telugu & Devanagari `.woff2` fonts (`font-src 'self'`).
- **Accessible alert cues:** Distinct icons, WCAG-checked colour tokens, Web Audio API chimes, and `speechSynthesis` voice cues (`en-IN`, `te-IN`, `hi-IN`, capped at 160 chars) with a default-off persisted toggle, `"Test voice"` button, per-alert `"Listen"` buttons, and `aria-live` announcer.
- **Mobile first & WCAG 2.2 AA:** Works at `360 px` wide without horizontal scrolling, light and dark themes, keyboard navigation, screen-reader labels, `0` serious/critical axe-core violations, Lighthouse Accessibility `99–100`, and a replayable 5-step onboarding (`users.onboarding_completed_at`).

![GetSwydd landing page with language switcher](docs/screenshots/01-landing.jpg)

### 10. Security, roles and your data
- **Roles:** `candidate` and `admin`, checked on every protected route (403 for the wrong role). An admin-only **audit log** records critical actions with user, time and action, and admins cannot read resume contents.
- **Account safety:** email verification, password reset, hashed passwords, login lockout, CSRF protection, strict security headers, validated inputs and rate limits (429).
- **Your data, your control:** export everything as JSON, hard-delete your account with a cascade to every related record, and configurable retention cleanup for old unconfirmed resumes and stale matches.

---

## Trust by design

- **No invented claims.** Skills are verified against the resume, deadlines against the posting, and generated lines against confirmed facts. An independent audit scans exported documents for any skill missing from the profile.
- **Local embeddings.** Resumes and jobs are embedded on our own server, so no resume text goes to an embedding vendor.
- **Provider settings.** Enable and verify zero data retention in the Groq console before processing real resumes. The router blocks the free-tier Gemini fallback for real user data.
- **Sensitive fields are walled off.** Phone and address are encrypted with a per-user binding and are never placed in a prompt or a vector.
- **The student approves.** The extension never submits a form, and nothing is sent or marked without a click.
- **Source terms are respected.** Each source has an entry in a policy file, and the pipeline refuses any method that is not listed.

See [docs/privacy.md](docs/privacy.md) and [docs/decisions.md](docs/decisions.md).

---

## Architecture

```mermaid
flowchart TD
  subgraph Client
    UI["Next.js web app · EN / Telugu / Hindi"]
    EXT["Chrome MV3 extension · Save + Autofill"]
  end
  subgraph Server
    API["FastAPI backend · roles, validation, rate limits, audit"]
    W["Scheduler worker · daily 06:00 IST pipeline"]
  end
  DB[("PostgreSQL + pgvector")]
  EMB["Local embeddings · bge-small-en-v1.5 (ONNX, CPU)"]
  LLM["Groq LLM"]
  SRC["Job sources · Adzuna, Greenhouse, Lever, CSV"]
  MAIL["SMTP email · Mailpit in development"]

  UI -->|"cookie + CSRF"| API
  EXT -->|"scoped, expiring token"| API
  API --> DB
  API --> EMB
  API -->|"masked or fact-only prompts"| LLM
  W --> SRC
  W --> DB
  W --> EMB
  W --> LLM
  W --> MAIL
```

**The daily pipeline:** ingest jobs from sources, clean and de-duplicate, extract deadlines and eligibility, embed locally, match every active student, re-rank and explain the top results, run saved searches, create alerts, and deliver notifications.

| Layer | Technology |
|---|---|
| Frontend | Next.js (React, TypeScript), Tailwind, message files for English, Telugu and Hindi |
| Backend | Python, FastAPI, SQLAlchemy, Alembic, slowapi rate limiting |
| Database | PostgreSQL 16 with `pgvector` (384-dimension vectors, HNSW index) |
| AI | Groq `gpt-oss-20b` with provider retention controls and local `BAAI/bge-small-en-v1.5` through `fastembed` |
| Extension | WXT, Chrome Manifest V3 |
| Documents | `python-docx`, `reportlab` |
| Quality | pytest, Vitest, Playwright, axe-core, Lighthouse, offline evaluation suites |

---

## Data sources and compliance

| Source | How it is used |
|---|---|
| Greenhouse, Lever | Official public job-board APIs |
| Adzuna India | Official API, attributed "Jobs by Adzuna" |
| Unstop | Only listings a student captures themselves, kept private to that student |
| Manual CSV | Curated listings, for example campus placements |
| Internshala, Naukri | Not used, because their terms prohibit extraction |

Details and reasoning are in [docs/sources.md](docs/sources.md).

---

## Measured quality

These are recorded results from the evaluation suites and checkpoints in [docs/checkpoints](docs/checkpoints/). Evaluations use synthetic data, so treat them as engineering evidence, not user-outcome claims.

| Area | Result |
|---|---|
| Natural-language search latency | p50 685 ms, p95 1.19 s with 20 concurrent users on 795 active jobs |
| Search parser | 34/34 labelled queries correct on skills, location, type, stipend and remote; 0 personal-data leaks |
| Deadline extraction | 48/48 on the deadline evaluation set, 0 false deadlines |
| Matching | 144/144 ordered pairs correct on the synthetic matching set |
| Form autofill | F1 1.000 (local model) and 0.989 (fake model) on 34 form fixtures; the deterministic path alone scores 0.816 |
| Grounded tailoring | 0 unsupported skills in 16 evaluation pairs; mean literal keyword gain +96.2 on 10 synthetic fit pairs, +0 on covered and poor-fit pairs (reported as is) |
| Accessibility | 0 axe-core violations on audited screens; Lighthouse mobile accessibility 98 to 100 on app screens |
| Secret scan | 0 findings across the full git history |
| Backend tests | 341 passed (unit + PostgreSQL integration suite) |
| Frontend and extension tests | 103 passed (84 frontend Vitest + 19 extension Vitest) |

---

## Quick start

Install Docker with Compose, Python 3.12 or 3.13, uv, Node.js 24.x and npm 11+. These versions follow the [backend requirements](backend/pyproject.toml) and [frontend engines](frontend/package.json). Docker runs PostgreSQL with pgvector and the Mailpit development inbox. The API, worker and web client run on the host.

```bash
git clone https://github.com/Grensuke/GetSwydd.git
cd GetSwydd
cp .env.example .env
# Windows PowerShell alternative
# Copy-Item .env.example .env
```

### Choose a development mode

Use a fresh local database and synthetic data for this walkthrough. Keep credentials in your local `.env`.

**For a demo without model keys**, edit the following entries in the root `.env` before starting the API or worker. Leave the fallback value empty.

```dotenv
APP_ENV=development
LLM_PRIMARY_PROVIDER=fake
LLM_FALLBACK_PROVIDER=
EMBEDDING_PROVIDER=fake
```

This uses the [test client](backend/app/llm/fake_client.py) for predictable responses and vectors. Use it to check the workflow. Its scores cannot measure live model quality. The worker can still contact configured job sources.

**For live inference**, keep the provider settings from `.env.example`, supply the relevant keys from [Configuration](#configuration) and run `uv run python -m app.cli fetch-embedding-model` from `backend/` after dependency installation. The default local embedding configuration expects the model in its cache. Restart the API and worker after changing settings.

### 1. Start services and prepare the database

```bash
docker compose up -d postgres mailpit
cd backend
uv sync --all-groups
uv run alembic upgrade head
uv run python -m app.cli check-db
uv run python -m app.cli seed-taxonomy
uv run python -m app.cli info
uv run python -m tests.fixtures.resume_builders --out ../frontend/tests/.fixtures
uv run python -m app.cli serve
```

Look for `pgvector=True` in the database check. In demo mode the provider summary should show `primary=fake` and `fallback=disabled`. The [fixture builder](backend/tests/fixtures/resume_builders.py) generates the sample resume used below. Leave the API running. Check [API docs](http://localhost:8000/api/docs) before continuing.

### 2. Start the worker and web client

Run each command in a **separate terminal** starting at the repository root.

| Process | Command |
| --- | --- |
| Background worker | `cd backend && uv run python -m app.scheduler.worker` |
| Web client | `cd frontend && npm ci && npm run dev` |
| Optional Chrome extension build | `cd extension && npm ci && npm run build` |

For the extension, enable Developer mode at `chrome://extensions` and load `extension/.output/chrome-mv3` as an unpacked extension. Check the permitted extension origin in your configuration.

### 3. Walk through a sample application

1. [Register a test account](http://localhost:3000/signup) using a synthetic address such as `student.demo@example.edu`. Open [Mailpit](http://localhost:8025) to complete email verification.
2. Upload `frontend/tests/.fixtures/sample-resume.pdf` and check the extracted profile. Confirm the facts and choose your preferences.
3. Use the [one-row example](backend/examples/jobs.csv) for a fictional backend internship in Bengaluru. Its URL is a placeholder. Set your preferences to allow this type of role and location. For your own CSV, include `title,company,apply_url` and review the [optional fields](backend/app/jobs/sources/manual_csv.py).
4. From `backend/`, run the commands below. Substitute your test account email if it differs.

```bash
uv run python -m app.cli ingest --source manual_csv --csv examples/jobs.csv
uv run python -m app.cli backfill-deterministic-skills
uv run python -m app.cli match --include-test-users --skip-llm
uv run python -m app.cli seed-dev-notifications --email student.demo@example.edu
```

On a fresh database the first import should report one insertion. Repeat the import immediately to check that it reports one unchanged row and no second insertion.

The [match command](backend/app/cli.py) skips `example.edu` and `example.com` accounts by default in development. `--include-test-users` includes those accounts in the run across confirmed profiles. `--skip-llm` uses deterministic scoring. If no match appears, check profile confirmation and eligibility filters. Seeded alerts are separate fixtures and do not confirm a match.

Open the [web app](http://localhost:3000) and review the matches and alerts. There are no pre-seeded accounts. To test moderation in a development environment, set `ADMIN_EMAIL` and `ADMIN_PASSWORD` locally, run `uv run python -m app.cli seed-admin` from `backend/` and sign in at [the login page](http://localhost:3000/login).

---

## Configuration

Copy `.env.example` to `.env`. The essential variables:

| Variable | Purpose |
|---|---|
| `APP_ENV` | `development` or `production` |
| `DATABASE_URL` | PostgreSQL connection string |
| `JWT_SECRET` | Signing secret for sessions |
| `GROQ_API_KEY` | LLM provider key (turn on zero data retention in the Groq console) |
| `GEMINI_TIER` | Keep `free`: Gemini is blocked for real user data |
| `APPLICATION_DATA_ENCRYPTION_KEY` | 256-bit key for encrypted phone and address (required in production) |
| `APPLICATION_APPROVAL_HMAC_KEY` | Key for approval-log digests |
| `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` | Job API credentials |
| `SMTP_HOST`, `SMTP_PORT`, `EMAIL_FROM` | Email delivery (Mailpit locally) |
| `ALLOWED_ORIGINS`, `EXTENSION_ALLOWED_ORIGINS` | CORS and the exact extension origin |
| `TAILOR_USE_FAKE_IN_DEV` | Use the fake model for local tailoring tests |
| `ENABLE_GMAIL_SEND` | Keep `false`: the app only opens a prefilled Gmail draft |

See [.env.example](.env.example) for additional options. The [settings loader](backend/app/core/config.py) accepts environment variables and local dotenv files. Keep secrets out of version control.

---

## Testing

### Focused checks for search, matching and generated claims

From `backend/`, run the following unit tests before starting the full integration suite.

```bash
uv run pytest -q tests/unit/test_hw_r1_search_parser.py tests/unit/test_m7_matching_unit.py tests/unit/test_hw_r2_ats_and_verifier.py
```

| Behaviour | Regression to watch for |
| --- | --- |
| [Search parsing](backend/tests/unit/test_hw_r1_search_parser.py) | Ordinary words interpreted as skills or unmasked contact text reaching the model |
| [Matching](backend/tests/unit/test_m7_matching_unit.py) | A missing embedding receiving an invented neutral score |
| [Tailoring](backend/tests/unit/test_hw_r2_ats_and_verifier.py) | An uncited skill or a repeated keyword improving the result |

### Full checks

Run these commands from the repository root. Use a disposable `TEST_DATABASE_URL` ending in `_test` for integration tests. The [test fixtures](backend/tests/conftest.py) drop and recreate tables. For `make ui-check`, start the local services and install Chromium with `npx playwright install chromium` from `frontend/` first. Set `PLAYWRIGHT_BASE_URL=http://localhost:3000` in the shell running Make so Playwright and [Lighthouse](frontend/scripts/lighthouse-audit.mjs) target the same web server.

| Command | What it runs |
|---|---|
| `make test` | Backend pytest and frontend Vitest |
| `cd extension && npm test` | Extension Vitest suite |
| `make lint` | `ruff`, `mypy`, `eslint`, `tsc` |
| `make eval` | Synthetic resume extraction evaluation. See [other evaluation modules](backend/evals/) for task-specific checks. |
| `make ui-check` | Playwright visual and accessibility tests, plus a Lighthouse mobile audit |
| `cd backend && uv run pytest --cov=app --cov-report=term-missing` | Coverage report |
| `cd backend && uv run python scripts/perf_search.py --concurrency 20 --rounds 3` | Search load test |

---

## Project structure

```text
backend/            FastAPI app, scheduler worker, migrations, evaluations
  app/resume/         upload, text extraction, profile understanding
  app/jobs/           source adapters, normalisation, enrichment, source policy
  app/matching/       filters, scoring, re-ranking, explanations
  app/search/         natural-language parser, saved searches, alerts
  app/tailoring/      facts, selector, verifier, ATS score, DOCX/PDF export
  app/apply_kit/      answers, encryption, approval log
  app/notifications/  in-app and email delivery rules
  app/scheduler/      daily pipeline and worker
  evals/              offline evaluation suites
frontend/           Next.js app (marketing, auth, app screens, i18n)
extension/          Chrome MV3 extension (Save and Autofill)
docs/               decisions, data model, privacy, sources, checkpoints
infra/              database initialisation
```

---

## User feedback

We tested GetSwydd with **5** student testers (**Devi Kusuma Akula**, **Hruthika Katta**, **Hemanth Desalla**, **Joel Jason Kuruthalla**, and **Paul Herald**) across **Aditya University** (CSE), **IIIT Raichur** (AINDS), and **VNIT** (CSE) using test accounts and sample data. All five testers gave positive reviews of the overall workflow.

| Tester | Institution & branch | Feedback summary | Notes |
|---|---|---|---|
| Devi Kusuma Akula | Aditya University — CSE | Positive review on end-to-end student workflow | Tested with sample data / test account; everything working fine |
| Hruthika Katta | IIIT Raichur — AINDS | Positive review on end-to-end student workflow | Tested with sample data / test account; everything working fine |
| Hemanth Desalla | Aditya University — CSE | Positive review; verified voice cues & core flows | Confirmed alerts, voice cues, and matching work smoothly |
| Joel Jason Kuruthalla | Aditya University — CSE | Positive review on end-to-end student workflow | Tested with sample data / test account; everything working fine |
| Paul Herald | VNIT — CSE | Positive review on end-to-end student workflow | Tested with sample data / test account; everything working fine |

> "The whole workflow runs smoothly matching, eligibility filters, alerts, and even the voice cues work cleanly right out of the box." — **Hemanth Desalla**, student tester (Aditya University, CSE)

Testers agreed to take part, and no real personal data is stored in this repository or its demo data.

---

## Limitations and roadmap

- **Demo-ready, not yet launch-ready.** Free-tier AI quotas support roughly 7 to 8 active students a day. Public launch needs a custom domain, production email (SPF, DKIM, DMARC), hosting, paid AI capacity and per-request CSP nonces.
- **The keyword score is a proxy** and only rises when a student really has the skills.
- **Voice cues depend on the device** having Telugu or Hindi voices.
- **Scanned PDFs** are not read yet, and students are asked for a text PDF or DOCX.
- **Not supported:** Internshala and Naukri (terms prohibit extraction). Unstop works through student capture only.
- **Next:** AI drafts for custom application questions, sending email directly through Gmail OAuth (after Google verification), local OCR for scanned resumes, and more regional sources through partnerships.

---

## Team and credits

| Member | Role | Main contribution |
|---|---|---|
| Nithilan Posani | Team Leader & Backend Dev | Backend |
| Neo Seelam | Frontend Dev | Frontend |
| Pepakayala Bakht Singh | Security & DevOps | DevOps |
| Koppala Devi Sri Charan | QA & Testing Engineer | QA |
| Yasmeen Mohammad | AI-ML Developer | AI-ML |
| Arava Deevena | Documentation | Documentation |

**How it was built.** Every architectural choice is recorded as a decision in [docs/decisions.md](docs/decisions.md), each milestone ended with a checkpoint document and a human review, and each major feature has an offline evaluation with pass criteria. We used an AI coding assistant (Antigravity) under human direction and review.

**Credits.** Job data from public Greenhouse and Lever boards and **Jobs by Adzuna**. Embeddings by `BAAI/bge-small-en-v1.5` (MIT license).

**Documentation:** [Decisions](docs/decisions.md) · [Data model](docs/data-model.md) · [Privacy](docs/privacy.md) · [Sources](docs/sources.md) · [Prompt registry](docs/prompts.md) · [Design system](docs/design-system.md) · [Earlier demo script](docs/demo-script.md) (predates the [tailoring update](docs/checkpoints/HW-R2-grounded-tailoring.md)) · [Standing rules](AGENTS.md)

---

## Appendix: HackWithAditya 2026 submission

GetSwydd was extended during HackWithAditya 2026 (Team Shadow Garden, HWA26-VLAU) on `main` (building on milestone tags `m0-approved` through `phase2-demo-ready` and `hw-r1-approved`). Where each hackathon requirement lives:

| Requirement | Where |
|---|---|
| R1 Natural-language job search | [Feature 4](#4-natural-language-search-and-saved-searches) · [checkpoint](docs/checkpoints/HW-R1-nl-search.md) |
| R2 Grounded tailored applications | [Feature 5](#5-grounded-tailored-resume-and-cover-letter) · [checkpoint](docs/checkpoints/HW-R2-grounded-tailoring.md) |
| R3 Application tracker | [Feature 7](#7-application-tracker) · [checkpoint](docs/checkpoints/HW-R3-R4-tracker-admin.md) |
| R4 Role-based access and protection of resumes | [Feature 10](#10-security-roles-and-your-data) · [checkpoint](docs/checkpoints/HW-R3-R4-tracker-admin.md) |
| R5 Telugu, Hindi and accessibility | [Feature 9](#9-multilingual-and-accessible) · [checkpoint](docs/checkpoints/HW-R5-i18n-accessibility.md) |
| NFR Performance, tests and setup | [Quick start](#quick-start) · [Testing](#testing) · [Measured quality](#measured-quality) |

# GetSwydd — Verified Technical Research Log

> **Standing rule:** Never invent APIs, model IDs, or package versions. Every library, model, and service below was checked against current official documentation or PyPI/npm registries on **2026-11-30**.

---

## 1. Primary LLM Provider: Groq (`console.groq.com/docs`)

Verified Date: **2026-11-30**
Official Docs:
- Models: https://console.groq.com/docs/models
- Rate Limits: https://console.groq.com/docs/rate-limits
- Structured Outputs: https://console.groq.com/docs/structured-outputs
- Reasoning: https://console.groq.com/docs/reasoning
- Privacy / Data Controls / DPA: https://console.groq.com/docs/your-data | https://groq.com/privacy-policy/ | https://groq.com/services-agreement/

### 1.1 Production Model IDs & Capabilities
- **`openai/gpt-oss-120b`** (Production): 120B total MoE (5.1B active), `131,072` context window, `65,536` max completion tokens, ~500 tok/s, Developer pricing `$0.15 / 1M` input, `$0.60 / 1M` output. Supports strict `json_schema` (`strict: true`), `temperature`, and `reasoning_effort` (`"low"`, `"medium"`, `"high"`).
- **`openai/gpt-oss-20b`** (Production): 20B total MoE (3.6B active), `131,072` context window, `65,536` max completion tokens, ~1,000 tok/s, Developer pricing `$0.075 / 1M` input, `$0.30 / 1M` output. Supports strict `json_schema` (`strict: true`), `temperature`, and `reasoning_effort` (`"low"`, `"medium"`, `"high"`).
- **Embeddings on Groq:** **None.** Confirmed against `console.groq.com/docs/models` and API reference: Groq does **not** host embedding models or an `/openai/v1/embeddings` endpoint. Embeddings remain on Gemini (`gemini-embedding-001`, 1536 dims).
- **Vision / Multimodal on Groq:** Groq supports image inputs (URL/base64, up to 20 MB per request) on vision models (e.g., Qwen/Llama vision variants), **not** raw PDF file inputs. Therefore, scanned-PDF multimodal fallback remains on Gemini (gated by `GEMINI_TIER=paid` for real user data).

### 1.2 Free-Plan Rate Limits (`console.groq.com/docs/rate-limits`)
| Model ID | RPM | RPD | TPM | TPD |
|---|---:|---:|---:|---:|
| `openai/gpt-oss-120b` | 30 | 1,000 | 8,000 | 200,000 |
| `openai/gpt-oss-20b` | 30 | 1,000 | 8,000 | 200,000 |

- **Scope & Operational Impact:** Limits are **organization-wide**; whichever cap hits first triggers HTTP `429`. `8,000 TPM` is tight (roughly 1–2 medium-sized extraction/judging calls per minute), so GetSwydd must:
  1. Estimate input+output tokens before each call and enforce an async per-provider **TPM + RPM token-bucket limiter**.
  2. Keep system prompts and job/profile context compact, and set `reasoning_effort="low"` by default for extraction/judging so chain-of-thought tokens do not exhaust the 8K TPM budget.
  3. Default `LLM_PRIMARY_MODEL_FAST=openai/gpt-oss-20b` and `LLM_PRIMARY_MODEL_STRONG=openai/gpt-oss-120b` (candidate defaults validated by the M3 eval set).

### 1.3 SDK, Call Signature, Strict JSON Schema & Temperature Rules
- **Packages:** `groq` (`1.7.0` on PyPI, install: `uv add groq`) for direct `AsyncGroq` structured calls; `langchain-groq` (`1.2.1` on PyPI) available if needed for M10 stretch agent tools.
- **Verified Structured-Output Signature (`AsyncGroq`):**
  ```python
  from groq import AsyncGroq

  client = AsyncGroq(api_key=settings.groq_api_key.get_secret_value(), timeout=30.0)
  response = await client.chat.completions.create(
      model=settings.llm_primary_model_fast,
      messages=[
          {"role": "system", "content": system_prompt},
          {"role": "user", "content": user_content},
      ],
      temperature=0,              # honored on gpt-oss models (0.0–2.0)
      reasoning_effort="low",     # 'low' | 'medium' (default) | 'high' on gpt-oss
      response_format={
          "type": "json_schema",
          "json_schema": {
              "name": "resume_profile",
              "strict": True,     # constrained decoding; requires custom strict schema helper
              "schema": strict_schema,
          },
      },
  )
  ```
- **Strict-Mode Schema Rules (Groq):**
  1. Every object in `schema` (and nested `$defs`) must set `"additionalProperties": false`.
  2. Every property in `properties` must be listed in `"required"`.
  3. Optional Pydantic fields (`str | None`) must be represented as nullable unions (`"anyOf": [{"type": "string"}, {"type": "null"}]` or `["string", "null"]`) without defaults if rejected by strict validator.
  4. **Never combine streaming or tool calling (`tools`) with `response_format` structured outputs.**
  5. Keep Pydantic validation, evidence checks, and the 2-retry-with-error-feedback loop on top of `strict=True`, because schema compliance guarantees valid JSON shape, **not** truthful content.

---

## 2. Fallback LLM & Embeddings Provider: Google Gemini (`ai.google.dev`)

Verified Date: **2026-11-30**
Official Docs:
- Models: https://ai.google.dev/gemini-api/docs/models
- Rate Limits: https://ai.google.dev/gemini-api/docs/rate-limits
- Pricing: https://ai.google.dev/gemini-api/docs/pricing
- LangChain Google GenAI: https://python.langchain.com/docs/integrations/chat/google_generative_ai/ | PyPI: https://pypi.org/project/langchain-google-genai/

### 2.1 Model IDs & Lifecycle Findings
- **Deprecation notice:** `gemini-2.5-flash` and `gemini-2.5-pro` are legacy/deprecated (with `gemini-2.5-flash` scheduled to auto-route to `gemini-3.5-flash-lite` starting **2026-12-01**).
- **Fallback chat/structured models:**
  - `LLM_FALLBACK_MODEL_FAST=gemini-3.5-flash-lite` (low-latency, cost-effective multimodal model; migration target for `gemini-2.5-flash`).
  - `LLM_FALLBACK_MODEL_STRONG=gemini-3.8-flash` (high-capability 1M-context reasoning Flash model; or Gemini 4 line via config).
- **Embeddings model (sole embedding provider):**
  - `EMBEDDING_MODEL=gemini-embedding-001` with `EMBEDDING_DIM=1536` via Matryoshka Representation Learning (MRL; supports 128–3072 dims, max `2,048` input tokens). Chosen at `1536` so vectors fit natively inside pgvector's `2,000`-dim HNSW `vector` index cap.
  - **MRL Normalization Rule (Verified 2026-12-02):** Per Gemini API embedding docs, only native `3072`-dim outputs are pre-normalized; truncated dimensions (`1536`, `768`) are **not** automatically L2-normalized. Normalize `1536`-dim vectors to unit L2 length before storing for cosine distance (`vector_cosine_ops`), and pass `task_type="RETRIEVAL_DOCUMENT"` / `"RETRIEVAL_QUERY"` via `GoogleGenerativeAIEmbeddings.aembed_documents(..., output_dimensionality=1536)`.

### 2.2 Temperature, `thinking_level` & Multimodal Signatures (`langchain-google-genai` `4.5.3`)
- **Important Gemini 3.5+ API rule:** On `gemini-3.5-flash-lite` and later Gemini 3.x models, legacy sampling controls (`temperature`, `top_p`, `top_k`) are **silently ignored** (and Google recommends leaving temperature at default `1.0` on Gemini 3 reasoning models because forcing `< 1.0` degrades reasoning).
- **Contrast with Groq:** Groq `gpt-oss` models **honor `temperature=0`** and use `reasoning_effort` (`low|medium|high`). Gemini uses **`thinking_level`** (`minimal|low|medium|high`) and ignores `temperature`.
- **Verified SDK Field Names (`2026-12-02`):** In `langchain-google-genai==4.5.3`, `ChatGoogleGenerativeAI` defines `reasoning_effort = Field(..., alias="thinking_level")` (accepts `thinking_level` at runtime and `reasoning_effort` under strict `mypy`), binds structured outputs via `with_structured_output(schema, method="json_schema", include_raw=True)`, and accepts PDF multimodal input via `{"type": "media", "mime_type": "application/pdf", "data": base64_str}`.
- **Implementation rule:** `GeminiClient` must **not** pass `temperature=0`. Instead, pass `reasoning_effort=settings.gemini_thinking_level` (default `"low"`) on `ChatGoogleGenerativeAI` and rely on `with_structured_output(..., method="json_schema", include_raw=True)`, Pydantic validation, evidence checks, caching, and the eval set.

### 2.3 Free-Tier Quotas & Privacy Gate (`GEMINI_TIER`)
- **Embedding Free Tier (`gemini-embedding-001`):** `100 RPM`, `30,000 TPM`, `1,000 RPD`.
- **Privacy trade-off:** AI Studio Free Tier prompts/outputs may be reviewed by humans and used by Google for product improvement.
- **Code Gate:** Config `GEMINI_TIER=free|paid` (default `free`). While `GEMINI_TIER=free`, `GeminiClient` (for fallback chat, multimodal PDF extraction, AND embeddings) **refuses any request tagged with real user data** (allowing only synthetic test fixtures or explicitly marked owner-only local dev runs), and the router skips Gemini fallback on real user requests.

---

## 3. Backend Python Stack (Python 3.12+ / Local 3.13.7)

Verified Date: **2026-11-30**

| Package | Verified Latest Stable | Install Command (`uv add`) | Purpose & Notes |
|---|---|---|---|
| `fastapi` | `0.165.0` | `uv add "fastapi[standard]"` | REST API framework + OpenAPI schema generation |
| `pydantic` | `2.14.4` | `uv add pydantic` | Core schemas, structured LLM contracts |
| `pydantic-settings` | `2.16.3` | `uv add pydantic-settings` | Env var loading & validation |
| `sqlalchemy` | `2.1.9` (or `2.0.58`) | `uv add "sqlalchemy[asyncio]"` | Async ORM (`2.0` style `Mapped[]` / `mapped_column`) |
| `alembic` | `1.20.1` | `uv add alembic` | Reversible DB migrations |
| `psycopg` | `3.3.9` | `uv add "psycopg[binary,pool]"` | Async PostgreSQL driver (`postgresql+psycopg://`) |
| `pgvector` | `0.5.1` | `uv add pgvector` | SQLAlchemy `Vector(1536)` column & cosine distance ops |
| `pdfplumber` | `0.11.11` | `uv add pdfplumber` | Primary PDF text & table extraction (`PdfminerException` wraps `PDFPasswordIncorrect`/`PDFSyntaxError`) |
| `python-docx` | `1.2.0` | `uv add python-docx` | DOCX sections (`header`/`footer`) & `iter_inner_content()` (`Paragraph` + `Table`) |
| `rapidfuzz` | `3.14.7` *(verified `2026-12-02`)* | `uv add "rapidfuzz>=3.10,<4.0"` | Fast MIT fuzzy string matching (`fuzz.WRatio`, `fuzz.partial_ratio`) for skill normalization (>3 chars) and PDF hyphen/line-wrap formatting recovery |
| `reportlab` *(dev)* | `5.1.3` | `uv add --dev reportlab` | Test-time synthetic PDF generation (incl. `StandardEncryption` & image PDFs; non-AGPL) |
| `pillow` *(dev)* | `13.0.0` | `uv add --dev pillow` | Test-time synthetic scanned-image generation for `reportlab` PDF fixtures |
| `httpx` | `0.28.1` *(1.0 is `.dev`)* | `uv add httpx` | Async HTTP client for job sources (15s timeout) |
| `tenacity` | `9.2.1` | `uv add tenacity` | Retries with exponential backoff + jitter |
| `typer` | `0.29.3` | `uv add typer` | Operator CLI (`python -m app.cli`) |
| `groq` | `1.7.0` | `uv add groq` | Primary LLM SDK (`AsyncGroq`, strict `json_schema`) |
| `langchain` | `1.4.7` | `uv add langchain` | Core abstractions & M10 agent foundation |
| `langchain-google-genai` | `4.5.3` | `uv add langchain-google-genai` | Gemini fallback chat, multimodal PDF, & embeddings |
| `langchain-groq` | `1.2.1` | `uv add langchain-groq` | Optional LangChain Groq adapter (M10 stretch agent) |
| `apscheduler` | `3.11.3` *(3.x stable)* | `uv add "apscheduler>=3.11,<4.0"` | **Pinned to 3.x!** (4.0 is still `4.0.0a6` alpha) |
| `aiosmtplib` | `5.1.3` | `uv add aiosmtplib` | Async SMTP email delivery (Mailpit in dev) |
| `pwdlib` + `argon2-cffi` | `0.4.2` / `25.1.0` | `uv add "pwdlib[argon2]"` | Argon2id password hashing (replaces broken `passlib`) |
| `pyjwt` | `2.15.1` | `uv add pyjwt` | HS256 JWT signing & verification (M1+) |
| `slowapi` | `0.1.10` | `uv add slowapi` | In-process rate limiting for auth & `/matches/refresh` |
| `tzdata` | `>=2024.1` | `uv add tzdata` | Explicit IANA timezone DB (`ZoneInfo("Asia/Kolkata")`) |
| `pytest` | `9.0.2+` | `uv add --dev pytest` | Test runner |
| `pytest-asyncio` | `1.5.0` | `uv add --dev pytest-asyncio` | Async test execution |
| `respx` | `0.23.1` | `uv add --dev respx` | `httpx` HTTP mocking in unit/integration tests |
| `ruff` | `0.17.4` | `uv add --dev ruff` | Linter & formatter |
| `mypy` | `2.4.1` | `uv add --dev mypy` | Static type checking |

---

## 4. Frontend Stack (Next.js + TypeScript)

Verified Date: **2026-11-30** (`Node v24.8.0`, `npm 11.6.0` verified locally).

| Package | Verified Latest Stable | Install / CLI | Notes |
|---|---|---|---|
| `next` | `16.4+` | `npx create-next-app@latest` | App Router, `next.config.ts`, `output: "standalone"` |
| `react` / `react-dom` | `19.3+` | bundled with Next 16 | Server Components + Client Components |
| `tailwindcss` | `4.3+` | `@tailwindcss/postcss` | **CSS-first config (`@theme` in CSS, no `tailwind.config.js`)** |
| `shadcn/ui` | `shadcn` CLI v4 | `npx shadcn@latest init` | Native Tailwind v4 + React 19 |
| `motion` | `13.2+` | `npm i motion` | Import from `"motion/react"` (replaces `framer-motion`) |
| `@tanstack/react-query` | `5.108+` | `npm i @tanstack/react-query` | Server state + optimistic updates |
| `react-hook-form` | `7.92+` | `npm i react-hook-form` | Form state management |
| `zod` | `4.x` | `npm i zod` | Schema validation (`z.email()` top-level in v4) |
| `@hookform/resolvers` | `5.0+` | `npm i @hookform/resolvers@latest` | **Must be v5.0+ for Zod v4 compatibility** |
| `openapi-typescript` | `7.13+` | `npm i -D openapi-typescript` | Static TS types from FastAPI `/openapi.json` |
| `openapi-fetch` | `0.13+` | `npm i openapi-fetch` | Typed fetch wrapper |
| `@playwright/test` | `1.65+` | `npm i -D @playwright/test` | E2E & responsive screenshot verification |
| `@axe-core/playwright` | latest | `npm i -D @axe-core/playwright` | Automated WCAG 2.2 AA accessibility checks |

### 4.1 Next.js 16 Specifics Affecting Brief
1. **`src/proxy.ts` replaces `middleware.ts`** (`export function proxy(request: NextRequest)`).
2. **`next/font/google` supports `Geist` and `Geist_Mono` natively.**
3. **Rewrites + Cookie Auth:** `next.config.ts` rewrites `/api/v1/:path*` to `${BACKEND_INTERNAL_URL}/api/v1/:path*` so cookies stay first-party; Server Components forward `Cookie` explicitly to `BACKEND_INTERNAL_URL`.

---

## 5. PostgreSQL + pgvector & Local Tooling

- **Docker & Compose (Verified Locally 2026-11-30):** `Docker version 29.8.0`, `Docker Compose version v5.5.1` installed.
- **Image:** `pgvector/pgvector:pg16`.
- **Index Type:** **HNSW** (`USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64)`), buildable on empty tables and well suited for `1536`-dim vectors (within pgvector's `2,000`-dim `vector` limit).
- **Shared LLM Budget & Run Scope Architecture (Verified 2026-12-03):**
  - Process-local memory counters cannot enforce global daily USD budgets across multiple Uvicorn workers/replicas and leak/drift across process restarts or concurrent in-flight requests.
  - M3 binds shared daily USD caps (`GROQ_DAILY_BUDGET_USD`, `GEMINI_DAILY_BUDGET_USD`) in PostgreSQL tables `llm_daily_budgets` + `llm_budget_reservations` via `SELECT ... FOR UPDATE` inside short independent transactions (`reserve` before provider SDK calls, idempotent `settle` after response usage even if downstream validation fails, idempotent `release` on network/rate-limit/timeout failures, and automatic reclamation of expired `expires_at` leases after crashes). Unreachable budget storage fails closed (`LLMBudgetExceededError`).
  - Per-run call caps (`GROQ_MAX_CALLS_PER_RUN`, `GEMINI_MAX_CALLS_PER_RUN`) are scoped via `contextvars.ContextVar` (`llm_run_scope`) around each individual resume parsing job or `evals.run_eval` batch run rather than accumulating over the lifetime of the FastAPI server process.
- **`uv` Local Setup (Windows PowerShell):** Not yet installed; install via `winget install --id=astral-sh.uv -e` or `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"` (optional for host dev since containers also run `uv`).

---

## 6. M5 Job Ingestion APIs & Runtime Verification

Verified Date: **2026-12-03** *(checked against official developer docs and live unauthenticated GET responses for Greenhouse/Lever)*.

### 6.1 Adzuna Jobs API v1 (`developer.adzuna.com`)
- **Official Docs:** https://developer.adzuna.com/ | https://developer.adzuna.com/docs/search | https://developer.adzuna.com/overview
- **Endpoint & Query Parameters:** `GET https://api.adzuna.com/v1/api/jobs/{country}/search/{page}` (`country="in"`, 1-indexed `page`)
  - Auth query params: `app_id`, `app_key` (sent in query string -> **must be redacted** from logs, exceptions, `last_error`, `stats_json`, and `raw_json`).
  - Search/filter params verified: `results_per_page` (up to `50`), `what`, `where`, `max_days_old` (integer recency window in days), `sort_by` (`relevance` | `date` | `salary`), `full_time` (`1`), `permanent` (`1`).
- **Response Fields Verified:**
  - `id`, `title`, `company.display_name`, `location.display_name`, `description` (often snippeted), `redirect_url` (outbound click URL), `category`, `contract_type`, `contract_time`.
  - **`created`**: ISO-8601 UTC posting timestamp (used for `jobs.posted_at`).
  - **`salary_min` / `salary_max`**: annual local currency amounts (`INR` on `in` endpoint when present).
  - **`salary_is_predicted`**: flag (`"0"` / `"1"` or `0` / `1`) indicating whether Adzuna's prediction engine estimated pay (`1`) vs employer-stated (`0`).
- **Quota & Terms Verified:** No single fixed static public rate limit is published globally; exact limits are account-specific inside the Adzuna Developer Portal dashboard. Free keys are permitted for evaluation, personal projects, and academic research (commercial use is limited to a 14-day evaluation trial without a paid license). Mandatory `"Jobs by Adzuna"` attribution linked to `https://www.adzuna.in`, outbound clicks via `redirect_url`, and cached API data must be purged upon termination (supported via `python -m app.cli purge-source`).

### 6.2 Greenhouse Job Board API v1 (`developers.greenhouse.io/job-board.html`)
- **Official Docs:** https://developers.greenhouse.io/job-board.html
- **Verified Live (`groww` & `stripe`, 2026-12-03):** `GET https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs?content=true` (unauthenticated).
- **Verified Live JSON Excerpts (`content` omitted for brevity):**
  ```json
  {
    "id": 4970739101,
    "internal_job_id": 4520058101,
    "requisition_id": "GRID-17832",
    "title": "Assistant Manager - Internal Audit",
    "company_name": "Groww",
    "first_published": "2026-09-14T03:49:28-04:00",
    "updated_at": "2026-09-14T03:52:53-04:00",
    "application_deadline": null,
    "absolute_url": "https://job-boards.eu.greenhouse.io/groww/jobs/4970739101",
    "location": {"name": "Bengaluru-VTP, India"}
  }
  ```
  ```json
  {
    "id": 8172510,
    "internal_job_id": 3537063,
    "requisition_id": "See Opening ID",
    "title": "Abuse Investigator",
    "company_name": "Stripe",
    "first_published": "2026-09-09T10:50:29-04:00",
    "updated_at": "2026-11-19T12:12:24-05:00",
    "application_deadline": null,
    "absolute_url": "https://stripe.com/jobs/search?gh_jid=8172510",
    "location": {"name": "Seattle, San Francisco, New York City"}
  }
  ```
- **Field Rules Verified Across 7 Live Boards (`groww`, `stripe`, `databricks`, `mongodb`, `vercel`, `figma`, `anthropic`, 2026-12-04):** All 7 boards returned both **`first_published`** and **`application_deadline`** directly on `GET /v1/boards/{token}/jobs?content=true` as well as on the detail endpoint `GET /v1/boards/{token}/jobs/{id}`. Because minimal official list-endpoint examples omit `first_published` / `application_deadline`, `GreenhouseSource` falls back to `GET /v1/boards/{token}/jobs/{id}` (capped per board via `GREENHOUSE_MAX_DETAIL_FETCHES_PER_BOARD`) whenever `first_published` is absent from a list item. `updated_at` reflects the last recruiter edit and is **not** used as `posted_at`. Additional keys present: `content` (HTML string with HTML entities), `departments`, `offices`, `metadata`, `data_compliance`, `language`, `ai_disclaimer`.

### 6.3 Lever Postings API v0 (`github.com/lever/postings-api`)
- **Official Docs:** https://github.com/lever/postings-api
- **Verified Live (`meesho`, 2026-12-03):** `GET https://api.lever.co/v0/postings/{site}?mode=json` (supports `skip`, `limit`, `location`, `team`, `department`, `commitment`; unauthenticated).
- **Verified Live Response Keys:** `id` (UUID string), `text` (title), **`createdAt`** (epoch milliseconds int -> UTC `datetime` for `posted_at`), **`country`** (ISO 3166-1 alpha-2 or `null`), **`workplaceType`** (`"remote" | "hybrid" | "onsite" | "on-site" | "unspecified"` — live payload returned `"onsite"` alongside `"on-site"` in docs), `categories` (`commitment`, `department`, `location`, `team`, `allLocations`), **`salaryRange`** (optional `{currency, interval, min, max}` where real `interval` values documented by Lever include `"per-year-salary"`, `"per-month-salary"`, `"per-hour-salary"`, `"per-hour-wage"` in addition to `"year"`/`"month"`/`"hour"`), `hostedUrl`, `applyUrl`, `description`, `descriptionPlain`, `descriptionBody`, `descriptionBodyPlain`, `lists`, `opening`, `additional`.

### 6.4 Ingestion HTML Hygiene & Multi-Source Locking
- **HTML Stripping:** Use Python stdlib `html.parser.HTMLParser` + `html.unescape` (handles Greenhouse double-escaped entities, drops `<script>`/`<style>`, preserves block/list newlines) — zero new third-party dependencies required.
- **Advisory Lock Scope:** Because M5 commits per source (and uses savepoints per job), `pg_advisory_xact_lock` would prematurely release on the first source commit. Hold a session-level `pg_try_advisory_lock` on a dedicated `AUTOCOMMIT` `AsyncConnection` across the entire pipeline run and unlock in `finally`, runnable under `asyncio.run(..., loop_factory=selector_loop_factory)` (`ADR-017`).


---

## 7. M6 Enrichment & Embedding Rate Limits, Batching & Shared TPD Budget (`2026-12-04`)

### 7.1 Official Provider Rate-Limit & Batch Citations
- **Google Gemini Embeddings (`gemini-embedding-001`):**
  - Embeddings docs (`https://ai.google.dev/gemini-api/docs/embeddings`, verified 200 OK on `2026-12-04`, asymmetric retrieval re-verified `2026-12-05`): **2,048 max input tokens** per text (`~2,040` safe after request/task overhead); MRL `1536` dimensions require client-side L2 normalization; supports asymmetric retrieval `task_type` (`RETRIEVAL_QUERY` for query texts such as student profiles searching job indices, `RETRIEVAL_DOCUMENT` for indexed job postings); paid tier pricing `$0.15 / 1M` input tokens.
  - Rate Limits docs (`https://ai.google.dev/gemini-api/docs/rate-limits`, verified 200 OK on `2026-12-04`) & SDK source check (`langchain-google-genai==4.5.3` `GoogleGenerativeAIEmbeddings.aembed_documents`): free-tier `gemini-embedding-001` limits are **100 RPM / 30,000 TPM / 1,000 RPD**, `_DEFAULT_BATCH_SIZE = 100` max texts per `embed_content` call, and batch item count/tokens count directly against RPM/TPM quotas — requiring explicit per-batch token spacing across minute windows (`JOB_EMBED_BATCH_SIZE = 20`, `JOB_EMBED_BATCH_MAX_TOKENS = 10_000`) to avoid HTTP `429`.
- **Groq Structured Extraction (`openai/gpt-oss-20b`):**
  - Models docs (`https://console.groq.com/docs/models`, verified 200 OK on `2026-12-04`): `131,072` context window, `65,536` max completion tokens, ~`1,000 tok/s`, `$0.075 / 1M` input, `$0.30 / 1M` output.
  - Rate Limits docs (`https://console.groq.com/docs/rate-limits`, verified 200 OK on `2026-12-04`): Free-tier org-wide limits for `openai/gpt-oss-20b` (and `120b`) are **30 RPM / 1,000 RPD / 8,000 TPM / 200,000 TPD** (Developer tier raises to `1,000 RPM` and `250,000 TPM`).

### 7.2 Daily Groq Free-Tier Shared Token Budget (M3 + M6 + M7)
Total organization-wide ceiling on Groq free plan: **200,000 TPD** (`8,000 TPM` sliding 60s window).
- **M6 per-job target:** compact head+tail+anchor-sentence excerpt (`JOB_ENRICH_MAX_INPUT_CHARS = 3_600`, `~1,030` input tokens) + system prompt (`~220` tokens) + output/low-reasoning (`~250` tokens actual avg) = **~1,500 tokens/job average** (max reserve capped at `max_output_tokens=900` + `estimated_reasoning_tokens=500` -> `<= 2,700` tokens/call worst-case, fitting cleanly inside `8,000 TPM`).
- **Deterministic pre-filter:** taxonomy exact/alias/fuzzy skill extraction + regex deadline/compensation scan skips LLM calls completely (`0` tokens) for postings that already carry `source_field` deadlines or zero deadline/comp cues with deterministic skills.
- **Shared Daily Allocation (`200,000 TPD` free ceiling across M3 + M6 + M7 + P2-M2, `ADR-047`):**
  | Workload | Daily Budget / Cap | Notes |
  |---|---|---|
  | **M3 Resume Parsing** | `~25,000 TPD` reserve | ~6 new/reparsed student resumes/day × ~4,000 tokens. |
  | **M6 Job Enrichment** (`JOB_ENRICH_MAX_LLM_TOKENS_PER_RUN=50_000`) | `50,000 TPD` hard cap | Max 50 jobs/run; typical `~35,000–48,000 TPD`. |
  | **M7 Match Re-Ranking** (`MATCH_RERANK_TOP_N=10`, ADR-011) | `~95,000 TPD` budget | ~75–80 candidate re-ranks/day. |
  | **P2-M2 Student Capture** (`CAPTURE_DAILY_LLM_TOKENS=20_000`) | **`20,000 TPD` hard cap** | Rolling 24h cap for `purpose='capture_extract'`; preview consumes tokens, confirm makes **0** chat LLM calls (falls back to deterministic extraction when exhausted). |
  | **Safety Buffer** | **`>= 10,000 TPD`** | Reserved for retries, validation repairs, and traffic spikes. |
  | **Total Free-Tier Ceiling** | **`200,000 TPD`** | `25K + 50K + 95K + 20K + 10K = 200K TPD`. |
- **Paid-Tier Upgrade Plan (Groq Developer Tier):** Removes the `200K TPD` ceiling cleanly (`1,000 RPM / 250,000 TPM`, `$0.075/$0.30` per 1M `gpt-oss-20b` tokens ≈ `$0.15` per 1,000 enriched jobs), enabling raising `GROQ_RPM_LIMIT`, `GROQ_TPM_LIMIT`, `JOB_ENRICH_MAX_JOBS_PER_RUN=250+`, `JOB_ENRICH_MAX_LLM_TOKENS_PER_RUN=500000`, `CAPTURE_DAILY_LLM_TOKENS=150000+`, `JOB_ENRICH_CONCURRENCY=4`, and `MATCH_RERANK_TOP_N=30`.

---

## 8. M7 Rate-Limit Telemetry & Empirical Token Rate (`2026-12-05`)

- **Groq TPD/RPD Reset Behavior (`console.groq.com/docs/rate-limits`, re-verified `2026-12-05` HTTP 200 OK):**
  - Official docs do **not** declare a fixed UTC midnight reset. Both the official illustrative daily RPD header example (`x-ratelimit-limit-requests: 14400`, `remaining: 14370`, `x-ratelimit-reset-requests: 2m59.56s` = `30 / 14400 * 86400s`) and live M6 Groq `429` telemetry (`"Limit 200000, Used 197847, Requested 2198. Please try again in 19.44s (TPD)"` = `45 / 200000 * 86400s`) follow a **rolling/continuous 24-hour (`86,400 s`) refill bucket**, not a UTC midnight cliff.
  - M7's pre-run Groq TPD guard queries `llm_calls` over a **rolling 24-hour window** (`created_at >= now() - 24h`) and persists live server `Retry-After` / TPD reset cooldowns.
- **Empirical Enrichment Cost & Throughput (`2026-12-05` Backfill Run):**
  - Prioritized enrichment processed `24` live LLM internship postings consuming `49,193` tokens (`2,049.7` tokens/job observed — higher than the `~1,500` target due to longer real JD excerpts + reasoning/output tokens).
  - On Groq's free tier (`8,000 TPM`, `200,000 TPD`, `50,000` per-run enrich cap), background enrichment averages `~24` LLM jobs per run (`~3` calls/min); deterministic skill/experience matching populates `required_skills`, `preferred_skills`, and `eligibility_json` on all surviving jobs at `0` LLM tokens so M7 matching works cleanly without waiting for full backlog LLM enrichment.
  - **Groq Developer Plan Upgrade Config Changes (when ready to clear backlog at ~$0.15 / 1,000 jobs):**
    - `GROQ_RPM_LIMIT=1000` (from `30`), `GROQ_TPM_LIMIT=250000` (from `8000`), `GROQ_TPD_LIMIT=10000000` (or Developer account ceiling)
    - `JOB_ENRICH_MAX_JOBS_PER_RUN=250`, `JOB_ENRICH_MAX_LLM_TOKENS_PER_RUN=500000`, `JOB_ENRICH_CONCURRENCY=4`
    - `MATCH_RERANK_TOP_N=20`–`30`, raising M7 daily LLM capacity far beyond the free-tier ~7–8 users/day ceiling.

---

## 9. M8 Scheduler & Async Email Transport Verification (`2026-12-06`)

- **APScheduler (`apscheduler>=3.11,<4.0`, verified `3.11.3` on PyPI `2026-12-06`):**
  - Docs / Changelog (`apscheduler.readthedocs.io/en/3.x/` & PyPI `3.11.3`, released 2026-06-28): `3.11.x` supports stdlib `zoneinfo.ZoneInfo` natively (`ZoneInfo("Asia/Kolkata")`, deprecating `pytz`) and fixes DST `CronTrigger` infinite-loop/folded-time edge cases in `3.11.1`–`3.11.3`. `4.0` remains alpha (`4.0.0a6`).
  - Verified runtime API:
    - `AsyncIOScheduler(timezone=ZoneInfo(settings.default_timezone), job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": ...})`
    - `CronTrigger.from_crontab(settings.daily_run_cron, timezone=tz)` and `CronTrigger(minute=0, timezone=tz)`
    - Requires running inside `asyncio.run(run_worker(), loop_factory=selector_loop_factory)` on Windows (`ADR-017` / `ADR-025`) so async `psycopg` connections run cleanly without `ProactorEventLoop` errors.
- **Email Transport (`aiosmtplib==5.1.3` + Docker Mailpit):**
  - Already installed and verified in M1 (`docs/decisions.md` `ADR-013`). Supports multipart plaintext + `html` alternative (`email.message.EmailMessage`), custom `List-Unsubscribe` headers, and explicit async `timeout=10.0`. Mailpit runs on `localhost:1025` (SMTP) and `http://127.0.0.1:8025/api/v1/messages` (local inspection API).


---

## 10. Landing Page Visual & Smooth-Scroll Libraries (`2026-12-09`)

- **`ogl` (`^1.0.11`, verified on npm `2026-12-07`):** Lightweight WebGL2 helper used by React Bits `WarpText` (`frontend/src/app/(marketing)/WarpText.tsx`).
- **`lenis` (`^1.3.30`, verified on npm `2026-12-09`, replaces deprecated `@studio-freight/lenis`):** Official `lenis/react` bindings (`ReactLenis`, `useLenis`, `lenis/dist/lenis.css`) with `options={{ autoRaf: true, lerp, smoothWheel }}` for smooth wheel scrolling and scroll-linked triggers (`frontend/src/app/(marketing)/SmoothScroll.tsx`).
- **`gsap` (`^3.15.1`, verified on npm `2026-12-09`):** `gsap` + `gsap/ScrollTrigger` (`gsap.registerPlugin(ScrollTrigger)`, `gsap.matchMedia()`, `gsap.context()`, `gsap.quickTo()`) synced with Lenis via `useLenis(() => ScrollTrigger.update())` in `SmoothScroll.tsx` to drive the sticky card/backdrop showcase (`StickyProjectShowcaseSection.tsx`), scrubbed typography reveals, rule line animations, velocity-coupled marquees (`StatementCapabilitiesSection.tsx`), the vertical progress timeline (`StudentTimelineSection.tsx`), the reactive job discovery orbit (`JobOrbitSection.tsx`), feature accordion reveals (`FeaturesFaqSection.tsx`), and the closing footer reveal (`FooterSection.tsx`).

---

## 11. P2-M3 Chrome MV3 Extension Framework & Permissions (`2026-12-14`)

- **Framework Verification (`2026-12-14` via npm registry & `https://wxt.dev/`):**
  - **`wxt` (`0.21.5`, pinned `wxt@0.21.5` with `@wxt-dev/module-react` + React `19.1.0` + `vite@^6.3.4`):** Actively maintained Vite-based Web Extension framework outputting clean offline-bundled Chrome Manifest V3 builds (`.output/chrome-mv3/`), `wxt/testing/fake-browser` (`@webext-core/fake-browser`) in-memory extension API mocks for Vitest, and full compatibility with Playwright persistent Chromium contexts (`channel: "chromium"`). Note: on Windows npm, `vite@8` can trigger `npm/cli#4828` optional native `@rolldown/binding` lookup failures, resolved cleanly by aligning `extension/` to `vite@^6.3.4` + `@vitejs/plugin-react@^4.5.0`.
  - **Rejected alternative (`plasmo` `0.90.5`):** Stalled npm release cadence and heavier wrapper coupling compared with `wxt@0.21.5`.
- **Chrome MV3 Minimal Permissions Docs (`developer.chrome.com`, verified `2026-12-14`):**
  - `activeTab` + `scripting`: Grants temporary tab access strictly when the student clicks the extension toolbar action, permitting `chrome.scripting.executeScript({ target: { tabId }, func: ... })` without `"tabs"` permission, persistent `content_scripts`, or `<all_urls>` / site-specific `host_permissions`.
  - `storage`: Required for `chrome.storage.local` (scoped extension bearer token stored client-side only).
  - Unpacked Playwright MV3 loading (`Chromium 14x`): Requires `chromium.launchPersistentContext(..., { channel: "chromium", headless: true, ignoreDefaultArgs: ["--disable-extensions"], args: ["--disable-extensions-except=...", "--load-extension=..."] })` against built `.output/chrome-mv3/` including static `public/icon/{16,32,48,128}.png` assets.

---

## 12. P2-M4 Local CPU ONNX Embeddings & Encryption Verification (`2026-12-15`)

- **Host Verification Environment (`2026-12-15`):** Windows 11, `12th Gen Intel(R) Core(TM) i5-12450H` (`8` cores / `12` logical processors), `23.7 GB` RAM, Python `3.13.7`.
- **FastEmbed (`fastembed==0.10.0` via `uv add fastembed`, installed with `onnxruntime==1.32.0`, `huggingface-hub==2.7.0`, `tokenizers==0.23.3`, `numpy==2.5.5`):**
  - Lightweight ONNX Runtime CPU embedding library with pre-built Windows Python `3.13` wheels and zero PyTorch dependency (`https://pypi.org/project/fastembed/`, `https://github.com/qdrant/fastembed`).
  - Verified `TextEmbedding.__init__` signature: `(model_name="BAAI/bge-small-en-v1.5", cache_dir=None, threads=None, providers=None, cuda=Device.AUTO, device_ids=None, lazy_load=False, **kwargs)` — supports `specific_model_path=<pinned_local_dir>` and `local_files_only=True` (`https://qdrant.github.io/fastembed/`).
  - Inspected `OnnxTextEmbedding` and `PooledEmbedding` in `fastembed==0.10.0`: `query_embed()` and `passage_embed()` forward directly to `embed()` **without adding query/document instruction prefixes automatically**; GetSwydd's adapter MUST prepend model-specific prefixes explicitly (`RETRIEVAL_QUERY` vs `RETRIEVAL_DOCUMENT`).
- **Candidate Models Inspected via `TextEmbedding.list_supported_models()` & `HfApi` (`2026-12-15`):**
  1. **`BAAI/bge-small-en-v1.5` (`Qdrant/bge-small-en-v1.5-onnx-Q`):**
     - **License:** `MIT` | **Dim:** `384` | **Max Input:** `512` tokens | **ONNX Disk Size:** `0.067 GB` (`model_optimized.onnx`)
     - **Pinned Hugging Face Commit SHA:** `aa8f8b060edb00e03bfdd08813a2949946c8ba55` (`2026-09-24`)
     - **Asymmetric Prefixes:** Query (`RETRIEVAL_QUERY`): `"Represent this sentence for searching relevant passages: "` + text; Document (`RETRIEVAL_DOCUMENT`): raw text.
  2. **`nomic-ai/nomic-embed-text-v1.5-Q` (`nomic-ai/nomic-embed-text-v1.5`):**
     - **License:** `Apache-2.0` | **Dim:** `768` (MRL down-scalable) | **Max Input:** `8,192` tokens | **ONNX Disk Size:** `0.13 GB` (`onnx/model_quantized.onnx`)
     - **Pinned Hugging Face Commit SHA:** `e9b6763023c676ca8431644204f50c2b100d9aab` (`2026-04-07`)
     - **Asymmetric Prefixes (required by Nomic BERT v1.5):** Query: `"search_query: "` + text; Document: `"search_document: "` + text.
- **Python Cryptography (`cryptography`, latest verified `51.0.1`, `Apache-2.0 OR BSD-3-Clause`, `https://pypi.org/project/cryptography/`):** Planned for `P2-M4b` `AESGCM` (`256`-bit AEAD with per-user `associated_data`) encryption at rest on sensitive `application_answers` fields (`phone`, `mailing_address`, custom Q&A templates).

---

## 13. R1 Natural-Language Search & Load Testing Stack Verification (`2026-12-18`)

- **No new third-party dependencies required:** All R1 search parsing, Postgres pgvector similarity ranking (`1 - (embedding <=> :query_vec)`), rate limiting (`slowapi`), and async 20-user concurrency load testing (`scripts/perf_search.py` via `asyncio` + `httpx.AsyncClient` pinned in `uv.lock`) reuse already-verified dependencies recorded in Sections 1–12.

---

## 14. Hackathon Task R2 Research & Token Allocation Notes (`2026-12-19`)

- **Groq ZDR-Only Strict Generation (`openai/gpt-oss-20b`, `ADR-054`):**
  - Grounded tailoring uses `LLMRouter(..., disable_fallback=True)` so `GEMINI_TIER=free` is never reachable when formatting confirmed facts, and enforces a daily `20,000` TPD pool (`groq:tailor` + `groq` shared `PostgresDailyBudgetStore`) alongside a `10/day` per-user `AuditEvent` cap (`tailoring_generated`). On pool exhaustion or provider failure, deterministic verbatim fact assembly (`used_fallback=True`) generates a valid resume + templated cover letter without errors.
- **Independent Taxonomy Audit (`skills_taxonomy.json`):**
  - Reuses the canonical `data/skills_taxonomy.json` entries and aliases via `load_taxonomy_entries()` cleanly across both deterministic ATS scoring (`ats_score.py`), line-by-line verification (`verifier.py`), and `evals/tailor_eval.py`'s independent whole-document claim audit. Zero new PyPI/npm packages were introduced.

---

## 15. Dashboard `Grainient` WebGL2 Shader Verification (`2026-12-19`)

- **React Bits `Grainient` (`https://reactbits.dev/r/Grainient-TS-TW.json`, fetched & verified `2026-12-19`):**
  - Pure React 19 + WebGL2 dual-pass shader (`FIELD` OKLab color interpolation + `COMPOSITE` film-grain overlay) with **zero new npm packages**.
  - Verified props used on `/dashboard`: `colors: string[]`, `angle: number`, `flow: number`, `silk: number`, `grainAmount: number`, `speed: number`, `contrast: number`, `stir: number`, `clickSwirl: boolean`. Respects `prefers-reduced-motion: reduce` natively inside its animation loop and degrades cleanly to a solid `#183f60` fallback when WebGL2 is unavailable (e.g., `jsdom`).

---

## 16. Hackathon Task R5 (`hw/r5-i18n-a11y`) i18n, Fonts & Accessibility Stack Verification (`2026-12-20`)

- **`next-intl` (`4.17.4`, MIT, `https://next-intl.dev/docs/getting-started/app-router/without-i18n-routing`):**
  - Installed cleanly alongside `next@16.x` (`npm install next-intl`).
  - Verified plugin export in `next-intl/plugin` (`createNextIntlPlugin` wrapping `next.config.ts`, pointed at `./src/i18n/request.ts`).
  - Verified server exports in `next-intl/server`: `getRequestConfig`, `getLocale`, `getMessages`, `getTranslations`, `getFormatter` for App Router cookie-based (`NEXT_LOCALE`) localization without URL path prefixes.
  - Client usage: `NextIntlClientProvider`, `useTranslations`, `useLocale`, `useFormatter` with ICU placeholders and `{count, plural, ...}`.
- **Self-Hosted Noto Fonts (`@fontsource/noto-sans-telugu@5.3.1`, `@fontsource/noto-sans-devanagari@5.3.2`, SIL Open Font License 1.1):**
  - Subsetted `.woff2` weights (`400`, `500`, `600`, `700` for `telugu` and `devanagari` subsets, `35–53 KB` per weight) copied from `node_modules/@fontsource/.../files/` into `frontend/src/fonts/` (with `OFL-LICENSE.txt`) and loaded via `next/font/local` in `frontend/src/app/layout.tsx` (`--font-noto-telugu`, `--font-noto-devanagari`).
  - Fully complies with `Content-Security-Policy: font-src 'self'` (zero external font CDNs at runtime).
- **`eslint-plugin-i18next` (`6.1.5`, MIT, `https://github.com/edvardchen/eslint-plugin-i18next`):**
  - Installed via `npm install -D eslint-plugin-i18next`.
  - Inspected `node_modules/eslint-plugin-i18next/lib/options/defaults.js`: ESLint 9 flat config uses `i18next/no-literal-string` with `{ mode: "jsx-text-only", "jsx-attributes": { exclude: [...] }, words: { exclude: [...] }, callees: { exclude: [...] } }`.
- **Browser Alert Cues (`Web Audio API` + `window.speechSynthesis`):**
  - Zero external audio assets; Web Audio `AudioContext` is constructed lazily only on/after an explicit user gesture (`Test voice`, toggle click, button click) with bounded gain (`<= 0.12`).
  - `window.speechSynthesis` uses BCP 47 tags `en-IN`, `te-IN`, and `hi-IN`, listens to `voiceschanged` for asynchronous voice enumeration, picks matching voices cleanly, cancels pending speech on route change or toggle-off, caps spoken strings at ~160 chars, and surfaces a non-blocking localized note when no voice exists for the active locale on the host OS.
- **Mobile Lighthouse Verification (`frontend/scripts/lighthouse-audit.mjs`):**
  - Uses Playwright Chromium + `lighthouse` (`13.7.0`/`13.9.1` verified on npm `2026-12-20`) with mobile emulation (`--only-categories=performance,accessibility,best-practices`).


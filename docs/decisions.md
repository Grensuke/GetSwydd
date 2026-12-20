# GetSwydd — Architecture & Product Decision Log

> **Format:** Record every opinionated choice made beyond locked brief decisions: what was chosen, why, date, and alternatives rejected. Re-check before locking new designs.

---

### ADR-001: Pin APScheduler 3.11.x over 4.0 alpha
- **Date:** 2026-11-30
- **Decision:** Use `apscheduler>=3.11,<4.0` (`AsyncIOScheduler` with `zoneinfo("Asia/Kolkata")`) and manage distributed run safety using PostgreSQL `pg_try_advisory_lock` + `pipeline_runs`.
- **Why:** APScheduler 4.0 is still in alpha pre-release (`4.0.0a6`) with breaking API changes. Section 18 requires boring, stable, well-documented dependencies.
- **Alternatives rejected:** APScheduler `4.0.0a6` (unstable alpha); Celery/RQ + Redis (violates Phase 1 no-Redis simplicity).

### ADR-002: Embedding Dimensionality (1536) & Legacy Gemini Defaults *(Partially Superseded by ADR-009)*
- **Date:** 2026-11-30
- **Decision:** Use `EMBEDDING_MODEL=gemini-embedding-001` with `EMBEDDING_DIM=1536` (MRL) and fallback chat models `gemini-3.5-flash-lite` (fast) / `gemini-3.8-flash` (strong). *(Primary chat/structured LLM provider choice superseded by ADR-009: Groq primary, Gemini fallback.)*
- **Why:** `gemini-2.5-flash` deprecates/auto-routes on `2026-12-01`. `gemini-embedding-001` MRL at `1536` cuts storage in half vs `3072` AND fits within pgvector's `2,000`-dim HNSW limit.
- **Alternatives rejected:** `3072` dims (exceeds pgvector HNSW `vector` limit); `768` dims (slightly lower retrieval fidelity).

### ADR-003: pgvector HNSW Index over IVFFlat
- **Date:** 2026-11-30
- **Decision:** Use `hnsw` index with `vector_cosine_ops` (`m=16, ef_construction=64`) on `profiles.embedding` and `jobs.embedding`.
- **Why:** HNSW indexes can be created cleanly on empty tables in Alembic migrations, require no periodic re-clustering as daily jobs churn, and provide superior speed/recall for 1k–100k rows.
- **Alternatives rejected:** IVFFlat (requires populated rows before index build and degrades on shifting data distributions).

### ADR-004: Initial Three Job Sources — Adzuna (India), Greenhouse, Lever + ManualCsvSource
- **Date:** 2026-11-30
- **Decision:** Implement `adzuna` (`in` endpoint), `greenhouse` (curated India/remote tech slugs), and `lever` (curated India/remote tech slugs) as the three automated sources in M5, alongside `manual_csv` for campus placements and manually copied postings. Keep `himalayas` documented as a ready #4 swap/addition.
- **Why:** Combines broad Indian market coverage (Adzuna) with high-signal, full-description direct ATS feeds from companies hiring interns/freshers in India (Greenhouse + Lever), with zero scraping and clear ToS compliance.
- **Alternatives rejected:** Arbeitnow (EU/Germany-focused, low India relevance); Remotive (24h public delay, senior remote skew); Jooble (ToS forbids persistent DB storage); Internshala/Unstop scraping (prohibited).

### ADR-005: Next.js 16 `proxy.ts`, First-Party Rewrites, and Cookie + Custom-Header CSRF Auth
- **Date:** 2026-11-30
- **Decision:**
  1. Proxy `/api/v1/*` via `next.config.ts` `rewrites()` to `BACKEND_INTERNAL_URL` so browser requests remain same-origin.
  2. Use Next.js 16's `src/proxy.ts` convention (replacing deprecated `middleware.ts`) to guard `(app)` and `(auth)` routes.
  3. Store short-lived JWT access token (`15m`) + refresh token (`7d`) in `HttpOnly`, `SameSite=Lax`, `Secure` (controlled by `COOKIE_SECURE`) cookies, with `POST /api/v1/auth/refresh` for silent renewal.
  4. Enforce CSRF protection via custom header `X-Requested-With: GetSwydd` (plus `Origin` allowlist verification when `Origin` is present) on **every** state-changing `/api/v1/*` endpoint (`POST`, `PUT`, `PATCH`, `DELETE`), **including** `/auth/login`, `/auth/signup`, `/auth/forgot-password`, and `/auth/reset-password`.
- **Why:** All frontend submissions use our typed `openapi-fetch` JSON/multipart client rather than native HTML `<form>` posts. Requiring `X-Requested-With: GetSwydd` blocks cross-site login/signup CSRF and state-mutation CSRF uniformly without extra CSRF-token round-trips.
- **Alternatives rejected:** Exempting `/auth/login` from CSRF checks (leaves login-CSRF open); storing JWT in `localStorage` (XSS vulnerable); Next.js Server Actions calling FastAPI (brief locks single typed REST API surface).

### ADR-006: Password Hashing with `pwdlib[argon2]`
- **Date:** 2026-11-30
- **Decision:** Use `pwdlib[argon2]` (`argon2-cffi` backend) instead of `passlib`.
- **Why:** `passlib` is unmaintained and breaks on Python 3.13 (`crypt` module removed in 3.13). `pwdlib` is the modern FastAPI-recommended Argon2id wrapper compatible with Python 3.12/3.13.
- **Alternatives rejected:** `passlib` (broken on Python 3.13).

### ADR-007: Normalized `user_job_status` + `resumes` / `profiles` Constraints
- **Date:** 2026-11-30
- **Decision:** Enforce partial unique index `UNIQUE (user_id) WHERE is_active = true` on `profiles` and `resumes`, and composite unique `(user_id, job_id)` on `user_job_status`. Perform immediate hard cascade delete in `DELETE /api/v1/me` (plus storage file deletion) so Section 12 deletion is atomic and verifiable.
- **Why:** Partial unique indexes guarantee at PostgreSQL level that a user never ends up with two active profiles simultaneously during concurrent confirm/reupload requests. Immediate hard delete in `DELETE /api/v1/me` gives immediate DPDP-aligned deletion guarantees.
- **Alternatives rejected:** Application-only active-profile uniqueness checks (race-prone); deferred soft-delete purge for MVP (adds operational failure mode).

### ADR-008: Visual Design & Brand Decisions
- **Date:** 2026-11-30
- **Decision:**
  - **Brand mark:** Geometric "G + upward spark/compass needle" monogram paired with `GetSwydd` wordmark in Geist Sans 600 (`-0.03em` tracking) and Brand Indigo (`#4F46E5` light / `#818CF8` dark).
  - **OKLCH tokens:** Define all colors in OKLCH in `frontend/src/styles/tokens.css` calibrated to Section 15.2, with accessible darker light-mode badge text tokens (`--success-text: #047857`, `--warning-text: #B45309`, `--danger-text: #BE123C`) while retaining `#059669` / `#D97706` / `#E11D48` for icons, FitRing strokes, and borders.
  - **Company avatars:** Deterministic 2-letter monogram rounded-square (`8px` radius) seeded by company name hash.
  - **Fit ring:** 44px/56px SVG radial progress ring with Geist Mono score centered (`tabular-nums`), paired with text label (`Apply soon`, `Good fit`, `Worth a look`).
- **Why:** Matches Section 15.2 and guarantees WCAG 2.2 AA contrast (`>= 4.84:1` on all light badges, `6.51:1` on dark solid accent buttons) and zero broken external logo assets.

### ADR-009: Groq Primary LLM + Gemini Fallback, Embeddings & Privacy Gate (`GEMINI_TIER`)
- **Date:** 2026-11-30
- **Supersedes:** Provider-selection portion of ADR-002.
- **Decision:**
  1. **Primary structured/chat LLM:** Groq (`LLM_PRIMARY_PROVIDER=groq`) using official `AsyncGroq` SDK and production `gpt-oss` models (`LLM_PRIMARY_MODEL_FAST=openai/gpt-oss-20b`, `LLM_PRIMARY_MODEL_STRONG=openai/gpt-oss-120b`, finalized via M3 evals) with `response_format={"type": "json_schema", "json_schema": {..., "strict": True}}` via a dedicated Pydantic-to-strict-JSON-Schema helper (all properties in `required`, optional fields as nullable unions, `additionalProperties: false` on every object). Never combine streaming or tool calls with structured outputs.
  2. **Fallback & non-Groq capabilities:** Gemini (`LLM_FALLBACK_PROVIDER=gemini`, empty `""` disables fallback) using `gemini-3.5-flash-lite` (fast) / `gemini-3.8-flash` (strong), plus `gemini-embedding-001` (`1536` dims) for all embeddings and Gemini multimodal input for scanned PDFs (Groq has no embedding endpoints and accepts images only, not raw PDFs).
  3. **Fallback & retry rules:** Fall back to Gemini **only** on HTTP `429` after backoff, `5xx`, timeouts, or unavailable model — **never** on Pydantic validation or evidence-check failures (those use the 2-retry error-feedback loop on the active provider, then fail the item).
  4. **Rate/budget controls & caching:** Per-provider async RPM + TPM limiters with pre-call token estimation (critical for Groq free tier's `8,000 TPM` / `200,000 TPD` / `30 RPM` / `1,000 RPD` cap) and per-provider `MAX_CALLS_PER_RUN` / `DAILY_BUDGET_USD`. Match/enrichment cache keys include `provider` and `model`; embeddings store `embedding_model` and `dimension`.
  5. **Privacy gate (`GEMINI_TIER=free|paid`):** While `GEMINI_TIER=free`, `GeminiClient` refuses (and the router will not fall back on) any call containing real user data (including embeddings and multimodal PDF extraction); only synthetic fixtures or explicitly flagged owner-only dev data may reach free-tier Gemini.
- **Why:** Groq provides ultra-fast inference (`~500–1000 tok/s`), constrained-decoding `strict: true` JSON Schema, and a processor DPA with no model training on customer data, while Gemini remains essential for `1536`-dim MRL embeddings, raw PDF multimodal OCR fallback, and resilient API outage fallback once on the paid tier.
- **Alternatives rejected:** Gemini-only (less favorable free-tier data training terms and slower throughput); Groq-only without Gemini (impossible because Groq lacks embedding models and raw PDF input).

### ADR-010: Per-Provider Temperature and Reasoning Controls
- **Date:** 2026-11-30
- **Decision:**
  - **Groq (`gpt-oss`):** Explicitly pass `temperature=0` (honored on `gpt-oss` models) and `reasoning_effort` (`"low"` by default for fast structured calls, configurable via `LLM_PRIMARY_REASONING_EFFORT` to `"low" | "medium" | "high"`).
  - **Gemini (`3.5-flash-lite` / `3.8-flash`):** Do **not** pass `temperature=0` (ignored on 3.5+ Flash-Lite and discouraged on Gemini 3 reasoning models); configure `thinking_level` (`"minimal" | "low" | "medium" | "high"`, default `GEMINI_THINKING_LEVEL=low`) and rely on schema validation, evidence checks, caching, and evals for output consistency.
- **Why:** Verified official provider documentation confirms Groq honors `temperature=0` + `reasoning_effort`, whereas Gemini 3.5+ ignores `temperature`/`top_p`/`top_k` in favor of `thinking_level`.
- **Alternatives rejected:** Uniform `temperature=0` across providers (misleading no-op or degraded reasoning on Gemini 3+).

### ADR-011: Native App Dev Loop + Postgres/Mailpit-Only Compose + `MATCH_RERANK_TOP_N`
- **Date:** 2026-12-01
- **Decision:**
  1. In development, `docker-compose.yml` runs **only `postgres` (`pgvector/pgvector:pg16`) and `mailpit`**. FastAPI backend (`uv run ...`), worker (`uv run ...`), and Next.js frontend (`npm run dev`) run natively on the host for instant reload and clean debugging. Full all-services Docker Compose lives optionally in `docker-compose.deploy.yml` for deployment.
  2. Configure `MATCH_RERANK_TOP_N` (default `10` on Groq free tier; `30` on paid tier) to match Groq's `8,000 TPM / 200,000 TPD` free quota cleanly.
- **Why:** Native host dev avoids multi-minute Docker image rebuilds on every code edit while keeping Postgres+pgvector and Mailpit reproducible. Lowering default `MATCH_RERANK_TOP_N` from `30` to `10` lets Groq free tier serve ~11–13 active users/day (~1,200 tokens/re-rank after daily enrichment budget) instead of 3–4.
- **Alternatives rejected:** Running backend/frontend inside Docker Compose watch loops during rapid M1–M8 iteration; hardcoding `top_n=30`.

### ADR-012: Login Uniformity & Signup `409` Enumeration Trade-off
- **Date:** 2026-12-01
- **Decision:** On `POST /api/v1/auth/login`, unknown emails run a dummy Argon2id verification against a precomputed hash and return the identical `401 INVALID_CREDENTIALS` (`"Invalid email or password."`) as wrong passwords (unless an existing account is locked via `locked_until`). On `POST /api/v1/auth/signup`, duplicate emails return `409 EMAIL_EXISTS` (`"An account with this email already exists. Try logging in or resetting your password."`).
- **Why:** Login endpoints must resist timing side-channels and email probing. By contrast, returning a generic `200`/`201` on student signup creates confusing onboarding UX when someone forgets they already registered; `409` is mitigated via IP rate limiting and non-actionable unverified accounts.
- **Alternatives rejected:** Returning `201` silently on duplicate signup (confusing UX); omitting dummy Argon2id verification on login (timing side-channel).

### ADR-013: M1 Auth, Rate-Limit, Email, and Checkbox Package Choices
- **Date:** 2026-12-01
- **Decision:**
  - `pyjwt` (`2.15.1`): HS256 access-token signing/verification (modern, actively maintained, typed).
  - `slowapi` (`0.1.10`): Route-level rate limiting on auth & refresh endpoints (in-memory for Phase 1 single-process backend, no Redis required).
  - `aiosmtplib` (`5.1.3`): Async SMTP email delivery for verification and password reset (Mailpit in dev).
  - `tzdata`: Explicitly declared in `pyproject.toml` so `ZoneInfo("Asia/Kolkata")` works reliably on Windows and slim Linux containers.
  - `@radix-ui/react-checkbox`: Accessible consent checkbox primitive on `/signup`, restyled to `tokens.css`.
- **Why:** Boring, well-maintained libraries matching Section 6/18 with minimal dependency weight.
- **Alternatives rejected:** `python-jose` (unmaintained); `fastapi-limiter` (requires Redis).

### ADR-014: Path-Scoped `refresh_token` (`/api/v1/auth`) + `/api/v1/auth/session` Silent Refresh
- **Date:** 2026-12-01
- **Decision:** Scope `refresh_token` (`HttpOnly`, `SameSite=Lax`) strictly to `Path="/api/v1/auth"`, paired with a non-secret `has_session=1` (`Path="/"`) flag cookie and a Next.js App Router Route Handler at `GET /api/v1/auth/session`. When `access_token` (`Path="/"`) is missing/expired and `has_session=1`, `src/proxy.ts` redirects to `/api/v1/auth/session?next=<safePath>`, which forwards the browser's `Path="/api/v1/auth"` `refresh_token` to FastAPI `POST /api/v1/auth/refresh`, forwards all `Set-Cookie` headers via `headers.getSetCookie()`, and redirects to the validated destination.
- **Why:** Next.js Server Components cannot set `Set-Cookie` headers, and a `Path="/api/v1/auth"` cookie is only sent by browsers to `/api/v1/auth/*` URLs. Next.js 16 `afterFiles` rewrites run *after* non-dynamic App Router Route Handlers, letting `/api/v1/auth/session` handle silent refresh cleanly while all other `/api/v1/*` requests proxy to FastAPI.
- **Alternatives rejected:** Scoping `refresh_token` to `Path="/"` (sends refresh secret on every page/asset request); bouncing expired users directly to `/login` when their `refresh_token` is still valid.

### ADR-015: Defer Live Multimodal PDF Fallback to M3 & Split `resumes.error` into `error_code` / `error_message`
- **Date:** 2026-12-02
- **Decision:**
  1. In M2, scanned/image-only PDFs detected by `is_extraction_garbled_or_short()` invoke a `MultimodalExtractor` `Protocol` defaulting to `DisabledMultimodalExtractor`, which marks the resume `status='failed'` with `error_code='RESUME_SCANNED_NEEDS_OCR'`. Live Gemini multimodal PDF extraction (gated by `GEMINI_TIER`) wires into this protocol in M3 alongside `LLMClient` and rate/budget controls.
  2. Split the brief's single `resumes.error` text column into `error_code VARCHAR(64)` and `error_message TEXT`.
  3. Set `MIN_EXTRACTED_CHARS=200` and `MIN_EXTRACTED_ALPHA_RATIO=0.65` in `Settings` as configurable initial thresholds, to be calibrated against real user resumes during M3.
  4. In Phase 1 (single-process FastAPI backend), startup recovery fails **all** rows left in `uploaded`/`parsing` regardless of `updated_at` age (`RESUME_INTERRUPTED`), since no other worker can own them after boot; future multi-worker deployments will require an age grace period or periodic stale-job sweep instead.
- **Why:** Keeping M2 free of live LLM/Gemini API calls keeps M2 fast, deterministic, and independent of external keys/quotas while validating the exact boundary where M3 plugs in. Separating `error_code` from `error_message` lets API consumers and UI components render tailored retry/help banners without fragile string matching.
- **Alternatives rejected:** Pulling `GeminiClient` early into M2; storing unstructured prose-only `error` strings.

### ADR-016: Pure-Python Magic-Byte/ZIP Upload Validation, ASGI Size Guard & Non-AGPL `reportlab` Fixtures
- **Date:** 2026-12-02
- **Decision:**
  1. Validate uploads by extension (`.pdf`, `.docx`), `%PDF-` / `PK\x03\x04` magic bytes, and strict `zipfile.ZipFile` inspection (`[Content_Types].xml`, `word/document.xml`, and `<= 25 MB` uncompressed guard) rather than `python-magic` / `libmagic`, accepting generic client MIME types such as `application/octet-stream`.
  2. Enforce upload size caps in a pre-parse ASGI middleware (`UploadSizeLimitMiddleware`) checking `Content-Length` and streamed chunk totals before FastAPI parses multipart bodies.
  3. Use `reportlab` + `pillow` (dev-only) and `python-docx` to synthesize PDF/DOCX test fixtures at runtime rather than PyMuPDF (`AGPL`) or committing binary resumes.
- **Why:** Avoids native `libmagic` DLL issues on Windows and AGPL licensing constraints while preventing oversized payloads from exhausting server memory/temp storage before handler validation.
- **Alternatives rejected:** Relying solely on `Content-Type` headers, reading multipart bodies in route handlers before rejecting oversized payloads, or installing `PyMuPDF`.

### ADR-017: Isolated Per-Task `subprocess.Popen` Extraction Worker & Separate Stage Timeouts
- **Date:** 2026-12-02
- **Decision:**
  1. Run synchronous PDF/DOCX extraction inside a per-task isolated `subprocess.Popen` worker (`python -m app.resume._extract_subproc`) invoked via `asyncio.to_thread()` and bounded by an event-loop `asyncio.Semaphore(EXTRACTION_MAX_WORKERS)`. On timeout or coroutine cancellation, kill and reap only that single child process (`proc.kill()` + `proc.communicate()`), leaving the semaphore and sibling extractions unaffected.
  2. Replace the single shared 30s timeout with dedicated configurable timeout budgets: `RESUME_LOCAL_EXTRACT_TIMEOUT_SECONDS=15.0`, `RESUME_MULTIMODAL_TIMEOUT_SECONDS=25.0`, `LLM_PARSE_TIMEOUT_SECONDS=30.0`, and `EMBEDDING_TIMEOUT_SECONDS=15.0`.
- **Why:**
  - `asyncio.to_thread()` + `asyncio.wait_for()` cancels only the Python awaitable while leaving hung `pdfplumber` threads running until process exit.
  - Terminating individual worker PIDs inside a shared `ProcessPoolExecutor` corrupts the pool (`BrokenProcessPool`) for concurrent/queued uploads.
  - Empirically verified on Windows Python 3.13 with `app.core.loop:selector_loop_factory` (`psycopg` async requirement): `asyncio.create_subprocess_exec()` raises `NotImplementedError` under `SelectorEventLoop`, whereas `subprocess.Popen` inside `asyncio.to_thread()` works identically on Windows `SelectorEventLoop` and Linux.
- **Alternatives rejected:** Killing PIDs in a shared `ProcessPoolExecutor` (breaks concurrent jobs), `asyncio.create_subprocess_exec` (`NotImplementedError` on Windows `SelectorEventLoop`), and `pebble.ProcessPool` (adds long-lived pool spawning under `uvicorn --reload` on Windows `spawn` without reducing per-task isolation).

### ADR-018: Draft-First Profile Lifecycle, Monotonic Versioning, `generation_key` Idempotency & `ON DELETE RESTRICT`
- **Date:** 2026-12-02
- **Decision:**
  1. Every profile created in M3 starts as an unconfirmed inactive draft (`confirmed_by_user=FALSE`, `is_active=FALSE`) so re-uploading or re-parsing a resume never disturbs an existing confirmed active profile until the student explicitly confirms it in M4. Matching (M5+) requires both `confirmed_by_user=TRUE` and `is_active=TRUE`.
  2. `profiles.version_number` is monotonically allocated per user under `pg_advisory_xact_lock('profile:<user_id>')` (decoupled from `resumes.version_number`), and `UNIQUE (user_id, generation_key)` prevents background retries from creating duplicate profiles or skills.
  3. `profiles.resume_id` uses `ON DELETE RESTRICT` instead of `CASCADE`: `DELETE /api/v1/resumes/{id}` returns `409 RESUME_HAS_CONFIRMED_PROFILE` when a confirmed profile references that resume (and cleans up unconfirmed drafts explicitly first), while account deletion (`DELETE /api/v1/me` in M9) explicitly deletes `profiles` before `resumes` and `users`.
- **Why:** Prevents background extraction retries or new resume experiments from silently overwriting confirmed career profiles or wiping confirmed data on accidental resume deletion.
- **Alternatives rejected:** `ON DELETE CASCADE` on `profiles.resume_id` (risks silent loss of confirmed profiles) or auto-activating unconfirmed LLM drafts.

### ADR-019: Strict Structured LLM Routing, Privacy-Gated Embeddings & Deterministic Post-Filters
- **Date:** 2026-12-02
- **Decision:**
  1. Transform Pydantic v2 schemas via `to_strict_json_schema()` for Groq `gpt-oss` structured outputs (no arbitrary `dict` maps; explicit `additionalProperties: false` and complete `required` lists) and wire `GeminiClient` using `langchain-google-genai` `thinking_level` (`reasoning_effort` alias), `output_dimensionality=1536` + manual L2 normalization, and `"type": "media"` multimodal PDF blocks.
  2. Enforce fail-closed free-tier Gemini gating (`GEMINI_TIER=free`) via backend-only `OWNER_USER_EMAILS` (`app_env="production"` disables `is_owner_dev`) across outage fallback, embeddings (nullable `profile.embedding` on gate/timeout), and scanned-PDF OCR.
  3. Reject oversized single-call resumes with `RESUME_TOO_LARGE_FOR_PARSING` instead of silent truncation, synchronize persistent UTC-day LLM spend into per-provider `ProviderRateLimiter`s across retries, and enforce post-LLM deterministic checks (`validate_profile_dates`, `verify_profile_urls`, DPDP `sanitize_resume_profile` rejecting date/12-digit ID phone lookalikes, `<=200`-char sentence-bounded `verify_skill_evidence`, and exact/alias-only matching for `<=3`-char skills).
- **Why:** Ensures structured profile parsing remains privacy-safe on free Gemini tiers, resilient against prompt injection and unsupported skill claims, accurately bounded for token/cost budgets, and consistent between production persistence and `evals.run_eval`.
- **Alternatives rejected:** Silent truncation of oversized resumes, fuzzy-matching short language tokens (`C`/`R`/`Go`), trusting unverified LLM URLs, or storing unvalidated free-text LLM output directly.

### ADR-020: Scoped Run Call Counters, Shared PostgreSQL Daily Budget Reservations & Separate Active/Draft Endpoints
- **Date:** 2026-12-03
- **Decision:**
  1. Bind `max_calls_per_run` via `contextvars.ContextVar` (`llm_run_scope`) per background resume parse job or `evals.run_eval` batch run instead of accumulating a process-lifetime counter on `ProviderRateLimiter`.
  2. Enforce daily USD caps via PostgreSQL (`llm_daily_budgets` + `llm_budget_reservations`, `0006_llm_daily_budgets`) with `SELECT ... FOR UPDATE` atomic reservations prior to provider SDK calls, exact-once settlement after provider usage, release on network/timeout errors, automatic expiration of stale crashed leases, and fail-closed `LLMBudgetExceededError` if budget storage is unavailable.
  3. Enforce `ck_profiles_active_requires_confirmed` (`NOT is_active OR confirmed_by_user`) in DB (`0005` + `0006` backstop) and ORM, and expose `GET /api/v1/profile/draft` + `GET /api/v1/profile/state` (`ProfileWorkspaceStatePublic`) alongside `GET /api/v1/profile` so M4 can review newer drafts separately without modifying active confirmed profiles.
- **Why:** Prevents process-lifetime lockout in long-running API servers, prevents concurrent requests or multiple workers from overspending daily LLM budgets, recovers cleanly from mid-call crashes, and ensures newer drafts remain cleanly accessible for M4 without destabilizing M5 matching.
- **Alternatives rejected:** Process-global `_run_calls` integers, in-memory-only daily spend trackers, or mutating `GET /api/v1/profile` to hide the confirmed active profile when a newer unconfirmed draft exists.

### ADR-021: Profile Review Edit Lifecycle, Draft Discard, Atomic Confirmation & Resume Active Sync
- **Date:** 2026-12-03
- **Decision:**
  1. `PUT /api/v1/profile` edits unconfirmed drafts in place (avoiding version bloat across incremental saves) and forks a new unconfirmed draft version (`generation_key="manual-edit:<source_id>:<uuid4>"`) when editing an already confirmed profile, keeping the active profile intact until confirmed. Concurrency conflicts return `409 PROFILE_STALE_DRAFT`.
  2. `DELETE /api/v1/profile/{id}` hard-deletes any non-active profile version (`is_active = FALSE`, including unconfirmed drafts and archived confirmed versions) along with its `profile_skills`, strictly protects the active profile (`409 PROFILE_CANNOT_DELETE_ACTIVE`, never auto-activating another version), and preserves the original `Resume` (row, file, and extracted text/links) while resetting an orphaned `needs_review` or `confirmed` resume back to `parsed` if no other profile references it.
  3. On manual review edits (`PUT /api/v1/profile`), student-added `https://` links are permitted even when not present in original resume links, resume-grounded `http://` links remain valid in their verified category, unsafe schemes (`javascript:`, `data:`, non-HTTPS manual links) are stripped, and a `warnings: list[str]` array explains everything scrubbed or adjusted. Interactive skill normalization runs strictly deterministically via `SkillNormalizer.normalize_deterministic()` (zero LLM calls).
  4. **Confirmation & `profile_skills.user_confirmed` semantics:** `profiles.confirmed_by_user` certifies the student reviewed and activated the overall profile for matching, whereas `profile_skills.user_confirmed` denotes individual student acceptance/addition/edit of that specific skill. `POST /api/v1/profile/confirm` NEVER blanket-sets `user_confirmed=True` across unreviewed extracted skills; it preserves per-skill flags and marks only IDs passed in `accepted_skill_ids` (or manually added/edited rows from `PUT`).
  5. **Active Profile <-> Active Resume Sync:** `POST /api/v1/profile/confirm` atomically synchronizes `resumes.is_active = TRUE` (and transitions `parsed`/`needs_review` to `confirmed`) onto `target_profile.resume_id` under per-user advisory locks, so reactivating an earlier profile version switches both active profile and active resume consistently.
- **Why:** Protects active matching state, prevents unreviewed inferred skills from masquerading as student-verified skills, guarantees resume/profile consistency across rollbacks, and gives students transparent sanitizer feedback.
- **Alternatives rejected:** Blanket-setting `user_confirmed=True` on confirm, mutating confirmed profiles in place without confirmation, or invoking LLMs synchronously inside interactive `PUT /profile` requests.

### ADR-022: Server-Verified Evidence Offsets & Preferences Pure-Read + City Aliases
- **Date:** 2026-12-03
- **Decision:**
  1. Profile read and mutation APIs compute verified character spans (`evidence_start`, `evidence_end`, `evidence_found`) server-side against the linked `Resume.extracted_text` via `find_evidence_span()`. When unmatched (e.g., `"Added by candidate during profile review"`), `evidence_found=False` and UI renders a `"Snippet not found in extracted resume text"` fallback.
  2. `GET /api/v1/preferences` is a pure read returning hydrated defaults (`is_saved=False`) without inserting a DB row; `PUT /api/v1/preferences` normalizes city aliases (e.g. `Bangalore -> Bengaluru`, `Bombay -> Mumbai`, `Gurgaon -> Gurugram`, `New Delhi/NCR -> Delhi NCR`) via `app.core.locations.normalize_city_list` and performs an atomic `ON CONFLICT DO UPDATE` upsert.
  3. Keep `profiles.resume_id ON DELETE RESTRICT` (verified at SQL level that `DELETE FROM users` cascades `resumes` and `profiles` cleanly in PostgreSQL while blocking direct resume deletion that would orphan confirmed profiles).
- **Why:** Prevents brittle frontend text search drift, avoids spurious DB writes on page view, normalizes job-location filters prior to M5/M7 matching, and preserves confirmed profile referential integrity.
- **Alternatives rejected:** Client-side regex evidence matching, insert-on-GET preferences rows, or unnormalized free-text city filters.

### ADR-023: Non-Unique `canonical_key` Index, Cross-Source Dedupe & Reappearance Rules
- **Date:** 2026-12-03
- **Decision:**
  1. Keep `ix_jobs_canonical_key` as a **non-unique** B-tree index (matching Brief Section 8) alongside `UNIQUE (source_id, external_id)` (`uq_jobs_source_external`). Apply `canonical_key` deduplication **across different sources only** (`source_id != incoming.source_id`): same-source postings with identical normalized `company|title|location` and distinct `external_id`s (multiple requisitions) remain separate rows.
  2. Resolve cross-source collisions inside the per-job savepoint by locking matching active `canonical_key` rows `FOR UPDATE` and ordering candidates using `(richness_score, source_priority)` with a fixed source-priority hierarchy (**ATS over aggregator**: `greenhouse: 40`, `lever: 35`, `manual_csv: 25`, `adzuna: 10`), preventing flip-flops across runs on equal-richness ties.
  3. Persist `jobs.deactivation_reason` (`'stale' | 'expired' | 'superseded' | NULL`, cleared to `NULL` on reactivation):
     - A **`superseded`** row **never** auto-reactivates on subsequent fetches as long as the active winning row on `canonical_key` remains active.
     - A **`stale`** or **`expired`** row that cleanly reappears in its own feed (and is neither currently past verified deadline nor superseded by a richer active cross-source winner) **reactivates** (`is_active = TRUE, deactivation_reason = NULL, last_seen_at = now`).
- **Why:** Multiple requisition IDs on one company ATS legitimately share `(company, title, location)`; fixed source-priority tie-breaking and explicit `superseded` tracking prevent cross-run active/inactive flip-flopping; reappeared openings recover cleanly without creating duplicate rows.
- **Alternatives rejected:** Unique index on `canonical_key`, allowing superseded aggregator rows to reactivate every run, or insertion-order tie-breaking.

### ADR-024: Structured Job-Location Parser & India/APAC Eligibility Gate
- **Date:** 2026-12-03
- **Decision:** Keep `normalize_city_name()` strict for user preference inputs (M4 / ADR-022) and add `parse_job_location(raw_location, *, country_hint, workplace_type) -> ParsedJobLocation` in `app/core/locations.py`. Split multi-part ATS location strings (`"Bengaluru, Karnataka, India"`, `"Whitefield, Bangalore"`, `"Hyderabad / Remote"`), map aliases and known Indian tech hubs per token without raising on remote tokens, preserve `location_raw` and `country`, and emit `india_eligible`. On global ATS feeds (`greenhouse`, `lever`, configurable per board), drop postings lacking India or APAC eligibility evidence — **plain `"Remote"` without India/APAC eligibility does not pass**.
- **Why:** Preserves preference validation semantics while accurately parsing real ATS strings and preventing US/EU-only remote jobs from consuming Groq free-tier M6 enrichment budget (`ADR-011`).
- **Alternatives rejected:** Loosening `normalize_city_name()` for M4 inputs or ingesting unrestricted `"Remote"` postings from US/EU company boards.

### ADR-025: Session-Level Dedicated Advisory Lock & Windows `SelectorEventLoop` CLI
- **Date:** 2026-12-03
- **Decision:** Guard pipeline runs using PostgreSQL session-level `pg_try_advisory_lock(lock_id)` on a dedicated `AUTOCOMMIT` `AsyncConnection` held for the entire run and released in a `finally` block (via `SELECT pg_advisory_unlock(lock_id)`), reusable by the M8 scheduler. Run all M5 async CLI commands (`python -m app.cli ingest`, `purge-source`) under `asyncio.run(..., loop_factory=selector_loop_factory)` (`ADR-017`).
- **Why:** Transaction-level `pg_advisory_xact_lock` releases on the first per-source `COMMIT`, leaving the remainder of a multi-source run unprotected; `SelectorEventLoop` is mandatory for async `psycopg` on Windows.
- **Alternatives rejected:** `pg_advisory_xact_lock` spanning multi-transaction runs or default Windows `ProactorEventLoop`.

### ADR-026: Per-Source Isolation (Savepoints, Circuit Breaker), Credential Redaction & Payload Bounds
- **Date:** 2026-12-03
- **Decision:**
  1. Execute each source in its own transaction with per-job `BEGIN NESTED` savepoints so one bad record rolls back only that record, while source HTTP failures trip only that source's circuit breaker without halting sibling sources.
  2. Enforce `http`/`https`-only `apply_url` validation across **all** sources (including API sources, not only `ManualCsvSource`).
  3. Redact sensitive URL query params (`app_key`, `app_id`, `api_key`, `token`, `secret`) and known secret values across logs, wrapped exceptions, `job_sources.last_error`, `pipeline_runs.stats_json`, and `jobs.raw_json`.
  4. Exclude full `description`/`content` bodies from `jobs.raw_json` and enforce a `16 KB` (`JOB_RAW_JSON_MAX_BYTES`) serialized cap.
- **Why:** Prevents Adzuna `app_key` query-param leakage in `httpx` errors/logs, isolates bad records cleanly, blocks unsafe `apply_url` schemes universally, and prevents multi-megabyte HTML duplication in `raw_json`.
- **Alternatives rejected:** Single transaction across all sources, logging raw `httpx` exception URLs, or storing unredacted raw ATS blobs.

### ADR-027: Source Completeness Guard, Configurable Per-Source Stale Windows & IST Deadline Expiry
- **Date:** 2026-12-03
- **Decision:** Keep global default `JOB_STALE_DAYS = 3` (`Settings`), overrideable per source in `job_sources.config_json` (`stale_days` integer or `null` for expiry-only). Default `greenhouse` and `lever` to `stale_days = 3`, and default `adzuna_in` (sliding paginated query window) to `stale_days = 14` (or `null` expiry-only). Evaluate stale deactivation **after** upserts and **strictly only when that source's fetch completed fully without mid-run errors, partial pagination truncation, or circuit breaker trips** (see `ADR-029` for empty/drop safeguards and Adzuna truncation). Expire active jobs past `deadline < today (Asia/Kolkata)` only when `deadline_source == 'source_field'` or `deadline_confidence >= DEADLINE_HIGH_CONFIDENCE_THRESHOLD` (`0.8`).
- **Why:** Prevents transient upstream outages or sliding-window Adzuna pagination caps from deactivating valid open jobs, and respects Section 10C's rule that low-confidence deadlines never drive urgent state changes.
- **Alternatives rejected:** Unconditional 3-day stale sweeping on partial fetches or Adzuna's search window, or expiring jobs on low-confidence deadlines.

### ADR-028: Compensation Normalization Contract, Source `posted_at`, Stable `content_hash` & Seniority Pre-Filter
- **Date:** 2026-12-03
- **Decision:**
  1. Add `compensation_period` (`monthly | annual | hourly | unknown`) and `is_estimated` (`BOOLEAN`, mapped from Adzuna `salary_is_predicted`) to `jobs`. Store source-native `stipend_*`/`salary_*` amounts at ingest without fabricating conversions. Keep period normalization strictly inside a deterministic **M7 comparison helper** using `round()` (`round(annual / 12)` for monthly stipend, `round(monthly * 12)` for annual salary, `round(hourly * 160)` / `round(hourly * 1920)`) applied only when `currency == 'INR'`, and never hard-exclude on `is_estimated = TRUE`.
  2. Populate `posted_at` strictly from true publish dates (`Greenhouse.first_published`, `Lever.createdAt`, `Adzuna.created`, `ManualCsv.posted_at`) — never fall back to `Greenhouse.updated_at`.
  3. Compute `content_hash` over normalized meaningful fields only (excluding volatile timestamps); only `content_hash` changes invalidate `embedding` and M6 enrichment fields.
  4. Apply a configurable deterministic seniority/experience title filter per source (`staff`, `principal`, `senior`/`sr.`, `lead`, `director`, `manager`, `architect`, etc.) and add Adzuna query/budget controls (`ADZUNA_MAX_CALLS_PER_RUN`, `max_pages`, `max_days_old`) plus `python -m app.cli purge-source` (Adzuna ToS compliance).
- **Why:** Protects M6 enrichment budget (`ADR-011`), ensures timestamp churn does not re-trigger M6 LLM/embedding costs, prevents estimated/foreign salaries from wrongly filtering candidates in M7, and ensures Adzuna cached data can be wiped cleanly.
- **Alternatives rejected:** Using `updated_at` as `posted_at`, hashing timestamps inside `content_hash`, or hard-filtering students on Adzuna's ML `salary_is_predicted` estimates.

### ADR-029: Per-Board `job_sources` Granularity, Empty-Feed Stale Guard, Manual CSV Keys & Purge Cascade
- **Date:** 2026-12-03
- **Decision:**
  1. Model **`job_sources` as one row per board/site** (`name` e.g. `"greenhouse:stripe"`, `"lever:paytm"`, `"adzuna_in"`, `"manual_csv"`), with `kind` storing the adapter type (`"greenhouse" | "lever" | "adzuna" | "manual_csv"`). Track `last_success_at`, `last_error`, circuit-breaker state, `stale_days`, and stale-sweep completeness per row; `--source greenhouse` fans out across all enabled `kind = 'greenhouse'` rows.
  2. **Suspicious empty/collapse stale guard (`ADR-027` addendum):** Even on HTTP 200, skip stale deactivation for a source/board and record `"suspicious_empty_feed"` in `pipeline_runs.stats_json` if `fetched_count == 0` when previously active jobs existed, or if active job count dropped by `> 50%` (`JOB_STALE_DROP_RATIO_THRESHOLD = 0.50`, configurable). Never mark `adzuna_in` as `fetch_complete = True` when `max_pages` or `ADZUNA_MAX_CALLS_PER_RUN` truncated pagination.
  3. **`ManualCsvSource` idempotent keys:** When `external_id` is omitted or blank in CSV, derive `external_id` deterministically via SHA-256 of normalized `company|title|apply_url`.
  4. **`--dry-run` safety & quota notice:** Under `--dry-run`, roll back / perform zero DB mutations (and refuse destructive `purge-source` deletions) while explicitly printing that live Adzuna requests still consume API quota.
  5. **`purge-source` & M7/M8 FK compatibility:** Planned future `matches.job_id` and `user_job_status.job_id` foreign keys will use **`ON DELETE CASCADE`** from `jobs(id)` (and `notifications.job_id` `ON DELETE SET NULL`), allowing `python -m app.cli purge-source --source adzuna_in` to cleanly delete cached Adzuna postings upon API termination without FK errors.
- **Why:** Isolates broken company ATS boards independently, avoids mass false deactivations on empty/truncated responses, makes manual CSV re-imports idempotent, ensures safe dry-runs with honest quota warnings, and prepares clean ToS-compliant Adzuna purging across future M7/M8 tables.
- **Alternatives rejected:** One shared `job_sources` row across 30+ independent company boards, unconditional stale sweeps on empty feeds, or `ON DELETE RESTRICT` blocking source purges from M7 matches.

### ADR-030: M5 Code-Review Lifecycle, Host Rate-Limiting, Budget, Timezone & Dedupe Refinements
- **Date:** 2026-12-04
- **Decision:**
  1. **Source lifecycle & purge lock:** Sync `enabled` / config updates onto existing `job_sources` rows and automatically retire boards removed from `job_boards.json` (`enabled = FALSE`). `purge-source` sets `enabled = FALSE` and `purged_at = now()`; config sync never silently re-enables a purged source until explicitly unlocked via `python -m app.cli enable-source`.
  2. **Shared host rate limiting & strict HTTP retry budget:** Share `HostRateLimiter` instances per hostname across all adapters in a run via `HostRateLimiterRegistry`. Count every actual HTTP attempt (including retries) against `ADZUNA_MAX_CALLS_PER_RUN` inside `RequestBudget`.
  3. **Safe stale recovery & incomplete-Adzuna aging:** Allow recovery from genuine >50% drops either after `JOB_STALE_CONSECUTIVE_DROP_CONFIRMATIONS` (`2`) consecutive clean non-zero confirmations OR via audited `--force-stale-sweep` CLI flag (`forced_stale_sweep: true` in `stats_json`); zero-job feeds never auto-confirm without `--force-stale-sweep`. For `adzuna_in` (where paginated caps normally set `fetch_complete=False`), if all configured queries finish with zero upstream/breaker errors and `fetched > 0`, still enforce the conservative `stale_days` (`14`) cutoff (`last_seen_at < now - 14d`) unless `stale_days` is `null` (`expiry_only`).
  4. **IST deadline boundaries, description caps, Lever intervals, Greenhouse detail fallback & canonical_key:**
     - Convert timezone-aware deadline timestamps to `DEFAULT_TIMEZONE` (`Asia/Kolkata`) before extracting `date`, preserving date-only strings as supplied.
     - Cap normalized `description_text` cleanly on word boundaries at `JOB_MAX_DESCRIPTION_CHARS` (`30,000`) and record `jobs.description_truncated`.
     - Map real Lever `salaryRange.interval` values (`per-year-salary`, `per-month-salary`, `per-hour-salary`, `per-hour-wage`) accurately.
     - Fall back to `GET /v1/boards/{token}/jobs/{id}` (capped per board via `GREENHOUSE_MAX_DETAIL_FETCHES_PER_BOARD`) when `first_published` is absent from a Greenhouse list entry.
     - Include normalized `opportunity_type` and `country` inside `canonical_key` (`company|opportunity_type|title|city|country`) so internships vs full-time roles and distinct countries never merge across sources.
- **Why:** Prevents rate-limit bursts across 30+ shared-host ATS boards, stops retry loops from exceeding Adzuna quota, prevents purged sources from silently resurrecting, prevents stale Adzuna postings from living indefinitely, avoids UTC/IST off-by-one deadline bugs, caps oversized descriptions before M6 enrichment, and prevents false cross-source merges across distinct countries or opportunity types.
- **Alternatives rejected:** Per-adapter isolated rate limiters, retry-exempt call counters, truncating descriptions silently mid-word, or leaving purged sources enabled.



---

## ADR-031 — Clean Paginated Adzuna Status, Budget-Abort Stale Guard & Mass Source Retirement Guard (2026-12-04)

- **Decision:**
  1. **Clean paginated Adzuna completion semantics (`_source_clean_ok`, `_ingest_one_source`):** An Adzuna run with zero HTTP/normalize/upsert errors, closed circuit breaker, valid credentials (`skipped_reason is None`), and full query-list execution without hitting `ADZUNA_MAX_CALLS_PER_RUN` (`"adzuna_call_budget_reached" not in warnings`) counts as a healthy run for `job_sources.last_success_at` and aggregate `pipeline_runs.status = "success"`, while still preserving `SourceRunStats.fetch_complete = False` and `"adzuna_pagination_truncated"` when `count > max_pages * results_per_page`. Actual errors, circuit opens, unconfigured skips, unexpected incomplete ATS/CSV fetches, and budget-aborted Adzuna runs keep `status = "partial_success"` / `"failed"`.
  2. **Adzuna stale-sweep budget guard:** `adzuna_sliding_clean` now additionally requires `"adzuna_call_budget_reached" not in stats.warnings` so mid-run budget truncation across multiple search queries cannot deactivate unseen jobs belonging to unqueried keywords.
  3. **Mass source retirement safeguard (`JOB_SOURCE_RETIRE_MAX_RATIO = 0.50`, `--force-retire-sources`):** `JobRepository.retire_missing_sources` refuses to disable `>= 2` currently enabled `job_sources` when disabling them would exceed `job_source_retire_max_ratio` (`50%`) or `100%` of multiple active sources, unless `--force-retire-sources` (`force_retire_sources=True`) is supplied. Blocked mass retirements append a `mass_source_retire_blocked` warning to `IngestionRunResult.warnings` / `pipeline_runs.stats_json["warnings"]` and mark `status = "partial_success"`.
- **Rationale:** Normal daily Adzuna ingestion always triggers pagination caps (`count > 100`) and previously falsely downgraded every `ingest --source all` run to `partial_success` and starved `adzuna_in.last_success_at`; meanwhile, an empty or truncated `job_boards.json` previously risked disabling every active ATS board silently on the next sync.
- **Consequences:** Healthy daily runs report `status = "success"` with an up-to-date `adzuna_in.last_success_at`, partial budget runs fail safe without sweeping unqueried keywords, and accidental config truncation requires explicit `--force-retire-sources`.


---

## ADR-032 — Deterministic-First Job Enrichment, Retry Tracking, Ambiguous Numeric Dates & Token-Spaced Embeddings (`2026-12-04`)

- **Date:** 2026-12-04
- **Decision:**
  1. **Schema extensions (`0010_jobs_enrichment`):** Add `preferred_skills`, `enrichment_content_hash`, `enriched_at`, `enrichment_model`, `enrichment_prompt_version`, `enrichment_attempts`, `enrichment_error`, `embedding_content_hash`, and `embedding_dim` onto `jobs`. Re-enrichment triggers whenever `is_active = TRUE` and `enrichment_attempts < JOB_ENRICH_MAX_ATTEMPTS (3)` and either `content_hash` OR `prompt_version` changed; re-embedding triggers on `NULL`, `content_hash`, `embedding_model`, or `embedding_dim` change.
  2. **Deterministic-first gating & head+tail+anchor excerpting:** Always run deterministic taxonomy skill matching (`extract_deterministic_job_skills`) and regex deadline/compensation/eligibility cue scanning (`scan_deadline_cues`) first. Call Groq (`openai/gpt-oss-20b` fast, `JOB_ENRICH_MAX_INPUT_CHARS = 3,600`, avg ~1,500 tokens) only when unresolved cues exist, preserving head + tail + middle anchor sentences so footer deadlines are never truncated.
  3. **Shared Groq free-tier budget (`200,000 TPD`, verified 2026-12-04):** Enforce `JOB_ENRICH_MAX_JOBS_PER_RUN = 50` and `JOB_ENRICH_MAX_LLM_TOKENS_PER_RUN = 75,000` (worst-case cap) with `rate_limit_max_wait_seconds = 70.0` so M3 (~30K TPD) and M7 re-ranking (`>= 95K TPD` headroom) are never starved.
  4. **Ambiguous numeric dates, `is_estimated` override & reversible expiry:** Numeric slash/dash dates like `05/12/2026` lacking a month name (and not unambiguous ISO `YYYY-MM-DD`) cap confidence `< 0.80` (`<= 0.65`) and never trigger expiry deactivation; explicit stated compensation with verbatim evidence overrides M5 `is_estimated = TRUE` estimates without converting periods; `JobRepository.upsert_job` keeps unchanged `llm_extracted` expired postings inactive while reversing expiry and resetting `enrichment_*` cleanly whenever `content_hash` changes.
  5. **Token-spaced batch embeddings (`gemini-embedding-001`, 1536 dims):** Global postings pass `LLMPrivacyContext(is_real_user_data=False, is_owner_dev=True)` cleanly on `GEMINI_TIER=free`. `plan_token_spaced_batches` caps batches at `JOB_EMBED_BATCH_SIZE = 20` and `JOB_EMBED_BATCH_MAX_TOKENS = 10,000` (`<= 2,500`-char text << `2,048` token cap), counting full batch item `request_count` and tokens inside `ProviderRateLimiter.acquire(..., max_wait_seconds=70.0)` so 200-job runs stay under `100 RPM / 30,000 TPM` without HTTP 429s.
- **Why:** Prevents wasting free-tier Groq TPD on simple postings or truncated deadlines, caps poison-pill job failures cleanly after 3 attempts, eliminates ambiguous DD/MM vs MM/DD false expirations while keeping expiry reversible on edited postings, and avoids Gemini batch 429 bursts.
- **Alternatives rejected:** Unconditional LLM enrichment on every job, silent head-only truncation, permanent retry loops on bad records, or single unbounded 200-item embedding bursts.


---

## ADR-033 — M6 Strict Deadline/Eligibility/Privacy Verification, TPD Headroom & M4 PUT Payload Guard (`2026-12-04`)

- **Date:** 2026-12-04
- **Decision:**
  1. **Literal deadline text required for auto-expiry (`deadlines.py`):** Explicit extracted deadlines require both a verified `evidence` snippet AND a literal `deadline_raw_text` match (containing matching calendar day & month tokens) in the posting text; guessed calendar dates or unverified expressions reject to `None`. Auto-expiry requires verified/source deadlines AND `confidence >= 0.80`.
  2. **Uncertain eligibility never hard-excludes:** Prompt & deterministic `_sanitize_eligibility()` leave ambiguous/generic cutoffs (`Any`, `all`, uncertain graduation years, vague CGPA statements) as `None` / unset so future M7 hard filters never exclude eligible students.
  3. **Public job privacy context (`is_owner_dev=False`):** Global job postings use `LLMPrivacyContext(is_real_user_data=False, is_owner_dev=False)`, permitting `gemini-embedding-001` embeddings on `GEMINI_TIER=free` and in production without requiring owner privileges.
  4. **Embedding task & normalization parity:** Profile (`app/resume/embedder.py`) and job (`app/jobs/embedder.py`) embeddings share `RETRIEVAL_DOCUMENT`, `embedding_model`, `embedding_dim=1536`, `embedding_content_hash`, and L2 unit normalization.
  5. **Shared `200K TPD` buffer & reporting (`JOB_ENRICH_MAX_LLM_TOKENS_PER_RUN = 50_000`):** Lower M6 default token budget to `50_000` (reserving `~25K` M3 + `<= 50K` M6 + `~95K` M7 + **`>= 30K` safety buffer = `200K TPD`**), and surface live UTC-day `groq_tpd_report` (`used_today / limit / remaining_after`) on `python -m app.cli enrich`.
  6. **M4 `PUT /api/v1/profile` DoS protection (`sanitizer.py`, `schemas/profile.py`, `upload_limit.py`):** Fix quadratic backtracking in `_INLINE_EMAIL_RE` (adding `(?<![A-Za-z0-9._%+-])` lookbehind, RFC `{1,64}`/`{1,253}` bounds, and `@` short-circuit; 80 KB runtime drops from `~23s` to `< 0.09s`), add explicit `max_length` constraints across every `ProfileUpdateRequest` text field & list, and reject oversized `> 256 KB` (`MAX_PROFILE_UPDATE_BYTES=262144`) `PUT /api/v1/profile` requests pre-parse with `413 PROFILE_PAYLOAD_TOO_LARGE`.
- **Why:** Prevents silent LLM deadline guesses from deactivating live postings, protects M7 candidates against false hard exclusions, keeps global job embeddings decoupled from owner flags, guarantees free-tier TPD safety margin, and eliminates both `3 MB` JSON memory bloat and `80 KB` quadratic regex stalls on M4 profile updates.


---

## ADR-034 — M6 Review Hardening: Independent Set 1 Mode, Co-Located Deadline Context, Asymmetric Embeddings & Token Reservations (`2026-12-05`)

- **Date:** 2026-12-05
- **Decision:**
  1. **Private Set 1 verification gate & negative-only mode (`evals/deadline_eval.py`):** `_load_private_deadline_cases` / `load_private_deadline_dataset` excludes `page_status == "page_unavailable"` rows and refuses (`ValueError`) whenever any included label lacks `human_verified: true` (never auto-verifies). Add dedicated `--dataset set1` (`evaluate_set1_false_deadlines`) isolated from `SYNTHETIC_JOB_CASES`, reporting `False Deadlines`, `False-Deadline Rate`, `High-Confidence False Deadlines`, `Wrongly Expired Jobs`, and explicit **`N/A`** for Precision and Recall (never applying the `>= 85%` target to a negative-only set).
  2. **Strengthened deadline context, co-location & zero floor (`app/jobs/deadlines.py`):** Require application-specific context for deadline anchors (`due date` alone without application context is ignored by `has_strong_anchor` and capped `< 0.80` when uncontextualized), reject invoice/payment/project/interview/test/joining/internship-period/publication contexts cleanly, require extracted date and supporting evidence to coexist in the same sentence/passage (inspecting immediate clause labels), and remove artificial `0.85` / `0.50` / `0.55` upward confidence floors so weak model predictions remain below automatic expiry (`< 0.80`).
  3. **Asymmetric Gemini embedding task types & M7 profile rebuild requirement (`app/resume/embedder.py`, `app/jobs/embedder.py`):** Switch student profile embeddings to `PROFILE_EMBEDDING_TASK_TYPE = "RETRIEVAL_QUERY"` while keeping job postings on `EMBEDDING_TASK_TYPE = "RETRIEVAL_DOCUMENT"` (`gemini-embedding-001`, `1536` MRL dims, L2 norm = 1.0). Because existing dev `profiles.embedding` rows (`19` non-null rows out of `20` profiles) were embedded under `RETRIEVAL_DOCUMENT`, require resetting/re-embedding legacy profile embeddings before M7 vector similarity matching (`15` existing `jobs.embedding` rows already use `RETRIEVAL_DOCUMENT`).
  4. **Pre-call run token reservations (`app/services/job_enrichment_service.py`):** Wrap primary and fallback enrichment calls with `_BudgetedLLMClient` backed by `RunTokenBudget` (`asyncio.Lock`), reserving `estimated_input + max_output + estimated_reasoning` before every call, refusing calls before start when `used + reserved + est > job_enrich_max_llm_tokens_per_run` (`50_000`), reconciling exact actual usage on success, and releasing unused reservations on failure. Deterministic-only jobs still run cleanly at `0` LLM tokens.
  5. **Distinct export URLs & `posted_at` immutability:** `build_labeling_row` exports `apply_url` (`jobs.apply_url`), `original_listing_url` (`raw_json["hostedUrl"]` on Lever when distinct; `None` on Greenhouse without guessing), explicit `url_status` (`distinct_listing_url_available` | `unavailable_no_distinct_listing_url` | `unavailable_missing_apply_url`), `human_verified: false`, and canonical `notes`. Preserve `Greenhouse.first_published` and `Lever.createdAt` (never `updated_at` / `updatedAt`).
- **Why:** Prevents unverified/unavailable labels or `100%` `N/A`-division bugs from distorting eval gates, eliminates invoice/non-application/cross-paragraph false deadlines and premature expiry on weak confidence, aligns Gemini query-vs-document retrieval geometry without corrupting mixed vectors, enforces strict `50K` free-tier TPD compliance under concurrency and provider fallback, and keeps `apply_url` vs listing URLs traceable without hallucinating URLs.

---

## ADR-035 — M7 Experience Guard, Hybrid Embedding Consistency & Rolling 24h TPD Lifecycle (`2026-12-05`)

- **Date:** 2026-12-05
- **Decision:**
  1. **Context-aware experience guard (`app/jobs/experience.py`):** Extract `min_experience_years` deterministically first (`required`/`minimum`/`at least`/`experience` context), ignore business/company-history/degree years (`"10+ years in business"`, `"5+ years of history"`), keep `"preferred"` / nice-to-have years and bare non-intern `"manager"` / `"associate"` titles as score signals (never ingest drops or hard exclusions), hard-exclude required `min_experience_years >= 3` for student/fresher/junior profiles, and penalize `1–2` yr roles.
  2. **Non-mixed hybrid ranking & unembedded job isolation (`matches`, `match_runs`):** Order results strictly Tier 1 (`llm_reranked = TRUE` ordered by `final_score DESC`) followed by Tier 2 (`llm_reranked = FALSE` ordered by `candidate_score DESC`). In hybrid mode (`profile.embedding IS NOT NULL`), exclude/isolate `jobs.embedding IS NULL` from the primary ranked feed until embedded; when `profile.embedding IS NULL`, renormalize strictly to `1.0 * skill_overlap` (`semantic_score = NULL`, never `50`).
  3. **Rolling 24h Groq TPD guard & per-user daily rerank cap:** Query `llm_calls` over a rolling 24-hour window (`created_at >= now() - 24h`) aligned with Groq's leaky-bucket 24h refill. When the user's daily cap or shared TPD headroom is reached, refresh matches deterministically (Tier 2), return `200`/`202` with `llm_unavailable_reason = "AI explanation available tomorrow"` and deterministic `reasons` (never errors or empty reasons).
  4. **`matches` vs `user_job_status` separation & startup recovery (`0011_m7_matching_tables`):** `/saved` and Applied tabs read `user_job_status JOIN jobs`, while `matches` refresh upserts `(profile_id, job_id)` rows and deletes stale/inactive/non-passing `matches` without disturbing `user_job_status`. Sweep stale `queued`/`running` `match_runs` to `'failed'` (`error_code='MATCH_RUN_INTERRUPTED'`) on FastAPI startup.
- **Why:** Prevents multi-year and marketing-history false positives, prevents incomparable unembedded or unreranked scores from corrupting rankings, respects Groq's observed rolling 24h free-tier quota without breaking user refreshes, and keeps saved/applied history durable across re-matching and server restarts.

---

## ADR-036 — M8 Notification Rules, Daily Email Caps, First-Run Baseline, Unverified 24h Window & Quiet Hours (`2026-12-06`)

- **Date:** 2026-12-06
- **Decision:**
  1. **Single explicit `new_strong_match` rule:** Trigger when `match.priority in ("apply_soon", "good_fit")` (aligned with `scoring.py`'s calibrated `final_score >= 55.0` threshold, suited to real hybrid scores in the `60–66` range). Keep `STRONG_MATCH_THRESHOLD=55` aligned in config rather than mixing redundant higher thresholds.
  2. **First-run backlog baseline (`users.notification_baseline_at`):** On a user's first notification evaluation (`notification_baseline_at IS NULL`), set `notification_baseline_at = now_utc` before evaluating `new_strong_match` so historical matches created at/before baseline are treated as seen (`0` backlog emails).
  3. **Email verification gate & 24h post-verification lookback:** Never create `email` notification rows for unverified users (`email_verified = False`). Once verified, `new_strong_match` emails require `match.created_at >= now_utc - 24h` (`NOTIFICATION_POST_VERIFY_LOOKBACK_HOURS=24`) so verifying an older account never unleashes stale bursts. `EmailChannel.send()` re-verifies `email_verified` & `is_active` right before SMTP dispatch.
  4. **Per-user daily caps & digest deduplication:** Cap individual `new_strong_match` emails at `NOTIFICATION_MAX_STRONG_MATCH_EMAILS_PER_DAY = 3`, total daily emails per user at `NOTIFICATION_MAX_EMAILS_PER_DAY = 4`, and individual `new_strong_match` in-app notifications at `NOTIFICATION_MAX_STRONG_MATCH_INAPP_PER_DAY = 10`. Also suppress `new_strong_match` for any `job_id` already present in `matches` for the user at/before `notification_baseline_at` so profile edits/re-confirms (`new profile_id`) never unleash floods. Excess strong matches roll cleanly into `daily_digest`, while `daily_digest` excludes any `job_id` already alerted individually on that channel that local day.
  5. **Channel preference, quiet hours, unsubscribe & saved nudge:** Respect saved `preferences.notification_channels` (`['inapp', 'email']` default), defer only `email` delivery outside wrap-around/same-day `[quiet_hours_start, quiet_hours_end)` in `user.timezone`, emit `List-Unsubscribe: <{app_url}/settings>` (deferring stateless RFC 8058 one-click unsubscribe endpoint to M9), keep `saved_nudge` (`>= 7d` saved, not applied) in-app only and **off by default** (`NOTIFICATION_ENABLE_SAVED_NUDGE=false`), and retain retry/backoff (`NOTIFICATION_MAX_ATTEMPTS=3`, `NOTIFICATION_RETRY_BASE_SECONDS=60`).
- **Why:** Prevents notification fatigue and backlog floods, enforces DPDP/consent email hygiene, eliminates same-day duplicate job alerts between instant triggers and the daily digest, and aligns M8 trigger thresholds with calibrated M7 scores.
- **Alternatives rejected:** Dual redundant score threshold `75` that silently suppresses `good_fit` (`60–66`) alerts; emitting `skipped` email rows for unverified users; emailing an un-capped backlog on initial enablement; including individually emailed jobs a second time in the same day's digest.

---

## ADR-037 — M8 Daily Pipeline Runner, Hourly Notification Tick & `SelectorEventLoop` Worker (`2026-12-06`)

- **Date:** 2026-12-06
- **Decision:**
  1. Upgrade `app/scheduler/worker.py` to `apscheduler 3.11.x` `AsyncIOScheduler(timezone=ZoneInfo(settings.default_timezone))` running on Windows-compatible `asyncio.run(..., loop_factory=selector_loop_factory)` (`ADR-017` / `ADR-025`).
  2. Register two cron jobs (`coalesce=True`, `max_instances=1`):
     - `daily_pipeline` (`DAILY_RUN_CRON`, default `0 6 * * *` IST, `misfire_grace_time=3600`): executes `ingest -> enrich -> match -> notify -> dispatch` under PostgreSQL session advisory lock `getswydd:daily_pipeline`, logging one aggregate `pipeline_runs` (`kind="daily"`) row. Downstream stages proceed cleanly on upstream `partial_success` or Groq TPD limits (`ADR-035`).
     - `hourly_notification_tick` (`CronTrigger(minute=0)`, `misfire_grace_time=300`): executes DB-only `notify -> dispatch` (`0` LLM calls, `0` HTTP scrapes) under advisory lock `getswydd:notify_tick` to deliver user-timezone `daily_digest` and post-quiet-hours deferred emails accurately.
  3. Sweep interrupted `pipeline_runs` left in `'running'` (older than `PIPELINE_STALE_RUNNING_MINUTES=120`) alongside interrupted `match_runs` on worker startup.
- **Why:** Keeps Redis unnecessary in Phase 1 (`ADR-001`), preserves Windows `psycopg` async compatibility, protects against concurrent worker/CLI overlap via session advisory locks, and decouples per-user digest delivery from early-morning scraping.
- **Alternatives rejected:** Running matching/digests on the web API process; polling every minute; running `DefaultEventLoop` (`ProactorEventLoop`) on Windows.


---

## ADR-038 — Marketing Landing Page WebGL Hero, GSAP Scroll Choreography & Lenis Smooth-Scroll Architecture (`2026-12-09`)

- **Date:** 2026-12-09
- **Decision:**
  1. Build the `/` marketing landing route (`frontend/src/app/(marketing)/`) with custom React Bits WebGL2 hero components (`Heatwave`, `WarpText`, `SpecularButton`) powered by `ogl@^1.0.11` and CSS `mix-blend-mode: difference` chameleon typography/monogram. Keep `LandingHero.tsx` self-contained and unmodified.
  2. Scope `lenis@^1.3.30` (`ReactLenis` + `useLenis`) strictly to `(marketing)/SmoothScroll.tsx` with `prefers-reduced-motion` bypass (`lerp: 1, smoothWheel: false`), synced directly to `gsap@^3.15.1` (`ScrollTrigger.update()`) so authenticated `(app)` dashboard routes keep standard native scrolling.
  3. Build the post-hero sections — `StickyProjectShowcaseSection.tsx` (pinned project photo cards using static imports from `frontend/assets/` paired with blurred backdrop copies lifting in sync with rolling counter), `StatementCapabilitiesSection.tsx` (statement reveal, numbered capability rows, velocity-driven marquees), `StudentTimelineSection.tsx` (minimalist `#ffffff` two-column pipeline with sticky heading, GSAP-scrubbed vertical progress line synced with Lenis, and typographic workflow steps), `JobOrbitSection.tsx` (GSAP ScrollTrigger word reveal, viewport-spanning upper half-orbital dashed ellipses with horizontal looping job cards, and reactive central GetSwydd monogram), `FeaturesFaqSection.tsx` (three-column feature & FAQ accordion strip), and `FooterSection.tsx` (inverted-Heatwave closing stage with chameleon `mix-blend-mode: difference` headline, `SpecularButton` CTA, plain bottom-left, and bottom-right monogram + `Copyright 2026`) — using `gsap.matchMedia()` for `(prefers-reduced-motion)` gating and zero unused legacy marketing components.
- **Why:** Keeps the creative landing experience fluid and visually distinctive while honoring `prefers-reduced-motion`, preserving CSP constraints, and isolating `ogl`, `lenis`, and `gsap` bundle weight to the marketing route.
- **Alternatives rejected:** Global `ReactLenis` in `app/layout.tsx` (would alter scroll feel across dashboard forms/tables); deprecated `@studio-freight/react-lenis`; keeping unused prototype section components alongside the live GSAP layout.

---

## ADR-039 — Unstop Policy History: `allowed with guardrails` *(Amended by `ADR-045`)* (`2026-12-13`)

- **Date:** 2026-12-13
- **Update (`2026-12-13`, `P2-M0` spike & `ADR-045`):** The `P2-M0` feasibility spike confirmed that individual Unstop listing paths use **plural `/jobs/` and `/internships/`** (while singular `/job/` and `/internship/` appear in SEO/city landing routes) and that Unstop job/internship HTML pages are **JS-only Angular `<app-root>` shells** with zero JSON-LD or `__NEXT_DATA__`. Combined with Hero's browser inspection showing Unstop loads data via `/api/v2/public/competition/<id>?round_lang=1` (disallowed by `robots.txt` `Disallow: /api/*`), server-side fetching is now **permanently cancelled** in **`ADR-045`** (`allowed_methods: ["user_capture"]` only).
- **Decision:** After Hero's review of Unstop's Terms of Service and `robots.txt` snapshot (captured `2026-12-13` and saved in `backend/tests/fixtures/unstop/robots.txt`), classify Unstop public `/job/` and `/internship/` pages as **`allowed with guardrails`** for GetSwydd Phase 2 (no written permission blocker; optional written partnership remains a future upgrade). Enforce strict guardrails:
  1. Never log in as a student, store Unstop credentials, proxy-cache for unregistered visitors, use third-party scrapers (e.g., Apify), imply Unstop endorsement, or work around blocks/rate limits.
  2. Never fetch registration pages (`/competitions/*/register`), profiles (`/u/*`, `/p/*`, `/pf/*`, `/directory/user/*`), attachments (`/api/get-attachment/*`), or unpermitted `/api/*` paths. Check every URL against `Protego` (`robots.txt`) before any request, falling under `User-agent: *` with an honest `GetSwyddBot/...` header carrying `UNSTOP_CONTACT_EMAIL` at `<= 1 req/s`.
  3. On HTTP `403` or `429`, back off, automatically disable the source (`enabled=false`, record `last_error`), and require an explicit operator `enable-source` command (`ADR-030`) before resuming.
  4. Store only minimal factual fields (capped description snippet, title, company, location, stipend/salary, deadline, skill tags) labelled `"Source: Unstop"` with a direct `apply_url` back to Unstop.
- **Why:** Unstop's terms do not prohibit automated access, copying factual links, deep linking, or AI use on public listings, while `robots.txt` explicitly permits `/job/` and `/internship/`. Keeping fail-closed robots compliance, rate limiting, and `403`/`429` kill switches ensures zero abusive crawling even though `robots.txt` is a convention rather than a contract.
- **Alternatives rejected:** Treating Unstop identically to `LinkedIn`/`Naukri`/`Internshala` (needlessly blocks high-value Indian student listings when terms allow it); crawling competitions, registrations, or user directories; bypassing rate limits or masking the bot's identity.

---

## ADR-040 — Code-Enforced Per-Source Method Policy (`SourcePolicy.require`) (`2026-12-13`)

- **Date:** 2026-12-13
- **Decision:** Model allowed ingestion methods (`official_api`, `public_fetch`, `user_capture`, `manual_csv`), sharing modes (`full` | `minimal_facts` | `none`), terms metadata, and kill switches in a declarative source policy config (`P2-M1`) enforced in code via `SourcePolicy.require(source, method)` inside ingestion services and adapters. Explicitly block `internshala`, `naukri`, and `linkedin` (`allowed_methods: []`), failing closed with `PolicyViolationError` recorded in `pipeline_runs.stats_json` without halting healthy sibling sources.
- **Why:** Extends `ADR-004` and `ADR-026` by turning source terms rules in `docs/sources.md` from documentation into a non-bypassable runtime invariant across both automated ingestion and student capture.
- **Alternatives rejected:** Documentation-only compliance checks or ad-hoc boolean flags scattered across adapters.

---

## ADR-041 — Shared Fetched Listings vs. Private Student-Captured Listings (`2026-12-13`)

- **Date:** 2026-12-13
- **Decision:** Keep fetched Unstop postings (`origin="unstop_fetch"`, `visibility="shared"`) visible across eligible users as minimal factual cards labelled `"Source: Unstop"`, whereas student-captured postings (`origin="user_capture"`, `visibility="private"`, P2-M3) remain strictly **private to `owner_user_id` by default**. Private listings are excluded from cross-user queries and cross-user deduplication, never supersede shared rows (`ADR-023`), are included in `GET /api/v1/me/export`, and are deleted by `DELETE /api/v1/me`. Optional student-to-community sharing is deferred to a post-P2-M3 checkpoint decision.
- **Why:** Prevents unverified user-pasted text (or prompt-injection payloads inside arbitrary external job text) from polluting shared listings or leaking across student accounts under Phase 1/DPDP isolation rules.
- **Alternatives rejected:** Auto-publishing student-pasted URLs/text into the shared catalog or allowing private postings to supersede shared ATS records.

---

## ADR-042 — Updated Source Dedupe Priority (`unstop = 30`) (`2026-12-13`)

- **Date:** 2026-12-13
- **Decision:** Extend `SOURCE_PRIORITY` (`app/jobs/models.py`, `ADR-023` cross-source dedupe tie-breaking) to **`greenhouse: 40`, `lever: 35`, `unstop: 30`, `manual_csv: 25`, `adzuna: 10`**.
- **Why:** Direct employer ATS feeds (`greenhouse`, `lever`) remain the highest-authority primary postings and must outrank aggregators/boards when the same role matches on `canonical_key` (`ADR-023`). Structured public `unstop` listings (`30`) carry richer student-focused fields (location, stipend, deadline) than inconsistent hand-entered `manual_csv` rows (`25`) or snippet-truncated `adzuna` entries (`10`), while never overriding official company Greenhouse/Lever postings.
- **Alternatives rejected:** Ranking `unstop` above `greenhouse`/`lever` (risks overwriting canonical employer ATS data) or below `adzuna` (`10`, which would let Adzuna snippets displace richer Unstop student details).

---

## ADR-043 — Chrome MV3 Extension-First Submission Assist (Supersedes Sandboxed Server Worker) (`2026-12-13`)

- **Date:** 2026-12-13
- **Decision:** Supersede Section 4 (`Sandboxed HITL Browser Worker Architecture`) of [docs/phase2-extension-points.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/phase2-extension-points.md) for Phase 2 in favor of a user-triggered **Chrome Manifest V3 extension** (`P2-M5`) running inside the student's own browser (`activeTab` + `scripting`, no background crawling, no stored platform credentials, dedicated scoped/revocable `extension_tokens` instead of session cookies). Retain `AutomatedATSProvider` strictly as a narrow future option only for ATS portals whose official APIs/terms explicitly permit programmatic submission.
- **Why:** Avoids server-side Playwright containers holding third-party logins or hitting anti-bot walls, guarantees the server never touches Unstop registration/profile pages (`ADR-039`), and keeps every form fill strictly under explicit student click and visual review before the student submits.
- **Alternatives rejected:** Building an ephemeral server-side Playwright browser worker pool for ATS/Unstop forms in Phase 2.

---

## ADR-044 — Phase 2 Milestone Order, `gmail.send` Scope & P2-M4 ZDR/Paid-Tier Gate (`2026-12-13`)

- **Date:** 2026-12-13
- **Decision:**
  1. Execute Phase 2 in locked sequence: **`P2-M0` -> `P2-M1` (source policy/origin) -> `P2-M2` (Unstop fetcher, subject to P2-M0 Go/No-Go spike) -> `P2-M3` (private student capture) -> `P2-M4` (Apply Kit) -> `P2-M5` (MV3 Extension) -> `P2-M6` (optional Gmail send) -> `P2-M7` (Hardening & Release)**, with the core portfolio/demo flow complete after `P2-M4`.
  2. Enforce a **hard prerequisite gate before starting `P2-M4`**: Hero must confirm Groq **Zero Data Retention (ZDR)** is enabled and **`GEMINI_TIER=paid`** (or embeddings switched to an approved local model) before storing phone/address `application_answers`, keeping `ADR-009` intact.
  3. Restrict optional `P2-M6` Gmail sending strictly to the **`gmail.send`** OAuth scope (never read/modify scopes), running in Google "Testing" mode (`<100` users) for the demo, requiring per-email explicit approval with SHA-256 payload verification (`application_approval_logs`), encrypted token storage, daily caps, revoke support, and an `"Open in Gmail"` prefilled compose fallback.
- **Why:** Running Unstop ingestion (`P2-M2`) before student capture (`P2-M3`) ensures immediate real student inventory feeds the shared matching/apply pipeline while keeping privacy-sensitive `application_answers` strictly blocked until third-party zero-retention/paid-tier guarantees are confirmed.
- **Alternatives rejected:** Requesting broad Gmail read/modify scopes; collecting phone numbers and addresses before ZDR/paid-tier sign-off; building Phase 2 chat/GitHub/resume-tailoring features out of sequence.

---

## ADR-045 — Unstop: No Server-Side Fetch; Student-Side Capture Only (`2026-12-13`)

- **Date:** 2026-12-13
- **Amends:** `ADR-039`, `ADR-041`, and `ADR-044`
- **Decision:**
  1. **No server-side Unstop fetcher & no Unstop API requests:** Following the `P2-M0` spike (`NO_GO_JS_ONLY_REORDER_RECOMMENDED` — `/jobs/` and `/internships/` HTML pages are empty Angular `<app-root>` shells) and Hero's unauthenticated incognito browser inspection showing page data loads from `https://unstop.com/api/v2/public/competition/<id>?round_lang=1` (which falls under `Disallow: /api/*` because `robots.txt` allows only `/api/public/*`, **not** `/api/v2/public/*`), GetSwydd permanently eliminates server-side fetching (`public_fetch`) and API polling (`public_api`) for Unstop. Neither the backend server nor the browser extension may call or probe any Unstop API endpoint.
  2. **Source policy restriction (`P2-M1`):** Unstop's `source_policy` allows **`["user_capture"]` only**. Both `"public_fetch"` (reason: JS-only Angular shell) and `"public_api"` (reason: `/api/v2/public/` disallowed by `robots.txt` `Disallow: /api/*`) are explicitly listed as refused and verified by unit/integration tests. No shared `unstop_fetch` rows exist (`ADR-041` shared-Unstop path retired; Unstop opportunities enter strictly as private student-captured rows).
  3. **Extension rendered-DOM rule (`P2-M3` / `P2-M5`):** The Chrome MV3 extension reads **only** the rendered DOM of the page the student is currently viewing, strictly on explicit click, and makes **zero** background or extra HTTP requests to Unstop or any Unstop API.
  4. **Final Phase 2 milestone order:**
     - **`P2-M1`:** Source policy + `origin` / `source_label` fields
     - **`P2-M2`:** Student capture (paste text; private to student)
     - **`P2-M3`:** Extension 5a — `"Save to GetSwydd"` (rendered DOM on click)
     - **`P2-M4`:** Apply kit *(still gated on Hero confirmation of Groq ZDR + `GEMINI_TIER=paid` or approved local embeddings)*
     - **`P2-M5`:** Extension 5b/5c — Greenhouse/Lever and Unstop-apply-page autofill (student's browser only)
     - **`P2-M6`:** Gmail send with per-email approval *(optional)*
     - **`P2-M7`:** Hardening, accessibility/Lighthouse cleanup, and release
- **Why:** Strictly upholds Section 13 `robots.txt` compliance without headless-browser workarounds, avoids sending requests to disallowed `/api/v2/public/*` endpoints, and delivers Unstop/opportunity workflows safely through explicit student capture and rendered-DOM extension assist.
- **Alternatives rejected:** Running headless Playwright on the backend to execute Unstop's Angular app; probing or calling `/api/v2/public/*` despite `Disallow: /api/*`; having the extension query Unstop APIs directly.

---

## ADR-046 — P2-M1 Source Policy Design, `user_capture` Kind, Origin Model & UI Attribution (`2026-12-13`)

- **Date:** 2026-12-13
- **Amends / Implements:** `ADR-040` and `ADR-045`
- **Decision:**
  1. **Platform-keyed declarative policy (`backend/config/source_policy.json`, `app/jobs/policy.py`):** Store typed policy entries keyed by platform/source (`adzuna`, `greenhouse`, `lever`, `manual_csv`, `user_capture`, `unstop`, `internshala`, `naukri`, `linkedin`) with `allowed_methods`, `refused_methods` (reason map), declarative `sharing` (`full | minimal_facts | none`), `origin`, `default_source_label`, `terms_url`, `terms_reviewed_on`, and `kill_switch` (plus `SOURCE_POLICY_DISABLED_SOURCES` env overrides). Enforce `SourcePolicy.require(source, method)` in `JobIngestionService` and every `JobSource` adapter, raising `PolicyViolationError` (`403 SOURCE_POLICY_VIOLATION`) on unlisted sources, refused/unlisted methods, or active kill switches. Unstop allows **`["user_capture"]` only** and explicitly refuses `"public_fetch"` and `"public_api"`; `internshala`, `naukri`, and `linkedin` have `allowed_methods: []`.
  2. **Schema & `user_capture` kind (`0013_p2_m1_source_policy_origin`):** Extend `job_sources.kind` CHECK to include `'user_capture'` (one generic source row shared across platforms captured by students, with the origin platform recorded per row on `jobs.source_label`, rather than `'unstop'` since GetSwydd never fetches Unstop). Restrict `jobs.origin` strictly to **`'official_api' | 'user_capture' | 'manual_csv'`** (omitting `'unstop_fetch'`), and add nullable `jobs.source_label VARCHAR(120)` backfilled to `'Jobs by Adzuna'` for `adzuna` rows and `NULL` for Greenhouse/Lever/`manual_csv`.
  3. **Pipeline & stale-sweep safety:** `sync_configured_sources` / `retire_missing_sources` never retire `kind = 'user_capture'` rows; `JobIngestionService` (`ingest --source all` and daily cron) never resolves or constructs an adapter for `user_capture`; `deactivate_stale_for_source` enforces `Job.origin != 'user_capture'` at the SQL layer so captured listings expire solely via verified deadlines or user deletion.
  4. **Declarative sharing & minimal UI attribution:** The policy `sharing` field is declarative only in `P2-M1` (zero behavior change for `manual_csv`). Across card/detail/saved views (`SourceAttribution`), display `"Jobs by Adzuna"` (`https://www.adzuna.in`) and non-official `user_capture` labels (`"Source: Unstop"`, `"Added by you"`) without adding Greenhouse, Lever, or manual labels onto existing cards.
- **Why:** Separates platform-level compliance rules (`unstop`, `internshala`, `linkedin`, `naukri`) from DB source rows (`user_capture`), protects student-captured data from automated sweep pipelines, and preserves calm UI density without visual noise.
- **Alternatives rejected:** Creating `job_sources.kind='unstop'` and `origin='unstop_fetch'` (implies server fetching); adding `'Greenhouse'`/`'Lever'` badges onto every card; enforcing sharing rules prematurely on existing `manual_csv` rows.

---

## ADR-047 — P2-M2 Student Capture Privacy Model, Groq 20K Allocation, `user_provided` Deadlines & Optional Sharing Future Boundary (`2026-12-14`)

- **Date:** 2026-12-14
- **Amends / Extends:** `ADR-023`, `ADR-027`, `ADR-032`, `ADR-033`, `ADR-035`, `ADR-045`, `ADR-046`
- **Decision:**
  1. **Strict Private Visibility & Single `visible_jobs_filter` Scoping (`0014_p2_m2_student_capture`):**
     - All `user_capture` openings enter `jobs` with `visibility = 'private'` and `owner_user_id = <student_id>` under the single `user_capture` `job_sources` row, enforced by `ck_jobs_visibility` (`'shared' | 'private'`) and `ck_jobs_private_owner` (`visibility <> 'private' OR owner_user_id IS NOT NULL`).
     - Every job query path (matching candidate loading, feed, detail, saved/applied status, export, search/dedupe, URL verification, and notification matching) MUST pass through [visible_jobs_filter](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/db/repositories/job_scope.py) (`visibility = 'shared' OR (visibility = 'private' AND owner_user_id = :user_id)`, or `visibility = 'shared'` when `user_id IS NULL`).
     - Deduplication (`find_shared_duplicate` / `find_owner_private_duplicate`) restricts cross-user deduplication strictly to active `visibility = 'shared'` rows so private rows never reveal other users' openings and never supersede or deactivate shared listings. Duplicate submission against the same owner's active private row returns a friendly `"You already added this opening."` response (`duplicate_kind="private"`) with the existing `job_id` instead of raising a DB conflict error. Matching an active shared listing returns `"This opening is already in GetSwydd."` (`duplicate_kind="shared"`).
  2. **Zero Link Fetching, Platform Job-Page Gate & Scrubbed Capture Extraction:**
     - GetSwydd never fetches pasted links server-side. Optional `apply_url` is strictly validated for HTTP/HTTPS, length, absence of credentials, and SSRF protection (blocking `localhost`, `.local`, private/loopback/reserved/link-local IPs) and stored nullable (`jobs.apply_url NULL`).
     - Known blocked platforms (`internshala`, `naukri`, `linkedin`) are rejected strictly on `apply_url` host and ONLY for job-posting URL shapes inside pasted text (`linkedin.com/jobs/`, `internshala.com/internship/` or `/job/`, `naukri.com/job-listings`); incidental company social links inside pasted descriptions do not trigger false refusals.
     - Preview (`30/day` tracked in `audit_events` with `event = 'capture_preview'` — storing zero pasted text) runs SSRF/policy validation, HTML-to-plain-text normalization, contact/phone scrubbing, deterministic extraction, and single-shot untrusted-delimiter LLM extraction (`capture_extract_v1.py`). Confirm (`10/day` saved limit) re-validates student-edited fields and persists without a second chat LLM extraction call.
  3. **Groq 20,000 TPD Allocation Within Shared Free-Tier Budget (`200,000 TPD`):**
     - Dedicated capture ceiling: **`CAPTURE_DAILY_LLM_TOKENS = 20_000`** (`10%` of the `200K TPD` Groq free ceiling, checked over a rolling 24h window for `purpose = 'capture_extract'`). Full free-tier split:
       - M3 Resume Parsing: `~25,000 TPD`
       - M6 Job Enrichment (`JOB_ENRICH_MAX_LLM_TOKENS_PER_RUN`): `50,000 TPD`
       - M7 Match Re-ranking (`MATCH_RERANK_TOP_N=10`): `~95,000 TPD`
       - **P2-M2 Student Capture (`CAPTURE_DAILY_LLM_TOKENS`): `20,000 TPD`**
       - Operational Safety Buffer: `>= 10,000 TPD` (`25K + 50K + 95K + 20K + 10K = 200K TPD`)
     - On Groq Developer Tier (`250K TPM / 1,000 RPM` and `$0.075/$0.30` per 1M `gpt-oss-20b` tokens), `CAPTURE_DAILY_LLM_TOKENS` can be scaled alongside `JOB_ENRICH_MAX_LLM_TOKENS_PER_RUN` without starving background ingestion or rerank budgets.
  4. **Embeddings Privacy Context & `ADR-035` Unembedded Feed Visibility:**
     - Pasted job-posting text is scrubbed third-party opportunity content (containing no student PII), so when embeddings are enabled (`GEMINI_TIER=paid`, or owner-dev mode under `ADR-033`), captured jobs are embedded under `JOB_PUBLIC_PRIVACY_CTX`.
     - Regardless of whether an embedding exists (`GEMINI_TIER=free`, rate limit, or immediate synchronous confirm-and-score), **`origin == 'user_capture'` rows MUST NOT be hidden or isolated by `ADR-035`**: `match_service.py` bypasses `unembedded_isolated_count` isolation for `user_capture` openings so the owner immediately sees deterministic + preference-scored cards in their feed and `/jobs/[id]`.
  5. **Trusted `user_provided` Deadlines & Notification Policy (`ADR-027` / `ADR-036`):**
     - Confirming a student-reviewed deadline sets `deadline_source = 'user_provided'` (added to `ck_jobs_deadline_source`). `rules.py` treats `user_provided` as high-confidence for `deadline_reminder` and `daily_digest` alerts, and `job_ingestion_service.py` enforces verified-deadline expiry (`deactivate_expired_captured_jobs`) even though stale sweeps never deactivate `user_capture`.
     - `new_strong_match` alerts and emails strictly skip `origin == 'user_capture'` / `visibility == 'private'` rows so adding one's own opening never alerts the owner as a brand-new discovery.
  6. **Decision-Only Future Boundary — Optional Sharing Later:**
     - No `shared_by_user_id` or community moderation workflow is built in P2-M2. If optional sharing is added later, only listings from explicitly permitted origins (`origin != 'user_capture'` or `policy.sharing != 'none'`, stripped to minimal factual metadata + link without third-party copywritten JD prose) may opt into community review.
- **Why:** Keeps student-captured opportunities completely isolated per user without breaking existing matching, reminders, or Groq quotas, while cleanly preserving zero server scraping.
- **Alternatives rejected:** Storing captured postings in a separate table (would duplicate matching/status/notification pipelines); auto-publishing user-pasted text to shared feeds; hitting `capture_extract` a second time on confirm; isolating unembedded captured jobs out of the owner's feed on `GEMINI_TIER=free`.

---

## ADR-048 — P2-M3 Chrome MV3 Extension Framework (`WXT`), Scoped `extension_tokens`, Pinned Dev ID & Exact Origin/CSRF Boundary (`2026-12-14`)

- **Date:** 2026-12-14
- **Extends / Relates to:** `ADR-005`, `ADR-043`, `ADR-045`, `ADR-046`, `ADR-047`
- **Decision:**
  1. **Extension Framework (`WXT 0.21.5` + React + TypeScript):** Build the Chrome MV3 extension in `extension/` using `wxt@0.21.5` and `@wxt-dev/module-react` (strictly excluding `plasmo@0.90.5` due to stalled npm release cadence and plain JS boilerplate lacking type checking and `fakeBrowser` tooling).
  2. **Minimal Permissions & Strict Pre-Send Two-Step Scan:**
     - `manifest.json` requests **only** `["activeTab", "scripting", "storage"]`, with **zero `host_permissions`**, **zero persistent `content_scripts`**, zero `"tabs"` permission, and strict CSP (`script-src 'self'; object-src 'self'`; zero `eval`/remote scripts).
     - Clicking **"Scan this page"** injects a self-contained read-only DOM extractor (`readTabDomSelfContained`) strictly on demand via `chrome.scripting.executeScript`, preferring `window.getSelection()` (`>= 20` chars) then `<main>`/`article`/`[role='main']`/`body.innerText`, capped at `15,000` chars. **Zero network requests fire on scan**; the popup shows site domain, capture source, character count, and a plain-text excerpt before a separate **"Send for preview"** button calls the backend. Refused sites (`internshala`, `naukri`, `linkedin`, `chrome://`) are blocked locally before any script injection.
  3. **Server URL Hardening (Localhost-Only Dev vs Locked Prod):**
     - Dev builds allow overriding the API URL **strictly** to `http(s)://localhost:<port>` or `http(s)://127.0.0.1:<port>` (rejecting arbitrary `https://` or LAN/private IPs to prevent token phishing).
     - Production builds (`VITE_EXTENSION_BUILD_TARGET=production`) hide the server URL field and lock `apiBaseUrl` / `appBaseUrl` at build time to official `HTTPS` origins (`VITE_GETSWYDD_API_URL`, `VITE_GETSWYDD_APP_URL`).
  4. **Dedicated Scoped Auth (`extension_tokens`, `0015_p2_m3_extension_tokens`) & Zero Overlap with Session Cookies:**
     - Store `SHA-256` token hashes (`gsw_ext_...` prefix, `capture:write` scope only, `90d` TTL, max `5` active tokens per user, `last_used_at`, instant `revoked_at`) in `extension_tokens`. Plaintext tokens live **only** in `chrome.storage.local` on the browser side.
     - Dedicated routes under `/api/v1/extension/captures/*` (`status`, `preview`, confirm) authenticate strictly via `Authorization: Bearer <token>` (`get_extension_capture_auth`, completely ignoring cookies, with bookmark `auto_save` forced `False` to stay within `capture:write` scope). All web routes (`/api/v1/captures/*`, `/api/v1/extension-tokens/*`, `/api/v1/matches`, `/api/v1/jobs/*`, `/api/v1/me/*`) accept session cookies only and reject extension Bearer tokens with `401`.
  5. **Pinned Dev ID & Exact Origin Allowlist (`EXTENSION_ALLOWED_ORIGINS`) + `ADR-005` CSRF:**
     - Dev/local unpacked builds pin a deterministic non-secret SPKI `"key"` in `extension/wxt.config.ts` (`lihlbakgodeimfinabijgafiidaiafgl`), omitted when packaging for Chrome Web Store (`GETSWYDD_CHROME_WEBSTORE_BUILD=true`) where Chrome assigns the production store ID.
     - `Settings.extension_allowed_origins` enforces **exact `chrome-extension://<32-char-id>` allowlist matching** (zero wildcards): defaulting outside production only to the pinned dev extension origin and failing closed (`[]`) in production until `EXTENSION_ALLOWED_ORIGINS` is configured.
     - Extension `fetch()` sets `credentials: "omit"`, `Authorization: Bearer ...`, and `X-Requested-With: GetSwydd`. `require_extension_csrf_and_origin` validates `X-Requested-With` and rejects web `http(s)://` origins (`403 EXTENSION_ORIGIN_REJECTED`), while `require_csrf` on web cookie routes rejects `chrome-extension://` origins (`403 CSRF_ORIGIN_REJECTED`).
- **Why:** Prevents token exfiltration via phishing server URLs or cross-origin cookie abuse, gives students an explicit preview of local text before network transmission, and ensures the Chrome extension never scrapes or contacts third-party listing backends.
- **Alternatives rejected:** Reusing session cookies in the extension; allowing arbitrary `https://` backend URLs in popup settings; wildcard `chrome-extension://*` regex CORS allowlisting; adding bookmark toggles in extension preview without separate saved-status scope.

---

## ADR-049 — Free-Tier `ADR-044` Gate Resolution: Groq ZDR + Local `BAAI/bge-small-en-v1.5` (`384`-d) & Apply Kit Security (`2026-12-15`)

- **Date:** 2026-12-15
- **Amends:** `ADR-002`, `ADR-009`, `ADR-033`, `ADR-034`, and `ADR-044`
- **Decision:**
  1. **Local CPU ONNX Embeddings (`fastembed==0.10.0`, `BAAI/bge-small-en-v1.5` `384`-d, MIT):** Replace `gemini-embedding-001` (`1536`-d) with `BAAI/bge-small-en-v1.5` pinned to Hugging Face SHA `aa8f8b060edb00e03bfdd08813a2949946c8ba55` (`job_embed_text_max_chars = 1_800`, explicit query prefix `"Represent this sentence for searching relevant passages: "` for `RETRIEVAL_QUERY` and raw text for `RETRIEVAL_DOCUMENT`). Selected over `nomic-ai/nomic-embed-text-v1.5-Q` (`768`-d, Apache-2.0) after P2-M4a benchmarks showed `144/144 (100.0%)` LOPO agreement with higher margin (`90.99` blended / `95.64` deterministic), `2.58x` faster CPU encode speed (`50.27 ms/job`), and `64.29 MB` disk footprint (`2.05x` smaller). Recalibrate semantic scoring bounds to **`MATCH_SEMANTIC_FLOOR=0.45`**, **`MATCH_SEMANTIC_CEIL=0.80`** via 3-fold LOPO CV.
  2. **Lossless Vector Migration (`0016_p2_m4_local_embedding_dim`):** Archive `1536`-d Gemini vectors & metadata in non-indexed `embedding_legacy_1536` / `embedding_legacy_*` columns while migrating active `jobs.embedding` & `profiles.embedding` (`USING hnsw (embedding vector_cosine_ops)`) to `Vector(384)`. Rolling back `0016 -> 0015` restores archived `1536`-d vectors without Gemini API calls. Remove `GEMINI_TIER=free` privacy skip on local profile embeddings since zero data leaves the server.
  3. **Partial Gate Clearance with Groq ZDR ON (Free `GEMINI_TIER=free` Retained):**
     - **Unblocked:** With Hero's confirmation that Groq Zero Data Retention (ZDR) is enabled organization-wide and embeddings moved locally (`$0`), **`P2-M4b`** (encrypted `application_answers`, deterministic checklist + copy buttons, `"Mark as applied"`, append-only HMAC approval logs) and **`P2-M4c`** (optional on-demand cached Groq free-text answer drafts) are unblocked on `GEMINI_TIER=free`.
     - **Still Blocked on `GEMINI_TIER=free`:** Scanned-PDF multimodal fallback (`GeminiMultimodalExtractor`, stays fail-closed `RESUME_SCANNED_NEEDS_OCR` unless local OCR is added later) and Gemini chat outage fallback (`LLM_FALLBACK_PROVIDER=gemini` must keep failing closed on real non-owner user data via `assert_gemini_privacy_allowed`). DPDP-forbidden personal fields (`DOB`, `gender`, `religion`, `caste`, `marital_status`, `nationality`, `photo`, `parents`, government IDs) remain strictly prohibited across `application_answers` and all prompts.
  4. **Strict `P2-M4b` / `P2-M4c` Safeguards:**
     - **Condition a (`P2-M4c`):** AI-draft prompts MUST build solely from a non-PII allowlist (`build_profile_text()`, confirmed skills/projects/education, `<UNTRUSTED_JOB_POSTING>` facts) and include a regression test failing if any `application_answers` field or PII reaches any LLM or embedding call.
     - **Condition b (`P2-M4b`/`M4c`):** Custom Q&A templates (`custom_answers_encrypted`) and saved drafts are **never sent to any LLM or embedding model**. Sensitive fields (`phone`, `mailing_address`, `custom_answers`) use `AES-256-GCM` authenticated encryption (`v1:<b64>`, per-user/field AAD) via `APPLICATION_DATA_ENCRYPTION_KEY` (with previous-key rotation support and graceful re-entry on key loss).
     - **Condition c & d (`P2-M4c` budget):** Reserve `15,000 TPD` (`5` drafts/user/day, on-demand + cached) within Groq's `200K TPD` free tier (`25K` Resume + `45K` Enrich + `80K` Rerank + `20K` Capture + `15K` Apply Kit + `>= 15K` Safety Buffer), verified against observed per-call token telemetry (`~2,187` enrich / `~1,146` rerank tok/call) so individual explanation quality and `ADR-033` headroom are preserved.
     - **Approval Log Integrity (`0017`):** `application_approval_logs` records `event_type` (`manual_applied_confirmation` / `manual_applied_undone`), computes **`payload_hmac_sha256`** (`HMAC-SHA256`, never plain SHA-256, when digests cover sensitive fields), enforces a DB-level `BEFORE UPDATE OR DELETE` append-only trigger allowing erasure cascades on `DELETE /api/v1/me` / `DELETE FROM users`, and implements Undo by inserting a new `'manual_applied_undone'` event without mutating history.
- **Why:** Unblocks the full student Apply Kit cleanly on a `$0` API budget while maintaining strict privacy boundaries between sensitive portal inputs, external LLM calls, and free-tier Gemini.
- **Alternatives rejected:** Maintaining `GEMINI_TIER=paid` exclusively for embeddings; keeping unquantized FP32 or slower `768`-d Nomic weights as default; allowing Gemini outage fallback or custom Q&A text inside LLM prompts; storing plain SHA-256 digests or mutable approval rows.

---

## ADR-050: P2-M5 Chrome MV3 Extension Autofill Host Restrictions, Zero-PII Hybrid Field Matching & HITL Review

- **Status:** Accepted (`2026-12-15`)
- **Date:** 2026-12-15
- **Extends:** `ADR-048` and `ADR-049`
- **Decision:**
  1. **Strict Supported Host Policy (No Generic Arbitrary-Site Filling):** Restrict `Scan & Fill` strictly to **Greenhouse** (`boards.greenhouse.io`, `job-boards.greenhouse.io`, `boards.eu.greenhouse.io`, `job-boards.eu.greenhouse.io`, plus detected verified `#grnhse_iframe` embeds), **Lever** (`jobs.lever.co`, `jobs.eu.lever.co`), and **Unstop** (`unstop.com`/`www.unstop.com` `/jobs/*`, `/internships/*`, `/competitions/*` rendered DOM only — zero Unstop API calls), plus `127.0.0.1` / `localhost` **exclusively in non-production builds/environments**. Generic arbitrary `https://` portals and all refused scraping targets (`linkedin`, `naukri`, `internshala`) remain blocked on both extension and backend. Extension `manifest.json` stays minimal (`activeTab`, `scripting`, `storage`, zero `host_permissions`, zero persistent `content_scripts`); inaccessible cross-origin frames remain manual-only.
  2. **Least-Privilege Extension Scopes & Expiry (`0018_p2_m5_extension_apply`):** New extension tokens default strictly to `["capture:write"]` (`90`-day expiry). Applying requires explicit student opt-in for `apply:read` (non-PII resolve, volatile RAM Apply Kit payload, zero-PII semantic matching) and `apply:confirm` (HITL submission confirmation), defaulting Apply Kit tokens to `30`-day expiry (optional `90`-day). Preserve immediate revocation, `max_active_tokens = 5`, `credentials: "omit"`, strict Origin + `X-Requested-With` header verification, and `Cache-Control: no-store`.
  3. **Job-Must-Exist Confirmation Gate:** `POST /api/v1/extension/apply-kit/confirm-submitted` strictly requires a pre-existing `visible_jobs_filter(user_id)` `job_id` (returning `404 JOB_NOT_SAVED_REQUIRED` otherwise) and **never auto-creates job rows**. If the opening isn't tracked yet, the popup prompts the student to save it first via Step 5a capture.
  4. **Deterministic-First + Zero-PII Layer 3 Semantic Field Matcher:**
     - **Layers 1–2 (`0` LLM tokens, browser-local):** Site adapters (`Greenhouse`, `Lever`, `Unstop`) and HTML `autocomplete` / accessible-label regexes run inside the extension before any network call. DPDP-forbidden personal prompts (`DOB`, `gender`, `caste`, `religion`, `Aadhaar`, `PAN`, `passport`, `photo`), unstored third-party/compensation prompts (`Expected CTC`, referrer/supervisor contact), file inputs, hidden/honeypot controls, and adversarial prompt-injection text are blocked as `manual_only`.
     - **Layer 3 (Zero-PII Escalation):** Unmatched fields escalate ONLY sanitized form metadata (`field_id`, `<UNTRUSTED_FORM_FIELD>` label/context/placeholder, `input_type`, `tag_name`, `options`) + non-PII allowlisted key metadata (`key`, `label`, `description`, `custom_answers.question_label` ONLY) to Groq `openai/gpt-oss-20b` (primary, confirmed ZDR enabled, `disable_fallback=True` blocking `GEMINI_TIER=free`) or optional local `BAAI/bge-small-en-v1.5` (`apply_semantic_match_provider="local"`, zero external egress). **Decrypted student values (`full_name`, `email`, `phone`, `mailing_address`, URLs, CGPA, `custom_answers.answer_text`, resume text) NEVER leave the backend to any AI model.** AI cannot invent answers (`P2-M4c` stays deferred).
  5. **15,000-Token Atomic Pool & Mandatory Human Approval:** Layer 3 Groq classification enforces the shared `15,000 TPD` `groq:apply_match` + `groq` pool reservation atomically via `PostgresDailyBudgetStore` (`llm_daily_budgets` + `llm_budget_reservations` in `0018`). Every AI-suggested field forces `requires_review=True` and starts **unapproved (`approved=false`)**; sensitive (`phone`, `mailing_address`), legal/work-auth/relocation, and `custom_qa:*` answers always require explicit approval before DOM injection. The extension **never clicks Submit or invokes `.submit()` / `.requestSubmit()`**; submission stays human-executed on the employer page followed by explicit `Confirm I submitted` writing `extension_autofill_confirmed` to `application_approval_logs`.
- **Why:** Prevents accidental PII exfiltration or unreviewed wrong-field fills across complex ATS forms while preserving strict browser least-privilege (`activeTab`), `$0` free-tier economics, and full auditability.
- **Alternatives rejected:** Enabling generic arbitrary-site autofill or `host_permissions`; sending student PII into classifier prompts; auto-creating job rows on confirm; auto-checking AI suggestions or auto-submitting employer forms.

---

## ADR-051: P2-M6 Split Gmail Draft Prepare (`P2-M6a`), Verified Attachment HMAC & Deferred OAuth Send (`P2-M6b`)

- **Status:** Accepted (`2026-12-16`)
- **Date:** 2026-12-16
- **Extends:** `ADR-049` and `ADR-050`
- **Decision:**
  1. **Two-Phase Split (`P2-M6a` then `P2-M6b`) & Default Feature Flag Off:** `ENABLE_GMAIL_SEND` defaults to **`false`**. **P2-M6a** ships deterministic zero-LLM / zero-OAuth draft preparation, `"Open in Gmail"` (`https://mail.google.com/mail/?view=cm&fs=1&...`, bounded by `gmail_compose_max_url_chars = 1800` with explicit truncation note), cross-job recipient cooldown checks, verified attachment content hashing, and HITL approval logging. **P2-M6b** (Google OAuth `gmail.send` connect, row-locked token refresh, revoke-first cleanup, actual API transmission) stays completely separate behind Hero's explicit approval of `P2-M6a`.
  2. **Distinct Approval vs Send Events (`0019_p2_m6a_gmail_drafts`):** Widen `ck_app_approval_logs_event_type` to include `'gmail_send_approved'`, `'gmail_send_succeeded'`, and `'gmail_send_failed'`. `'gmail_send_approved'` strictly records that the student inspected and approved the exact frozen draft payload (`dispatch.status = 'approved'`, `application.status = 'approved'`); it **never** marks an application `'submitted'` or `user_job_status = 'applied'`.
  3. **Ambiguous Failure / No Auto-Retry Table Design (`application_email_dispatches`):** Model `status IN ('prepared', 'approved', 'sending', 'sent', 'failed', 'unknown')` so `P2-M6b` can lock the dispatch row and mark `'sending'` **before** issuing the Google API request, never auto-retry on network timeout, and direct the user to verify their Gmail `Sent` folder on `'unknown'`.
  4. **Opt-In Attachment Binding (Default OFF):** Resume attachment (`attach_resume`) defaults strictly to **`false`** per draft. When opted in, the backend reads live binary bytes via `StorageBackend`, sanitizes the filename (`sanitize_filename` + ASCII/CRLF header cleanup), surfaces filename + size + SHA-256 preview in UI, and binds `(attachment_resume_id, attachment_filename, attachment_sha256, attachment_size_bytes)` into `payload_hmac_sha256` alongside normalized `recipient_email`, `subject`, `body_text`, and consent version (`409 PAYLOAD_DRIFT` on any mismatch or disk byte swap).
  5. **Unverified Recipient Warning & Cross-Job Cooldown:** Because most student applications use ATS forms, manually typed recipient emails show a persistent warning (`recipient_unverified=True`, plus domain mismatch vs `apply_url` host) and require explicit review acknowledgement. Querying `application_email_dispatches` across the user's other jobs within `gmail_same_recipient_cooldown_days = 14` warns (`policy="warn"`) or blocks (`policy="block"`, `409 SAME_RECIPIENT_COOLDOWN`).
  6. **M6b OAuth & M7 Readiness Requirements Recorded Up Front:** `P2-M6b` will serialize token refresh under a DB row lock (`SELECT ... FOR UPDATE`), delete local encrypted OAuth tokens even if Google's revoke endpoint errors, and add Google OAuth verification (authorized domain, `/privacy` page `gmail.send` disclosure, OAuth consent screen review) to the `P2-M7` production hardening checklist.
- **Why:** Allows students to review/customize application emails and launch Gmail safely right away on zero OAuth overhead while establishing cryptographic payload integrity, attachment verification, and schema readiness before live Gmail API sending.
- **Alternatives rejected:** Defaulting resume attachment ON; treating `'gmail_send_approved'` as applied/sent; omitting attachment content hash from HMAC; auto-retrying ambiguous Google API timeouts.

---

## ADR-052: P2-M7 Security Hardening, Extension Pairing, Shorter TTLs & Honest Demo/Hosted Boundary (`2026-12-16`)

- **Status:** Accepted (`2026-12-16`)
- **Date:** 2026-12-16
- **Amends:** `ADR-048` and `ADR-050`
- **Decision:**
  1. **One-Time Extension Pairing Flow & Shorter Token TTLs (`0020_p2_m7_extension_pairing`):** Mint single-use `8`-character unambiguous alphanumeric pairing codes (`5`-minute TTL, stored only as `SHA-256` hash in `extension_pairing_codes`, strict `5`-attempt limit + lockout/invalidation) in Settings and exchange once via `POST /api/v1/extension/pair/exchange` under `EXTENSION_ALLOWED_ORIGINS` + `X-Requested-With: GetSwydd`. Keep manual token paste only as a collapsed fallback. Shorten default token expiry to **`14` days** (`extension_token_days = 14`) for `capture:write` and **`7` days strictly** (`extension_apply_token_days = 7`, removing the `30d`/`90d` Apply Kit option) for `apply:read`/`apply:confirm`.
  2. **Automatic Extension Token Revocation on Password Change/Reset:** Password reset (`AuthService.reset_password`) revokes **all active extension tokens** owned by `user_id` alongside all refresh tokens in the same DB transaction.
  3. **Targeted Rejection-Reason Links:** `capture_reasons.py` emits `filter_rejection_action` (`"preferences" | "profile" | "none"`) so UI renders `"Update preferences"` only when preference changes can fix the mismatch (hiding it for `deadline_passed`, `inactive_job`, `user_status_applied`, `user_status_dismissed`, `not_india_eligible`) and links `no_confirmed_profile` directly to `/profile`.
  4. **Production Extension Check & Deferred Hosted CSP Nonces:** Add an automated production build validator confirming `https://` API/app URLs, zero `localhost`, zero wildcards, and exact `chrome-extension://<32-char-[a-p]-id>` `EXTENSION_ALLOWED_ORIGINS` (using placeholder `https://app.example.com` / `https://api.example.com` rather than inventing real domains). Defer per-request CSP nonces (`'unsafe-inline'` in `next.config.ts`) to the hosted public-launch checklist so `/` stays statically prerendered in demo builds.
  5. **Demo-Ready vs Public-Launch-Ready Boundary:** `P2-M7` delivers a **Demo-Ready** local/portfolio build cleanly within `$0` free-tier limits (`~7–8 active users/day` under Groq `200K TPD` + local `BAAI/bge-small-en-v1.5`), while **Public-Launch-Ready** stays gated on custom domain, hosted API/worker, real SMTP (`SPF/DKIM/DMARC`), paid Groq tier above `~7–8` daily users, CSP nonces, and (only if `P2-M6b` is ever unparked) Google OAuth consent verification.
- **Why:** Tightens extension credential exposure windows (`14d`/`7d` + password-reset revocation + pairing lockout), eliminates misleading `"Update preferences"` links and landing accessibility defects, and guarantees every marketing, doc, and demo claim reflects shipped Phase 2 behavior truthfully.
- **Alternatives rejected:** Keeping `90d`/`30d` Apply Kit tokens or copy-paste-only onboarding; keeping `'Update preferences'` on expired/non-India jobs; forcing dynamic SSR CSP nonces before hosted domain deployment.

---

## ADR-053: Natural-Language Job Search, `QUERY_ANON_PRIVACY_CTX` & Saved-Search Alerts (`2026-12-18`)

- **Status:** Accepted (`2026-12-18`, Hackathon Task R1)
- **Date:** 2026-12-18
- **Amends / Extends:** `ADR-033`, `ADR-036`, `ADR-049`
- **Decision:**
  1. **Deterministic-First NL Query Parser (`app/search/parser.py`):** Parse queries deterministically first using `data/skills_taxonomy.json`, `app/core/locations.py` (`CITY_ALIASES`, `INDIAN_HUB_TO_CITY`), opportunity type (`internship` vs `job`), INR monthly stipend / annual LPA bounds, and remote/WFH tokens, returning `ParsedQuery` with per-field confidence and `unresolved_spans`.
  2. **Anonymous-Only LLM Fallback (`QUERY_ANON_PRIVACY_CTX`):** Call an LLM **only** when non-empty `unresolved_spans` remain. Dedicated context `QUERY_ANON_PRIVACY_CTX` (`is_real_user_data=False`, `is_anonymous_query=True`, `purpose="nl_search_query_anon"`) is the **only** context permitted to use free-tier Gemini (`GEMINI_TIER=free`) on live traffic (`assert_gemini_privacy_allowed`). Requests under `QUERY_ANON_PRIVACY_CTX` MUST contain strictly PII-scrubbed query text (`mask_sensitive_ids` + email/phone/URL/@handle/intro scrubbing) — zero user IDs, zero profiles, zero resume text, and zero stored preferences. Responses require strict Pydantic JSON validation, are cached in-memory by normalized query SHA-256 hash, enforce a daily token cap (`search_parse_daily_llm_tokens = 20_000`), and degrade gracefully to deterministic fields with an unresolved-spans note on LLM failure. Every profile, resume, match-rerank, or Apply Kit path continues using Groq ZDR with zero Gemini free-tier fallback (`ADR-049` unchanged).
  3. **Preference Override & Sub-3s Ranking (`app/search/engine.py`):** `POST /api/v1/search/parse` returns editable filter chips; `POST /api/v1/search` executes filtered queries scoped strictly by `visible_jobs_filter(user_id)`. Search filters explicitly override stored `preferences` for that query (`overrides_preferences=True` with visible UI notice). Ranking computes Postgres pgvector cosine similarity in SQL against precomputed `384`-d `BAAI/bge-small-en-v1.5` job/profile embeddings + `matching/scoring.py` skill overlap and deterministic reasons (`build_deterministic_reasons`), tie-breaking on deterministic query relevance (`skills`, `keywords`, `location`/`remote`), with **zero** LLM calls at search time to hold `p95 < 3.0s`.
  4. **Saved Searches & Pipeline Alerts (`0021_hw_r1_saved_searches`):** Persist up to `10` saved searches per user in `saved_searches` (exported via `GET /api/v1/me/export` and deleted cleanly via `DELETE /api/v1/me`). Daily pipeline Stage 4b scans active saved searches against jobs with `first_seen_at > last_run_at`, emitting `saved_search_match` notifications (widening `ck_notifications_kind`) keyed by `dedupe_key = "saved_search:<search_id>:job:<job_id>:<channel>"`, honoring quiet hours and daily caps.
  5. **Isolated Search `i18n` Dictionary:** Keep all search & saved-search UI strings in `frontend/src/lib/i18n/search-strings.ts` with complete standalone/parameterized strings (no concatenated fragments) so Telugu/Hindi translation packs can swap in cleanly.
- **Why:** Achieves fast (`p95 < 3s`) personalized search over `500+` jobs with zero search-time LLM latency, handles messy Indian student queries cleanly without weakening the `ADR-033`/`ADR-049` profile PII fence, and keeps alert delivery idempotent.
- **Alternatives rejected:** Running Groq/Gemini on every search query; mutating user `preferences` on search; passing profile context into free-tier Gemini; assembling translated sentences from split fragments.

---

## ADR-054: Evidence-Grounded Tailored Resumes & Cover Letters (Method A–H, Reversing Earlier "No Tailoring" Rule) (`2026-12-19`)

- **Status:** Accepted (`2026-12-19`, Hackathon Task R2)
- **Date:** 2026-12-19
- **Reverses / Extends:** Earlier "no resume tailoring / no cover letters" policy (`ADR-043`, `P2-M4c` deferral note, `ADR-052`); extends `ADR-033` and `ADR-049`.
- **Decision:**
  1. **Strict Grounding Architecture ("Model Proposes, Code Verifies"):** Reverse the Phase 1/Phase 2 "no tailoring" restriction exclusively behind a deterministic verification firewall (`app/tailoring/`):
     - **Atomic Facts (`facts.py`):** Split ONLY confirmed `Profile` / `ProfileSkill` (`user_confirmed=True`) items (`skills`, `projects`, `experience` bullets, `education`, `certifications`, `achievements`, `summary`) into stable IDs (`skill:*`, `proj:*`, `exp:*`, `edu:*`, etc.) with stored resume evidence snippets. Candidate identity/contact fields (`full_name`, `email`, `phone`, `location`, `links`) are kept strictly out of `AtomicFactSet` and inserted deterministically by code after generation.
     - **Deterministic ATS Keyword Proxy (`ats_score.py`):** Score candidate document vs job `required_skills` (weight `2`) and `preferred_skills` (weight `1`) deterministically using canonical `skills_taxonomy.json` alias matching. Explicitly label the metric as a **keyword proxy** (not a real commercial ATS parser), and never tune weights or add artificial bonuses to inflate scores.
     - **Zero-PII Groq ZDR Prompt (`tailoring_v1.py`):** Wrap sanitized job keywords/role cues inside `<UNTRUSTED_JOB_POSTING>` and send ONLY selected confirmed fact texts + stable IDs (omitting candidate name, email, phone, address, and links). Run strictly via **Groq with ZDR (`disable_fallback=True`, blocking `GEMINI_TIER=free`)**, enforcing `tailoring_daily_llm_tokens = 20_000` (`groq:tailor` + `groq` pool via `PostgresDailyBudgetStore`) and a per-user daily cap (`tailoring_user_daily_limit = 10`). On budget exhaustion or Groq error, degrade cleanly to deterministic verbatim fact assembly (`used_fallback=True`).
     - **Deterministic Verifier (`verifier.py` -> `verify_line`):** Require non-empty valid `fact_ids` owned by `user_id`; require every taxonomy skill/alias token, number, percentage, year, date, and non-allowlisted proper name in the line to appear in the cited facts; block ungrounded strong claim verbs (`led`, `managed`, `architected`, `owned`, `spearheaded`, `pioneered`, `directed`, `orchestrated`, or numeric `increased/reduced/improved/boosted ... by X%`) unless literally present in the cited facts. Allow **at most one retry** with violation feedback; any line still failing is recorded in `blocked_lines` with reason codes and replaced with the original fact text verbatim (or dropped if already emitted).
     - **Templated Cover Letter Framing:** Greeting (`Dear <Company> Hiring Team,`), target role header, and signature (`Sincerely, <full_name> + contact`) are templated deterministically in code after generation; every cover letter body sentence passes the identical `{text, fact_ids}` + `verify_line` firewall.
  2. **Persistence, Caching & Privacy Rights (`0022_hw_r2_tailored_documents`):** Persist per-`(user_id, job_id, profile_hash, job_hash, prompt_version)` outputs in `tailored_documents` (resume lines, cover letter lines, blocked lines + reasons, facts snapshot, `ats_before`, `ats_after`, matched/missing keyword arrays, model/prompt metadata). Export via `GET /api/v1/me/export` (`tailored_documents`), cascade-delete via `DELETE /api/v1/me`, and log non-PII `tailoring_generated` events in `audit_events`.
  3. **UI Disclosure & Isolated `i18n` Dictionary:** Render inside `/jobs/[id]` (`TailoringPanel`) with Before/After ATS proxy gauge, interactive evidence chips revealing exact underlying fact + resume snippet, blocked-lines audit drawer, `"Add only if you really have them"` missing-skills notice, and `.md`/`.txt` copy & download. Isolate all UI strings in `frontend/src/lib/i18n/tailoring-strings.ts` with zero concatenated sentence fragments. Update marketing copy, `/terms`, and `README.md` in lockstep to eliminate contradicting "never tailors" claims.
- **Why:** Allows students to emphasize confirmed, ATS-compatible project/skill phrasing for specific openings cleanly while structurally eliminating fabricated skills, exaggerated claim verbs, prompt-injected claims, and contact PII egress.
- **Alternatives rejected:** Allowing free-form LLM bullets without deterministic post-verification; sending candidate contact PII in prompts; falling back to `GEMINI_TIER=free` for user profile facts.

---

## ADR-055: Framed Side NavBar, `Grainient` Bento Dashboard & Dedicated `/matches` Workspace (`2026-12-19`)

- **Status:** Accepted (`2026-12-19`)
- **Date:** 2026-12-19
- **Amends / Extends:** `ADR-011`, `docs/design-system.md`
- **Decision:**
  1. **Left Side NavBar Frame (`AppShell`):** Replace the desktop top navigation bar with a clean left Side NavBar rail inside a white outer viewport border (`~72px` left rail margin vs compact top/right/bottom margins), retaining the mobile `<header>` + bottom navigation bar on `< md`.
  2. **Non-Scrolling Desktop `Grainient` Bento Dashboard (`/dashboard`):** Render the dashboard overview inside a single `rounded-[24px]` `Grainient` WebGL2 container (`md:h-[100dvh] md:overflow-hidden` on desktop, scrolling freely on mobile) with a full-width dark-navy top scrim guaranteeing WCAG contrast (`>= 4.5:1`) for white GSAP roll-up metrics (`All Pool matches` + inline counts) and greeting controls, plus 3 bottom white Bento cards (**`Pool listings`** capped at top 3–4 roles, **`Highlights`**, and **`Fit telemetry`**) each with internal `overflow-y-auto` fallback so content is never clipped at `1280×720` or `1366×768`.
  3. **Dedicated Full Listings & Brief Workspace (`/matches`):** Move the filterable `Ranked openings` list and `OpportunityDetailPanel` to `/matches`, and route all deep links that expect the listings or detail view (digest/strong-match emails, job-detail back link, notification empty-state browse CTA, onboarding completion CTA) to `/matches`.
- **Why:** Keeps `/dashboard` focused, calm, and non-scrolling on desktop laptops while preserving 100% of GetSwydd's matching, telemetry, filtering, and job inspection capabilities on `/matches`.
- **Alternatives rejected:** Keeping dense 3-column ranked listings + job descriptions jammed inside `/dashboard` or clipping overflow on smaller laptop viewports.

---

## ADR-056: Application Tracker (`R3`) — Five Kanban Stages, Stage Event Log, 7-Day Follow-Up & Fact-Grounded Interview Prep (`2026-12-19`)

- **Status:** Accepted (`2026-12-19`, Hackathon Task R3)
- **Date:** 2026-12-19
- **Extends:** `ADR-029` (M7 statuses), `ADR-036` (M8 notifications), `ADR-049` (Groq ZDR + no Gemini free fallback), `ADR-054` (Atomic facts extraction)
- **Decision:**
  1. **Dedicated `/tracker` Page + Five Columns:** Render the Kanban board on its own `/tracker` route with a `Tracker` nav item while keeping `Alerts` (`/notifications`) strictly for the notification inbox. Columns are exactly `Saved`, `Applied`, `Interview`, `Offer`, and `Rejected`. `"No reply"` is computed as a derived badge (`(now - applied_at) > 14d` while still in `Applied`), never a column. Cards support both drag-and-drop and a keyboard/mobile `"Move to"` selector.
  2. **Stage History (`application_stage_events`):** Every transition writes an append-only `(user_id, job_id, from_stage, to_stage, at)` row. Applied timestamps, follow-up reminder timers, and per-source response analytics (`interview`/`offer`/`rejected` reached in history divided by applied jobs) derive strictly from stage history.
  3. **7-Day Follow-Up Reminder:** Student options are `Off`, `3`, `7`, or `14` days (default `7` days when entering `Applied`). Fires one `application_followup` notification only if the card remains in `Applied` when due, honoring quiet hours, daily caps, email verification, and idempotent `dedupe_key`.
  4. **Fact-Grounded Interview Prep (`GET /api/v1/jobs/{job_id}/interview-prep`):** Generates 8–10 role-specific questions referencing confirmed profile `fact_id`s from required skills and student projects via **Groq ZDR** (zero contact PII, zero Gemini free fallback) cached in `interview_preps` by `(user_id, job_id, profile_hash, job_hash)`, with a deterministic per-skill/project question bank fallback.
- **Why:** Prevents silent drop-offs after applying, keeps follow-ups strictly manual/student-paced, and anchors interview practice in real confirmed student projects instead of generic or fabricated claims.
- **Alternatives rejected:** Putting Kanban inside `/notifications`; adding `"No reply"` as a sixth manual column; storing only current status without stage transition history; allowing ungrounded or identity-leaking interview prep prompts.

---

## ADR-057: Role-Based Access (`candidate` | `admin`), Shared-Only Job Flagging & Zero-PII Read-Only Admin Console (`2026-12-19`)

- **Status:** Accepted (`2026-12-19`, Hackathon Task R4)
- **Date:** 2026-12-19
- **Extends:** `ADR-005` (Auth hardening), `ADR-041` (Visibility scoping)
- **Decision:**
  1. **Immutable User Role + Single `/login`:** Add `users.role` (`candidate` | `admin`, default `candidate`) enforced via `require_admin` (`403` for candidates, `401` unauthenticated). `role` is excluded from all user-writable API schemas (`SignupRequest`, `UpdateMeRequest`). Single `/login` authenticates both roles and redirects admins to `/admin`.
  2. **Safe Admin Seeding (`seed-admin`):** Provision admin accounts via `python -m app.cli seed-admin` reading `ADMIN_EMAIL` (Pydantic-validated) and `ADMIN_PASSWORD` from environment/prompt, strictly refusing default/weak passwords in production and writing an `admin_role_seeded` audit event. No hardcoded admin credentials appear in source code.
  3. **Shared-Only Moderation & Zero-PII Audit Log:** Candidates may open at most one open `job_flags` report per shared job (`visibility = 'shared'`), rate-limited (`429`), while private captures are rejected. Admin endpoints expose only aggregate stats, shared job flags, and read-only zero-PII `audit_events` (`login`, `logout`, `resume_upload`, `account_export`, `account_deleted`, `apply_kit_mark_applied`, `tracker_stage_changed`, `flag_created`, `admin_flag_resolved`, `admin_job_flagged`, `admin_job_deactivated`, `admin_role_seeded`) — never resumes, profiles, answers, or emails.
- **Why:** Protects student resume/Apply-Kit privacy even from privileged operators while giving moderators clean tooling to deactivate expired/broken/spam shared postings.
- **Alternatives rejected:** Hardcoding default admin credentials in migrations/code; allowing admins to browse student resumes; allowing flags on private student-captured jobs.

---

## ADR-058: Multilingual UI (`en` | `te` | `hi`), Cookie-Based `next-intl`, Local Noto Fonts, Audio/Voice Alert Cues & Replayable Onboarding (`2026-12-20`)

- **Status:** Accepted (`2026-12-20`, Hackathon Task R5)
- **Date:** 2026-12-20
- **Extends:** `ADR-005` (Auth), `ADR-011` (Design System), `ADR-036` (Notifications), `ADR-049` (No runtime paid/free LLM translation)
- **Decision:**
  1. **Cookie-Based `next-intl` Without URL Prefixes:** Use `next-intl@4.17.4` with `NEXT_LOCALE` (`en` | `te` | `hi`, plus dev/test pseudo-locale `qps` enabled only in non-production builds or explicit `ENABLE_PSEUDO_LOCALE=true`) so existing routes (`/dashboard`, `/matches`, `/search`, `/tracker`, etc.), OAuth/email links, and E2E tests keep their exact URLs. Persist authenticated choice on `users.ui_language` (`CHECK (ui_language IN ('en', 'te', 'hi'))`, default `'en'`) via migration `0026_hw_r5_i18n_onboarding`, sync via `/api/v1/me` and `/api/v1/preferences`, include in `GET /api/v1/me/export`, and remove cleanly on `DELETE /api/v1/me`.
  2. **Bundled Message Catalogs & Zero Runtime Translation:** Store compile-time JSON catalogs in `frontend/src/messages/{en,te,hi}.json` (namespaced per screen/feature, loading only the active locale in `getRequestConfig`), migrating isolated string dictionaries (`search-strings`, `tailoring-strings`, `tracker-strings`, etc.). No external or LLM translation runs at runtime. Dates, numbers, INR compensation, IST timestamps, and relative times format via `Intl` with `en-IN` / `te-IN` / `hi-IN` using Latin digits (`-u-nu-latn`).
  3. **Self-Hosted Subsetted Noto Fonts (OFL, `font-src 'self'`):** Bundle subsetted `@fontsource/noto-sans-telugu` (`5.3.1`) and `@fontsource/noto-sans-devanagari` (`5.3.2`) `.woff2` weights under `frontend/src/fonts/` via `next/font/local` with tuned line-heights (`>= 1.55` for body in `te`/`hi`) so CSP remains `font-src 'self'` with zero external requests.
  4. **Documented English-Only Exceptions (Labeled `"Generated in English"`):**
     - Raw scraped/ingested/captured job postings, employer/company names, and user-entered custom text stay in their source language with `lang="en"` spans inside Telugu/Hindi prose.
     - LLM-written match explanations, tailored resume bullets, tailored cover letter text, and `.docx`/`.pdf`/`.md`/`.txt` tailoring exports stay English and carry a localized `"Generated in English"` badge. Deterministic matching reasons (`reasons` / red-flag keys) and notification/auth emails localize into `user.ui_language`.
     - `/privacy` and `/terms` render a localized plain-language summary banner at the top while keeping binding English clauses intact.
     - `/admin` moderation chrome translates key headings/actions or falls back to English internal operator logs (`audit_events` event codes stay canonical).
  5. **Central Alert Cue System & Replayable 5-Step Onboarding:** Implement Web Audio oscillator tones (user-gesture initialized, volume-limited) + `speechSynthesis` (`en-IN` / `te-IN` / `hi-IN`, voice availability check, 160-char cap, navigation cancel, explicit opt-in default off persisted locally + reachable from Settings and AppShell header, `aria-live` announcements, per-minute anti-spam cap). Persist first-run onboarding completion in `users.onboarding_completed_at` and allow unlimited replay from Settings and the user menu.
- **Why:** Delivers genuine English, Telugu, and Hindi accessibility on low-end 360 px mobile viewports and desktop without breaking existing URLs, leaking PII to external translation APIs, or weakening CSP.
- **Alternatives rejected:** Path-prefixed `[locale]/...` routing (breaks existing bookmarks, tests, and email links); Google Fonts CDN (blocked by `font-src 'self'` CSP); runtime LLM translation of static UI chrome (slow, costly, non-deterministic).


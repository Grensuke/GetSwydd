# GetSwydd — Job Sources Compliance & Technical Evaluation

> **Standing rule (Section 13 & `ADR-040`/`ADR-046`):** Never scrape sites whose terms forbid it or that require login. Record official docs, auth, rate limits, terms, fields, attribution, and verdict **before** writing any adapter code. Runtime enforcement lives in `backend/config/source_policy.json` via `SourcePolicy.require(source, method)` (`PolicyViolationError`).

Verified Date: **2026-11-30** *(M5 job-board schema & terms re-verified **2026-12-03**; `P2-M0`/`P2-M1` Unstop policy & `source_policy.json` audited **2026-12-16**)*

---

## Summary Recommendation (Phase 1 Initial Three + Manual Import)

Build these **three automated sources** in M5, plus **`ManualCsvSource`**:
1. **Adzuna API (`in` India endpoint)** — broadest legal Indian job/internship coverage via an official REST API.
2. **Greenhouse Job Board API** — direct, unauthenticated public ATS feeds for curated India & global-remote tech companies hiring interns and freshers.
3. **Lever Postings API** — direct, unauthenticated public ATS feeds with explicit `commitment` (Intern / Full-time) and `workplaceType` metadata.
4. **`ManualCsvSource`** — local CSV import for campus placement cells and postings Hero copies manually from portals without APIs.

*(Ready #4 backup if needed in M5+: **Himalayas Remote Jobs API**, which has an open JSON endpoint, India-accessible remote tech roles, and an explicit `expiryDate` field.)*

---

## Detailed Source Evaluation

### 1. Adzuna API (India `in` Endpoint)
- **Official Documentation:** https://developer.adzuna.com/ | https://developer.adzuna.com/overview
- **Access Method:** `GET https://api.adzuna.com/v1/api/jobs/in/search/{page}` (JSON); supports `results_per_page` (max 50), `what`, `where`, `max_days_old`, `sort_by` (`relevance`|`date`|`salary`), `full_time`, `permanent`.
- **Authentication:** `app_id` and `app_key` query params (free developer signup on Adzuna Developer Portal; must always be redacted from logs, exceptions, `last_error`, `stats_json`, and `raw_json`).
- **Rate Limits:** No fixed universal public number; exact limits are account-specific inside the Adzuna Developer dashboard (typically evaluation-scale daily quotas, HTTP 429 on excess). Enforce configurable `ADZUNA_MAX_CALLS_PER_RUN` + backoff.
- **Terms of Use Summary:** Free for evaluation, personal projects, and academic research; commercial use is restricted to a 14-day evaluation trial without a paid license agreement. Upon termination of agreement, cached API data must be purged (run `python -m app.cli purge-source --source adzuna_in`).
- **Fields Available:** `id`, `title`, `company.display_name`, `location.display_name`, `description` (often snippeted compared to full ATS postings), `salary_min`, `salary_max` (annual INR on `in`), **`salary_is_predicted`** (`"0"`/`"1"` or `0`/`1` indicating Jobsworth ML estimate), **`created`** (ISO-8601 UTC posting timestamp -> `posted_at`), `category`, `contract_type`/`contract_time`, **`redirect_url`** (apply/land URL). **Deadline field:** None (`deadline_source = none` until M6 LLM extraction if stated in text).
- **Attribution Requirements:** **Mandatory.** Every displayed Adzuna listing must display **"Jobs by Adzuna"** / Adzuna logo (`>= 116x23 px` if logo used) hyperlinked to `https://www.adzuna.in`, and outbound clicks must go through `redirect_url`.
- **India / Student Relevance:** **High.** Dedicated `in` endpoint covering Bengaluru, Hyderabad, Pune, Delhi NCR, Mumbai, Chennai, and remote India roles, including internships and entry-level engineering roles. Queries (`software intern`, `sde intern`, `software engineer fresher`, `graduate engineer trainee`, `data science intern`, `backend developer`, `frontend developer`) stay within `ADZUNA_MAX_CALLS_PER_RUN=15` (`<= 14` calls at `max_pages=2`).
- **Verdict:** **ALLOWED — RECOMMENDED (#1)**

---

### 2. Greenhouse Job Board API
- **Official Documentation:** https://developers.greenhouse.io/job-board.html
- **Access Method:** `GET https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs?content=true` (JSON) for a curated list of company board tokens (`config/job_boards.json`).
- **Authentication:** None required for public `GET` endpoints (only `POST` application submission requires a key, which Phase 1 never uses).
- **Rate Limits:** Dynamic short-window rate limits (per 10–30s window); returns `429 Too Many Requests` with `X-RateLimit-*` headers. Safe when queried once daily with 0.5–1s pacing between company slugs.
- **Terms of Use Summary:** Explicitly designed as a public JSON API for querying published company career boards. Honest `User-Agent` and polite request pacing required.
- **Fields Available:** `id`, `requisition_id`, `title`, `company_name`, `content` (HTML job description with HTML entities), `location.name`, `departments`, `offices`, **`first_published`** (ISO-8601 original publish timestamp -> `posted_at`), `updated_at` (last recruiter edit — not used as `posted_at`), `application_deadline` (ISO timestamp/date when configured -> `deadline_source = source_field`), `metadata`, **`absolute_url`** (direct company application page). **Deadline field:** Structured `application_deadline` when populated (`null` on most boards -> `none` / M6 text extraction).
- **Attribution Requirements:** Link directly to `absolute_url`; display company name cleanly.
- **Verified Public India-Hiring Slugs (`backend/config/job_boards.json`, re-verified `2026-12-05` HTTP 200):** Original 30 boards plus 9 verified India-hiring boards (`purestorage`, `highradius`, `smartsheet`, `gleanwork`, `twilio`, `contentstack`, `commerceiq`, `starburst`, `jfrog`). Note: all use standard public `boards-api.greenhouse.io/v1/boards/{slug}/jobs` with India postings present.
- **India / Student Relevance:** **Very High.** Many high-signal startups and tech firms hiring Indian interns & SDE-1s host public boards on Greenhouse.
- **Verdict:** **ALLOWED — RECOMMENDED (#2)**

---

### 3. Lever Postings API
- **Official Documentation:** https://github.com/lever/postings-api
- **Access Method:** `GET https://api.lever.co/v0/postings/{site}?mode=json` (JSON) for a curated list of company slugs.
- **Authentication:** None required for public Postings API `GET` endpoints (distinct from the private Lever Data API).
- **Rate Limits:** No strict developer key cap on public reads; polite pacing (~2–5 req/s max) + exponential backoff on 429/5xx.
- **Terms of Use Summary:** Publicly documented feed specifically for syndicating a company's open postings.
- **Fields Available:** `id`, `text` (title), `description` / `descriptionPlain` / `lists` (requirements, responsibilities), `categories` (`commitment` e.g. Intern/Full-time, `location`, `team`, `department`, `allLocations`), **`country`** (ISO 3166-1 alpha-2 or `null`), **`workplaceType`** (`remote` / `hybrid` / `onsite` / `on-site` / `unspecified`), **`createdAt`** (epoch ms -> `posted_at`), **`salaryRange`** (optional `{currency, interval, min, max}`), `hostedUrl`, **`applyUrl`** (direct apply URL). **Deadline field:** None natively (`none` / M6 text extraction when stated).
- **Attribution Requirements:** Link to `applyUrl` or `hostedUrl`; attribute company/Lever cleanly.
- **Verified Public India-Hiring Slugs (`backend/config/job_boards.json`, re-verified `2026-12-05` HTTP 200):** Original 8 sites plus `mindtickle` (`api.lever.co/v0/postings/mindtickle?mode=json`, 16 India postings / 8 non-senior).
- **India / Student Relevance:** **Very High.** Strong signal for tech internships and fresher roles in India & remote.
- **Verdict:** **ALLOWED — RECOMMENDED (#3)**

---

### 4. Himalayas Remote Jobs API *(Strong #4 Candidate)*
- **Official Documentation:** https://himalayas.app/api
- **Access Method:** `GET https://himalayas.app/jobs/api?limit=20&offset=0` and `/jobs/api/search` (JSON)
- **Authentication:** None required for public feed (free API key optional for higher limits).
- **Rate Limits:** Polite usage expected; cache locally and avoid polling aggressively.
- **Terms of Use Summary:** Permitted for personal and commercial apps; **prohibited** from re-syndicating to Google Jobs, LinkedIn Jobs, or other aggregators. Expired jobs must be deactivated promptly.
- **Fields Available:** `title`, `companyName`, `description`, `categories`, `locationRestrictions`, `timezoneRestrictions`, `minSalary`, `maxSalary`, `currency`, `pubDate` (epoch sec), **`expiryDate`** (epoch sec — structured expiry/deadline!), **`applicationLink`** (must be preserved verbatim).
- **Attribution Requirements:** **Mandatory.** Attribute Himalayas as the source with a visible link to Himalayas, and keep `applicationLink` unaltered.
- **India / Student Relevance:** **Medium-High** (great for remote roles open to India / UTC+5:30 timezone, though fewer India-only internships than Adzuna/ATS boards).
- **Verdict:** **ALLOWED — BACKUP / STRETCH #4**

---

### 5. Remotive Public API
- **Official Documentation:** https://github.com/remotive-com/remote-jobs-api
- **Access Method:** `GET https://remotive.com/api/remote-jobs`
- **Authentication:** None required.
- **Rate Limits:** Recommend **<= 4 calls/day**; hard IP block above **2 requests/minute**. Public feed is **delayed 24 hours** vs live site.
- **Terms of Use Summary:** Must attribute Remotive + link back to original Remotive URL; cannot mirror to aggregators (Google Jobs, LinkedIn, Jooble) or gate behind email-capture walls.
- **Fields Available:** `id`, `title`, `company_name`, `category`, `job_type`, `publication_date`, `candidate_required_location`, `salary`, `description`, **`url`**. **Deadline field:** None.
- **India / Student Relevance:** **Low-Medium.** Mostly senior/mid global remote roles; 24h delay hurts time-sensitive student applications.
- **Verdict:** **ALLOWED — NOT SELECTED FOR INITIAL 3**

---

### 6. Arbeitnow Job Board API
- **Official Documentation:** https://www.arbeitnow.com/api/job-board-api (doc: https://documenter.getpostman.com/view/18545278/UVJbJdKh)
- **Access Method:** `GET https://www.arbeitnow.com/api/job-board-api`
- **Authentication:** None required.
- **Rate Limits:** No published key quota; polite polling required.
- **Terms of Use Summary:** Link back to `arbeitnow.com` required; unauthorized commercial mirroring prohibited.
- **Fields Available:** `slug`, `company_name`, `title`, `description`, `remote` (bool), `url`, `tags`, `job_types`, `location`, `created_at`. **Deadline field:** None.
- **India / Student Relevance:** **Low.** Primarily Germany/Europe jobs (mostly German-language or EU-located).
- **Verdict:** **ALLOWED — NOT SELECTED**

---

### 7. Unstop Opportunity Pages (`P2-M0` Final Policy Verdict — Student-Side Capture Only)
- **Official Site / Terms Reviewed:** `https://unstop.com/` (`https://unstop.com/terms-and-conditions`, `https://unstop.com/robots.txt`) — Terms and `robots.txt` snapshot reviewed by Hero (`2026-12-13`, `ADR-039`, amended by **`ADR-045`**).
- **Technical Observation & Disallowed API Path (`2026-12-13`):**
  - The one-off `P2-M0` HTTP spike (`15/15` requests, `1 req/s`, `contact: <redacted>`; `backend/scripts/unstop_spike.py`, must never be re-run) confirmed individual listing routes use plural `/jobs/<slug>-<id>` and `/internships/<slug>-<id>` (via `https://unstop.com/sitemap` -> `/sitemaps/opportunity/sitemap*.xml`), while `/sitemaps/static-sitemap.xml` lists singular `/job/` and `/internship/` SEO/city directory routes. **All fetched HTML pages returned empty Angular `<app-root>` JS-only shells (`~31–35 KB`, zero `application/ld+json` `JobPosting`, zero `__NEXT_DATA__`).**
  - Incognito (no-login) browser inspection by Hero confirmed the client SPA loads listing details from **`https://unstop.com/api/v2/public/competition/<id>?round_lang=1`**. Because Unstop's `robots.txt` (`backend/tests/fixtures/unstop/robots.txt`) `Allow`s only `/api/public/*` and **does NOT `Allow` `/api/v2/public/*`**, `/api/v2/public/*` falls under **`Disallow: /api/*`**.
  - **Rule (`ADR-045`):** **NO server-side fetcher (`public_fetch` refused) and NO Unstop API calls (`public_api` refused).** Neither the backend server nor the browser extension may call or probe any Unstop API endpoint.
- **Access Method Allowed:** **`user_capture` ONLY** (`P2-M2` student paste-text capture — strictly private per student via `visibility='private'`, `owner_user_id=user.id`, with zero server-side URL fetching — and `P2-M3` Chrome MV3 extension reading only the already-rendered DOM of the active tab the student is currently viewing, on click, with zero extra requests to Unstop).
- **Platform Gate Boundary (`backend/config/source_policy.json` -> `domains` & `job_url_path_prefixes`, `P2-M2`):** Refused platforms (`internshala`, `naukri`, `linkedin`) fail closed on `apply_url` domain match (`domains`) and fail on pasted-text URLs matching job-listing path shapes (`job_url_path_prefixes`: `/internship/`, `/job/` on Internshala; `/job-listings` on Naukri; `/jobs/` on LinkedIn) without falsely blocking company social links inside descriptions. Unstop URLs map cleanly to `"Source: Unstop"` while unknown domains default to `"Added by you"`.
- **Authentication:** None. Strictly never log in as a student or store Unstop credentials.
- **Rate Limits & Politeness:** N/A for automated fetching (disabled permanently). User-triggered capture operates strictly on pasted text or single-click reading of the active rendered tab with zero extra HTTP requests to Unstop.
- **Terms of Use Summary (Reviewed `2026-12-13`):** No clause restricts copying factual links or manual user workflows; bans account sharing and proxy-caching for unregistered users; organizer text remains third-party content.
- **Data Fields Exposed by Browser Endpoint (High-Level Only — API Never Probed by Code):** Per Hero's incognito browser observation, the client SPA fetches rendered listing data from `/api/v2/public/competition/<id>?round_lang=1` (opportunity title, organization/company, description/requirements, rounds/timelines, and related listing details rendered in the browser UI). Exact backend API JSON keys were intentionally **not** probed or captured; GetSwydd extraction runs only on student-pasted text or active-tab rendered DOM text.
- **Attribution Requirements:** Display source label (`"Added by you"` / `"Source: Unstop"` for Unstop listings captured by the student) and link directly to the original Unstop listing (`apply_url`); never imply Unstop endorsement.
- **`robots.txt` Snapshot Summary (`backend/tests/fixtures/unstop/robots.txt`, captured `2026-12-13`, live exact match `84/84` lines):** `User-agent: *` `Allow`s `/job/`, `/internship/`, `/api/public/*`, etc., while **`Disallow`ing `/api/*`** (covering `/api/v2/public/*`), `/api/get-attachment/*`, `/directory/user/*`, `/u/*`, `/p/*`, `/pf/*`, `/competitions/*/register`, `/mentor/book-mentor/*`, and `/certificate-preview/*`. Individual listing URLs `/jobs/...` and `/internships/...` match zero `Disallow` rules.
- **Verdict:** **STUDENT-SIDE CAPTURE ONLY (`allowed_methods = ["user_capture"]`; NO SERVER FETCH / NO API CALLS)** *(locked in `ADR-045`; `public_fetch` and `public_api` explicitly refused).*
- **Verified (`2026-12-13`):**
  - Live `robots.txt` exact match (`84/84` lines); `User-agent: *` `Disallow: /api/*` excludes `/api/v2/public/*`.
  - HTML responses on both `/job/`+`/internship/` directory routes and `/jobs/`+`/internships/` individual routes are JS-only Angular `<app-root>` shells (`has_job_posting_ld_json=false`, `has_next_data=false`).
  - Client SPA fetches listing data from `/api/v2/public/competition/<id>?round_lang=1` (verified by Hero in incognito browser).
- **Not Verified (Out of Scope Permanently):**
  - Exact JSON response schema of `/api/v2/public/competition/<id>` (disallowed under `robots.txt` `Disallow: /api/*` and prohibited by `ADR-045`).

---

### 8. Other Evaluated & Pending Sources
| Source | Access / Auth | Verdict | Reason / Status |
|---|---|---|---|
| **Jooble API** | Free API key on request | **NOT ALLOWED** | Terms prohibit persistent DB storage of job listings (incompatible with GetSwydd's enrichment, embedding, and matching pipeline). |
| **The Muse API** | Public REST API | **ALLOWED (NOT SELECTED)** | Heavily US-centric; negligible Indian student coverage. |
| **Internshala** | Login-walled / anti-bot | **NOT ALLOWED** | No official public API; automated scraping violates Terms of Service. Parked/excluded (`allowed_methods = []` in policy). |
| **LinkedIn / Naukri / Indeed** | Login-walled / anti-bot | **NOT ALLOWED** | Explicit anti-scraping ToS and auth gates; strictly prohibited by Section 13 and Phase 2 policy (`allowed_methods = []`). |
| **Careerjet / Ashby / SmartRecruiters** | Public / Partner APIs | **UNCLEAR — TERMS NOT YET REVIEWED** | API docs and Terms of Use not yet reviewed; do not implement until evaluated in `docs/sources.md`. |
| **NCS (India Govt)** | No open self-serve API | **UNCLEAR / UNAVAILABLE** | Requires institutional partnership / API Setu approval; not feasible for self-serve ingestion. |

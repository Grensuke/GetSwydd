# GetSwydd — Job Sources Compliance & Technical Evaluation

> **Standing rule (Section 13):** Never scrape sites whose terms forbid it or that require login. Record official docs, auth, rate limits, terms, fields, attribution, and verdict **before** writing any adapter code.

Verified Date: **2026-11-30**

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
- **Access Method:** `GET https://api.adzuna.com/v1/api/jobs/in/search/{page}` (JSON)
- **Authentication:** `app_id` and `app_key` query params (free developer signup on Adzuna Developer Portal).
- **Rate Limits:** Free evaluation tier typically enforces ~250 calls/day and ~2,500 calls/month (exact account quota shown in dashboard); HTTP 429 on excess. Plenty for once-daily paginated queries (e.g., 5–15 queries/day).
- **Terms of Use Summary:** Free for prototyping, personal/student apps, and non-commercial/evaluation use (higher/commercial scale requires contacting Adzuna). Upon termination of agreement, cached API data must be purged.
- **Fields Available:** `id`, `title`, `company.display_name`, `location.display_name`, `description` (note: Adzuna snippets can be truncated compared to full ATS postings — enrich/link cleanly), `salary_min`, `salary_max`, `created` (ISO-8601), `category`, `contract_type`/`contract_time`, **`redirect_url`** (apply/land URL). **Deadline field:** None (`deadline_source = llm_extracted` or `none`).
- **Attribution Requirements:** **Mandatory.** Every displayed Adzuna listing must display **"Jobs by Adzuna"** / Adzuna logo (`>= 116x23 px` if logo used) hyperlinked to `https://www.adzuna.in`, and outbound clicks must go through `redirect_url`.
- **India / Student Relevance:** **High.** Dedicated `in` endpoint covering Bengaluru, Hyderabad, Pune, Delhi NCR, Mumbai, Chennai, and remote India roles, including internships and entry-level engineering roles.
- **Verdict:** **ALLOWED — RECOMMENDED (#1)**

---

### 2. Greenhouse Job Board API
- **Official Documentation:** https://developers.greenhouse.io/job-board.html
- **Access Method:** `GET https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs?content=true` (JSON) for a curated list of company board tokens (`config/job_boards.json`).
- **Authentication:** None required for public `GET` endpoints (only `POST` application submission requires a key, which Phase 1 never uses).
- **Rate Limits:** Dynamic short-window rate limits (per 10–30s window); returns `429 Too Many Requests` with `X-RateLimit-*` headers. Safe when queried once daily with 0.5–1s pacing between company slugs.
- **Terms of Use Summary:** Explicitly designed as a public JSON API for querying published company career boards. Honest `User-Agent` and polite request pacing required.
- **Fields Available:** `id`, `title`, `content` (full HTML job description), `location.name`, `departments`, `offices`, `updated_at` (ISO-8601), `metadata`, **`absolute_url`** (direct company application page). **Deadline field:** Rarely structured (occasionally in `metadata` or description text -> `llm_extracted` or `none`).
- **Attribution Requirements:** Link directly to `absolute_url`; display company name cleanly.
- **India / Student Relevance:** **Very High.** Many high-signal startups and tech firms hiring Indian interns & SDE-1s host public boards on Greenhouse.
- **Verdict:** **ALLOWED — RECOMMENDED (#2)**

---

### 3. Lever Postings API
- **Official Documentation:** https://github.com/lever/postings-api
- **Access Method:** `GET https://api.lever.co/v0/postings/{site}?mode=json` (JSON) for a curated list of company slugs.
- **Authentication:** None required for public Postings API `GET` endpoints (distinct from the private Lever Data API).
- **Rate Limits:** No strict developer key cap on public reads; polite pacing (~2–5 req/s max) + exponential backoff on 429/5xx.
- **Terms of Use Summary:** Publicly documented feed specifically for syndicating a company's open postings.
- **Fields Available:** `id`, `text` (title), `descriptionPlain` / `lists` (requirements, responsibilities), `categories` (`commitment` e.g. Intern/Full-time, `location`, `team`, `department`), `workplaceType` (`remote` / `hybrid` / `onsite`), `createdAt` (epoch ms), `hostedUrl`, **`applyUrl`** (direct apply URL). **Deadline field:** Rarely populated natively; extracted from text when stated.
- **Attribution Requirements:** Link to `applyUrl` or `hostedUrl`; attribute company/Lever cleanly.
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

### 7. Other Evaluated Sources (Excluded)
| Source | Access / Auth | Verdict | Reason |
|---|---|---|---|
| **Jooble API** | Free API key on request | **NOT ALLOWED** | Terms prohibit persistent DB storage of job listings (incompatible with GetSwydd's enrichment, embedding, and matching pipeline). |
| **The Muse API** | Public REST API | **ALLOWED (NOT SELECTED)** | Heavily US-centric; negligible Indian student coverage. |
| **Internshala / Unstop** | No public API | **NOT ALLOWED** | No official API; scraping violates Terms of Service. Use `ManualCsvSource` for hand-copied campus/Internshala listings. |
| **LinkedIn / Naukri / Indeed** | Login-walled / anti-bot | **NOT ALLOWED** | Explicit anti-scraping ToS; strictly prohibited by Section 13. |
| **NCS (India Govt)** | No open self-serve API | **UNCLEAR / UNAVAILABLE** | Requires institutional partnership / API Setu approval; not feasible for Phase 1 self-serve dev. |

# Milestone P2-M0 Checkpoint — Decisions, Honest Copy, Source Entry & Unstop Feasibility Spike

**Branch:** `p2/m0-decisions` (branched from `main` `cc4f7a5` after M9 / M10 landing merge)
**Status:** **APPROVED (`p2-m0-approved`)** — Full CI (`143/143` backend tests including `53` integration tests, `16/16` eval, `49/49` frontend tests, `19/19` routes) green; merged to `main` and tagged `p2-m0-approved`.

---

## 1. What Was Built

1. **Repository Hygiene & Privacy Safeguards:**
   - Removed tracked root log artifacts (`backend_test.err`, `backend_test.out`) via `git rm` and added both to `.gitignore`.
   - Verified `.env` is gitignored (`.gitignore:2:.env`) and never tracked (`git ls-files .env` empty).
   - Added empty `UNSTOP_CONTACT_EMAIL=` placeholder to `.env.example` so no real email is hardcoded or committed.

2. **Phase 2 Decisions (`docs/decisions.md` `ADR-039`–`ADR-045` & `docs/phase2-extension-points.md`):**
   - `ADR-039` *(amended by `ADR-045`)*: Recorded Hero's `2026-12-13` ToS + `robots.txt` review (`backend/tests/fixtures/unstop/robots.txt`), plural `/jobs/` and `/internships/` individual listing URLs, and JS-only `<app-root>` HTML discovery.
   - `ADR-040`: Enforced declarative per-source method policy (`SourcePolicy.require`) in code (`P2-M1`), keeping `internshala`, `naukri`, and `linkedin` explicitly blocked (`allowed_methods = []`).
   - `ADR-041`: Separated shared fetched listings from private student-captured listings (`P2-M2`, private by default).
   - `ADR-042`: Updated cross-source dedupe tie-break priority (`ADR-023`) to `greenhouse: 40 > lever: 35 > unstop: 30 > manual_csv: 25 > adzuna: 10`.
   - `ADR-043`: Superseded Section 4 (Sandboxed HITL Browser Worker) in `docs/phase2-extension-points.md` with the user-triggered Chrome Manifest V3 browser extension (`P2-M3` / `P2-M5`).
   - `ADR-044` *(amended by `ADR-045`)*: `gmail.send`-only scope (`P2-M6`) and hard prerequisite gate before `P2-M4` requiring Hero confirmation of Groq Zero Data Retention + `GEMINI_TIER=paid` (or approved local embeddings).
   - `ADR-045` (**Final Unstop Decision & Revised Milestone Order**): Permanently eliminates any server-side Unstop fetcher or API polling (`/api/v2/public/competition/<id>?round_lang=1` falls under `Disallow: /api/*` since `robots.txt` allows `/api/public/*` only). Locks Unstop policy to `allowed_methods: ["user_capture"]` only (`public_fetch` and `public_api` refused), enforces rendered-DOM-only active-tab capture on click in the extension (zero requests to Unstop or Unstop APIs from extension or server), and sets the final sequence: `P2-M1` -> `P2-M2` (student capture) -> `P2-M3` (extension 5a) -> `P2-M4` (Apply Kit) -> `P2-M5` (extension 5b/5c) -> `P2-M6` (Gmail) -> `P2-M7` (hardening).

3. **Honest Marketing & Terms Copy Updates (`frontend/src/app/(marketing)/*`):**
   - Updated [FeaturesFaqSection.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(marketing)/FeaturesFaqSection.tsx), [StatementCapabilitiesSection.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(marketing)/StatementCapabilitiesSection.tsx), [JobOrbitSection.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(marketing)/JobOrbitSection.tsx), [StudentTimelineSection.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(marketing)/StudentTimelineSection.tsx), and [terms/page.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/app/(marketing)/terms/page.tsx) to claim **only what exists today**: *"official company career boards and job APIs, with a link to the original apply page. We never scrape LinkedIn, Naukri, or Internshala."*
   - Removed non-existent `"automated resume tailoring, cover letter suggestions"` copy and `"ZERO SCRAPING"` / `"OFFICIAL APIS"` marquee phrasing in favor of `"SOURCE LABELLED"` and `"ATTRIBUTED SOURCES"` (`"Verified Sources"` heading). Left `LandingHero.tsx` and landing animations untouched (`ADR-038`).

4. **Source Registry & Unstop Feasibility Spike (`docs/sources.md`, `backend/scripts/unstop_spike.py`):**
   - Added Unstop policy entry (`allowed with guardrails`), separated `Internshala`, `LinkedIn`/`Naukri`/`Indeed`, and added `Careerjet` / `Ashby` / `SmartRecruiters` as `UNCLEAR — terms not yet reviewed`.
   - Built standalone throwaway script `backend/scripts/unstop_spike.py` (not imported by `app/`, `>= 1.0s` spacing, hard request cap `15`, fail-closed `robots.txt`, immediate abort on HTTP `403`/`429`, `User-Agent: GetSwyddBot/0.1-spike (+https://github.com/Grensuke/GetSwydd; contact: <redacted>)` read from `UNSTOP_CONTACT_EMAIL`).

---

## 2. Unstop Feasibility Spike Findings & Go/No-Go Decision (`2026-12-13`)

**Total HTTP requests sent across spike:** **`15 / 15`** (`0` HTTP `403`, `0` HTTP `429`, `1 req/s` pacing, User-Agent `contact: <redacted>`).

1. **Live `robots.txt` vs Appendix A:**
   - `GET https://unstop.com/robots.txt` -> HTTP `200`, **`84` lines**, **exact match** with Appendix A (`diff_preview: []`).
   - Note: `robots.txt` explicitly `Allow`s `/job/`, `/internship/`, and `/api/public/*`, and `Disallow`s `/api/*` (plus `/u/*`, `/p/*`, `/pf/*`, `/directory/user/*`, `/competitions/*/register`, etc.). Actual individual opportunity sitemap URLs use plural `/jobs/<slug>-<id>` and `/internships/<slug>-<id>`, which match zero `Disallow` rules and remain implicitly allowed under `User-agent: *`.
2. **Sitemaps Inspected:**
   - `GET https://unstop.com/sitemap` -> HTTP `200` (`text/xml; charset=UTF-8`), **`sitemapindex`** with **`765`** child sitemaps (`has_lastmod: true`, e.g. `https://unstop.com/sitemaps/opportunity/sitemap1.xml`…).
   - `GET https://unstop.com/sitemaps/opportunity/sitemap1.xml` -> HTTP `200`, **`urlset`** with **`2,000`** entries (`has_lastmod: true`), containing individual `/jobs/...` and `/internships/...` listing URLs (whereas `sitemap765.xml` returned `200` with `0` entries).
   - `GET https://unstop.com/sitemaps/static-sitemap.xml` -> HTTP `200`, flat **`urlset`** with **`525`** entries (`has_lastmod: false`), containing **`124`** `/job/...` and **`310`** `/internship/...` SEO/city landing routes (e.g. `/job/jobs-in-hyderabad`, `/internship/internship-in-pune`) rather than individual listings.
3. **HTML Page Inspection (9 pages fetched: 5 directory routes + 4 individual listings from `opportunity/sitemap1.xml`):**
   - `https://unstop.com/job/jobs-in-hyderabad` (`job` directory, `200 OK`) — `34,865` B, `has_app_root=true`, `application/ld+json JobPosting`: **No**, `__NEXT_DATA__`: **No** (Angular CSR shell)
   - `https://unstop.com/job/jobs-in-delhi` (`job` directory, `200 OK`) — `34,865` B, `has_app_root=true`, `JobPosting` JSON-LD: **No**, `__NEXT_DATA__`: **No**
   - `https://unstop.com/job/jobs-in-mumbai` (`job` directory, `200 OK`) — `34,865` B, `has_app_root=true`, `JobPosting` JSON-LD: **No**, `__NEXT_DATA__`: **No**
   - `https://unstop.com/internship/internship-in-pune` (`internship` directory, `200 OK`) — `34,865` B, `has_app_root=true`, `JobPosting` JSON-LD: **No**, `__NEXT_DATA__`: **No**
   - `https://unstop.com/internship/internship-in-hyderabad` (`internship` directory, `200 OK`) — `34,865` B, `has_app_root=true`, `JobPosting` JSON-LD: **No**, `__NEXT_DATA__`: **No**
   - `https://unstop.com/jobs/software-development-engineer-1-cashfree-payments-1852519` (`job` listing, `200 OK`) — byte-identical `31,301` B, `visible_text_chars: 104`, `has_app_root=true`, `JobPosting` JSON-LD: **No**, `__NEXT_DATA__`: **No**, `__next_f`: **No**
   - `https://unstop.com/jobs/associate-software-engineer-agilon-health-inc-1841728` (`job` listing, `200 OK`) — `31,301` B, `visible_text_chars: 104`, `has_app_root=true`, `JobPosting` JSON-LD: **No**, `__NEXT_DATA__`: **No**
   - `https://unstop.com/internships/software-engineering-internship-visa-inc-1845045` (`internship` listing, `200 OK`) — `31,301` B, `visible_text_chars: 104`, `has_app_root=true`, `JobPosting` JSON-LD: **No**, `__NEXT_DATA__`: **No**
   - `https://unstop.com/internships/business-strategy-internship-genpact-1839338` (`internship` listing, `200 OK`) — `31,301` B, `visible_text_chars: 104`, `has_app_root=true`, `JobPosting` JSON-LD: **No**, `__NEXT_DATA__`: **No**
4. **Trimmed Non-PII Samples:**
   - **Sitemap sample (`opportunity/sitemap1.xml`, `urlset`, `<lastmod>` present):**
     `https://unstop.com/jobs/software-development-engineer-1-cashfree-payments-1852519`, `https://unstop.com/internships/software-engineering-internship-visa-inc-1845045`
   - **Individual listing HTML payload (`31,301` B Angular `<app-root>` bootstrap shell):**
     Generic `<title>` and `visible_text_preview`: `"Unstop - Competitions, Quizzes, Hackathons, Scholarships and Internships for Students and Corporates"` (`has_job_posting_ld_json: false`, `has_next_data: false`). Zero job attributes are embedded in the unrendered HTML response.
5. **Final Unstop Decision (`ADR-045` — No Server Fetch / Student Capture Only):**
   - **Browser Inspection (`Hero`, incognito, no login):** Confirmed Unstop listing pages hydrate via `https://unstop.com/api/v2/public/competition/<id>?round_lang=1`, supplying rendered opportunity title, description, requirements, rounds/timelines, and listing metadata.
   - **Robots Compliance Block:** `robots.txt` allows `/api/public/*` only — **not** `/api/v2/public/*`, which falls under `Disallow: /api/*`. Therefore GetSwydd permanently rejects `public_fetch` (JS-only HTML shell) and `public_api` (`/api/v2/public/` disallowed by `robots.txt`), never calls or probes Unstop APIs from either server or extension, sets Unstop `allowed_methods: ["user_capture"]` only in `P2-M1`, and locks [unstop_spike.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/scripts/unstop_spike.py) as a historical one-off artifact that must never be re-run.
   - **Final Milestone Sequence:** `P2-M1` (source policy + origin fields) -> `P2-M2` (student capture; paste text; private) -> `P2-M3` (extension 5a Save to GetSwydd; rendered DOM on click only) -> `P2-M4` (Apply Kit, ZDR + paid-tier gated) -> `P2-M5` (extension 5b/5c autofill) -> `P2-M6` (Gmail optional) -> `P2-M7` (hardening & release).

---

## 3. What Was Tested (Real Results)

- **Backend Lint & Typecheck:**
  - `.venv\Scripts\ruff.exe check app tests scripts`: **`All checks passed!`**
  - `.venv\Scripts\ruff.exe format --check app tests scripts`: **`154` files already formatted**
  - `.venv\Scripts\mypy.exe app tests scripts`: **`Success: no issues found in 154 source files`**
- **Database Migrations (`docker compose up -d`, `.venv\Scripts\alembic.exe upgrade head`):**
  - `getswydd-postgres-1` (`healthy`), `getswydd-mailpit-1` (`healthy`), `alembic upgrade head` passed (`0012_m8_notifications_table`).
- **Full Backend Test Suite (`.venv\Scripts\pytest.exe -v` — 90 unit + 53 Postgres integration):**
  - **`143 passed, 0 failed`** (`4` pre-existing `httpx` cookie deprecation warnings) in **`277.26s` (`0:04:37`)** — covering all unit (`90/90`) and PostgreSQL integration (`53/53`) suites cleanly.
- **Offline Synthetic Eval (`.venv\Scripts\python.exe -m evals.run_eval --mode synthetic --split all`):**
  - **`16/16`** cases passed (`offline-fake`): Contact **`100.0%`**, Seniority **`100.0%`**, Post-filter skill P/R **`0.988 / 1.000`**, **`0`** DPDP forbidden-field / contact / unverified URL leaks.
- **Frontend CI (`cd frontend`):**
  - `npm ci`: passed (`added 679 packages` in `47s`)
  - `npm run lint`: **`0` errors**
  - `npm run typecheck`: **`0` errors**
  - `npm test`: **`8 test files passed (8)`, `49 tests passed (49)`**
  - `npm run build`: Next.js `16.4.6` compiled cleanly (**`19/19`** routes)
- **Playwright UI Verification (`next start -p 3101` + `verify_p2m0_ui.mjs`):**
  - `/terms`: **`0` console errors**, **`0` horizontal overflow** across `320`/`375`/`768`/`1280` px in light and dark mode, **`0` `@axe-core/playwright` violations** across all 6 captures.
  - `/`: **`0` console errors**, **`0` horizontal overflow** across `375`/`768`/`1280` px across `StatementCapabilitiesSection`, `StudentTimelineSection`, `JobOrbitSection` (`#api-orbit`), and `FeaturesFaqSection`; verified updated honest copy text and absence of removed claims.
- **Screenshots Captured (Brain Artifact Directory):**
  - `/terms` light + dark (`375`, `768`, `1280`): `p2m0-terms-light-mobile-375.png`, `p2m0-terms-light-tablet-768.png`, `p2m0-terms-light-desktop-1280.png`, `p2m0-terms-dark-mobile-375.png`, `p2m0-terms-dark-tablet-768.png`, `p2m0-terms-dark-desktop-1280.png`
  - `/` `StatementCapabilitiesSection`: `p2m0-home-capabilities-mobile-375.png`, `p2m0-home-capabilities-tablet-768.png`, `p2m0-home-capabilities-desktop-1280.png`
  - `/` `StudentTimelineSection`: `p2m0-home-timeline-mobile-375.png`, `p2m0-home-timeline-tablet-768.png`, `p2m0-home-timeline-desktop-1280.png`
  - `/` `JobOrbitSection` (`#api-orbit`): `p2m0-home-orbit-mobile-375.png`, `p2m0-home-orbit-tablet-768.png`, `p2m0-home-orbit-desktop-1280.png`
  - `/` `FeaturesFaqSection` (`#features-faq`): `p2m0-home-faq-mobile-375.png`, `p2m0-home-faq-tablet-768.png`, `p2m0-home-faq-desktop-1280.png`

---

## 4. Known Issues & P2-M7 Carryover

1. **Pre-existing Landing `/` Axe Accessibility Violations (left untouched in P2-M0 per scope rule):**
   - `color-contrast` (`serious`) on small muted eyebrow/step codes (`.tracking-[0.22em]`, `#183F60/45` timeline step markers, `.mt-5`, `.sm:text-sm` body opacity) on `/`.
   - `nested-interactive` (`serious`) on `.scale-[1.04]` in the showcase/orbit markup.
   - **Carryover to P2-M7 Hardening List:** **Fix landing accessibility violations and re-run Lighthouse on `/`.**
2. **Unstop Server Fetch & API Probing Permanently Cancelled (`ADR-045`):** Do not re-run `backend/scripts/unstop_spike.py` and do not call `/api/v2/public/*` from backend or extension code.

---

## 5. What Milestone P2-M1 Depends On

- **Approved P2-M0 Baseline (`p2-m0-approved` merged into `main`):**
  - `P2-M1` implements `backend/config/source_policy.json`, `SourcePolicy.require(source, method)` (`PolicyViolationError`), migration `0013` (`job_sources.kind` + `jobs.origin` + `jobs.source_label`), tests verifying Unstop refuses both `"public_fetch"` and `"public_api"` while allowing `"user_capture"`, tests verifying `internshala`/`naukri`/`linkedin` remain completely blocked, and UI `source_label` attribution.

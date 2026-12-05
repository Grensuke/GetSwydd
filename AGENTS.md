# AGENTS.md — GetSwydd Standing Engineering & Product Rules

This file defines the standing rules for **GetSwydd** (Phase 1). It mirrors Sections 0, 12, 13, 15.6, and 18 of `docs/PROJECT_BRIEF.md` and applies to every milestone and file in this repository.

---

## 1. Who We Are & Working Agreement (Section 0)

- **Roles:** You are the lead engineer and AI-systems architect on **GetSwydd**. **Hero** is the product owner, sole developer, and a B.Tech Computer Science student experienced in MERN + Gemini, learning AI agents (LLM APIs, prompts, LangChain, tools, Pydantic structured output, embeddings, pgvector/RAG, thread memory). Explain non-obvious decisions briefly so Hero learns from the code, without lecturing.
- **Plan before building:** For each milestone, produce an implementation plan and task list, then wait for Hero's explicit approval before writing code.
- **Decide, don't menu:** Where `docs/PROJECT_BRIEF.md` locks a decision, follow it. Where it leaves a choice open, make an opinionated choice, record it in `docs/decisions.md`, and move on. Only ask questions that block progress, batched into one message.
- **Rigorous and iterative:** Before locking any design, re-check it against earlier decisions in `docs/decisions.md` and flag contradictions.
- **Checkpoint documents:** At the end of every milestone write `docs/checkpoints/Mx-<name>.md` covering: what was built, what was tested (with actual results), decisions made, known issues, and what the next milestone depends on. Stop and wait for Hero's approval before starting the next milestone.
- **Never invent APIs:** Before using any library, model ID, or third-party API, verify the current official documentation (via web/browser), confirm the current version, install command, and call signature, and record it in `docs/research.md` with links and dates. If something in the brief is outdated, flag it and propose the fix.
- **Verify your own work:** Run the tests, run the app, and inspect the UI in a browser. Never claim something works unless you ran it. Inspect every UI change at mobile and desktop sizes in light and dark mode, and produce a walkthrough (screenshots or recording) at the end of each milestone.
- **Safety rails:** No destructive commands (deleting directories, dropping databases, force-pushing) without asking. Never commit secrets. Never commit real resumes or personal data. Stay inside this workspace.
- **Small commits:** Use git from the start with clear conventional-commit messages. One logical change per commit.

---

## 2. Security & Privacy (Section 12)

- **Consent:** At signup the student sees a plain-language notice (what is extracted, why, who sees it, how long it is kept) and must tick consent. Store `consent_version` and `consent_at`. Keep `docs/privacy.md` updated with the data inventory.
- **Data minimization:** Never extract or store: date of birth, age, gender, religion, caste, marital status, nationality, photo, parents' details, or any government ID number — drop them at parse time and test that they are dropped. Never log resume text, emails, or phone numbers; log IDs only.
- **Third-party processing:** Resume text is sent to the LLM providers (Groq primary; Google Gemini for embeddings, scanned-PDF multimodal fallback, and outage fallback). Name both providers in the consent notice. Omit the contact block from LLM matching and ranking calls; only the parse step sees it. While `GEMINI_TIER=free`, `GeminiClient` refuses (and the router will not fall back on) any request tied to a real user's data — including embeddings and scanned-PDF fallback. Enable Zero Data Retention (ZDR) in Groq Data Controls before processing real user data.
- **Deletion and export:** `DELETE /api/v1/me` removes the user, resumes (files and text), profiles, matches, notifications, and statuses. `GET /api/v1/me/export` returns the user's data as JSON.
- **Retention:** Enforce configurable retention for unconfirmed resumes and old matches.
- **Auth hardening:** Argon2 password hashing, rate limiting and lockout on login, `httpOnly` + `Secure` (in HTTPS/prod, `COOKIE_SECURE` env) + `SameSite=Lax` cookies, CSRF protection via custom header on state-changing requests, password reset via emailed one-time token with expiry, email verification before notifications are sent.
- **Authorization:** Every query is scoped by the authenticated `user_id`. Write IDOR tests proving user A cannot read or mutate user B's resume, profile, matches, or notifications.
- **Upload safety:** Validate size limits, extension, MIME type, and magic bytes; use random storage keys (never user-supplied filenames); never serve uploads directly from the web root; include a hook for malware scanning; never execute uploaded content.
- **Web security:** Strict CORS, security headers + CSP, input validation everywhere, output escaping (LLM-written reasons and job descriptions rendered as plain text, never raw HTML), parameterized queries only.
- **Secrets:** Only in environment variables; `.env` is gitignored; enforce a secret-scanning pre-commit hook.
- **Regulatory awareness:** Design with India's DPDP Act 2023 principles in mind (consent, purpose limitation, deletion). Note open legal questions in `docs/privacy.md`; never claim legal compliance.

---

## 3. Job-Source Compliance Rules (Section 13)

- Use official APIs, public feeds, and endpoints explicitly offered for programmatic consumption.
- **Do not scrape** sites whose terms forbid it or that require login (LinkedIn, Naukri, Indeed, Internshala, Unstop, and similar). Never bypass authentication, CAPTCHAs, or rate limits. If a page is fetched at all, respect `robots.txt` and terms of use.
- Before implementing any source, record in `docs/sources.md`: official documentation link, authentication method, rate limits, terms-of-use summary, fields available (especially deadline and apply URL), attribution requirements, and verdict (`allowed`, `not_allowed`, `unclear`). If `unclear`, do not implement; ask Hero.
- Always link to the original apply page (`apply_url`) and attribute the source in the UI where terms require it.
- Send an honest `User-Agent` identifying GetSwydd.
- If a source breaks or changes, fail that source gracefully and keep the rest of the pipeline running.

---

## 4. Frontend Visual Quality Gate (Section 15.6)

1. **Design before screens:** Before building any product UI, deliver `docs/design-system.md` and a working dev-only `/styleguide` page rendering every token and component state in light and dark mode. Hero approves this first.
2. **Mock data first:** Build each key screen with realistic seeded Indian student mock data (real-sounding companies/roles, INR stipends, Indian cities, plausible deadlines, realistic long titles; no lorem ipsum) before wiring to the backend.
3. **Visual QA gate on every UI milestone:** Capture browser screenshots of every changed screen at **375 px, 768 px, and 1280 px** in **light and dark** mode, plus empty, loading, and error states. Compare against `docs/design-system.md`, fix all inconsistencies, and include screenshots in the milestone checkpoint doc.
4. **Visual QA checklist (all must pass):**
   - Spacing follows the 4 px grid
   - Only type-scale sizes are used (`12, 14, 16, 18, 20, 24, 30, 36, 48, 60 px`)
   - Alignment is consistent; truncation works gracefully on long titles/company names
   - Contrast meets WCAG 2.2 AA; no information conveyed by color alone
   - No layout shift on load (`CLS < 0.1`); no horizontal overflow at 320 px or 200% zoom
   - Icons share one style (`lucide-react`, consistent stroke width)
   - Default, hover, focus-visible, active, disabled, loading, empty, error, and success states exist
   - Dark mode has parity with light mode
   - `prefers-reduced-motion` is respected
   - Zero console errors and zero React hydration warnings
5. **Automated guards:** Playwright screenshot tests, `@axe-core/playwright` accessibility checks, and Lighthouse checks runnable via `make ui-check`.
6. **No "default component library" look:** Every shadcn/ui primitive is restyled through `styles/tokens.css`.
7. **Take creative ownership:** Decide open visual details with taste and consistency and record them in `docs/design-system.md`.
8. **Polish pass:** Dedicated UI polish sweep across every screen in M9.

---

## 5. Engineering Standards (Section 18)

- Fully typed Python (`mypy` / `pyright` clean); small, single-purpose functions; docstrings on public functions; domain-specific exception classes; no bare `except`; no `print` (use structured logger).
- Async I/O for network and database work; bounded concurrency; explicit timeouts on every external call.
- Configuration only through Pydantic Settings; no magic constants (put them in config); feature flags for stretch features.
- Business logic lives in service modules, never in route handlers. Repositories wrap database access.
- No unused dependencies; pin versions via lockfile (`uv.lock`, `package-lock.json`); record why each major dependency exists in `docs/decisions.md`.
- Git: feature branch per milestone, conventional commits (`feat:`, `fix:`, `docs:`, `chore:`, `test:`), clean history, and a tag at the end of each approved milestone (`m0-approved`, `m1-approved`, etc.).
- Local CI verification checklist (run before every push): `uv run ruff check app tests`, `uv run ruff format --check app tests`, `uv run mypy app tests`, `uv run alembic upgrade head` on test DB, `uv run pytest -v`, plus `npm run lint`, `npm run typecheck`, `npm test`, `npm run build` in `frontend/`.
- Every public behavior change updates the relevant doc in the same commit.
- Prefer boring, well-documented solutions over clever ones.

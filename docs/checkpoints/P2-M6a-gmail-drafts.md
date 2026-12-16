# Milestone Checkpoint — P2-M6a: Gmail Draft Preparation, Verified Attachment HMAC & "Open in Gmail"

- **Milestone:** `P2-M6a` (`GmailDraftService`, zero-OAuth draft review, verified attachment content hashing, `"Open in Gmail"` compose URLs, cross-job same-recipient cooldown guard)
- **Branch:** `p2/m6-gmail-send` (cut from `main` `006beb9`)
- **Date:** `2026-12-16`
- **Status:** **APPROVED (`p2-m6a-approved`)** — Manual browser check completed by Hero; **`P2-M6b` (Google OAuth `gmail.send`) is parked on the deferred list** with design notes preserved below and in `ADR-051`.

---

## 1. What Was Built

### Schema & Config (`0019_p2_m6a_gmail_drafts`)
- **Migration [0019_p2_m6a_gmail_drafts.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/alembic/versions/0019_p2_m6a_gmail_drafts.py) & [application.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/db/models/application.py):**
  - Widens `ck_app_approval_logs_event_type` to add `'gmail_send_approved'`, `'gmail_send_succeeded'`, and `'gmail_send_failed'` (Condition 1: approval and live send outcome remain strictly separate events). Reversible `downgrade()` removes rows using the erasure-guarded session flag so trigger invariants hold.
  - Adds `application_email_dispatches` (`uq_app_email_dispatches_user_job`, `ix_app_email_dispatches_recipient_cooldown`) storing normalized recipient, `recipient_source` (`apply_url_mailto | manual_typed`), `recipient_unverified`, subject, plain-text body, `payload_hmac_sha256`, attachment metadata + `attachment_sha256` content digest, and delivery `status` (`prepared | approved | sending | sent | failed | unknown`) ready for `P2-M6b` ambiguous-timeout locking (Condition 2).
- **Config ([config.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/core/config.py) & [.env.example](file:///c:/Users/STARK/Documents/GetSwydd/.env.example)):**
  - `ENABLE_GMAIL_SEND=false` default, `GMAIL_DAILY_SEND_LIMIT=5`, `GMAIL_SAME_RECIPIENT_COOLDOWN_DAYS=14`, `GMAIL_SAME_RECIPIENT_POLICY="warn"` (`warn | block`), `GMAIL_COMPOSE_MAX_URL_CHARS=1800`.
- **Export & Right to Erasure ([account_repo.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/db/repositories/account_repo.py), [account_service.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/services/account_service.py), [auth.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/schemas/auth.py)):**
  - `GET /api/v1/me/export` includes `application_email_dispatches`; `DELETE /api/v1/me` cascades cleanly across dispatches and append-only approval logs.

### Backend Service, Security & API
- **Draft Preparation, Attachment Hashing & HITL Approval ([gmail_draft_service.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/services/gmail_draft_service.py), [gmail.py schemas](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/schemas/gmail.py), [gmail.py router](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/api/gmail.py)):**
  - `GET /api/v1/jobs/{job_id}/gmail`, `POST /api/v1/jobs/{job_id}/gmail/prepare` (`require_csrf`), `POST /api/v1/jobs/{job_id}/gmail/approve` (`require_csrf`), all returning `Cache-Control: no-store` and isolating cookies vs extension Bearer tokens.
  - **Zero-LLM / Zero-OAuth Starter Drafts:** Deterministic template grounded in confirmed profile/resume context; starter draft extracts normalized email only from explicit `mailto:` job `apply_url`s.
  - **Opt-In Resume Attachment (`attach_resume=False` default, Condition 4):** Reads live bytes via `StorageBackend`, sanitizes filename via `sanitize_filename` + strict ASCII MIME header sanitization, previews sanitized filename + `size_bytes` + SHA-256 content hash, and binds `(attachment_resume_id, attachment_filename, attachment_sha256, attachment_size_bytes)` into `payload_hmac_sha256` (`409 PAYLOAD_DRIFT` if draft text OR underlying resume file bytes change before approval).
  - **Header Injection & Recipient Safety (Conditions 3 & 6):** Blocks CR/LF/NUL characters and multi-recipient lists (`validate_single_recipient_email`, `validate_header_safe_subject`), warns permanently on manually typed addresses (`recipient_unverified=True`, reminding students that most postings use ATS forms) plus host mismatches against `apply_url`, and enforces cross-job `14`-day same-recipient cooldown (`warn` acknowledgment or `block` `409 SAME_RECIPIENT_COOLDOWN`).
  - **Approval Semantics (Condition 1):** `POST /approve` logs `'gmail_send_approved'` and moves `dispatch.status` + `applications.status` to `'approved'` — never `'submitted'` and never marks `user_job_status` as `'applied'`.
  - **`"Open in Gmail"` Fallback:** Safely URL-encoded `https://mail.google.com/mail/?view=cm&fs=1&...` link bounded to `1800` chars with truncation notice when long drafts are trimmed for URL safety.

### Frontend UI & Type Generation
- **OpenAPI Types & Components ([api.d.ts](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/types/api.d.ts), [api-client.ts](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/lib/api-client.ts), [gmail-draft-section.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/gmail-draft-section.tsx), [apply-kit-panel.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/src/components/apply-kit-panel.tsx)):**
  - Renders `<GmailDraftSection>` inside `#apply-kit` with editable recipient/subject/plain-text body, prominent unverified-recipient and duplicate-recipient notices, strictly opt-in resume attachment checkbox (`default=false`) displaying sanitized filename, formatted size, and SHA-256 hash lock once frozen, `"Prepare & freeze email draft"`, `"Approve email payload"`, `"Approved (not sent yet)"` badge, explicit `enable_gmail_send === false` notice, and always-available `"Open in Gmail"` link.
  - Updates `ApplyKitPanel` approval log display labels for `gmail_send_approved`, `gmail_send_succeeded`, and `gmail_send_failed`.

### Architecture & Compliance Docs
- Updated [decisions.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/decisions.md) (`ADR-051`), [data-model.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/data-model.md), and [privacy.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/privacy.md).

---

## 2. Verification Results (All Observed Directly)

### Backend Lint, Typecheck, Migration & Pytest
- `backend/.venv/Scripts/python.exe -m ruff check app tests evals`: **`All checks passed!`** (`0` errors)
- `backend/.venv/Scripts/python.exe -m ruff format --check app tests evals`: **`216 files already formatted`**
- `backend/.venv/Scripts/python.exe -m mypy app tests evals`: **`Success: no issues found in 208 source files`**
- `backend/.venv/Scripts/python.exe -m alembic -c alembic.ini upgrade head`: upgraded dev DB cleanly from `0018_p2_m5_extension_apply` to `0019_p2_m6a_gmail_drafts`.
- Full pytest suite (`backend/.venv/Scripts/python.exe -m pytest -v`): **`261 passed, 4 warnings in 427.40s`**, including:
  - [test_p2_m6a_gmail_draft_unit.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/unit/test_p2_m6a_gmail_draft_unit.py) (`7/7` passed): CR/LF/NUL & bulk recipient rejection, schema strictness & `attach_resume=False` default, path-traversal/MIME filename sanitization, single-byte attachment content SHA-256 HMAC sensitivity, Open-in-Gmail URL truncation cap, `mailto:` vs `manual_typed` warnings.
  - [test_p2_m6a_gmail_drafts.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/integration/test_p2_m6a_gmail_drafts.py) (`3/3` passed): reversible `0019` upgrade/downgrade with trigger-guarded `application_approval_logs` cleanup, opt-in attachment byte-swap `409 PAYLOAD_DRIFT`, `gmail_send_approved` without `submitted`/`applied`, cross-job `14`-day cooldown (`warn` ack + `block` `409`), cross-user IDOR (`404` job / `422` resume), `GET /me/export`, `DELETE /me` cascade, CSRF `403`, and extension Bearer rejection `401`.

### Frontend Lint, Typecheck, Unit Tests, Production Build & Playwright Visual/Axe QA
- `cd frontend && npm run lint`: **`0` warnings / `0` errors**
- `cd frontend && npm run typecheck`: **`next typegen && tsc --noEmit` clean (`0` errors)**
- `cd frontend && npx vitest run --maxWorkers=2`: **`13/13 test files, 62/62 tests passed`** (including [p2-m6a-gmail-drafts.test.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/tests/unit/p2-m6a-gmail-drafts.test.tsx) and updated path-aware mocks in [p2-m4b-apply-kit.test.tsx](file:///c:/Users/STARK/Documents/GetSwydd/frontend/tests/unit/p2-m4b-apply-kit.test.tsx)).
- `cd frontend && npm run build`: **Next.js 16.4.6 production build succeeded**.
- `cd frontend && npx playwright test tests/visual/p2-m6a-gmail-drafts.spec.ts` (against live `uvicorn --loop app.core.loop:selector_loop_factory` + `next start --port 3000`): **`1 passed (17.6s)`**, `0` console/page errors, `0` Axe WCAG 2.2 AA violations across all `375 px`, `768 px`, and `1280 px` light/dark captures, and `0` horizontal overflow at `320 px` (`hero.m6a.qa.*` ephemeral QA user + binary cleaned after run).

### Visual QA Screenshots Captured (Inspected)
All saved in [brain artifacts](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7):
- [p2m6a-job-gmail-light-mobile-375.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/p2m6a-job-gmail-light-mobile-375.png), [p2m6a-job-gmail-dark-mobile-375.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/p2m6a-job-gmail-dark-mobile-375.png)
- [p2m6a-job-gmail-light-tablet-768.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/p2m6a-job-gmail-light-tablet-768.png), [p2m6a-job-gmail-dark-tablet-768.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/p2m6a-job-gmail-dark-tablet-768.png)
- [p2m6a-job-gmail-light-desktop-1280.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/p2m6a-job-gmail-light-desktop-1280.png), [p2m6a-job-gmail-dark-desktop-1280.png](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/p2m6a-job-gmail-dark-desktop-1280.png)

---

## 3. Decisions, Known Limitations & `P2-M7` OAuth Checklist Carryover

- **Decisions:** Recorded cleanly in `ADR-051` ([decisions.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/decisions.md)).
- **`P2-M6b` Parked on Deferred List (Design Notes Preserved):** No Google OAuth credentials, token storage table, OAuth callback/revoke endpoints, or live Gmail `messages/send` client code were added (`ENABLE_GMAIL_SEND=false`). **`P2-M6b` is formally deferred** until post-Phase 2 / OAuth readiness; when scheduled, implement directly from [decisions.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/decisions.md) (`ADR-051`: Condition 2 ambiguous `sending` row lock with zero auto-retry, Condition 5 row-locked token refresh + local token deletion even if Google revoke fails, Condition 7 Google OAuth production verification).
- **`P2-M7` Hardening Carryover (Condition 7 — Google OAuth Verification Steps):**
  1. Complete Google Search Console **authorized domain** verification for the production GetSwydd domain.
  2. Ensure the deployed **`/privacy` page** matches Google API Services User Data Policy & clearly explains restricted `https://www.googleapis.com/auth/gmail.send` scope (user-triggered send only; zero `gmail.readonly`).
  3. Configure and submit the **OAuth consent screen** (homepage, `/privacy`, `/terms`, scope justification video) for Google Cloud verification before opening OAuth connect to external users (`P2-M6b` dev testing can use Google Cloud Test Users until verified).
  4. Re-verify pre-existing `P2-M7` carryovers (`P2-M3` rejection-reason links, Web Store `EXTENSION_ALLOWED_ORIGINS`, landing page `/` Axe items).

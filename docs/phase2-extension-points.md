# GetSwydd — Phase 2 Extension Points (`PROJECT_BRIEF.md` §19)

> Phase 1 intentionally ships discovery, matching, tracking, and alerts without automated job submission. This document locks the architectural extension points so Phase 2 human-in-the-loop (HITL) auto-apply integrates cleanly without breaking Phase 1 data, privacy, or compliance boundaries.
>
> **Phase 2 Decisions (`2026-12-13`):** Architectural choices for Phase 2 are finalized in [docs/decisions.md](decisions.md) (`ADR-039`–`ADR-045`) and [GETSWYDD_PHASE2_KICKOFF_PROMPT.md](../GETSWYDD_PHASE2_KICKOFF_PROMPT.md). Specifically:
> - **Section 4 below (Sandboxed HITL Browser Worker) is superseded for Phase 2 by the Chrome Manifest V3 extension-first design (`ADR-043`)**; student browser actions run on click inside the student's own Chrome session rather than on a server-side browser worker.
> - **Unstop policy (`ADR-045`):** Server-side fetching and Unstop API calls are permanently disallowed; the Chrome extension reads **only** the rendered DOM of the student's active tab on click and makes **zero** extra requests to Unstop or Unstop APIs.
> - **Phase 2 Implementation Status (`2026-12-16`):**
>   - **Shipped:** `P2-M1` (`source_policy.json` + `origin`/`source_label`), `P2-M2` (private student paste capture `/capture`), `P2-M3` (extension 5a Save to GetSwydd), `P2-M4a` (local `BAAI/bge-small-en-v1.5` `384`-d embeddings, `$0`), `P2-M4b` (encrypted Apply Kit answers, checklist/copy, `"Mark as applied"` + HMAC logs), `P2-M5` (extension 5b/5c DOM autofill + zero-PII semantic matcher on Greenhouse/Lever/Unstop with mandatory human review and zero submit), `P2-M6a` (deterministic email drafts, opt-in resume SHA-256 HMAC attachment, `"Open in Gmail"`, zero OAuth), `HW-R1` (natural-language search & saved-search alerts), `HW-R2` (evidence-grounded resume tailoring & cover letters with deterministic verifier).
>   - **Deferred / Parked:** `P2-M4c` (arbitrary free-text Apply Kit form question AI answers) and `P2-M6b` (Google OAuth `gmail.send` direct API send; design notes preserved in `ADR-051` and `docs/checkpoints/P2-M6a-gmail-drafts.md`).
>   - **Active Closeout:** `P2-M7` (hardening, pairing/TTL tightening, copy/docs honesty, security & fresh-clone QA, demo readiness).

---

## 1. Phase 1 Foundations Already Preserved

- **Confirmed Source-of-Truth Candidate Data:** `resumes` (unmodified binary via `StorageBackend` + random `storage_key`) paired with versioned, user-confirmed `profiles` + evidence-backed `profile_skills` (`confirmed_by_user = TRUE`).
- **Action Tracking & Apply Destination:** Every ingested opportunity retains its canonical `jobs.apply_url`, and `user_job_status` already models `new | saved | dismissed | applied` independently of `matches` expiry/refresh cycles.
- **Non-PII Lifecycle Ledger:** `audit_events` captures append-only event types (`signup`, `account_exported`, `account_deleted`, `email_unsubscribed`, etc.) with `user_id` (`ON DELETE SET NULL`) and ID-only `meta_json`.
- **Service-Layer Isolation:** Matching (`app/matching/*`, `app/services/match_service.py`), resume parsing (`app/resume/*`, `app/services/resume_service.py`), ingestion (`app/jobs/*`), and notifications (`app/notifications/*`) are pure typed services decoupled from FastAPI route handlers (`AGENTS.md` §5).

---

## 2. Phase 2 Application Data Model & Approval State Machine

### 2.1 `applications` Entity
Introduce a dedicated `applications` table (one row per `(user_id, job_id)` submission attempt, distinct from quick manual `user_job_status='applied'`):

- **Strict State Machine:**
  `draft` → `awaiting_approval` → `approved` → `submitted` → (`confirmed` | `failed`)
  - *Cancellation transitions:* `draft | awaiting_approval | approved` → `cancelled`
  - *Invariant:* **Nothing transitions to `submitted` without an explicit `approved` record backed by a matching human approval event.**

```
draft ──(prefill ready)──▶ awaiting_approval ──(explicit user approve + OTP/password/session)──▶ approved
                                  │                                                              │
                             (cancel/edit)                                                 (worker submit)
                                  ▼                                                              ▼
                              cancelled                                              submitted ──▶ confirmed / failed
```

### 2.2 Immutable Approval Audit Log (`application_approval_logs`)
- Append-only table (no `UPDATE`/`DELETE` grants from app role; retained independently of UI draft edits) storing:
  `id`, `application_id`, `user_id`, `profile_id`, `resume_id`, `target_apply_url`, `payload_sha256` (hash of the exact frozen form answers + resume version reviewed by the student), `explicit_consent_version`, `approved_at`.
- Before the Phase 2 submission worker clicks submit on any external form, it verifies `payload_sha256` matches the prepared payload verbatim; any mismatch aborts cleanly (`failed` with `PAYLOAD_DRIFT`) and returns to `awaiting_approval`.

### 2.3 Application-Only Personal Details & Reusable `application_answers` Store
- **Strict Separation from Matching Prompts (`AGENTS.md` §2):** Personal fields required by job application portals (phone number, mailing address, work authorization, notice period, preferred start date, relocation willingness, portfolio/LinkedIn URLs, verified CGPA, demographic EEO opt-outs where strictly portal-required) live in a dedicated user-confirmed **`application_answers`** store (encrypted-at-rest columns for sensitive fields, explicit consent version bump), **never injected into Phase 1 matching or ranking LLM prompts**.
- Supports reusable canonical keys (`notice_period_days`, `cgpa_scale_10`, `earliest_join_date`, `github_url`, `linkedin_url`, `willing_to_relocate`) plus per-company custom question templates (`question_hash`, `answer_text`, `last_confirmed_at`).

---

## 3. `ApplicationProvider` Protocol & Terms Compliance

Define an explicit provider abstraction (`app/applications/providers/base.py`):

- **`GuidedFormProvider` (Default safe tier):** Opens the official `apply_url`, maps confirmed profile/answers into a copyable checklist or pre-filled browser extension assist, and logs `submitted` only when the student confirms submission.
- **`AutomatedATSProvider` (Strict allowlist only):** Implemented *only* for ATS portals whose official APIs or Terms of Service explicitly permit programmatic application submission (e.g., documented Greenhouse Harvest/Job Board POST application endpoints where company partner consent applies). Sites forbidding automation in `robots.txt` or Terms (LinkedIn, Naukri, Internshala, etc.) stay strictly **`GuidedFormProvider` (`not_allowed` for automation)**.

---

## 4. Sandboxed HITL Browser Worker Architecture *(Superseded for Phase 2 by `ADR-043`)*

> **Status (`2026-12-13`, `ADR-043`):** **Superseded for Phase 2** by the user-triggered Chrome Manifest V3 browser extension (`P2-M5`), which performs form capture and apply-kit autofill inside the student's own browser on explicit click without server-side headless crawling or stored third-party credentials. Kept below solely as a narrow future reference for ATS portals whose official terms explicitly allow automated server-side submission.

When permitted browser-assisted preparation runs (`draft` → `awaiting_approval`):
1. Runs in an **isolated, ephemeral sandboxed container** (`playwright` with per-run clean browser context, zero shared cookies/storage across users, strict egress allowlist restricted to the target ATS domain + CDN assets).
2. **Mandatory HITL Pause:** Worker fills fields and captures final form review screenshot/field summary → saves frozen `payload_sha256` and transitions application to `awaiting_approval` → sends notification (`action required before deadline`). Worker exits and releases container!
3. Only after the student explicitly clicks **Approve & Submit** in the GetSwydd review drawer (recording explicit per-application consent + `application_approval_logs` row) does a short-lived submission job run — **never auto-submitting on cron, timeout, or LLM decision**.
4. Any CAPTCHA, MFA challenge, or unexpected form step halts immediately and notifies the student (`manual_handoff` / `failed`), never attempting anti-bot/CAPTCHA bypass (`AGENTS.md` §3).

---

## 5. Multi-Agent Orchestration Readiness (LangGraph)

Phase 1 stage functions (`extract_text`, `sanitize_resume_profile`, `evaluate_job_filters`, `score_candidate_job`, `rerank_candidate_job`, `run_notification_rules`) are already stateless/pure or DB-repository-backed typed async units. In Phase 2, a LangGraph coordinator (e.g., `ResumeAgent`, `SearchAgent`, `ApplicationPrepAgent`) can wrap these existing service methods cleanly as typed nodes/tools with PostgreSQL checkpointing (`langgraph-checkpoint-postgres`) without rewriting core matching, privacy sanitization, or quota reservation logic.

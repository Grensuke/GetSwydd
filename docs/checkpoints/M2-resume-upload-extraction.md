# Milestone M2 Checkpoint — Resume Upload & Text Extraction

**Date:** 2026-12-02
**Branch:** `feat/m2-resume-upload`
**Status:** Ready for Review (M2 review fixes applied; awaiting Hero's approval before tagging `m2-approved` and starting M3)

---

## 1. What Was Built

- **Documentation, ADRs & Extension Guardrails:**
  - `docs/decisions.md`: recorded **ADR-015** (deferring live Gemini multimodal PDF fallback to M3 via `MultimodalExtractor` + `RESUME_SCANNED_NEEDS_OCR`, splitting `resumes.error` into `error_code` / `error_message`, config-driven `MIN_EXTRACTED_CHARS=200` / `MIN_EXTRACTED_ALPHA_RATIO=0.65`, and single-process startup orphan recovery note that multi-worker deployments would require a grace period or periodic sweep) and **ADR-016** (pure-Python magic-byte + `zipfile` container validation without trusting `Content-Type`, pre-parse ASGI upload size guard, and non-AGPL `reportlab` test-time fixture generation).
  - `docs/research.md`: logged verified `pdfplumber==0.11.11`, `python-docx==1.2.0`, `reportlab==5.1.3`, and `pillow==13.0.0` details.
  - `docs/data-model.md`: documented `0003_resumes_table` accurately (`file_sha256 VARCHAR(64)`, `RESUME_TOO_LITTLE_TEXT` and `RESUME_EXTRACT_ERROR` codes, ascending `ix_resumes_user_uploaded (user_id, uploaded_at)`, `uq_resumes_user_sha256`, `uq_resumes_user_version`, partial `uq_resumes_one_active_per_user`).
  - `docs/privacy.md`: updated `Last Updated: 2026-12-02`, documented Verhoeff Aadhaar / 16-digit VID / PAN / keyword-anchored Passport masking in `resumes.extracted_text` (while original uploaded binaries stay unmodified in private storage and other raw extracted text remains until deletion), marked automated 30-day/90-day retention purge as **planned for M9, not yet implemented**, and marked the self-serve Groq ZDR item resolved.
  - `docs/phase2-extension-points.md`: created with the Phase 2 DOB/application-details guardrail entry (zero DOB extraction/storage code in M2/M3).
  - `Makefile`: added `make fixtures` target generating Playwright synthetic fixtures without committing binaries, and wired `ui-check: fixtures`.
- **Backend Upload Guard, Storage, Concurrency, Extraction & API (`backend/`):**
  - `alembic/versions/0003_resumes_table.py` & `app/db/models/resume.py`: `resumes` schema where newly uploaded rows start `is_active = FALSE` and become active **only after extraction succeeds** (failed uploads never deactivate an active resume).
  - `app/core/upload_limit.py`: `UploadSizeLimitMiddleware` wrapped outermost around FastAPI enforcing `MAX_UPLOAD_MB` (`5 MB` + `256 KiB` multipart overhead) on `Content-Length` AND streamed `receive()` byte totals before FastAPI parses multipart bodies.
  - `app/core/config.py` & `app/main.py`: config-driven limits (`MAX_PDF_PAGES=10`, `MAX_EXTRACTED_CHARS=50000`, `RESUME_EXTRACTION_TIMEOUT_SECONDS=30`, `MAX_RESUMES_PER_USER=10`, `MIN_EXTRACTED_CHARS=200`, `MIN_EXTRACTED_ALPHA_RATIO=0.65`), production warning when `TRUSTED_PROXY_IPS` is empty, and startup recovery sweep failing all `uploaded`/`parsing` rows left over from a restart with `RESUME_INTERRUPTED`.
  - `app/storage/local.py`: `LocalDiskStorage.save` writes atomically via a same-directory temp file + `fsync` + `os.replace` with temp-file cleanup on failure.
  - `app/resume/pii_mask.py`: Verhoeff checksum validator masking 12-digit Aadhaar and 16-digit Aadhaar VIDs while skipping Indian mobile patterns (`+919876543210`, `91 9876543210`, `91-9876-543210`, `919876543210`, `"9876543210 8765432109"`) and Verhoeff-invalid numbers (`2345-6789-0123`), plus PAN and keyword-anchored Passport masking (leaving `"Roll No: B1234567"` intact).
  - `app/resume/extract_text.py`: `pdfplumber` (true `>= 24 pt` vertical-gutter two-column splitting, table extraction, recursive `PdfminerException` unwrapping for `RESUME_ENCRYPTED` vs `RESUME_CORRUPT`, `RESUME_TOO_MANY_PAGES`, `RESUME_SCANNED_NEEDS_OCR` + `MultimodalExtractor` hook) and `python-docx` (section headers/footers + `iter_inner_content()` + zip-bomb check + `RESUME_TOO_LITTLE_TEXT` for sparse DOCX text).
  - `app/db/repositories/resume_repo.py`, `app/services/resume_service.py`, `app/api/resumes.py`:
    - Per-user upload serialization via `pg_advisory_xact_lock(hashtext(:uid))` and `IntegrityError` (`uq_resumes_user_version`/`uq_resumes_user_sha256`) safety net returning `409 UPLOAD_CONFLICT` with blob cleanup.
    - Duplicate upload differentiation: `409 DUPLICATE_ACTIVE_RESUME`, `409 DUPLICATE_INACTIVE_RESUME` (`can_reactivate=True` only for `parsed`/`needs_review`/`confirmed`), `409 DUPLICATE_FAILED_RESUME` (`can_reactivate=False`, `can_reparse` only for retryable error codes), and `409 DUPLICATE_PROCESSING_RESUME`.
    - Atomic conditional `atomic_queue_reparse` (`409 RESUME_ALREADY_PROCESSING`), `activate_on_success=False` preservation on re-parse unless the user currently has no active resume (`activate_if_none_active`), and graceful `StaleDataError` handling if a resume is deleted mid-extraction.
    - `backend/tests/conftest.py`: `_override_db` yields a fresh `AsyncSession` per HTTP request matching production isolation so background task commits are immediately visible across requests.
- **Frontend Onboarding & User-Facing Copy (`frontend/`):**
  - `src/lib/resume-labels.ts`: `formatResumeError()` (friendly error copy + muted `Reference: CODE`), `formatExtractionSource()` (`"Read from your PDF"`, `"Read from your Word document"`), and `selectReadyActiveResume()` (`is_active && status === "parsed"`).
  - `src/components/onboarding-workspace.tsx` & `src/components/resume-upload-dropzone.tsx`: non-overlapping self-scheduling polling with backoff (`800 ms -> 2 s`) capped at ~90s showing `"This is taking longer than expected"` + **Retry** button, disabled **Re-parse**/**Delete** while `uploaded` or `parsing`, confirmation `Dialog` before delete, duplicate banner gating **Reactivate vN** / **Re-parse vN** by backend flags, accurate dropzone consent/masking summary, and removal of all internal milestone labels (`M2`, `M3`, `M4`, `M7`, `M8`, `M9`) across all app, auth, and marketing pages.

---

## 2. What Was Tested & Observed Results

| Check | Command | Result |
|---|---|---|
| DB Migration & Fixture CLI | `cd backend && .\.venv\Scripts\python.exe -m alembic upgrade head && .\.venv\Scripts\python.exe -m tests.fixtures.resume_builders --out ../frontend/tests/.fixtures` | **Passed** (`0003_resumes_table` applied; 5 synthetic `.pdf`/`.docx` fixtures generated cleanly) |
| Backend Lint & Types | `cd backend && .\.venv\Scripts\python.exe -m ruff check app tests && .\.venv\Scripts\python.exe -m mypy app tests` | **Passed** (`All checks passed!`; `0` mypy issues across `51` source files) |
| Backend Unit + Postgres Integration | `cd backend && .\.venv\Scripts\python.exe -m pytest -v` | **Passed** (`32 passed` in `27.46s`: `test_health.py` `4/4`, `test_auth_flow.py` `5/5`, `test_resumes_flow.py` `6/6` including `5s`/`45s` startup recovery, `reparse` concurrency/active preservation/mid-extraction delete, `asyncio.gather` concurrent upload lock & `409 UPLOAD_CONFLICT`, `409 DUPLICATE_FAILED_RESUME`/`DUPLICATE_PROCESSING_RESUME`, `test_auth_security.py` `5/5`, `test_core.py` `4/4`, `test_resume_extraction.py` `8/8` including `RESUME_TOO_LITTLE_TEXT` and atomic `LocalDiskStorage.save`) |
| Frontend Lint & Types | `cd frontend && npm run lint && npm run typecheck` | **Passed** (`eslint` clean; `next typegen && tsc --noEmit` clean) |
| Frontend Unit Tests | `cd frontend && npm test` | **Passed** (`4` files, `24 passed` in `12.11s`: `session-and-proxy` `6/6`, `auth-and-redirect` `5/5`, `styleguide-components` `3/3`, `resume-onboarding` `10/10` covering validation, empty/failed/processing/duplicate banners, ~90s polling cap, friendly labels, delete confirmation dialog, and `selectReadyActiveResume`) |
| Frontend Production Build | `cd frontend && npm run build` | **Passed** (`Next.js 16.4.6 Turbopack`: `19/19` routes + `Proxy` built cleanly) |
| Playwright E2E, Visual & Axe Gate | `cd frontend && npx playwright test --workers=2` (vs live `uvicorn --loop app.core.loop:selector_loop_factory` `:8000` + `next dev` `:3000` + Postgres + Mailpit) | **Passed** (`26 passed` in `1.9m`: `m2-onboarding.spec.ts` covers `onboarding-empty`, `onboarding-processing`, `onboarding`, `onboarding-failed`, and `onboarding-duplicate` states across `375 px / 768 px / 1280 px` in light & dark mode with `0` horizontal overflow, `0` WCAG 2.2 AA Axe violations, and `0` console errors alongside all M0/M1 tests) |

Visual walkthrough artifact with captured screenshots: [m2_walkthrough.md](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/m2_walkthrough.md).

---

## 3. Known Issues & M3 Carry-Over Notes

1. **Extraction timeout thread lifecycle (`asyncio.wait_for` + `to_thread`):** `asyncio.wait_for` cancels the awaiting coroutine and marks the DB row `RESUME_EXTRACTION_TIMEOUT`, while the synchronous `pdfplumber`/`python-docx` worker thread runs to completion in the background pool. Carry-over to **M3**: move CPU-bound parsing onto a dedicated bounded executor or worker process with explicit cancellation/isolation.
2. **Asymmetric multi-column PDF layout (30/70 sidebar resumes):** `_extract_pdf_sync` detects two columns around the geometric 50% page midpoint (`>= 24 pt` gutter). A 30/70 sidebar resume does not split cleanly around the 50% gutter and interleaves sidebar and main-column lines on the same horizontal band. Carry-over to **M3** layout-aware extraction / calibration.
3. **DOCX text boxes and merged table cells:** `python-docx` paragraph/table traversal skips DrawingML text boxes (`w:txbxContent`, silently omitted while still reporting `parsed`) and repeats merged horizontal/vertical table cell text once per spanned grid cell. Carry-over to **M3**.
4. **`MIN_EXTRACTED_ALPHA_RATIO=0.65` thin margin:** Synthetic/number-heavy valid resumes scored as close as `0.655` against the `0.65` floor (`MIN_EXTRACTED_CHARS=200`). Calibrate `min_extracted_alpha_ratio` against Hero's real resumes in **M3** before locking production thresholds.
5. **Deferred ADRs requiring Hero's explicit sign-off:** Confirm explicit sign-off on **ADR-015** (deferring live Gemini multimodal scanned-PDF fallback to M3; `RESUME_SCANNED_NEEDS_OCR` deterministic failure in M2) and **ADR-016** (validating uploads strictly by extension + magic bytes/`zipfile` container without rejecting on client `Content-Type`).
6. **Non-blocking test warning:** `tests/integration/test_auth_flow.py` emits `4` `httpx` `cookies=` deprecation warnings.

---

## 4. What M3 Depends On

M3 (**Resume Understanding, Taxonomy Normalization, Embeddings & Gold-Set Evals**) builds directly on:
- `resumes` (`id`, `user_id`, `extracted_text`, `status = 'parsed'`, `is_active`), `MultimodalExtractor` protocol, and atomic `LocalDiskStorage`.
- Hero's 10–15 real/consenting friends' resumes in `data/private/` (Groq-only while `GEMINI_TIER=free`, calibrating `min_extracted_alpha_ratio` and running `openai/gpt-oss-20b` vs `openai/gpt-oss-120b` + local-vs-Gemini embedding benchmarks).

**Next step:** Awaiting Hero's explicit review and approval before tagging `m2-approved` and starting **M3**.

# Milestone M2 Checkpoint — Resume Upload & Text Extraction

**Date:** 2026-12-02
**Branch:** `feat/m2-resume-upload`
**Status:** Ready for Review (awaiting Hero's approval before tagging `m2-approved` and starting M3)

---

## 1. What Was Built

- **Documentation, ADRs & Extension Guardrails:**
  - `docs/decisions.md`: recorded **ADR-015** (deferring live Gemini multimodal PDF fallback to M3 via `MultimodalExtractor` + `RESUME_SCANNED_NEEDS_OCR`, splitting `resumes.error` into `error_code` / `error_message`, and config-driven `MIN_EXTRACTED_CHARS=200` / `MIN_EXTRACTED_ALPHA_RATIO=0.65`) and **ADR-016** (pure-Python magic-byte + `zipfile` container validation, pre-parse ASGI upload size guard, and non-AGPL `reportlab` test-time fixture generation).
  - `docs/research.md`: logged verified `pdfplumber==0.11.11`, `python-docx==1.2.0`, `reportlab==5.1.3`, and `pillow==13.0.0` details.
  - `docs/data-model.md`: documented `0003_resumes_table` (`resumes` table, `uq_resumes_user_sha256`, `uq_resumes_user_version`, partial `uq_resumes_one_active_per_user`, `ix_resumes_user_uploaded`).
  - `docs/privacy.md`: updated `Last Updated: 2026-12-02`, documented Verhoeff Aadhaar / 16-digit VID / PAN / keyword-anchored Passport masking in `resumes.extracted_text` (while original uploaded binaries stay unmodified in private storage and other raw extracted text remains until deletion), and marked the self-serve Groq ZDR item resolved.
  - `docs/phase2-extension-points.md`: created with the Phase 2 DOB/application-details guardrail entry (zero DOB extraction/storage code in M2/M3).
  - `Makefile`: added `make fixtures` target generating Playwright synthetic fixtures without committing binaries (`.gitignore` excludes `*.pdf`, `*.docx`, `frontend/tests/.fixtures/`, `/storage/`, `/backend/storage/`).
- **Backend Upload Guard, Storage, Extraction & API (`backend/`):**
  - `alembic/versions/0003_resumes_table.py` & `app/db/models/resume.py`: `resumes` schema where newly uploaded rows start `is_active = FALSE` and become active **only after extraction succeeds** (failed uploads never deactivate an active resume).
  - `app/core/upload_limit.py`: `UploadSizeLimitMiddleware` wrapped outermost around FastAPI enforcing `MAX_UPLOAD_MB` (`5 MB` + `256 KiB` multipart overhead) on `Content-Length` AND streamed `receive()` byte totals before FastAPI parses multipart bodies (prevents downstream `400` conversion).
  - `app/core/config.py` & `app/main.py`: config-driven limits (`MAX_PDF_PAGES=10`, `MAX_EXTRACTED_CHARS=50000`, `RESUME_EXTRACTION_TIMEOUT_SECONDS=30`, `MAX_RESUMES_PER_USER=10`, `MIN_EXTRACTED_CHARS=200`, `MIN_EXTRACTED_ALPHA_RATIO=0.65`), production warning when `TRUSTED_PROXY_IPS` is empty, and startup recovery sweep failing only rows stuck in `uploaded`/`parsing` older than `timeout + 60s` (`RESUME_INTERRUPTED`).
  - `app/storage/`: `StorageBackend` + `MalwareScanner` (`NoOpMalwareScanner`) + `LocalDiskStorage` writing UUID keys safely under `STORAGE_PATH`.
  - `app/resume/pii_mask.py`: Verhoeff checksum validator masking 12-digit Aadhaar and 16-digit Aadhaar VIDs while skipping Indian mobile patterns (`+919876543210`, `91 9876543210`, `91-9876-543210`, `919876543210`, `"9876543210 8765432109"`) and Verhoeff-invalid numbers (`2345-6789-0123`), plus PAN and keyword-anchored Passport masking (leaving `"Roll No: B1234567"` intact).
  - `app/resume/extract_text.py`: `pdfplumber` (true `>= 24 pt` vertical-gutter two-column splitting, table extraction, recursive `PdfminerException` unwrapping for `RESUME_ENCRYPTED` vs `RESUME_CORRUPT`, `RESUME_TOO_MANY_PAGES`, `RESUME_SCANNED_NEEDS_OCR` + `MultimodalExtractor` hook) and `python-docx` (section headers/footers + `iter_inner_content()` + zip-bomb check).
  - `app/db/repositories/resume_repo.py`, `app/services/resume_service.py`, `app/api/resumes.py`: `POST/GET /api/v1/resumes`, `GET/DELETE /api/v1/resumes/{id}`, `POST /api/v1/resumes/{id}/reparse`, `POST /api/v1/resumes/{id}/reactivate`, inactive-duplicate `409 DUPLICATE_INACTIVE_RESUME` reactivation details, filename sanitization, MIME-agnostic extension+magic-byte checks (`application/octet-stream` accepted), and strict IDOR scoping.
- **Frontend Onboarding & Dashboard Integration (`frontend/`):**
  - Regenerated `src/types/api.d.ts`; added `uploadResumeFile()` in `src/lib/api-client.ts` and `getServerResumesState()` in `src/lib/server-auth.ts`.
  - `src/components/resume-upload-dropzone.tsx`, `src/components/onboarding-workspace.tsx`, `src/app/(app)/onboarding/page.tsx`, and `src/app/(app)/dashboard/page.tsx`: drag-and-drop & file-picker upload, `uploaded -> parsing -> parsed | failed` polling, `Reactivate vN` banner on inactive duplicate uploads, retryable error recovery, plain-text `<pre>` preview, version management (`Inspect`, `Make active`, `Re-parse`, `Delete`), and live active-resume status on `/dashboard`.

---

## 2. What Was Tested & Observed Results

| Check | Command | Result |
|---|---|---|
| DB Migration & Fixture CLI | `.\.venv\Scripts\python.exe -m alembic upgrade head && .\.venv\Scripts\python.exe -m tests.fixtures.resume_builders --out ../frontend/tests/.fixtures` | **Passed** (`0003_resumes_table` applied; 5 synthetic `.pdf`/`.docx` fixtures generated cleanly) |
| Backend Lint & Types | `cd backend && .\.venv\Scripts\python.exe -m ruff check app tests && .\.venv\Scripts\python.exe -m mypy app tests` | **Passed** (`All checks passed!`; `0` mypy issues across `51` source files) |
| Backend Unit + Postgres Integration | `cd backend && .\.venv\Scripts\python.exe -m pytest -v` | **Passed** (`29 passed` in `13.71s`: Verhoeff Aadhaar/VID/phone/PAN/passport masking, single/two-col/table PDF + header/table DOCX fixtures, encrypted/corrupt/scanned/multipage/char-cap/timeout PDFs, pre-parse `413` Content-Length & chunked stream rejection, active-preservation on failed upload, inactive-duplicate reactivation, startup `timeout+60s` sweep, IDOR `404`, `MAX_RESUMES_PER_USER=10`, and empty `TRUSTED_PROXY_IPS` production warning) |
| Frontend Lint & Types | `cd frontend && npm run lint && npm run typecheck` | **Passed** (`eslint` clean; `next typegen && tsc --noEmit` clean) |
| Frontend Unit Tests | `cd frontend && npm test` | **Passed** (`4` files, `18` tests passed in `8.85s`: including `resume-onboarding.test.tsx` `4/4` covering client file validation, empty state, `Reactivate v1` banner, and `RESUME_INTERRUPTED` retry UI) |
| Frontend Production Build | `cd frontend && npm run build` | **Passed** (`Next.js 16.4.6 Turbopack`: `19/19` routes + `Proxy` built cleanly) |
| Playwright E2E, Visual & Axe Gate | `cd frontend && npx playwright test --workers=2` (vs live `uvicorn` `:8000` + `next dev` `:3000` + Postgres + Mailpit) | **Passed** (`26 passed` in `1.4m`: `m2-onboarding.spec.ts` uploads PDF -> `375/768/1280 px` light/dark `/onboarding` screenshots + `0` Axe violations + `0` overflow -> encrypted PDF fails without deactivating `v1` -> DOCX becomes active `v3` -> re-uploading `v1` PDF triggers & executes `Reactivate v1` -> `/dashboard` displays active resume status, alongside all M0/M1 tests) |

---

## 3. Known Issues & Calibration Notes

- **Threshold calibration pending M3 real resumes:** `MIN_EXTRACTED_CHARS=200` and `MIN_EXTRACTED_ALPHA_RATIO=0.65` are config-driven defaults validated on synthetic fixtures; `min_extracted_alpha_ratio` will be calibrated against Hero's real resumes before locking `0.65` in M3.
- **Multimodal OCR fallback:** Scanned PDFs currently fail deterministically with `RESUME_SCANNED_NEEDS_OCR` via `DisabledMultimodalExtractor`; live Gemini multimodal extraction (gated by `GEMINI_TIER`) connects in M3.
- **Pre-existing test warning:** `tests/integration/test_auth_flow.py` still emits `4` non-blocking `httpx` `cookies=` deprecation warnings.

---

## 4. What M3 Depends On

M3 (**Resume Understanding, Taxonomy Normalization, Embeddings & Gold-Set Evals**) builds directly on:
- `resumes` (`id`, `user_id`, `extracted_text`, `status = 'parsed'`, `is_active`), `MultimodalExtractor` protocol, and `LocalDiskStorage`.
- Hero's 10–15 real/consenting friends' resumes in `data/private/` (Groq-only while `GEMINI_TIER=free`, calibrating `min_extracted_alpha_ratio` and running `openai/gpt-oss-20b` vs `openai/gpt-oss-120b` + local-vs-Gemini embedding benchmarks).

**Next step:** Awaiting Hero's explicit approval before merging/tagging `m2-approved` and preparing the **M3** implementation plan.

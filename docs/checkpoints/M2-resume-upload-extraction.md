# Milestone M2 Checkpoint — Resume Upload & Text Extraction

**Date:** 2026-12-02
**Branch:** `feat/m2-resume-upload`
**Status:** Ready for Re-Review (M2 review fixes + embedded hyperlink extraction completed; awaiting Hero's approval before merging to `main`, tagging `m2-approved`, and starting M3)

---

## 1. What Was Built

- **Documentation, ADRs & Extension Guardrails:**
  - `docs/decisions.md`: recorded **ADR-015** (deferring live Gemini multimodal PDF fallback to M3 via `MultimodalExtractor` + `RESUME_SCANNED_NEEDS_OCR`, splitting `resumes.error` into `error_code` / `error_message`, config-driven `MIN_EXTRACTED_CHARS=200` / `MIN_EXTRACTED_ALPHA_RATIO=0.65`, and single-process startup orphan recovery note) and **ADR-016** (pure-Python magic-byte + `zipfile` container validation without trusting `Content-Type`, pre-parse ASGI upload size guard, and non-AGPL `reportlab` test-time fixture generation).
  - `docs/research.md`: logged verified `pdfplumber==0.11.11`, `python-docx==1.2.0`, `reportlab==5.1.3`, and `pillow==13.0.0` details.
  - `docs/data-model.md`: documented `0003_resumes_table` and `0004_resumes_extracted_links` (`extracted_links JSONB NULL` storing `{"url": str, "label": str | null, "is_contact": bool}`, `file_sha256 VARCHAR(64)`, `RESUME_TOO_LITTLE_TEXT` and `RESUME_EXTRACT_ERROR`, ascending `ix_resumes_user_uploaded`, `uq_resumes_user_sha256`, `uq_resumes_user_version`, partial `uq_resumes_one_active_per_user`).
  - `docs/privacy.md`: updated `Last Updated: 2026-12-02`, documented Verhoeff Aadhaar / 16-digit VID / PAN / keyword-anchored Passport masking in `resumes.extracted_text`, documented `resumes.extracted_links` boundaries (LinkedIn/personal-site/social `is_contact` links omitted from matching/ranking prompts; `mailto:`/`javascript:`/`file:` dropped; **URLs never logged**), marked automated retention purge as **planned for M9, not yet implemented**, and marked the self-serve Groq ZDR item resolved.
  - `docs/phase2-extension-points.md`: created with the Phase 2 DOB/application-details guardrail entry (zero DOB extraction/storage code in M2/M3).
  - `Makefile`: added `make fixtures` target generating Playwright synthetic fixtures without committing binaries, and wired `ui-check: fixtures`.
- **Backend Upload Guard, Storage, Concurrency, Extraction & Hyperlinks (`backend/`):**
  - `alembic/versions/0003_resumes_table.py`, `alembic/versions/0004_resumes_extracted_links.py` & `app/db/models/resume.py`: `resumes` schema where newly uploaded rows start `is_active = FALSE` and become active **only after extraction succeeds**, with separate `extracted_links` `JSONB` persistence.
  - `app/core/upload_limit.py`: `UploadSizeLimitMiddleware` enforcing `MAX_UPLOAD_MB` (`5 MB` + `256 KiB` multipart overhead) on `Content-Length` and streamed `receive()` byte totals before FastAPI parses multipart bodies.
  - `app/core/config.py`, `app/core/logging.py` & `app/main.py`: config-driven limits (`MAX_PDF_PAGES=10`, `MAX_EXTRACTED_CHARS=50000`, `MAX_EXTRACTED_LINKS=30`, `MAX_EXTRACTED_LINK_CHARS=300`, `RESUME_EXTRACTION_TIMEOUT_SECONDS=30`, `MAX_RESUMES_PER_USER=10`, `MIN_EXTRACTED_CHARS=200`, `MIN_EXTRACTED_ALPHA_RATIO=0.65`), `scrub_pii` URL/key redaction (`[REDACTED_URL]`, `[REDACTED]` for `extracted_links`/`links`/`url`), production warning when `TRUSTED_PROXY_IPS` is empty, and startup recovery sweep failing all orphaned `uploaded`/`parsing` rows with `RESUME_INTERRUPTED`.
  - `app/storage/local.py`: atomic `LocalDiskStorage.save` via same-directory temp file + `fsync` + `os.replace`.
  - `app/resume/pii_mask.py`: Verhoeff checksum validator masking 12-digit Aadhaar and 16-digit Aadhaar VIDs while skipping Indian mobile patterns and invalid checksums, plus PAN and keyword-anchored Passport masking.
  - `app/resume/extract_text.py`:
    - PDF (`pdfplumber`): `page.hyperlinks` collected and matched by word bounding-box overlap to their visible label; `>= 24 pt` vertical-gutter two-column splitting, table fallback, recursive `PdfminerException` unwrapping (`RESUME_ENCRYPTED`, `RESUME_CORRUPT`, `RESUME_TOO_MANY_PAGES`, `RESUME_SCANNED_NEEDS_OCR` + `MultimodalExtractor` hook).
    - DOCX (`python-docx`): external `RT.HYPERLINK` extraction from each part's `.rels` across body, tables, headers, and footers, zip-bomb check, `RESUME_TOO_LITTLE_TEXT`, and header/footer-only consecutive duplicate line collapse (body duplicates preserved).
    - Link hygiene & privacy: keeps `http`/`https` only (`<= 300` chars, max `30` unique URLs preserving order), drops `javascript:`/`file:`/`mailto:`/`data:`, evaluates `min_extracted_chars`/`min_extracted_alpha_ratio` strictly on plain text without links, attaches accepted URLs inline beside their visible label in `extracted_text`, and classifies LinkedIn/personal-site/social links as `is_contact=True` (with `exclude_contact_links()` helper for M3/M5).
  - `app/schemas/resume.py`, `app/db/repositories/resume_repo.py`, `app/services/resume_service.py`, `app/api/resumes.py`: returns `extracted_links` in `GET /api/v1/resumes/{id}`, per-user upload lock (`pg_advisory_xact_lock`), `409 UPLOAD_CONFLICT` safety net, `409 DUPLICATE_INACTIVE_RESUME` / `DUPLICATE_FAILED_RESUME` / `DUPLICATE_PROCESSING_RESUME`, atomic `reparse` concurrency guard (`409 RESUME_ALREADY_PROCESSING`), active-version preservation on reparse, and `StaleDataError` handling if deleted mid-extraction.
- **Frontend Onboarding & User-Facing Copy (`frontend/`):**
  - Regenerated `src/types/api.d.ts` and updated `src/lib/resume-labels.ts`, `src/components/onboarding-workspace.tsx`, and `src/components/resume-upload-dropzone.tsx`: non-overlapping backoff polling (~90s cap + **Retry**), disabled **Re-parse**/**Delete** while processing, confirmation `Dialog` before delete, duplicate banner gating **Reactivate vN**/**Re-parse vN**, safe `http`/`https`-filtered **Extracted hyperlinks** list with Contact/Project badges, and zero internal milestone labels across app/auth/marketing copy.

---

## 2. What Was Tested & Observed Results

| Check | Command | Result |
|---|---|---|
| DB Migration & Fixture CLI | `cd backend && .\.venv\Scripts\python.exe -m alembic upgrade head && .\.venv\Scripts\python.exe -m tests.fixtures.resume_builders --out ../frontend/tests/.fixtures` | **Passed** (`0004_resumes_extracted_links` applied; 6 synthetic `.pdf`/`.docx` fixtures including `linked-resume.pdf` generated cleanly) |
| Backend Lint & Types | `cd backend && .\.venv\Scripts\python.exe -m ruff check app tests && .\.venv\Scripts\python.exe -m mypy app tests` | **Passed** (`All checks passed!`; `0` mypy issues across `51` source files) |
| Backend Unit + Postgres Integration | `cd backend && .\.venv\Scripts\python.exe -m pytest -v` | **Passed** (`34 passed` in `31.55s`: `test_health` `4/4`, `test_auth_flow` `5/5`, `test_resumes_flow` `7/7` including `extracted_links` PDF/DOCX round-trip & zero URLs in `caplog`, `test_auth_security` `5/5`, `test_core` `4/4` including URL redaction in `scrub_pii`/`JsonLogFormatter`, `test_resume_extraction` `9/9` including PDF/DOCX links, unsafe-scheme rejection, `30`-link cap, `is_contact` filtering, plain-text-only short-PDF failure, and DOCX body duplicate line preservation) |
| Frontend Lint & Types | `cd frontend && npm run lint && npm run typecheck` | **Passed** (`eslint` clean; `next typegen && tsc --noEmit` clean) |
| Frontend Unit Tests | `cd frontend && npm test` | **Passed** (`4` files, `24 passed` in `4.53s`: `resume-onboarding` `10/10` including safe `extracted_links` rendering & `javascript:` rejection) |
| Frontend Production Build | `cd frontend && npm run build` | **Passed** (`Next.js 16.4.6 Turbopack`: `19/19` routes + `Proxy` built cleanly) |
| Playwright E2E, Visual & Axe Gate | `cd frontend && npx playwright test --workers=2` (vs live `uvicorn --loop app.core.loop:selector_loop_factory` `:8000` + `next dev` `:3000` + Postgres + Mailpit) | **Passed** (`26 passed` in `1.1m`: `m2-onboarding.spec.ts` uploads `linked-resume.pdf` -> verifies extracted links UI & `empty`/`processing`/`parsed`/`failed`/`duplicate` states across `375 px / 768 px / 1280 px` in light & dark mode with `0` horizontal overflow, `0` WCAG 2.2 AA Axe violations, and `0` console errors) |

Visual walkthrough artifact with captured screenshots: [m2_walkthrough.md](file:///C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7/m2_walkthrough.md).

---

## 3. Known Issues & M3 Carry-Over Notes

1. **Extraction timeout thread lifecycle (`asyncio.wait_for` + `to_thread`):** `asyncio.wait_for` cancels the awaiting coroutine and marks the DB row `RESUME_EXTRACTION_TIMEOUT`, while the synchronous `pdfplumber`/`python-docx` worker thread finishes synchronously. Carry-over to **M3**: move CPU-bound parsing onto a dedicated bounded executor or worker process.
2. **Asymmetric multi-column PDF layout (30/70 sidebar resumes):** `_extract_pdf_sync` detects two columns around the geometric 50% midpoint (`>= 24 pt` gutter). A 30/70 sidebar PDF can interleave sidebar and main text lines. Carry-over to **M3**.
3. **DOCX text boxes and merged table cells:** `python-docx` paragraph/table traversal skips DrawingML text boxes (`w:txbxContent`) and repeats merged table cell text once per spanned grid cell. Carry-over to **M3**.
4. **`MIN_EXTRACTED_ALPHA_RATIO=0.65` thin margin:** Number-heavy normal resumes can score near `0.65` (`0.655` observed). Calibrate `min_extracted_alpha_ratio` against Hero's real resumes in **M3**.
5. **Deferred ADRs requiring Hero's explicit sign-off:** Confirm explicit sign-off on **ADR-015** and **ADR-016**.
6. **Non-blocking test warning:** `tests/integration/test_auth_flow.py` emits `4` `httpx` `cookies=` deprecation warnings.

---

## 4. What M3 Depends On

M3 (**Resume Understanding, Taxonomy Normalization, Embeddings & Gold-Set Evals**) builds directly on:
- `resumes` (`id`, `user_id`, `extracted_text`, `extracted_links`, `status = 'parsed'`, `is_active`), `exclude_contact_links()`, `MultimodalExtractor`, and atomic `LocalDiskStorage`.
- Hero's 10–15 real/consenting friends' resumes in `data/private/` (Groq-only while `GEMINI_TIER=free`, calibrating `min_extracted_alpha_ratio` and benchmarking extraction/embedding models).

**Next step:** Awaiting Hero's explicit re-review approval before merging `feat/m2-resume-upload` to `main`, tagging `m2-approved`, and preparing M3.

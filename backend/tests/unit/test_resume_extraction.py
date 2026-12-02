"""Unit tests for resume text extraction, error unwrapping, ID masking, and config warnings."""

import asyncio

import pytest
from app.core.config import Settings
from app.main import lifespan
from app.resume.extract_text import (
    DisabledMultimodalExtractor,
    ResumeExtractionError,
    exclude_contact_links,
    extract_resume_text,
    is_extraction_garbled_or_short,
    validate_docx_container,
)
from app.resume.pii_mask import compute_verhoeff_check_digit, is_valid_verhoeff, mask_sensitive_ids
from app.services.resume_service import sanitize_filename
from tests.fixtures.resume_builders import (
    build_corrupt_pdf,
    build_docx_with_header_and_table,
    build_docx_with_links,
    build_encrypted_pdf,
    build_fake_docx_zip,
    build_long_text_pdf,
    build_multipage_pdf,
    build_pdf_with_links,
    build_pdf_with_many_links,
    build_scanned_image_pdf,
    build_single_column_pdf,
    build_table_pdf,
    build_two_column_pdf,
)


def _make_verhoeff_valid(prefix: str) -> str:
    return prefix + compute_verhoeff_check_digit(prefix)


def test_pii_masking_verhoeff_aadhaar_vid_pan_and_keyword_passport() -> None:
    """Mask valid Aadhaar, VID, PAN, and keyword passports while skipping phones & roll nos."""
    valid_aadhaar = _make_verhoeff_valid("49911866524")
    valid_aadhaar_dashed = f"{valid_aadhaar[:4]}-{valid_aadhaar[4:8]}-{valid_aadhaar[8:]}"
    valid_vid = _make_verhoeff_valid("314159265358979")
    valid_vid_spaced = (
        f"{valid_vid[:4]} {valid_vid[4:8]} {valid_vid[8:12]} {valid_vid[12:]}"
    )

    assert is_valid_verhoeff(valid_aadhaar)
    assert is_valid_verhoeff(valid_vid)
    assert not is_valid_verhoeff("234567890123")

    sample = "\n".join(
        [
            "Phone: +919876543210 | 91 9876543210 | 91-9876-543210 | 919876543210",
            "Contacts: 9876543210 8765432109",
            "Not Aadhaar checksum: 2345-6789-0123",
            "Roll No: B1234567",
            "GitHub: https://github.com/abcde1234f",
            f"Aadhaar: {valid_aadhaar_dashed}",
            f"VID: {valid_vid_spaced}",
            "PAN Card: ABCDE1234F",
            "pan no: wxyza5678m and standalone pqrst9012k",
            "Passport No: K1234567",
        ]
    )
    masked = mask_sensitive_ids(sample)

    assert "+919876543210" in masked
    assert "91 9876543210" in masked
    assert "91-9876-543210" in masked
    assert "919876543210" in masked
    assert "9876543210 8765432109" in masked
    assert "2345-6789-0123" in masked
    assert "Roll No: B1234567" in masked
    assert "https://github.com/abcde1234f" in masked
    assert valid_aadhaar_dashed not in masked
    assert "[REDACTED_AADHAAR]" in masked
    assert valid_vid_spaced not in masked
    assert "[REDACTED_AADHAAR_VID]" in masked
    assert "ABCDE1234F" not in masked
    assert "wxyza5678m" not in masked
    assert "pqrst9012k" not in masked
    assert "[REDACTED_PAN]" in masked
    assert "K1234567" not in masked
    assert "Passport No: [REDACTED_PASSPORT]" in masked


async def test_pdf_and_docx_fixtures_extract_cleanly() -> None:
    """Single-col, two-col, table PDFs and header/table DOCX extract expected content."""
    settings = Settings()

    single = await extract_resume_text(
        build_single_column_pdf(), kind="pdf", settings=settings
    )
    assert single.method == "pdfplumber"
    assert "AARAV SHARMA" in single.text
    assert "KaveriPay" in single.text

    two_col = await extract_resume_text(
        build_two_column_pdf(), kind="pdf", settings=settings
    )
    assert "Rohan Kulkarni" in two_col.text
    assert "NimblyAPI" in two_col.text
    # Left column ("CONTACT") should appear cleanly before right column ("SUMMARY")
    assert two_col.text.index("CONTACT") < two_col.text.index("SUMMARY")

    table_pdf = await extract_resume_text(
        build_table_pdf(), kind="pdf", settings=settings
    )
    assert "KaveriPay Systems" in table_pdf.text
    assert "Database Management Systems" in table_pdf.text

    docx_res = await extract_resume_text(
        build_docx_with_header_and_table(), kind="docx", settings=settings
    )
    assert docx_res.method == "docx"
    assert "priya.verma@example.edu" in docx_res.text
    assert "FastAPI, Next.js, Playwright" in docx_res.text
    assert "Bengaluru, India" in docx_res.text


async def test_encrypted_and_corrupt_pdf_errors_unwrap_cleanly() -> None:
    """PdfminerException unwraps to RESUME_ENCRYPTED and syntax errors to RESUME_CORRUPT."""
    settings = Settings()

    with pytest.raises(ResumeExtractionError) as enc_err:
        await extract_resume_text(build_encrypted_pdf(), kind="pdf", settings=settings)
    assert enc_err.value.error_code == "RESUME_ENCRYPTED"

    with pytest.raises(ResumeExtractionError) as corrupt_err:
        await extract_resume_text(build_corrupt_pdf(), kind="pdf", settings=settings)
    assert corrupt_err.value.error_code == "RESUME_CORRUPT"

    with pytest.raises(ResumeExtractionError) as bad_zip_err:
        validate_docx_container(build_fake_docx_zip())
    assert bad_zip_err.value.error_code == "INVALID_FILE_TYPE"


async def test_scanned_pdf_and_multimodal_hook() -> None:
    """Scanned image-only PDF yields RESUME_SCANNED_NEEDS_OCR unless MultimodalExtractor handles."""
    settings = Settings()
    scanned = build_scanned_image_pdf()

    with pytest.raises(ResumeExtractionError) as err:
        await extract_resume_text(
            scanned,
            kind="pdf",
            settings=settings,
            multimodal_extractor=DisabledMultimodalExtractor(),
        )
    assert err.value.error_code == "RESUME_SCANNED_NEEDS_OCR"
    assert "M3" not in err.value.message

    from io import BytesIO

    from docx import Document

    short_doc = Document()
    short_doc.add_paragraph("Hi")
    short_buf = BytesIO()
    short_doc.save(short_buf)
    with pytest.raises(ResumeExtractionError) as docx_err:
        await extract_resume_text(short_buf.getvalue(), kind="docx", settings=settings)
    assert docx_err.value.error_code == "RESUME_TOO_LITTLE_TEXT"

    from app.llm.privacy import LLMPrivacyContext

    class _FakeMultimodal:
        async def extract_pdf(
            self, pdf_bytes: bytes, *, privacy_ctx: LLMPrivacyContext
        ) -> str | None:
            del pdf_bytes, privacy_ctx
            return (
                "Ananya Patel, final-year B.Tech Computer Science student at IIIT Hyderabad. "
                "Built distributed Python FastAPI services, PostgreSQL analytics pipelines, "
                "Docker deployments, Redis job queues, and TypeScript dashboards across three "
                "engineering internships and open source software projects."
            )

    res = await extract_resume_text(
        scanned,
        kind="pdf",
        settings=settings,
        multimodal_extractor=_FakeMultimodal(),
        privacy_ctx=LLMPrivacyContext(is_real_user_data=False, is_owner_dev=False),
    )
    assert res.method == "multimodal"
    assert "IIIT Hyderabad" in res.text


async def test_extraction_limits_pages_chars_and_alpha_ratio() -> None:
    """Config-driven max_pdf_pages, max_extracted_chars, and min_alpha_ratio apply cleanly."""
    strict_settings = Settings(max_pdf_pages=10, max_extracted_chars=5_000)

    with pytest.raises(ResumeExtractionError) as pages_err:
        await extract_resume_text(build_multipage_pdf(12), kind="pdf", settings=strict_settings)
    assert pages_err.value.error_code == "RESUME_TOO_MANY_PAGES"

    capped = await extract_resume_text(
        build_long_text_pdf(15_000), kind="pdf", settings=strict_settings
    )
    assert capped.truncated is True
    assert len(capped.text) <= 5_000

    assert is_extraction_garbled_or_short("abc", min_chars=200, min_alpha_ratio=0.65)
    numeric_heavy = "12345 67890 " * 30 + "abcdef"
    assert is_extraction_garbled_or_short(numeric_heavy, min_chars=50, min_alpha_ratio=0.65)
    assert not is_extraction_garbled_or_short(numeric_heavy, min_chars=50, min_alpha_ratio=0.01)


def test_sanitize_filename_strips_paths_and_unsafe_chars() -> None:
    """sanitize_filename strips directories, unsafe symbols, and enforces valid extension."""
    assert sanitize_filename("../../etc/passwd.pdf", ".pdf") == "passwd.pdf"
    assert (
        sanitize_filename("C:\\Users\\Aarav\\My Resume (Final)!.docx", ".docx")
        == "My Resume _Final_.docx"
    )
    assert sanitize_filename("...", ".pdf") == "resume.pdf"


async def test_production_startup_warns_when_trusted_proxy_ips_empty(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Production boot logs a clear warning if TRUSTED_PROXY_IPS is unset."""
    from app.core.config import get_settings

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("JWT_SECRET", "z" * 48)
    monkeypatch.setenv("COOKIE_SECURE", "true")
    monkeypatch.setenv("TRUSTED_PROXY_IPS", "")
    get_settings.cache_clear()
    try:
        from fastapi import FastAPI

        dummy_app = FastAPI()
        with pytest.MonkeyPatch.context() as mp:
            async def _fake_recover(*_args: object, **_kwargs: object) -> int:
                return 0

            async def _fake_dispose() -> None:
                return None

            mp.setattr("app.main.recover_stuck_resumes_on_startup", _fake_recover)
            mp.setattr(
                "app.main.get_engine",
                lambda: type("_E", (), {"dispose": staticmethod(_fake_dispose)})(),
            )
            async with lifespan(dummy_app):
                await asyncio.sleep(0)

        captured_err = capsys.readouterr().err
        assert "TRUSTED_PROXY_IPS is empty in production" in captured_err
    finally:
        get_settings.cache_clear()


async def test_local_disk_storage_writes_atomically_and_cleans_temp_files(tmp_path: object) -> None:
    """LocalDiskStorage.save persists payloads via temp-file replace without leftover temps."""
    from pathlib import Path

    from app.storage.local import LocalDiskStorage

    assert isinstance(tmp_path, Path)
    storage = LocalDiskStorage(tmp_path)
    await storage.save("resumes/sample.pdf", b"first-payload")
    assert await storage.open("resumes/sample.pdf") == b"first-payload"

    await storage.save("resumes/sample.pdf", b"second-payload")
    assert await storage.open("resumes/sample.pdf") == b"second-payload"
    assert [p.name for p in (tmp_path / "resumes").iterdir()] == ["sample.pdf"]


async def test_pdf_and_docx_link_extraction_filters_caps_context_and_dedupe() -> None:
    """Extract http/https links with labels/context, drop unsafe/overcap, and keep body dupes."""
    settings = Settings()

    pdf_res = await extract_resume_text(build_pdf_with_links(), kind="pdf", settings=settings)
    pdf_urls = [item.url for item in pdf_res.links]
    assert pdf_urls == [
        "https://linkedin.com/in/aaravsharma",
        "https://aaravsharma.dev",
        "https://github.com/aarav-sharma/kaveri-upi",
        "https://kaveri-demo.vercel.app",
        "https://github.com/aarav-sharma/campusbus",
    ]
    assert all(url.startswith("https://") for url in pdf_urls)
    assert "javascript:alert(1)" not in pdf_res.text
    assert "mailto:aarav.sharma@example.edu" not in pdf_res.text
    # Project labels preserve paired URLs inline in exact project lines
    assert "KaveriPay UPI Reconciler - GitHub (https://github.com/aarav-sharma/kaveri-upi)" in (
        pdf_res.text
    )
    assert "CampusBus Tracker - GitHub (https://github.com/aarav-sharma/campusbus)" in pdf_res.text

    # Contact classification separates LinkedIn & personal site from GitHub/demo links
    non_contact_urls = [item.url for item in exclude_contact_links(pdf_res.links)]
    assert "https://linkedin.com/in/aaravsharma" not in non_contact_urls
    assert "https://aaravsharma.dev" not in non_contact_urls
    assert "https://github.com/aarav-sharma/kaveri-upi" in non_contact_urls
    assert "https://kaveri-demo.vercel.app" in non_contact_urls

    # Cap of 30 links + min-chars ignores link text
    capped_res = await extract_resume_text(
        build_pdf_with_many_links(35, sparse_text=False), kind="pdf", settings=settings
    )
    assert len(capped_res.links) == 30
    assert capped_res.links[0].url == "https://github.com/aarav/project-0"
    assert capped_res.links[-1].url == "https://github.com/aarav/project-29"

    with pytest.raises(ResumeExtractionError) as sparse_err:
        await extract_resume_text(
            build_pdf_with_many_links(12, sparse_text=True), kind="pdf", settings=settings
        )
    assert sparse_err.value.error_code == "RESUME_SCANNED_NEEDS_OCR"

    # DOCX header, body, table, footer links + repeated body lines NOT collapsed
    docx_res = await extract_resume_text(build_docx_with_links(), kind="docx", settings=settings)
    docx_urls = [item.url for item in docx_res.links]
    assert docx_urls == [
        "https://linkedin.com/in/priyaverma",
        "https://github.com/priya/placement-cal",
        "https://placement-cal.example.com",
        "https://github.com/priya/cli-tool",
        "https://priyaverma.dev",
    ]
    assert "https://github.com/priya/placement-cal" in docx_res.text
    assert "javascript:alert(1)" not in docx_res.text
    assert "mailto:priya@example.edu" not in docx_res.text
    # Repeated body line must stay count=2 (only header/footer duplicates collapse)
    assert docx_res.text.count("Developed production REST APIs using Python and FastAPI.") == 2
    assert docx_res.text.count("Bengaluru | Personal Site (https://priyaverma.dev)") == 1


async def test_subprocess_timeout_kills_child_repeats_cleanly_and_isolates_concurrent_jobs(
    tmp_path: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Stuck extractions kill only their child PID; timeouts and healthy jobs keep working."""
    from pathlib import Path

    from app.resume.extract_text import _invoke_extraction_subproc_sync

    assert isinstance(tmp_path, Path)
    hang_script = tmp_path / "hang_subproc.py"
    hang_script.write_text(
        "import sys, time\nsys.stdin.buffer.read()\ntime.sleep(10)\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))

    tight = Settings(resume_local_extract_timeout_seconds=0.15, extraction_max_workers=2)

    # 1. Repeated timeouts succeed cleanly without poisoning future calls
    for _ in range(2):
        with pytest.raises(ResumeExtractionError) as exc:
            await asyncio.to_thread(
                _invoke_extraction_subproc_sync,
                kind="pdf",
                file_bytes=b"%PDF-1.4\n",
                max_pdf_pages=tight.max_pdf_pages,
                max_links=tight.max_extracted_links,
                max_link_chars=tight.max_extracted_link_chars,
                timeout_seconds=tight.resume_local_extract_timeout_seconds,
                module_name="hang_subproc",
            )
        assert exc.value.error_code == "RESUME_EXTRACTION_TIMEOUT"

    # 2. Unrelated valid extraction running concurrently finishes cleanly despite a stuck sibling
    healthy_task = asyncio.create_task(
        extract_resume_text(build_single_column_pdf(), kind="pdf", settings=Settings())
    )
    with pytest.raises(ResumeExtractionError) as hung_exc:
        await asyncio.to_thread(
            _invoke_extraction_subproc_sync,
            kind="pdf",
            file_bytes=b"%PDF-1.4\n",
            max_pdf_pages=tight.max_pdf_pages,
            max_links=tight.max_extracted_links,
            max_link_chars=tight.max_extracted_link_chars,
            timeout_seconds=tight.resume_local_extract_timeout_seconds,
            module_name="hang_subproc",
        )
    assert hung_exc.value.error_code == "RESUME_EXTRACTION_TIMEOUT"
    healthy_res = await healthy_task
    assert "AARAV SHARMA" in healthy_res.text


async def test_multimodal_timeout_and_privacy_gate_contexts() -> None:
    """Multimodal timeout uses separate budget and free-tier gate fails closed on real users."""
    from app.core.errors import PrivacyGateError
    from app.llm.privacy import (
        LLMPrivacyContext,
        assert_gemini_privacy_allowed,
        resolve_privacy_context,
    )

    scanned = build_scanned_image_pdf()

    class _SlowMultimodal:
        async def extract_pdf(
            self, pdf_bytes: bytes, *, privacy_ctx: LLMPrivacyContext
        ) -> str | None:
            del pdf_bytes, privacy_ctx
            await asyncio.sleep(0.3)
            return "too late"

    ocr_timeout_settings = Settings(
        resume_local_extract_timeout_seconds=10.0,
        resume_multimodal_timeout_seconds=0.05,
    )
    with pytest.raises(ResumeExtractionError) as ocr_err:
        await extract_resume_text(
            scanned,
            kind="pdf",
            settings=ocr_timeout_settings,
            multimodal_extractor=_SlowMultimodal(),
            privacy_ctx=LLMPrivacyContext(is_real_user_data=False, is_owner_dev=False),
        )
    assert ocr_err.value.error_code == "RESUME_OCR_TIMEOUT"

    dev_settings = Settings(
        app_env="development",
        gemini_tier="free",
        OWNER_USER_EMAILS="hero@example.edu",
    )
    real_ctx = resolve_privacy_context("student@example.edu", settings=dev_settings)
    assert real_ctx == LLMPrivacyContext(is_real_user_data=True, is_owner_dev=False)
    with pytest.raises(PrivacyGateError):
        assert_gemini_privacy_allowed(real_ctx, dev_settings)

    owner_dev_ctx = resolve_privacy_context("HERO@example.edu", settings=dev_settings)
    assert owner_dev_ctx == LLMPrivacyContext(is_real_user_data=True, is_owner_dev=True)
    assert_gemini_privacy_allowed(owner_dev_ctx, dev_settings)

    prod_settings = Settings(
        app_env="production",
        jwt_secret="p" * 48,
        cookie_secure=True,
        gemini_tier="free",
        OWNER_USER_EMAILS="hero@example.edu",
    )
    prod_owner_ctx = resolve_privacy_context("hero@example.edu", settings=prod_settings)
    assert prod_owner_ctx == LLMPrivacyContext(is_real_user_data=True, is_owner_dev=False)
    with pytest.raises(PrivacyGateError):
        assert_gemini_privacy_allowed(prod_owner_ctx, prod_settings)

    syn_ctx = resolve_privacy_context(None, is_synthetic=True, settings=prod_settings)
    assert syn_ctx == LLMPrivacyContext(is_real_user_data=False, is_owner_dev=False)
    assert_gemini_privacy_allowed(syn_ctx, prod_settings)

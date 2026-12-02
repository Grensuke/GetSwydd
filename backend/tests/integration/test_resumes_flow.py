"""PostgreSQL integration tests for M2 resume upload, extraction, reactivation, and IDOR."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from app.core.config import get_settings
from app.core.rate_limit import limiter
from app.db.models.resume import Resume
from app.db.repositories.resume_repo import ResumeRepository
from app.resume.extract_text import ResumeExtractionError
from app.services.resume_service import process_resume_extraction, recover_stuck_resumes_on_startup
from app.storage.local import LocalDiskStorage
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from tests.fixtures.resume_builders import (
    build_docx_with_header_and_table,
    build_docx_with_links,
    build_encrypted_pdf,
    build_fake_pdf_from_text,
    build_pdf_with_links,
    build_scanned_image_pdf,
    build_single_column_pdf,
)

CSRF = {"X-Requested-With": "GetSwydd"}


async def _signup(client: AsyncClient, email: str, name: str = "Aarav Sharma") -> UUID:
    res = await client.post(
        "/api/v1/auth/signup",
        headers=CSRF,
        json={
            "email": email,
            "password": "StrongPassword123!",
            "full_name": name,
            "consent_accepted": True,
        },
    )
    assert res.status_code == 201
    return UUID(res.json()["user"]["id"])


async def test_upload_extract_reactivate_failed_isolation_and_delete(
    pg_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Full lifecycle: upload PDF, failed upload preserves active, reactivate old, delete."""
    user_id = await _signup(pg_client, "aarav.m2@example.edu")
    pdf_bytes = build_single_column_pdf()

    # Upload accepting arbitrary application/octet-stream MIME when magic + ext match
    up1 = await pg_client.post(
        "/api/v1/resumes",
        headers=CSRF,
        files={"file": ("../../Aarav Resume.pdf", pdf_bytes, "application/octet-stream")},
    )
    assert up1.status_code == 201
    v1_data = up1.json()
    assert v1_data["original_filename"] == "Aarav Resume.pdf"
    assert v1_data["mime_type"] == "application/pdf"
    assert v1_data["version_number"] == 1
    assert v1_data["status"] == "uploaded"

    detail1 = await pg_client.get(f"/api/v1/resumes/{v1_data['id']}")
    assert detail1.status_code == 200
    assert detail1.json()["status"] in {"parsed", "needs_review"}
    assert detail1.json()["is_active"] is True
    assert "AARAV SHARMA" in detail1.json()["extracted_text"]

    # Active duplicate returns 409 DUPLICATE_ACTIVE_RESUME
    dup_active = await pg_client.post(
        "/api/v1/resumes",
        headers=CSRF,
        files={"file": ("Aarav Resume.pdf", pdf_bytes, "application/pdf")},
    )
    assert dup_active.status_code == 409
    assert dup_active.json()["error"]["code"] == "DUPLICATE_ACTIVE_RESUME"

    # Encrypted PDF fails extraction and MUST NOT deactivate v1
    up_enc = await pg_client.post(
        "/api/v1/resumes",
        headers=CSRF,
        files={"file": ("locked.pdf", build_encrypted_pdf(), "application/pdf")},
    )
    assert up_enc.status_code == 201
    v2_data = up_enc.json()
    v2_detail = (await pg_client.get(f"/api/v1/resumes/{v2_data['id']}")).json()
    assert v2_detail["status"] == "failed"
    assert v2_detail["error_code"] == "RESUME_ENCRYPTED"
    assert v2_detail["is_active"] is False

    # Scanned image PDF fails with standardized RESUME_SCANNED_NEEDS_OCR and preserves v1 active
    scan_pdf = build_scanned_image_pdf()
    up_scan = await pg_client.post(
        "/api/v1/resumes",
        headers=CSRF,
        files={"file": ("scan.pdf", scan_pdf, "application/pdf")},
    )
    assert up_scan.status_code == 201
    scan_detail = (await pg_client.get(f"/api/v1/resumes/{up_scan.json()['id']}")).json()
    assert scan_detail["status"] == "failed"
    assert scan_detail["error_code"] == "RESUME_SCANNED_NEEDS_OCR"

    # Re-uploading failed scanned PDF returns 409 DUPLICATE_FAILED_RESUME with can_reactivate=False
    dup_failed = await pg_client.post(
        "/api/v1/resumes",
        headers=CSRF,
        files={"file": ("scan.pdf", scan_pdf, "application/pdf")},
    )
    assert dup_failed.status_code == 409
    dup_failed_err = dup_failed.json()["error"]
    assert dup_failed_err["code"] == "DUPLICATE_FAILED_RESUME"
    assert dup_failed_err["details"]["can_reactivate"] is False
    assert dup_failed_err["details"]["can_reparse"] is False

    v1_still_active = await pg_client.get(f"/api/v1/resumes/{v1_data['id']}")
    assert v1_still_active.json()["is_active"] is True

    # Valid DOCX upload becomes v4 active and flips v1 inactive
    docx_bytes = build_docx_with_header_and_table()
    up_docx = await pg_client.post(
        "/api/v1/resumes",
        headers=CSRF,
        files={
            "file": (
                "priya.docx",
                docx_bytes,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert up_docx.status_code == 201
    v4_data = up_docx.json()
    v4_detail = (await pg_client.get(f"/api/v1/resumes/{v4_data['id']}")).json()
    assert v4_detail["status"] in {"parsed", "needs_review"}
    assert v4_detail["is_active"] is True

    # Re-uploading v1 offers reactivation (409 DUPLICATE_INACTIVE_RESUME) -> reactivate endpoint
    dup_inactive = await pg_client.post(
        "/api/v1/resumes",
        headers=CSRF,
        files={"file": ("Aarav Resume.pdf", pdf_bytes, "application/pdf")},
    )
    assert dup_inactive.status_code == 409
    err_body = dup_inactive.json()["error"]
    assert err_body["code"] == "DUPLICATE_INACTIVE_RESUME"
    assert err_body["details"]["existing_resume_id"] == v1_data["id"]
    assert err_body["details"]["can_reactivate"] is True

    reactivate = await pg_client.post(
        f"/api/v1/resumes/{v1_data['id']}/reactivate",
        headers=CSRF,
    )
    assert reactivate.status_code == 200
    assert reactivate.json()["is_active"] is True

    # Verify storage key on disk never uses user filename
    row = (
        await db_session.execute(select(Resume).where(Resume.id == UUID(v1_data["id"])))
    ).scalar_one()
    assert "Aarav" not in row.storage_key
    assert row.user_id == user_id

    # Deleting active v1 removes DB row & storage blob, promoting v4 back to active
    delete_res = await pg_client.delete(f"/api/v1/resumes/{v1_data['id']}", headers=CSRF)
    assert delete_res.status_code == 200
    v4_after = await pg_client.get(f"/api/v1/resumes/{v4_data['id']}")
    assert v4_after.json()["is_active"] is True


async def test_upload_rejects_oversized_before_parse_and_magic_spoof(
    pg_client: AsyncClient,
) -> None:
    """ASGI upload guard rejects >5 MB payloads (413) and magic-byte mismatches (422)."""
    await _signup(pg_client, "limits.m2@example.edu")

    # Magic-byte spoof (.pdf extension, plain text bytes)
    spoof = await pg_client.post(
        "/api/v1/resumes",
        headers=CSRF,
        files={"file": ("fake.pdf", build_fake_pdf_from_text(), "application/pdf")},
    )
    assert spoof.status_code == 422
    assert spoof.json()["error"]["code"] == "INVALID_FILE_TYPE"

    # Oversized > 5 MB + overhead triggers 413 FILE_TOO_LARGE from ASGI middleware
    oversized = b"%PDF-1.4\n" + (b"0" * (5 * 1024 * 1024 + 400_000))
    too_big = await pg_client.post(
        "/api/v1/resumes",
        headers=CSRF,
        files={"file": ("huge.pdf", oversized, "application/pdf")},
    )
    assert too_big.status_code == 413
    assert too_big.json()["error"]["code"] == "FILE_TOO_LARGE"

    # Chunked generator without Content-Length triggers streaming ASGI 413
    async def _chunk_gen() -> AsyncIterator[bytes]:
        yield (
            b"--bound\r\n"
            b'Content-Disposition: form-data; name="file"; filename="stream.pdf"\r\n'
            b"Content-Type: application/pdf\r\n\r\n%PDF-1.4\n"
        )
        chunk = b"X" * 1_048_576
        for _ in range(6):
            yield chunk
        yield b"\r\n--bound--\r\n"

    stream_big = await pg_client.post(
        "/api/v1/resumes",
        headers={**CSRF, "Content-Type": "multipart/form-data; boundary=bound"},
        content=_chunk_gen(),
    )
    assert stream_big.status_code == 413
    assert stream_big.json()["error"]["code"] == "FILE_TOO_LARGE"


async def test_idor_isolation_and_max_resumes_per_user(
    pg_client: AsyncClient,
    monkeypatch: object,
) -> None:
    """User B cannot access/mutate User A's resume, and max_resumes_per_user is enforced."""
    del monkeypatch
    # User A uploads resume
    await _signup(pg_client, "usera.m2@example.edu", "User A")
    up = await pg_client.post(
        "/api/v1/resumes",
        headers=CSRF,
        files={"file": ("usera.pdf", build_single_column_pdf(), "application/pdf")},
    )
    assert up.status_code == 201
    resume_id = up.json()["id"]

    # Switch session to User B
    await pg_client.post("/api/v1/auth/logout", headers=CSRF)
    await _signup(pg_client, "userb.m2@example.edu", "User B")

    assert (await pg_client.get(f"/api/v1/resumes/{resume_id}")).status_code == 404
    assert (
        await pg_client.post(f"/api/v1/resumes/{resume_id}/reparse", headers=CSRF)
    ).status_code == 404
    assert (
        await pg_client.post(f"/api/v1/resumes/{resume_id}/reactivate", headers=CSRF)
    ).status_code == 404
    assert (await pg_client.delete(f"/api/v1/resumes/{resume_id}", headers=CSRF)).status_code == 404

    # Enforce MAX_RESUMES_PER_USER=10 (reset per-minute upload burst limiter first)
    limiter.reset()
    settings = get_settings()
    base_pdf = build_single_column_pdf()
    for idx in range(settings.max_resumes_per_user):
        if idx == 9:
            limiter.reset()
        variant = base_pdf + f"\n% unique-variant-{idx}\n".encode()
        res = await pg_client.post(
            "/api/v1/resumes",
            headers=CSRF,
            files={"file": (f"cv-{idx}.pdf", variant, "application/pdf")},
        )
        assert res.status_code == 201

    limiter.reset()
    over_cap = await pg_client.post(
        "/api/v1/resumes",
        headers=CSRF,
        files={"file": ("cv-11.pdf", base_pdf + b"\n% over-limit\n", "application/pdf")},
    )
    assert over_cap.status_code == 422
    assert over_cap.json()["error"]["code"] == "MAX_RESUMES_EXCEEDED"


async def test_startup_recovery_and_extraction_timeout(
    pg_client: AsyncClient,
    db_session: AsyncSession,
    tmp_path: object,
) -> None:
    """Startup fails all uploaded/parsing rows (5s/45s old) and extraction handles timeouts."""
    del tmp_path
    user_id = await _signup(pg_client, "recovery.m2@example.edu")
    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    session_factory = async_sessionmaker(bind=bind, expire_on_commit=False, autoflush=False)
    settings = get_settings()
    now = datetime.now(UTC)

    row_5s = Resume(
        user_id=user_id,
        original_filename="five-sec.pdf",
        mime_type="application/pdf",
        storage_key="resumes/five-sec.pdf",
        file_sha256="a" * 64,
        size_bytes=1234,
        status="uploaded",
        version_number=1,
        is_active=False,
        uploaded_at=now - timedelta(seconds=5),
        updated_at=now - timedelta(seconds=5),
    )
    row_45s = Resume(
        user_id=user_id,
        original_filename="fortyfive-sec.pdf",
        mime_type="application/pdf",
        storage_key="resumes/fortyfive-sec.pdf",
        file_sha256="b" * 64,
        size_bytes=1234,
        status="parsing",
        version_number=2,
        is_active=False,
        uploaded_at=now - timedelta(seconds=45),
        updated_at=now - timedelta(seconds=45),
    )
    db_session.add_all([row_5s, row_45s])
    await db_session.commit()
    id_5s = row_5s.id
    id_45s = row_45s.id

    recovered = await recover_stuck_resumes_on_startup(session_factory)
    assert recovered == 2

    repo = ResumeRepository(db_session)
    db_session.expire_all()
    after_5s = await repo.get_by_id_internal(id_5s)
    after_45s = await repo.get_by_id_internal(id_45s)
    assert after_5s is not None and after_5s.status == "failed"
    assert after_5s.error_code == "RESUME_INTERRUPTED"
    assert after_45s is not None and after_45s.status == "failed"
    assert after_45s.error_code == "RESUME_INTERRUPTED"

    # Extraction timeout test on a separate row
    timeout_row = Resume(
        user_id=user_id,
        original_filename="slow.pdf",
        mime_type="application/pdf",
        storage_key="resumes/slow-key.pdf",
        file_sha256="c" * 64,
        size_bytes=1234,
        status="uploaded",
        version_number=3,
        is_active=False,
    )
    db_session.add(timeout_row)
    await db_session.commit()
    timeout_id = timeout_row.id

    storage = LocalDiskStorage(settings.storage_path)
    await storage.save("resumes/slow-key.pdf", build_single_column_pdf())
    tight_settings = settings.model_copy(update={"resume_local_extract_timeout_seconds": 0.1})

    async def _slow_extract(*_args: object, **_kwargs: object) -> object:
        raise ResumeExtractionError(
            "RESUME_EXTRACTION_TIMEOUT",
            "Text extraction timed out. Click Re-parse or upload a simpler PDF.",
        )

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("app.services.resume_service.extract_resume_text", _slow_extract)
        try:
            await process_resume_extraction(
                resume_id=timeout_id,
                session_factory=session_factory,
                storage=storage,
                settings=tight_settings,
            )
        finally:
            await storage.delete("resumes/slow-key.pdf")

    db_session.expire_all()
    timed_out = await repo.get_by_id_internal(timeout_id)
    assert timed_out is not None
    assert timed_out.status == "failed"
    assert timed_out.error_code == "RESUME_EXTRACTION_TIMEOUT"


async def test_reparse_guard_active_preservation_and_delete_mid_extraction(
    pg_client: AsyncClient,
    db_session: AsyncSession,
    tmp_path: object,
) -> None:
    """Reparse rejects 409 while parsing, keeps active v2, activates sole, and survives delete."""
    from pathlib import Path

    from app.resume.extract_text import ExtractionResult

    assert isinstance(tmp_path, Path)
    await _signup(pg_client, "reparse.m2@example.edu")
    pdf_bytes = build_single_column_pdf()
    docx_bytes = build_docx_with_header_and_table()

    up1 = await pg_client.post(
        "/api/v1/resumes",
        headers=CSRF,
        files={"file": ("v1.pdf", pdf_bytes, "application/pdf")},
    )
    assert up1.status_code == 201
    v1_id = up1.json()["id"]

    up2 = await pg_client.post(
        "/api/v1/resumes",
        headers=CSRF,
        files={
            "file": (
                "v2.docx",
                docx_bytes,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert up2.status_code == 201
    v2_id = up2.json()["id"]

    # Reparse inactive v1 succeeds without switching active away from v2
    reparse_v1 = await pg_client.post(f"/api/v1/resumes/{v1_id}/reparse", headers=CSRF)
    assert reparse_v1.status_code == 202
    v1_after = (await pg_client.get(f"/api/v1/resumes/{v1_id}")).json()
    v2_after = (await pg_client.get(f"/api/v1/resumes/{v2_id}")).json()
    assert v1_after["status"] in {"parsed", "needs_review"}
    assert v1_after["is_active"] is False
    assert v2_after["is_active"] is True

    # Reparse while status is already parsing/uploaded returns 409 RESUME_ALREADY_PROCESSING
    repo = ResumeRepository(db_session)
    v1_row = await repo.get_by_id_internal(UUID(v1_id))
    assert v1_row is not None
    v1_row.status = "parsing"
    await db_session.commit()

    conflict = await pg_client.post(f"/api/v1/resumes/{v1_id}/reparse", headers=CSRF)
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "RESUME_ALREADY_PROCESSING"

    dup_processing = await pg_client.post(
        "/api/v1/resumes",
        headers=CSRF,
        files={"file": ("v1.pdf", pdf_bytes, "application/pdf")},
    )
    assert dup_processing.status_code == 409
    assert dup_processing.json()["error"]["code"] == "DUPLICATE_PROCESSING_RESUME"
    assert dup_processing.json()["error"]["details"]["can_reactivate"] is False

    # Delete v2 and reset v1 to failed/inactive -> reparse sole version activates it!
    await pg_client.delete(f"/api/v1/resumes/{v2_id}", headers=CSRF)
    db_session.expire_all()
    v1_row = await repo.get_by_id_internal(UUID(v1_id))
    assert v1_row is not None
    v1_row.status = "failed"
    v1_row.is_active = False
    await db_session.commit()

    reparse_sole = await pg_client.post(f"/api/v1/resumes/{v1_id}/reparse", headers=CSRF)
    assert reparse_sole.status_code == 202
    v1_sole_after = (await pg_client.get(f"/api/v1/resumes/{v1_id}")).json()
    assert v1_sole_after["status"] in {"parsed", "needs_review"}
    assert v1_sole_after["is_active"] is True

    # Mid-extraction deletion: delete row while extraction runs -> returns quietly without raising
    import asyncio

    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    session_factory = async_sessionmaker(bind=bind, expire_on_commit=False, autoflush=False)
    settings = get_settings()
    storage = LocalDiskStorage(tmp_path / "storage")
    started = asyncio.Event()
    proceed = asyncio.Event()

    async def _blocking_extract(*_args: object, **_kwargs: object) -> ExtractionResult:
        started.set()
        await proceed.wait()
        return ExtractionResult(text="Cleaned text", method="pdfplumber", truncated=False)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("app.services.resume_service.extract_resume_text", _blocking_extract)
        task = asyncio.create_task(
            process_resume_extraction(
                resume_id=UUID(v1_id),
                session_factory=session_factory,
                storage=storage,
                settings=settings,
                activate_on_success=False,
            )
        )
        await started.wait()
        del_res = await pg_client.delete(f"/api/v1/resumes/{v1_id}", headers=CSRF)
        assert del_res.status_code == 200
        proceed.set()
        await task


async def test_concurrent_uploads_serialize_and_integrity_safety_net(
    pg_client: AsyncClient,
    tmp_path: object,
) -> None:
    """Two concurrent uploads never 500, leave no orphan blobs, and map conflicts to 409."""
    import asyncio
    from pathlib import Path

    assert isinstance(tmp_path, Path)
    await _signup(pg_client, "concurrent.m2@example.edu")
    pdf_bytes = build_single_column_pdf()
    docx_bytes = build_docx_with_header_and_table()

    res_a, res_b = await asyncio.gather(
        pg_client.post(
            "/api/v1/resumes",
            headers=CSRF,
            files={"file": ("first.pdf", pdf_bytes, "application/pdf")},
        ),
        pg_client.post(
            "/api/v1/resumes",
            headers=CSRF,
            files={
                "file": (
                    "second.docx",
                    docx_bytes,
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        ),
    )
    assert res_a.status_code in {201, 409}
    assert res_b.status_code in {201, 409}
    assert 201 in {res_a.status_code, res_b.status_code}

    listed = (await pg_client.get("/api/v1/resumes")).json()
    versions = sorted(item["version_number"] for item in listed)
    assert versions == [1, 2]

    stored_blobs = list((tmp_path / "storage" / "resumes").glob("*"))
    assert len(stored_blobs) == len(listed)

    # Trigger real PostgreSQL UniqueViolation on uq_resumes_user_version -> 409 UPLOAD_CONFLICT
    async def _colliding_version(_self: object, _uid: UUID) -> int:
        return 1

    different_pdf = build_scanned_image_pdf()
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(ResumeRepository, "next_version_number", _colliding_version)
        conflict_res = await pg_client.post(
            "/api/v1/resumes",
            headers=CSRF,
            files={"file": ("collide.pdf", different_pdf, "application/pdf")},
        )
    assert conflict_res.status_code == 409
    assert conflict_res.json()["error"]["code"] == "UPLOAD_CONFLICT"
    stored_blobs_after = list((tmp_path / "storage" / "resumes").glob("*"))
    assert len(stored_blobs_after) == len(listed)


async def test_extracted_links_persisted_returned_and_never_logged(
    pg_client: AsyncClient,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Uploaded PDF/DOCX store safe http/https links in DB JSONB and omit URLs from logs."""
    import logging

    await _signup(pg_client, "links.m2@example.edu")
    with caplog.at_level(logging.INFO):
        pdf_up = await pg_client.post(
            "/api/v1/resumes",
            headers=CSRF,
            files={"file": ("linked.pdf", build_pdf_with_links(), "application/pdf")},
        )
        assert pdf_up.status_code == 201
        pdf_detail = (await pg_client.get(f"/api/v1/resumes/{pdf_up.json()['id']}")).json()
        assert pdf_detail["status"] in {"parsed", "needs_review"}
        urls = [item["url"] for item in pdf_detail["extracted_links"]]
        assert "https://github.com/aarav-sharma/kaveri-upi" in urls
        assert "https://linkedin.com/in/aaravsharma" in urls
        assert not any(url.startswith(("javascript:", "mailto:", "file:")) for url in urls)

        docx_up = await pg_client.post(
            "/api/v1/resumes",
            headers=CSRF,
            files={
                "file": (
                    "linked.docx",
                    build_docx_with_links(),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        )
        assert docx_up.status_code == 201
        docx_detail = (await pg_client.get(f"/api/v1/resumes/{docx_up.json()['id']}")).json()
        assert docx_detail["status"] in {"parsed", "needs_review"}
        docx_urls = [item["url"] for item in docx_detail["extracted_links"]]
        assert "https://github.com/priya/cli-tool" in docx_urls
        assert "https://priyaverma.dev" in docx_urls

    log_blob = "\n".join(rec.getMessage() for rec in caplog.records)
    assert "kaveri-upi" not in log_blob
    assert "priyaverma.dev" not in log_blob
    assert "aaravsharma" not in log_blob

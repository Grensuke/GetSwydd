"""Resume upload, validation, extraction lifecycle, reactivation, and deletion service."""

import hashlib
import re
from datetime import UTC, datetime
from pathlib import PurePosixPath, PureWindowsPath
from typing import Literal, cast
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm.exc import StaleDataError

from app.core.config import Settings
from app.core.errors import AppError, ConflictError, NotFoundError, ValidationDomainError
from app.core.logging import get_logger
from app.db.models.resume import Resume
from app.db.models.user import User
from app.db.repositories.profile_repo import ProfileRepository
from app.db.repositories.resume_repo import ResumeRepository
from app.db.repositories.skill_repo import SkillRepository
from app.llm.base import LLMBudgetExceededError, LLMError
from app.llm.gemini_client import GeminiMultimodalExtractor
from app.llm.privacy import resolve_privacy_context
from app.llm.rate_limit import llm_run_scope
from app.llm.router import LLMRouter
from app.resume.extract_text import (
    MultimodalExtractor,
    ResumeExtractionError,
    extract_resume_text,
    validate_docx_container,
)
from app.schemas.resume import (
    ExtractedLink,
    ExtractionMethod,
    ResumeDetail,
    ResumePublic,
    ResumeStatus,
)
from app.services.profile_service import ProfileService
from app.storage.base import MalwareScanner, NoOpMalwareScanner, StorageBackend

logger = get_logger(__name__)

_SAFE_CHAR_RE = re.compile(r"[^A-Za-z0-9._ -]+")
_PDF_MIME = "application/pdf"
_DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_REACTIVATABLE_STATUSES = frozenset({"parsed", "needs_review", "confirmed"})
_RETRYABLE_ERROR_CODES = frozenset(
    {
        "RESUME_INTERRUPTED",
        "RESUME_EXTRACTION_TIMEOUT",
        "RESUME_OCR_TIMEOUT",
        "RESUME_EXTRACT_ERROR",
        "RESUME_PROFILE_PARSE_ERROR",
    }
)


def sanitize_filename(raw_name: str | None, ext: str) -> str:
    """Strip path components and unsafe characters from user-supplied filenames."""
    candidate = (raw_name or "").strip()
    if candidate:
        candidate = PureWindowsPath(candidate).name
        candidate = PurePosixPath(candidate).name
    cleaned = _SAFE_CHAR_RE.sub("_", candidate).strip(" ._-")
    if not cleaned:
        return f"resume{ext}"
    if not cleaned.lower().endswith(ext):
        stem = cleaned.rsplit(".", 1)[0] if "." in cleaned else cleaned
        cleaned = f"{stem or 'resume'}{ext}"
    if len(cleaned) > 180:
        stem = cleaned[: -len(ext)][: 180 - len(ext)]
        cleaned = f"{stem}{ext}"
    return cleaned


def _to_public(resume: Resume) -> ResumePublic:
    return ResumePublic(
        id=resume.id,
        original_filename=resume.original_filename,
        mime_type=resume.mime_type,
        size_bytes=resume.size_bytes,
        extraction_method=cast(ExtractionMethod | None, resume.extraction_method),
        status=cast(ResumeStatus, resume.status),
        error_code=resume.error_code,
        error_message=resume.error_message,
        version_number=resume.version_number,
        is_active=resume.is_active,
        uploaded_at=resume.uploaded_at,
        updated_at=resume.updated_at,
        extracted_char_count=len(resume.extracted_text) if resume.extracted_text else None,
    )


def _to_detail(resume: Resume) -> ResumeDetail:
    base = _to_public(resume)
    links = [ExtractedLink.model_validate(item) for item in (resume.extracted_links or [])]
    return ResumeDetail(
        **base.model_dump(),
        extracted_text=resume.extracted_text,
        extracted_links=links,
    )


class ResumeService:
    """Coordinate resume upload, extraction, reactivation, listing, and deletion."""

    def __init__(
        self,
        repo: ResumeRepository,
        storage: StorageBackend,
        settings: Settings,
        scanner: MalwareScanner | None = None,
    ) -> None:
        self.repo = repo
        self.storage = storage
        self.settings = settings
        self.scanner = scanner or NoOpMalwareScanner()

    def _validate_upload(self, filename: str | None, data: bytes) -> tuple[str, str, str]:
        """Validate size, extension, and magic bytes (ignoring unreliable MIME headers)."""
        if not data:
            raise ValidationDomainError(
                "The uploaded file is empty. Please choose a PDF or DOCX resume.",
                code="EMPTY_FILE",
            )
        max_bytes = self.settings.max_upload_mb * 1024 * 1024
        if len(data) > max_bytes:
            raise AppError(
                f"Resume file exceeds the {self.settings.max_upload_mb} MB limit.",
                code="FILE_TOO_LARGE",
                status_code=413,
                details={"max_upload_mb": self.settings.max_upload_mb},
            )

        raw_name = (filename or "").strip()
        lower = raw_name.lower()
        if lower.endswith(".pdf"):
            ext = ".pdf"
            if not data.startswith(b"%PDF-"):
                raise ValidationDomainError(
                    "This file has a .pdf extension but does not appear to be a valid PDF.",
                    code="INVALID_FILE_TYPE",
                )
            mime_type = _PDF_MIME
        elif lower.endswith(".docx"):
            ext = ".docx"
            try:
                validate_docx_container(data)
            except ResumeExtractionError as exc:
                raise ValidationDomainError(exc.message, code=exc.error_code) from exc
            mime_type = _DOCX_MIME
        else:
            raise ValidationDomainError(
                "Only .pdf and .docx resume files are supported.",
                code="INVALID_FILE_TYPE",
            )

        return ext, sanitize_filename(raw_name, ext), mime_type

    async def upload_resume(
        self,
        *,
        user_id: UUID,
        filename: str | None,
        data: bytes,
    ) -> ResumePublic:
        """Validate, scan, store, and register a new inactive resume version."""
        ext, safe_filename, normalized_mime = self._validate_upload(filename, data)

        scan_result = await self.scanner.scan(data, normalized_mime)
        if not scan_result.clean:
            raise ValidationDomainError(
                scan_result.reason or "Uploaded file was rejected by security screening.",
                code="MALWARE_DETECTED",
            )

        digest = hashlib.sha256(data).hexdigest()
        await self.repo.acquire_user_upload_lock(user_id)
        existing = await self.repo.get_by_sha256_for_user(user_id, digest)
        if existing is not None:
            if existing.is_active:
                raise ConflictError(
                    "This file is already your active resume.",
                    code="DUPLICATE_ACTIVE_RESUME",
                    details={"existing_resume_id": str(existing.id)},
                )
            if existing.status in ("uploaded", "parsing"):
                raise ConflictError(
                    f"This exact file (v{existing.version_number}) is already being processed.",
                    code="DUPLICATE_PROCESSING_RESUME",
                    details={
                        "existing_resume_id": str(existing.id),
                        "version_number": existing.version_number,
                        "status": existing.status,
                        "can_reactivate": False,
                        "can_reparse": False,
                    },
                )
            if existing.status == "failed":
                can_reparse = existing.error_code in _RETRYABLE_ERROR_CODES
                msg = (
                    f"You uploaded this exact file earlier (v{existing.version_number}), and "
                    "processing failed before finishing. Try re-parsing that version instead?"
                    if can_reparse
                    else f"You uploaded this exact file earlier (v{existing.version_number}), and "
                    "text extraction failed. Upload a fixed file or delete that failed version."
                )
                raise ConflictError(
                    msg,
                    code="DUPLICATE_FAILED_RESUME",
                    details={
                        "existing_resume_id": str(existing.id),
                        "version_number": existing.version_number,
                        "status": existing.status,
                        "error_code": existing.error_code,
                        "can_reactivate": False,
                        "can_reparse": can_reparse,
                    },
                )
            can_reactivate = existing.status in _REACTIVATABLE_STATUSES
            raise ConflictError(
                f"You uploaded this exact file earlier (v{existing.version_number}). "
                "Reactivate it instead?",
                code="DUPLICATE_INACTIVE_RESUME",
                details={
                    "existing_resume_id": str(existing.id),
                    "version_number": existing.version_number,
                    "status": existing.status,
                    "can_reactivate": can_reactivate,
                    "can_reparse": False,
                },
            )

        total_count = await self.repo.count_for_user(user_id)
        if total_count >= self.settings.max_resumes_per_user:
            raise ValidationDomainError(
                f"You can keep up to {self.settings.max_resumes_per_user} stored resumes. "
                "Delete an older version before uploading a new one.",
                code="MAX_RESUMES_EXCEEDED",
                details={"max_resumes_per_user": self.settings.max_resumes_per_user},
            )

        storage_key = f"resumes/{uuid4()}{ext}"
        await self.storage.save(storage_key, data)
        try:
            version = await self.repo.next_version_number(user_id)
            resume = Resume(
                user_id=user_id,
                original_filename=safe_filename,
                mime_type=normalized_mime,
                storage_key=storage_key,
                file_sha256=digest,
                size_bytes=len(data),
                status="uploaded",
                parse_generation_id=uuid4(),
                version_number=version,
                is_active=False,
            )
            await self.repo.create(resume)
            await self.repo.add_audit_event(
                user_id=user_id,
                event="resume_upload",
                meta_json={
                    "resume_id": str(resume.id),
                    "size_bytes": resume.size_bytes,
                    "version": version,
                },
            )
            await self.repo.session.commit()
        except IntegrityError as exc:
            await self.repo.session.rollback()
            await self.storage.delete(storage_key)
            err_text = str(exc.orig or exc)
            if "uq_resumes_user_version" in err_text or "uq_resumes_user_sha256" in err_text:
                raise ConflictError(
                    "Another upload is in progress. Please try again.",
                    code="UPLOAD_CONFLICT",
                ) from exc
            raise
        except Exception:
            await self.repo.session.rollback()
            await self.storage.delete(storage_key)
            raise

        logger.info(
            "Resume uploaded",
            extra={
                "extra_fields": {
                    "user_id": str(user_id),
                    "resume_id": str(resume.id),
                    "size_bytes": resume.size_bytes,
                }
            },
        )
        return _to_public(resume)

    async def list_resumes(self, user_id: UUID) -> list[ResumePublic]:
        """Return all resume versions owned by user_id."""
        rows = await self.repo.list_for_user(user_id)
        return [_to_public(row) for row in rows]

    async def get_resume_detail(self, *, user_id: UUID, resume_id: UUID) -> ResumeDetail:
        """Return resume metadata and extracted text if owned by user_id."""
        resume = await self.repo.get_by_id_for_user(resume_id, user_id)
        if resume is None:
            raise NotFoundError("Resume not found.", code="RESUME_NOT_FOUND")
        return _to_detail(resume)

    async def queue_reparse(self, *, user_id: UUID, resume_id: UUID) -> ResumePublic:
        """Atomically reset an idle owned resume to 'uploaded' for background re-extraction."""
        now = datetime.now(UTC)
        updated = await self.repo.atomic_queue_reparse(
            resume_id=resume_id,
            user_id=user_id,
            now=now,
        )
        if updated is None:
            existing = await self.repo.get_by_id_for_user(resume_id, user_id)
            if existing is None:
                raise NotFoundError("Resume not found.", code="RESUME_NOT_FOUND")
            raise ConflictError(
                "This resume is already being processed. Please wait a moment.",
                code="RESUME_ALREADY_PROCESSING",
            )
        if not await self.storage.exists(updated.storage_key):
            await self.repo.session.rollback()
            raise ValidationDomainError(
                "Original file is missing from storage; please upload a new copy.",
                code="STORAGE_OBJECT_MISSING",
            )
        await self.repo.add_audit_event(
            user_id=user_id,
            event="resume_reparse_queued",
            meta_json={"resume_id": str(updated.id)},
        )
        await self.repo.session.commit()
        await self.repo.session.refresh(updated)
        return _to_public(updated)

    async def reactivate_resume(self, *, user_id: UUID, resume_id: UUID) -> ResumePublic:
        """Promote an existing parsed resume version to active without re-uploading."""
        resume = await self.repo.get_by_id_for_user(resume_id, user_id)
        if resume is None:
            raise NotFoundError("Resume not found.", code="RESUME_NOT_FOUND")
        if resume.status not in ("parsed", "needs_review", "confirmed"):
            raise ValidationDomainError(
                "Only successfully parsed resumes can be reactivated directly. "
                "Use Re-parse first.",
                code="RESUME_NOT_PARSED",
            )
        updated = await self.repo.activate_resume(user_id, resume.id)
        await self.repo.add_audit_event(
            user_id=user_id,
            event="resume_reactivated",
            meta_json={"resume_id": str(resume.id), "version": resume.version_number},
        )
        await self.repo.session.commit()
        assert updated is not None
        await self.repo.session.refresh(updated)
        return _to_public(updated)

    async def delete_resume(self, *, user_id: UUID, resume_id: UUID) -> None:
        """Delete unconfirmed drafts + resume + blob; refuse if a confirmed profile relies on it."""
        resume = await self.repo.get_by_id_for_user(resume_id, user_id)
        if resume is None:
            raise NotFoundError("Resume not found.", code="RESUME_NOT_FOUND")
        profile_repo = ProfileRepository(self.repo.session)
        if await profile_repo.has_confirmed_profile_for_resume(resume.id):
            raise ConflictError(
                "This resume backs a confirmed profile. Confirm another resume version before "
                "deleting this file.",
                code="RESUME_HAS_CONFIRMED_PROFILE",
                details={"resume_id": str(resume.id)},
            )
        storage_key = resume.storage_key
        was_active = resume.is_active
        await profile_repo.delete_unconfirmed_profiles_for_resume(resume.id, user_id)
        try:
            await self.repo.delete(resume)
        except IntegrityError as exc:
            await self.repo.session.rollback()
            raise ConflictError(
                "This resume backs a confirmed profile. Confirm another resume version before "
                "deleting this file.",
                code="RESUME_HAS_CONFIRMED_PROFILE",
                details={"resume_id": str(resume_id)},
            ) from exc
        if was_active:
            await self.repo.promote_latest_parsed_if_none_active(user_id)
        await self.repo.add_audit_event(
            user_id=user_id,
            event="resume_deleted",
            meta_json={"resume_id": str(resume_id)},
        )
        await self.repo.session.commit()
        await self.storage.delete(storage_key)


def _should_run_profile_parse(settings: Settings, llm_router: LLMRouter | None) -> bool:
    """Return True when LLM parsing is configured (or mandatory in production)."""
    if llm_router is not None or settings.llm_primary_provider == "fake":
        return True
    if settings.llm_primary_provider == "groq" and settings.groq_api_key.get_secret_value():
        return True
    if settings.llm_primary_provider == "gemini" and settings.gemini_api_key.get_secret_value():
        return True
    return settings.app_env == "production"


async def process_resume_extraction(
    *,
    resume_id: UUID,
    session_factory: async_sessionmaker[AsyncSession],
    storage: StorageBackend,
    settings: Settings,
    multimodal_extractor: MultimodalExtractor | None = None,
    llm_router: LLMRouter | None = None,
    run_profile_parse: bool = True,
    activate_on_success: bool = True,
) -> None:
    """Extract text and build a draft Profile inside an isolated per-job LLM run scope."""
    async with llm_run_scope(
        groq_limit=settings.groq_max_calls_per_run,
        gemini_limit=settings.gemini_max_calls_per_run,
    ):
        await _run_resume_extraction_job(
            resume_id=resume_id,
            session_factory=session_factory,
            storage=storage,
            settings=settings,
            multimodal_extractor=multimodal_extractor,
            llm_router=llm_router,
            run_profile_parse=run_profile_parse,
            activate_on_success=activate_on_success,
        )


async def _run_resume_extraction_job(
    *,
    resume_id: UUID,
    session_factory: async_sessionmaker[AsyncSession],
    storage: StorageBackend,
    settings: Settings,
    multimodal_extractor: MultimodalExtractor | None = None,
    llm_router: LLMRouter | None = None,
    run_profile_parse: bool = True,
    activate_on_success: bool = True,
) -> None:
    """Execute extraction and structured profile generation for a single resume job."""
    async with session_factory() as session:
        repo = ResumeRepository(session)
        try:
            resume = await repo.get_by_id_internal(resume_id)
            if resume is None:
                return

            resume.status = "parsing"
            resume.error_code = None
            resume.error_message = None
            await session.commit()

            user_email = (
                await session.execute(select(User.email).where(User.id == resume.user_id))
            ).scalar_one_or_none()
            privacy_ctx = resolve_privacy_context(
                user_email,
                is_synthetic=False,
                settings=settings,
            )

            effective_multimodal = multimodal_extractor or (
                GeminiMultimodalExtractor(settings) if settings.gemini_api_key else None
            )
            kind: Literal["pdf", "docx"] = "pdf" if resume.mime_type == _PDF_MIME else "docx"
            try:
                raw_bytes = await storage.open(resume.storage_key)
                result = await extract_resume_text(
                    raw_bytes,
                    kind=kind,
                    settings=settings,
                    multimodal_extractor=effective_multimodal,
                    privacy_ctx=privacy_ctx,
                )
            except ResumeExtractionError as exc:
                resume.status = "failed"
                resume.error_code = exc.error_code
                resume.error_message = exc.message
                await repo.add_audit_event(
                    user_id=resume.user_id,
                    event="resume_extract_failed",
                    meta_json={"resume_id": str(resume_id), "error_code": exc.error_code},
                )
                await session.commit()
                return
            except Exception:  # noqa: BLE001 - capture unexpected extraction errors safely
                logger.exception(
                    "Unexpected resume extraction error",
                    extra={"extra_fields": {"resume_id": str(resume_id)}},
                )
                resume.status = "failed"
                resume.error_code = "RESUME_EXTRACT_ERROR"
                resume.error_message = (
                    "Unexpected error while reading file. Please try re-uploading."
                )
                await repo.add_audit_event(
                    user_id=resume.user_id,
                    event="resume_extract_failed",
                    meta_json={"resume_id": str(resume_id), "error_code": resume.error_code},
                )
                await session.commit()
                return

            resume.extracted_text = result.text
            resume.extracted_links = [
                {"url": link.url, "label": link.label, "is_contact": link.is_contact}
                for link in result.links
            ]
            resume.extraction_method = result.method
            await repo.add_audit_event(
                user_id=resume.user_id,
                event="resume_extract_ok",
                meta_json={
                    "resume_id": str(resume.id),
                    "method": result.method,
                    "char_count": len(result.text),
                    "link_count": len(result.links),
                    "truncated": result.truncated,
                },
            )

            next_status: ResumeStatus = "parsed"
            if run_profile_parse and _should_run_profile_parse(settings, llm_router):
                still_exists = (
                    await session.execute(select(Resume.id).where(Resume.id == resume.id))
                ).scalar_one_or_none()
                if still_exists is None:
                    await session.rollback()
                    return
                profile_repo = ProfileRepository(session)
                skill_repo = SkillRepository(session)
                effective_router = llm_router or LLMRouter(settings, profile_repo=profile_repo)
                profile_svc = ProfileService(profile_repo, skill_repo, settings)
                try:
                    await profile_svc.generate_draft_for_resume(
                        resume=resume,
                        privacy_ctx=privacy_ctx,
                        router=effective_router,
                    )
                    next_status = "needs_review"
                except LLMBudgetExceededError:
                    resume.status = "failed"
                    resume.error_code = "RESUME_TOO_LARGE_FOR_PARSING"
                    resume.error_message = (
                        "Resume text exceeds the single-call structured parsing size limit. "
                        "Please trim extra pages or dense text and re-upload."
                    )
                    await repo.add_audit_event(
                        user_id=resume.user_id,
                        event="resume_profile_failed",
                        meta_json={
                            "resume_id": str(resume_id),
                            "error_code": resume.error_code,
                        },
                    )
                    await session.commit()
                    return
                except LLMError as exc:
                    logger.warning(
                        "LLM profile parsing failed",
                        extra={
                            "extra_fields": {
                                "resume_id": str(resume_id),
                                "error_type": type(exc).__name__,
                            }
                        },
                    )
                    resume.status = "failed"
                    resume.error_code = "RESUME_PROFILE_PARSE_ERROR"
                    resume.error_message = (
                        "Structured profile parsing failed due to a temporary model error. "
                        "Click Re-parse to try again."
                    )
                    await repo.add_audit_event(
                        user_id=resume.user_id,
                        event="resume_profile_failed",
                        meta_json={
                            "resume_id": str(resume_id),
                            "error_code": resume.error_code,
                        },
                    )
                    await session.commit()
                    return
                except Exception:  # noqa: BLE001
                    logger.exception(
                        "Unexpected profile parsing error",
                        extra={"extra_fields": {"resume_id": str(resume_id)}},
                    )
                    resume.status = "failed"
                    resume.error_code = "RESUME_PROFILE_PARSE_ERROR"
                    resume.error_message = (
                        "Structured profile parsing encountered an unexpected error. "
                        "Click Re-parse to try again."
                    )
                    await repo.add_audit_event(
                        user_id=resume.user_id,
                        event="resume_profile_failed",
                        meta_json={
                            "resume_id": str(resume_id),
                            "error_code": resume.error_code,
                        },
                    )
                    await session.commit()
                    return
            elif run_profile_parse:
                logger.info(
                    "profile_parse_skipped_unconfigured",
                    extra={"extra_fields": {"resume_id": str(resume.id)}},
                )

            resume.status = next_status
            resume.error_code = None
            resume.error_message = None
            if activate_on_success:
                await repo.activate_resume(resume.user_id, resume.id)
            else:
                await repo.activate_if_none_active(resume.user_id, resume.id)
            await session.commit()
        except StaleDataError:
            await session.rollback()
            logger.info(
                "Resume deleted mid-extraction; skipping status update",
                extra={"extra_fields": {"resume_id": str(resume_id)}},
            )


async def recover_stuck_resumes_on_startup(
    session_factory: async_sessionmaker[AsyncSession],
) -> int:
    """Fail any orphaned uploaded/parsing rows left over from a prior process restart."""
    now = datetime.now(UTC)
    async with session_factory() as session:
        repo = ResumeRepository(session)
        recovered = await repo.recover_stuck_resumes(now=now)
        if recovered:
            await repo.add_audit_event(
                user_id=None,
                event="resume_startup_recovery",
                meta_json={"recovered_count": recovered},
            )
        await session.commit()
        return recovered

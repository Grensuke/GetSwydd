"""P2-M6a zero-LLM, zero-OAuth email draft service, attachment hashing & HITL approval."""

from __future__ import annotations

import hashlib
import hmac
import re
from datetime import UTC, datetime, timedelta
from typing import cast
from urllib.parse import unquote, urlencode, urlparse
from uuid import UUID

from app.core.config import Settings
from app.core.crypto import compute_canonical_hmac_sha256
from app.core.errors import ConflictError, NotFoundError, ValidationDomainError
from app.db.models.application import (
    Application,
    ApplicationApprovalLog,
    ApplicationEmailDispatch,
)
from app.db.models.job import Job
from app.db.models.resume import Resume
from app.db.repositories.apply_kit_repo import ApplyKitRepository
from app.schemas.apply_kit import ApprovalLogPublic
from app.schemas.gmail import (
    AvailableResumeAttachmentInfo,
    DuplicateRecipientNotice,
    EmailDispatchStatus,
    GmailAttachmentPreview,
    GmailDraftApproveRequest,
    GmailDraftPrepareRequest,
    GmailDraftStateResponse,
    RecipientSource,
    validate_single_recipient_email,
)
from app.services.apply_kit_service import (
    ApplyKitService,
    _to_approval_log_public,
    extract_profile_apply_context,
)
from app.services.resume_service import sanitize_filename
from app.storage.base import StorageBackend

_DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_CRLF_RE = re.compile(r"[\r\n\x00\"]+")


def extract_mailto_recipient(apply_url: str | None) -> str | None:
    """Extract normalized email only when job.apply_url is an explicit mailto: link."""
    if not apply_url:
        return None
    raw = apply_url.strip()
    if not raw.lower().startswith("mailto:"):
        return None
    parsed = urlparse(raw)
    target = unquote(parsed.path or "").strip()
    try:
        return validate_single_recipient_email(target)
    except ValueError:
        return None


def _sanitize_attachment_filename(raw_name: str | None, mime_type: str | None) -> str:
    ext = ".docx" if mime_type == _DOCX_MIME else ".pdf"
    base = sanitize_filename(raw_name, ext)
    # Force strict ASCII MIME header-safe basename
    ascii_clean = _CRLF_RE.sub("_", base).encode("ascii", errors="ignore").decode("ascii").strip()
    if not ascii_clean or not ascii_clean.lower().endswith(ext):
        return f"resume{ext}"
    return ascii_clean


def compute_gmail_draft_hmac(
    *,
    settings: Settings,
    user_id: UUID,
    job_id: UUID,
    recipient_email_norm: str,
    subject: str,
    body_text: str,
    attach_resume: bool,
    attachment_resume_id: UUID | None,
    attachment_filename: str | None,
    attachment_sha256: str | None,
    attachment_size_bytes: int | None,
    explicit_consent_version: str,
) -> str:
    """Compute HMAC-SHA256 freezing recipient, headers, body, and attachment content hash."""
    payload = {
        "user_id": str(user_id),
        "job_id": str(job_id),
        "recipient_email_norm": recipient_email_norm,
        "subject": subject,
        "body_text": body_text,
        "attach_resume": bool(attach_resume),
        "attachment_resume_id": str(attachment_resume_id) if attachment_resume_id else None,
        "attachment_filename": attachment_filename,
        "attachment_sha256": attachment_sha256,
        "attachment_size_bytes": attachment_size_bytes,
        "explicit_consent_version": explicit_consent_version,
    }
    return compute_canonical_hmac_sha256(payload, settings=settings)


def build_open_in_gmail_url(
    *,
    recipient_email: str | None,
    subject: str,
    body_text: str,
    max_url_chars: int = 1800,
) -> tuple[str, bool]:
    """Build a prefilled Gmail web compose link while respecting safe URL length bounds."""
    to_val = (recipient_email or "").strip()
    base = "https://mail.google.com/mail/"
    params = {"view": "cm", "fs": "1"}
    if to_val:
        params["to"] = to_val
    params["su"] = subject
    params["body"] = body_text

    encoded = f"{base}?{urlencode(params)}"
    if len(encoded) <= max_url_chars:
        return encoded, False

    # Binary search / trim body so query URL fits cleanly inside browser URL limit.
    suffix = "\n\n[Draft shortened for Gmail URL; copy full body above]"
    low, high = 0, len(body_text)
    best = body_text[:120]
    while low <= high:
        mid = (low + high) // 2
        candidate_body = f"{body_text[:mid].rstrip()}{suffix}"
        params["body"] = candidate_body
        candidate_url = f"{base}?{urlencode(params)}"
        if len(candidate_url) <= max_url_chars:
            best = candidate_body
            low = mid + 1
        else:
            high = mid - 1
    params["body"] = best
    return f"{base}?{urlencode(params)}", True


def _apply_url_host(apply_url: str | None) -> str | None:
    if not apply_url:
        return None
    try:
        parsed = urlparse(apply_url.strip())
    except ValueError:
        return None
    if parsed.scheme not in {"http", "https"}:
        return None
    return (parsed.hostname or "").lower().removeprefix("www.") or None


def _evaluate_recipient_warnings(
    *,
    recipient_email: str | None,
    mailto_from_job: str | None,
    job: Job,
) -> tuple[RecipientSource, bool, list[str]]:
    warnings: list[str] = []
    if recipient_email and mailto_from_job and recipient_email == mailto_from_job:
        return "apply_url_mailto", False, warnings

    warnings.append(
        "Unverified recipient address: manually typed email addresses are not verified. "
        "Most job applications go through ATS forms rather than email — double-check this address "
        "against the official employer posting before sending."
    )
    if recipient_email:
        rec_domain = recipient_email.split("@", 1)[-1].lower()
        apply_host = _apply_url_host(job.apply_url)
        if (
            apply_host
            and rec_domain != apply_host
            and not apply_host.endswith(f".{rec_domain}")
            and not rec_domain.endswith(f".{apply_host}")
        ):
            warnings.append(
                f"Recipient domain ({rec_domain}) differs from the listing "
                f"apply host ({apply_host})."
            )
    return "manual_typed", True, warnings


class GmailDraftService:
    """Service layer managing P2-M6a deterministic drafts, attachments, guards & approval."""

    def __init__(
        self,
        repo: ApplyKitRepository,
        settings: Settings,
        storage: StorageBackend,
    ) -> None:
        self.repo = repo
        self.settings = settings
        self.storage = storage

    def _req_consent_version(self) -> str:
        return (self.settings.apply_kit_consent_version or self.settings.consent_version).strip()

    async def _build_default_draft_content(
        self,
        *,
        user_id: UUID,
        job: Job,
    ) -> tuple[str, str, Resume | None]:
        user = await self.repo.get_user_by_id(user_id)
        if user is None:
            raise NotFoundError("Account not found.", code="USER_NOT_FOUND")
        profile, skills, resume = await self.repo.load_confirmed_profile_context(user_id)
        if resume is None:
            resume = await self.repo.get_active_resume_owned(user_id)
        ans_row = await self.repo.get_application_answers(user_id)
        answers = ApplyKitService(self.repo, self.settings).decrypt_answers_row(
            user_id=user_id, row=ans_row
        )
        edu_summary, skills_text, contact_links = extract_profile_apply_context(profile, skills)

        full_name = (user.full_name or "Candidate").strip()
        subject = f"Application for {job.title} ({job.company}) — {full_name}"[:250]

        lines = [
            f"Hello {job.company} Hiring Team,",
            "",
            f"I am applying for the {job.title} opening at {job.company}.",
        ]
        if edu_summary:
            lines.append(f"Education: {edu_summary}.")
        if skills_text:
            lines.append(f"Core Skills: {skills_text}.")

        links: list[str] = []
        li = answers.linkedin_url or contact_links.get("linkedin")
        gh = answers.github_url or contact_links.get("github")
        pf = answers.portfolio_url or contact_links.get("portfolio")
        if li:
            links.append(f"LinkedIn: {li}")
        if gh:
            links.append(f"GitHub: {gh}")
        if pf:
            links.append(f"Portfolio: {pf}")
        if links:
            lines.append("")
            lines.extend(links)

        lines.extend(["", "Best regards,", full_name, user.email])
        if answers.phone:
            lines.append(answers.phone)
        return subject, "\n".join(lines), resume

    async def _load_available_resume_info(
        self, resume: Resume | None
    ) -> AvailableResumeAttachmentInfo | None:
        if resume is None:
            return None
        return AvailableResumeAttachmentInfo(
            resume_id=resume.id,
            filename=_sanitize_attachment_filename(resume.original_filename, resume.mime_type),
            content_type=resume.mime_type,
            size_bytes=resume.size_bytes,
            content_sha256=resume.file_sha256,
        )

    async def _compute_verified_attachment(
        self,
        *,
        user_id: UUID,
        requested_resume_id: UUID | None,
    ) -> tuple[Resume, GmailAttachmentPreview]:
        if requested_resume_id is not None:
            resume = await self.repo.get_resume_owned(user_id, requested_resume_id)
        else:
            _, _, resume = await self.repo.load_confirmed_profile_context(user_id)
            if resume is None:
                resume = await self.repo.get_active_resume_owned(user_id)

        if resume is None:
            raise ValidationDomainError(
                "No uploaded resume found to attach. Upload a PDF/DOCX resume first "
                "or uncheck Attach resume.",
                code="ATTACHMENT_RESUME_MISSING",
            )
        if not await self.storage.exists(resume.storage_key):
            raise ValidationDomainError(
                "Stored resume binary is unavailable; re-upload your resume before attaching.",
                code="ATTACHMENT_FILE_MISSING",
            )
        raw_bytes = await self.storage.open(resume.storage_key)
        content_sha256 = hashlib.sha256(raw_bytes).hexdigest()
        size_bytes = len(raw_bytes)
        if size_bytes <= 0:
            raise ValidationDomainError("Stored resume file is empty.", code="ATTACHMENT_EMPTY")

        clean_name = _sanitize_attachment_filename(resume.original_filename, resume.mime_type)
        preview = GmailAttachmentPreview(
            resume_id=resume.id,
            filename=clean_name,
            content_type=resume.mime_type,
            size_bytes=size_bytes,
            content_sha256=content_sha256,
        )
        return resume, preview

    async def _build_duplicate_notices(
        self,
        *,
        user_id: UUID,
        job_id: UUID,
        recipient_email_norm: str | None,
        now: datetime,
    ) -> list[DuplicateRecipientNotice]:
        if not recipient_email_norm:
            return []
        since_utc = now - timedelta(days=self.settings.gmail_same_recipient_cooldown_days)
        hits = await self.repo.find_recent_dispatches_for_recipient(
            user_id=user_id,
            recipient_email_norm=recipient_email_norm,
            exclude_job_id=job_id,
            since_utc=since_utc,
        )
        notices: list[DuplicateRecipientNotice] = []
        for disp, other_job in hits:
            notices.append(
                DuplicateRecipientNotice(
                    job_id=other_job.id,
                    job_title=other_job.title,
                    company=other_job.company,
                    status=cast(EmailDispatchStatus, disp.status),
                    created_at=disp.created_at,
                    message=(
                        f"You already {disp.status} an email draft to {recipient_email_norm} for "
                        f"'{other_job.title}' at {other_job.company} within the last "
                        f"{self.settings.gmail_same_recipient_cooldown_days} days."
                    ),
                )
            )
        return notices

    async def _load_approval_logs(
        self, *, user_id: UUID, application: Application | None
    ) -> list[ApprovalLogPublic]:
        if application is None:
            return []
        rows = await self.repo.list_approval_logs(user_id=user_id, application_id=application.id)
        return [_to_approval_log_public(r) for r in rows]

    async def get_draft_state(
        self,
        *,
        user_id: UUID,
        job_id: UUID,
    ) -> GmailDraftStateResponse:
        """Return existing frozen dispatch draft or deterministic starter preview."""
        job = await self.repo.get_visible_job(user_id, job_id)
        if job is None:
            raise NotFoundError("Opportunity not found.", code="JOB_NOT_FOUND")

        now = datetime.now(UTC)
        dispatch = await self.repo.get_email_dispatch_for_job(user_id=user_id, job_id=job.id)
        app_row = await self.repo.get_application_for_job(user_id, job.id)
        logs = await self._load_approval_logs(user_id=user_id, application=app_row)
        mailto_from_job = extract_mailto_recipient(job.apply_url)

        _, _, active_resume = await self.repo.load_confirmed_profile_context(user_id)
        if active_resume is None:
            active_resume = await self.repo.get_active_resume_owned(user_id)
        available_resume = await self._load_available_resume_info(active_resume)

        if dispatch is not None:
            rec_email = dispatch.recipient_email_norm
            rec_src, rec_unverified, warnings = _evaluate_recipient_warnings(
                recipient_email=rec_email,
                mailto_from_job=mailto_from_job,
                job=job,
            )
            dups = await self._build_duplicate_notices(
                user_id=user_id,
                job_id=job.id,
                recipient_email_norm=rec_email,
                now=now,
            )
            attachment: GmailAttachmentPreview | None = None
            if (
                dispatch.attachment_sha256
                and dispatch.attachment_filename
                and dispatch.attachment_size_bytes
            ):
                attachment = GmailAttachmentPreview(
                    resume_id=dispatch.attachment_resume_id
                    or (active_resume.id if active_resume else job.id),
                    filename=dispatch.attachment_filename,
                    content_type=(active_resume.mime_type if active_resume else "application/pdf"),
                    size_bytes=dispatch.attachment_size_bytes,
                    content_sha256=dispatch.attachment_sha256,
                )
            compose_url, truncated = build_open_in_gmail_url(
                recipient_email=rec_email,
                subject=dispatch.subject,
                body_text=dispatch.body_text,
                max_url_chars=self.settings.gmail_compose_max_url_chars,
            )
            return GmailDraftStateResponse(
                job_id=job.id,
                application_id=dispatch.application_id,
                dispatch_id=dispatch.id,
                dispatch_status=cast(EmailDispatchStatus, dispatch.status),
                recipient_email=rec_email,
                recipient_source=rec_src,
                recipient_unverified=rec_unverified,
                recipient_warnings=warnings,
                duplicate_recipient_matches=dups,
                same_recipient_policy=self.settings.gmail_same_recipient_policy,
                same_recipient_cooldown_days=self.settings.gmail_same_recipient_cooldown_days,
                same_recipient_blocked=(
                    self.settings.gmail_same_recipient_policy == "block" and len(dups) > 0
                ),
                subject=dispatch.subject,
                body_text=dispatch.body_text,
                attach_resume=attachment is not None,
                attachment=attachment,
                available_resume=available_resume,
                payload_hmac_sha256=dispatch.payload_hmac_sha256,
                open_in_gmail_url=compose_url,
                compose_body_truncated=truncated,
                enable_gmail_send=self.settings.enable_gmail_send,
                required_consent_version=self._req_consent_version(),
                approved_at=dispatch.approved_at,
                approval_logs=logs,
            )

        default_subject, default_body, _ = await self._build_default_draft_content(
            user_id=user_id,
            job=job,
        )
        initial_recipient = mailto_from_job or ""
        rec_src, rec_unverified, warnings = _evaluate_recipient_warnings(
            recipient_email=initial_recipient or None,
            mailto_from_job=mailto_from_job,
            job=job,
        )
        dups = await self._build_duplicate_notices(
            user_id=user_id,
            job_id=job.id,
            recipient_email_norm=initial_recipient or None,
            now=now,
        )
        compose_url, truncated = build_open_in_gmail_url(
            recipient_email=initial_recipient or None,
            subject=default_subject,
            body_text=default_body,
            max_url_chars=self.settings.gmail_compose_max_url_chars,
        )
        return GmailDraftStateResponse(
            job_id=job.id,
            application_id=app_row.id if app_row else None,
            dispatch_id=None,
            dispatch_status=None,
            recipient_email=initial_recipient,
            recipient_source=rec_src,
            recipient_unverified=rec_unverified,
            recipient_warnings=warnings,
            duplicate_recipient_matches=dups,
            same_recipient_policy=self.settings.gmail_same_recipient_policy,
            same_recipient_cooldown_days=self.settings.gmail_same_recipient_cooldown_days,
            same_recipient_blocked=(
                self.settings.gmail_same_recipient_policy == "block" and len(dups) > 0
            ),
            subject=default_subject,
            body_text=default_body,
            attach_resume=False,  # Opt-in per email, strictly OFF by default
            attachment=None,
            available_resume=available_resume,
            payload_hmac_sha256=None,
            open_in_gmail_url=compose_url,
            compose_body_truncated=truncated,
            enable_gmail_send=self.settings.enable_gmail_send,
            required_consent_version=self._req_consent_version(),
            approved_at=None,
            approval_logs=logs,
        )

    async def prepare_draft(
        self,
        *,
        user_id: UUID,
        job_id: UUID,
        payload: GmailDraftPrepareRequest,
    ) -> GmailDraftStateResponse:
        """Freeze editable email draft + optional attachment SHA-256 HMAC and cooldown checks."""
        job = await self.repo.get_visible_job(user_id, job_id)
        if job is None:
            raise NotFoundError("Opportunity not found.", code="JOB_NOT_FOUND")

        profile, _, active_resume = await self.repo.load_confirmed_profile_context(user_id)
        if active_resume is None:
            active_resume = await self.repo.get_active_resume_owned(user_id)
        available_resume = await self._load_available_resume_info(active_resume)

        now = datetime.now(UTC)
        mailto_from_job = extract_mailto_recipient(job.apply_url)
        rec_norm = payload.recipient_email
        rec_domain = rec_norm.split("@", 1)[-1]
        rec_src, rec_unverified, warnings = _evaluate_recipient_warnings(
            recipient_email=rec_norm,
            mailto_from_job=mailto_from_job,
            job=job,
        )

        dups = await self._build_duplicate_notices(
            user_id=user_id,
            job_id=job.id,
            recipient_email_norm=rec_norm,
            now=now,
        )

        attachment_preview: GmailAttachmentPreview | None = None
        attached_resume: Resume | None = None
        if payload.attach_resume:
            attached_resume, attachment_preview = await self._compute_verified_attachment(
                user_id=user_id,
                requested_resume_id=payload.resume_id,
            )

        req_consent = self._req_consent_version()
        digest = compute_gmail_draft_hmac(
            settings=self.settings,
            user_id=user_id,
            job_id=job.id,
            recipient_email_norm=rec_norm,
            subject=payload.subject,
            body_text=payload.body_text,
            attach_resume=payload.attach_resume,
            attachment_resume_id=attached_resume.id if attached_resume else None,
            attachment_filename=attachment_preview.filename if attachment_preview else None,
            attachment_sha256=attachment_preview.content_sha256 if attachment_preview else None,
            attachment_size_bytes=attachment_preview.size_bytes if attachment_preview else None,
            explicit_consent_version=req_consent,
        )

        app_row = await self.repo.get_or_create_application(
            user_id=user_id,
            job_id=job.id,
            profile_id=profile.id if profile else None,
            resume_id=(
                attached_resume.id
                if attached_resume
                else (active_resume.id if active_resume else None)
            ),
            target_apply_url=job.apply_url,
        )
        if app_row.status == "draft":
            app_row.status = "awaiting_approval"

        dispatch = await self.repo.get_email_dispatch_for_job(user_id=user_id, job_id=job.id)
        if dispatch is None:
            dispatch = ApplicationEmailDispatch(
                user_id=user_id,
                job_id=job.id,
                application_id=app_row.id,
                recipient_email_norm=rec_norm,
                recipient_domain=rec_domain,
                recipient_source=rec_src,
                recipient_unverified=rec_unverified,
                subject=payload.subject,
                body_text=payload.body_text,
                payload_hmac_sha256=digest,
                attachment_resume_id=attached_resume.id if attached_resume else None,
                attachment_filename=attachment_preview.filename if attachment_preview else None,
                attachment_sha256=attachment_preview.content_sha256 if attachment_preview else None,
                attachment_size_bytes=attachment_preview.size_bytes if attachment_preview else None,
                status="prepared",
            )
            self.repo.session.add(dispatch)
        else:
            if dispatch.status in {"sending", "sent", "unknown"}:
                raise ConflictError(
                    "An email send is already completed or in an unknown state; "
                    "inspect your Gmail Sent folder.",
                    code="GMAIL_DISPATCH_LOCKED",
                )
            dispatch.recipient_email_norm = rec_norm
            dispatch.recipient_domain = rec_domain
            dispatch.recipient_source = rec_src
            dispatch.recipient_unverified = rec_unverified
            dispatch.subject = payload.subject
            dispatch.body_text = payload.body_text
            dispatch.payload_hmac_sha256 = digest
            dispatch.attachment_resume_id = attached_resume.id if attached_resume else None
            dispatch.attachment_filename = (
                attachment_preview.filename if attachment_preview else None
            )
            dispatch.attachment_sha256 = (
                attachment_preview.content_sha256 if attachment_preview else None
            )
            dispatch.attachment_size_bytes = (
                attachment_preview.size_bytes if attachment_preview else None
            )
            dispatch.status = "prepared"
            dispatch.approved_at = None

        await self.repo.session.flush()
        await self.repo.add_audit_event(
            user_id=user_id,
            event="gmail_draft_prepared",
            meta_json={"attach_resume": payload.attach_resume, "dups": len(dups)},
        )
        await self.repo.session.commit()

        logs = await self._load_approval_logs(user_id=user_id, application=app_row)
        compose_url, truncated = build_open_in_gmail_url(
            recipient_email=rec_norm,
            subject=payload.subject,
            body_text=payload.body_text,
            max_url_chars=self.settings.gmail_compose_max_url_chars,
        )
        return GmailDraftStateResponse(
            job_id=job.id,
            application_id=app_row.id,
            dispatch_id=dispatch.id,
            dispatch_status="prepared",
            recipient_email=rec_norm,
            recipient_source=rec_src,
            recipient_unverified=rec_unverified,
            recipient_warnings=warnings,
            duplicate_recipient_matches=dups,
            same_recipient_policy=self.settings.gmail_same_recipient_policy,
            same_recipient_cooldown_days=self.settings.gmail_same_recipient_cooldown_days,
            same_recipient_blocked=(
                self.settings.gmail_same_recipient_policy == "block" and len(dups) > 0
            ),
            subject=payload.subject,
            body_text=payload.body_text,
            attach_resume=payload.attach_resume,
            attachment=attachment_preview,
            available_resume=available_resume,
            payload_hmac_sha256=digest,
            open_in_gmail_url=compose_url,
            compose_body_truncated=truncated,
            enable_gmail_send=self.settings.enable_gmail_send,
            required_consent_version=req_consent,
            approved_at=None,
            approval_logs=logs,
        )

    async def approve_draft(
        self,
        *,
        user_id: UUID,
        job_id: UUID,
        payload: GmailDraftApproveRequest,
    ) -> GmailDraftStateResponse:
        """Verify frozen HMAC (incl. live attachment bytes SHA-256) and log gmail_send_approved."""
        if not payload.confirmed_review:
            raise ValidationDomainError(
                "Tick the review checkbox confirming you inspected recipient, "
                "subject, body, and attachment.",
                code="CONFIRMATION_REQUIRED",
            )
        req_consent = self._req_consent_version()
        if payload.explicit_consent_version != req_consent:
            raise ValidationDomainError(
                f"Expected active consent version {req_consent!r}.",
                code="CONSENT_VERSION_MISMATCH",
            )

        job = await self.repo.get_visible_job(user_id, job_id)
        if job is None:
            raise NotFoundError("Opportunity not found.", code="JOB_NOT_FOUND")

        dispatch = await self.repo.get_email_dispatch_for_job(user_id=user_id, job_id=job.id)
        if dispatch is None:
            raise ValidationDomainError(
                "Prepare and freeze the email draft before approving it.",
                code="DRAFT_NOT_PREPARED",
            )
        if dispatch.status in {"sending", "sent", "unknown"}:
            raise ConflictError(
                "An email dispatch is already recorded or unknown for this job.",
                code="GMAIL_DISPATCH_LOCKED",
            )

        # Re-read attachment bytes if attach_resume=True to verify zero content drift
        att_filename: str | None = None
        att_sha256: str | None = None
        att_size: int | None = None
        att_resume_id: UUID | None = None
        if payload.attach_resume:
            att_res, att_prev = await self._compute_verified_attachment(
                user_id=user_id,
                requested_resume_id=payload.resume_id,
            )
            att_resume_id = att_res.id
            att_filename = att_prev.filename
            att_sha256 = att_prev.content_sha256
            att_size = att_prev.size_bytes
            if payload.attachment_sha256 and not hmac.compare_digest(
                payload.attachment_sha256, att_sha256
            ):
                raise ConflictError(
                    "Attachment bytes changed since draft preparation; "
                    "re-prepare before approving.",
                    code="PAYLOAD_DRIFT",
                )

        expected_hmac = compute_gmail_draft_hmac(
            settings=self.settings,
            user_id=user_id,
            job_id=job.id,
            recipient_email_norm=payload.recipient_email,
            subject=payload.subject,
            body_text=payload.body_text,
            attach_resume=payload.attach_resume,
            attachment_resume_id=att_resume_id,
            attachment_filename=att_filename,
            attachment_sha256=att_sha256,
            attachment_size_bytes=att_size,
            explicit_consent_version=req_consent,
        )

        if not hmac.compare_digest(
            expected_hmac, dispatch.payload_hmac_sha256
        ) or not hmac.compare_digest(expected_hmac, payload.payload_hmac_sha256):
            raise ConflictError(
                "Email recipient, content, or attachment differs from the prepared draft. "
                "Re-prepare first.",
                code="PAYLOAD_DRIFT",
            )

        mailto_from_job = extract_mailto_recipient(job.apply_url)
        _, rec_unverified, _ = _evaluate_recipient_warnings(
            recipient_email=payload.recipient_email,
            mailto_from_job=mailto_from_job,
            job=job,
        )
        if rec_unverified and not payload.acknowledge_unverified_recipient:
            raise ValidationDomainError(
                "Acknowledge the unverified recipient warning before approving this draft.",
                code="UNVERIFIED_RECIPIENT_ACK_REQUIRED",
            )

        now = datetime.now(UTC)
        dups = await self._build_duplicate_notices(
            user_id=user_id,
            job_id=job.id,
            recipient_email_norm=payload.recipient_email,
            now=now,
        )
        if dups:
            if self.settings.gmail_same_recipient_policy == "block":
                raise ConflictError(
                    f"Blocked by same-recipient cooldown: {dups[0].message}",
                    code="SAME_RECIPIENT_COOLDOWN",
                )
            if not payload.acknowledge_duplicate_recipient:
                raise ValidationDomainError(
                    "Acknowledge the duplicate-recipient warning before approving this draft.",
                    code="DUPLICATE_RECIPIENT_ACK_REQUIRED",
                )

        app_row = await self.repo.get_application_for_job(user_id, job.id)
        if app_row is None:
            raise NotFoundError("Application draft missing.", code="APPLICATION_NOT_FOUND")
        profile, _, _ = await self.repo.load_confirmed_profile_context(user_id)

        # Condition 1: gmail_send_approved means approved, NOT sent/submitted!
        dispatch.status = "approved"
        dispatch.approved_at = now
        app_row.status = "approved"
        app_row.approved_at = now

        log_row = ApplicationApprovalLog(
            application_id=app_row.id,
            user_id=user_id,
            event_type="gmail_send_approved",
            profile_id=profile.id if profile else None,
            resume_id=att_resume_id or app_row.resume_id,
            target_apply_url=f"mailto:{payload.recipient_email}",
            payload_hmac_sha256=expected_hmac,
            explicit_consent_version=req_consent,
            note=payload.note.strip() if payload.note else None,
            approved_at=now,
        )
        await self.repo.append_approval_log(log_row)
        await self.repo.add_audit_event(
            user_id=user_id,
            event="gmail_send_approved",
            meta_json={"attach_resume": payload.attach_resume},
        )
        await self.repo.session.commit()

        return await self.get_draft_state(user_id=user_id, job_id=job.id)

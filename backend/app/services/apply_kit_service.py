"""Service layer for P2-M4b Apply Kit answers store, checklist, and approval audit logs."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from app.core.config import Settings
from app.core.crypto import (
    ApplicationDataDecryptionError,
    compute_canonical_hmac_sha256,
    decrypt_application_secret,
    encrypt_application_secret,
)
from app.core.errors import ConflictError, NotFoundError, ValidationDomainError
from app.core.logging import get_logger
from app.db.models.application import Application, ApplicationAnswer, ApplicationApprovalLog
from app.db.models.job import Job
from app.db.models.profile import Profile, ProfileSkill
from app.db.models.resume import Resume
from app.db.models.user import User
from app.db.repositories.apply_kit_repo import ApplyKitRepository
from app.schemas.apply_kit import (
    ApplicationAnswersPublic,
    ApplicationAnswersUpdateRequest,
    ApplicationRecordPublic,
    ApplicationsListItem,
    ApplicationsListResponse,
    ApplicationStatus,
    ApplyChecklistItem,
    ApplyKitResponse,
    ApplyKitUpdateRequest,
    ApprovalEventType,
    ApprovalLogPublic,
    CustomAnswerItem,
    MarkAppliedRequest,
    UndoAppliedRequest,
    WorkAuthorization,
)

logger = get_logger(__name__)

_PHONE_ALLOWED_RE = re.compile(r"^\+?[\d\s().-]{7,24}$")
_WORK_AUTH_LABELS: dict[str, str] = {
    "india_authorized": "Authorized to work in India (no sponsorship needed)",
    "requires_sponsorship": "Requires visa / work sponsorship",
    "other_note": "See work authorization note",
}


def _clean_opt_str(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", value).strip()
    return cleaned or None


def _clean_multiline_str(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", value).strip()
    return cleaned or None


def _hash_question(label: str) -> str:
    norm = re.sub(r"\s+", " ", label.strip().lower())
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:32]


def _normalize_work_auth(raw: str | None) -> WorkAuthorization | None:
    if raw == "india_authorized":
        return "india_authorized"
    if raw == "requires_sponsorship":
        return "requires_sponsorship"
    if raw == "other_note":
        return "other_note"
    return None


def _normalize_app_status(raw: str) -> ApplicationStatus:
    if raw in {
        "draft",
        "awaiting_approval",
        "approved",
        "submitted",
        "confirmed",
        "failed",
        "cancelled",
    }:
        return raw  # type: ignore[return-value]
    return "draft"


def _normalize_event_type(raw: str) -> ApprovalEventType:
    if raw in {
        "manual_applied_confirmation",
        "manual_applied_undone",
        "extension_autofill_confirmed",
        "gmail_send_approved",
        "gmail_send_succeeded",
        "gmail_send_failed",
    }:
        return raw  # type: ignore[return-value]
    return "manual_applied_confirmation"


def _decode_custom_answers_json(raw_json: str) -> list[CustomAnswerItem]:
    parsed = json.loads(raw_json)
    if not isinstance(parsed, list):
        return []
    return [CustomAnswerItem.model_validate(item) for item in parsed]


def _to_record_public(app_row: Application) -> ApplicationRecordPublic:
    return ApplicationRecordPublic(
        id=app_row.id,
        job_id=app_row.job_id,
        profile_id=app_row.profile_id,
        resume_id=app_row.resume_id,
        status=_normalize_app_status(app_row.status),
        provider_kind=(
            "automated_ats" if app_row.provider_kind == "automated_ats" else "guided_form"
        ),
        target_apply_url=app_row.target_apply_url,
        answers_snapshot_json=dict(app_row.answers_snapshot_json or {}),
        approved_at=app_row.approved_at,
        submitted_at=app_row.submitted_at,
        cancelled_at=app_row.cancelled_at,
        created_at=app_row.created_at,
        updated_at=app_row.updated_at,
    )


def extract_profile_apply_context(
    profile: Profile | None,
    skills: list[ProfileSkill],
) -> tuple[str | None, str | None, dict[str, Any]]:
    """Extract (education_summary, skills_text, contact_links) without duplicating logic."""
    profile_json: dict[str, Any] = (
        dict(profile.profile_json) if profile and profile.profile_json else {}
    )
    contact_links: dict[str, Any] = {}
    raw_contact = profile_json.get("contact")
    if isinstance(raw_contact, dict):
        raw_links = raw_contact.get("links")
        if isinstance(raw_links, dict):
            contact_links = raw_links

    edu_summary: str | None = None
    raw_edu = profile_json.get("education")
    if isinstance(raw_edu, list) and raw_edu:
        first = raw_edu[0]
        if isinstance(first, dict):
            parts = [
                str(first.get(k) or "").strip()
                for k in ("degree", "field_of_study", "institution")
                if str(first.get(k) or "").strip()
            ]
            grad_y = first.get("graduation_year")
            if grad_y:
                parts.append(f"Class of {grad_y}")
            if parts:
                edu_summary = " · ".join(parts)

    skill_names = [
        (s.normalized_name or s.raw_name or "").strip()
        for s in skills
        if (s.normalized_name or s.raw_name)
    ]
    deduped_skills = list(dict.fromkeys(skill_names))[:15]
    skills_text = ", ".join(deduped_skills) if deduped_skills else None
    return edu_summary, skills_text, contact_links


def _to_approval_log_public(log_row: ApplicationApprovalLog) -> ApprovalLogPublic:
    return ApprovalLogPublic(
        id=log_row.id,
        application_id=log_row.application_id,
        event_type=_normalize_event_type(log_row.event_type),
        profile_id=log_row.profile_id,
        resume_id=log_row.resume_id,
        target_apply_url=log_row.target_apply_url,
        payload_hmac_sha256=log_row.payload_hmac_sha256,
        explicit_consent_version=log_row.explicit_consent_version,
        note=log_row.note,
        approved_at=log_row.approved_at,
    )


class ApplyKitService:
    """Zero-LLM deterministic Apply Kit service enforcing privacy & append-only audit logs."""

    def __init__(self, repo: ApplyKitRepository, settings: Settings) -> None:
        self.repo = repo
        self.settings = settings

    def decrypt_answers_row(
        self,
        *,
        user_id: UUID,
        row: ApplicationAnswer | None,
    ) -> ApplicationAnswersPublic:
        """Decrypt user-owned answers gracefully, surfacing undecipherable fields if key lost."""
        req_ver = self.settings.apply_kit_consent_version
        if row is None:
            return ApplicationAnswersPublic(
                configured=False,
                required_consent_version=req_ver,
            )

        undecipherable: list[str] = []
        phone_val: str | None = None
        address_val: str | None = None
        custom_val: list[CustomAnswerItem] = []

        if row.phone_encrypted:
            try:
                phone_val = decrypt_application_secret(
                    row.phone_encrypted,
                    user_id=user_id,
                    field_name="phone",
                    settings=self.settings,
                )
            except ApplicationDataDecryptionError:
                undecipherable.append("phone")

        if row.mailing_address_encrypted:
            try:
                address_val = decrypt_application_secret(
                    row.mailing_address_encrypted,
                    user_id=user_id,
                    field_name="mailing_address",
                    settings=self.settings,
                )
            except ApplicationDataDecryptionError:
                undecipherable.append("mailing_address")

        if row.custom_answers_encrypted:
            try:
                raw_custom = decrypt_application_secret(
                    row.custom_answers_encrypted,
                    user_id=user_id,
                    field_name="custom_answers",
                    settings=self.settings,
                )
                custom_val = _decode_custom_answers_json(raw_custom)
            except (ApplicationDataDecryptionError, ValueError, TypeError):
                undecipherable.append("custom_answers")

        return ApplicationAnswersPublic(
            configured=True,
            phone=phone_val,
            mailing_address=address_val,
            city=row.city,
            postal_code=row.postal_code,
            work_authorization=_normalize_work_auth(row.work_authorization),
            work_authorization_note=row.work_authorization_note,
            notice_period_days=row.notice_period_days,
            earliest_join_date=row.earliest_join_date,
            willing_to_relocate=row.willing_to_relocate,
            cgpa_scale_10=row.cgpa_scale_10,
            linkedin_url=row.linkedin_url,
            github_url=row.github_url,
            portfolio_url=row.portfolio_url,
            custom_answers=custom_val,
            consent_version=row.consent_version,
            required_consent_version=req_ver,
            consent_at=row.consent_at,
            last_confirmed_at=row.last_confirmed_at,
            undecipherable_fields=undecipherable,
        )

    async def get_answers(self, *, user_id: UUID) -> ApplicationAnswersPublic:
        """Load decrypted reusable application answers for user_id."""
        row = await self.repo.get_application_answers(user_id)
        return self.decrypt_answers_row(user_id=user_id, row=row)

    async def upsert_answers(
        self,
        *,
        user_id: UUID,
        payload: ApplicationAnswersUpdateRequest,
    ) -> ApplicationAnswersPublic:
        """Validate consent, encrypt sensitive fields with AES-256-GCM, and save."""
        if not payload.consent_accepted:
            raise ValidationDomainError(
                "Please confirm consent before saving application details.",
                code="CONSENT_REQUIRED",
            )
        if payload.consent_version != self.settings.apply_kit_consent_version:
            raise ValidationDomainError(
                f"Consent version must be {self.settings.apply_kit_consent_version}.",
                code="CONSENT_VERSION_MISMATCH",
            )

        clean_phone = _clean_opt_str(payload.phone)
        if clean_phone is not None and not _PHONE_ALLOWED_RE.match(clean_phone):
            raise ValidationDomainError(
                "Please enter a valid phone number (7–24 digits/phone characters).",
                code="INVALID_PHONE",
            )
        clean_addr = _clean_multiline_str(payload.mailing_address)
        clean_city = _clean_opt_str(payload.city)
        clean_pin = _clean_opt_str(payload.postal_code)
        clean_auth_note = _clean_opt_str(payload.work_authorization_note)

        now = datetime.now(UTC)
        clean_custom_items: list[CustomAnswerItem] = []
        for entry in payload.custom_answers:
            q_label = _clean_opt_str(entry.question_label)
            a_text = _clean_multiline_str(entry.answer_text)
            if not q_label or not a_text:
                continue
            item_id = _clean_opt_str(entry.id) or str(uuid4())
            clean_custom_items.append(
                CustomAnswerItem(
                    id=item_id,
                    question_hash=_hash_question(q_label),
                    question_label=q_label,
                    answer_text=a_text,
                    last_confirmed_at=now,
                )
            )

        phone_enc = (
            encrypt_application_secret(
                clean_phone,
                user_id=user_id,
                field_name="phone",
                settings=self.settings,
            )
            if clean_phone
            else None
        )
        addr_enc = (
            encrypt_application_secret(
                clean_addr,
                user_id=user_id,
                field_name="mailing_address",
                settings=self.settings,
            )
            if clean_addr
            else None
        )
        custom_enc = (
            encrypt_application_secret(
                json.dumps(
                    [item.model_dump(mode="json") for item in clean_custom_items],
                    ensure_ascii=False,
                ),
                user_id=user_id,
                field_name="custom_answers",
                settings=self.settings,
            )
            if clean_custom_items
            else None
        )

        existing = await self.repo.get_application_answers(user_id)
        if existing is None:
            existing = ApplicationAnswer(
                user_id=user_id,
                consent_version=payload.consent_version,
                consent_at=now,
                last_confirmed_at=now,
            )
        existing.phone_encrypted = phone_enc
        existing.mailing_address_encrypted = addr_enc
        existing.custom_answers_encrypted = custom_enc
        existing.city = clean_city
        existing.postal_code = clean_pin
        existing.work_authorization = payload.work_authorization
        existing.work_authorization_note = clean_auth_note
        existing.notice_period_days = payload.notice_period_days
        existing.earliest_join_date = payload.earliest_join_date
        existing.willing_to_relocate = payload.willing_to_relocate
        existing.cgpa_scale_10 = payload.cgpa_scale_10
        existing.linkedin_url = payload.linkedin_url
        existing.github_url = payload.github_url
        existing.portfolio_url = payload.portfolio_url
        existing.consent_version = payload.consent_version
        existing.consent_at = now
        existing.last_confirmed_at = now

        saved = await self.repo.save_application_answers(existing)
        await self.repo.add_audit_event(
            user_id=user_id,
            event="application_answers_updated",
            meta_json={
                "has_phone": bool(phone_enc),
                "has_address": bool(addr_enc),
                "custom_count": len(clean_custom_items),
            },
        )
        await self.repo.session.commit()
        await self.repo.session.refresh(saved)
        return self.decrypt_answers_row(user_id=user_id, row=saved)

    def _build_checklist(
        self,
        *,
        user: User,
        profile: Profile | None,
        skills: list[ProfileSkill],
        resume: Resume | None,
        answers: ApplicationAnswersPublic,
    ) -> list[ApplyChecklistItem]:
        edu_summary, skills_text, contact_links = extract_profile_apply_context(profile, skills)

        city_pin = (
            " ".join(
                part for part in (answers.city, answers.postal_code) if part and part.strip()
            ).strip()
            or None
        )

        work_auth_text: str | None = None
        if answers.work_authorization:
            work_auth_text = _WORK_AUTH_LABELS.get(
                answers.work_authorization, answers.work_authorization
            )
            if answers.work_authorization_note:
                work_auth_text = f"{work_auth_text} — {answers.work_authorization_note}"
        elif answers.work_authorization_note:
            work_auth_text = answers.work_authorization_note

        notice_text = (
            f"{answers.notice_period_days} days" if answers.notice_period_days is not None else None
        )
        reloc_text = (
            ("Yes" if answers.willing_to_relocate else "No")
            if answers.willing_to_relocate is not None
            else None
        )
        cgpa_text = (
            f"{answers.cgpa_scale_10:.2f} / 10" if answers.cgpa_scale_10 is not None else None
        )

        linkedin = answers.linkedin_url or _clean_opt_str(
            str(contact_links.get("linkedin")) if contact_links.get("linkedin") else None
        )
        github = answers.github_url or _clean_opt_str(
            str(contact_links.get("github")) if contact_links.get("github") else None
        )
        portfolio = answers.portfolio_url or _clean_opt_str(
            str(contact_links.get("portfolio")) if contact_links.get("portfolio") else None
        )

        items: list[ApplyChecklistItem] = [
            ApplyChecklistItem(
                key="full_name",
                label="Full name",
                category="profile",
                value=_clean_opt_str(user.full_name),
                is_missing=not bool(_clean_opt_str(user.full_name)),
                fix_path="/settings",
            ),
            ApplyChecklistItem(
                key="email",
                label="Email address",
                category="profile",
                value=user.email,
                is_missing=False,
            ),
            ApplyChecklistItem(
                key="education",
                label="Education summary",
                category="profile",
                value=edu_summary,
                is_missing=edu_summary is None,
                fix_path="/profile",
            ),
            ApplyChecklistItem(
                key="top_skills",
                label="Confirmed skills",
                category="profile",
                value=skills_text,
                is_missing=skills_text is None,
                fix_path="/profile",
            ),
            ApplyChecklistItem(
                key="resume_filename",
                label="Resume file reference",
                category="profile",
                value=resume.original_filename if resume else None,
                is_missing=resume is None,
                fix_path="/profile",
            ),
            ApplyChecklistItem(
                key="phone",
                label="Phone number",
                category="contact_and_logistics",
                value=answers.phone,
                is_sensitive=True,
                is_missing=answers.phone is None,
                fix_path="/settings#application-answers",
            ),
            ApplyChecklistItem(
                key="mailing_address",
                label="Mailing address",
                category="contact_and_logistics",
                value=answers.mailing_address,
                is_sensitive=True,
                is_missing=answers.mailing_address is None,
                fix_path="/settings#application-answers",
            ),
            ApplyChecklistItem(
                key="city_postal",
                label="City & postal code",
                category="contact_and_logistics",
                value=city_pin,
                is_missing=city_pin is None,
                fix_path="/settings#application-answers",
            ),
            ApplyChecklistItem(
                key="work_authorization",
                label="Work authorization",
                category="contact_and_logistics",
                value=work_auth_text,
                is_missing=work_auth_text is None,
                fix_path="/settings#application-answers",
            ),
            ApplyChecklistItem(
                key="notice_period_days",
                label="Notice period",
                category="contact_and_logistics",
                value=notice_text,
                is_missing=notice_text is None,
                fix_path="/settings#application-answers",
            ),
            ApplyChecklistItem(
                key="earliest_join_date",
                label="Earliest joining date",
                category="contact_and_logistics",
                value=(
                    answers.earliest_join_date.isoformat() if answers.earliest_join_date else None
                ),
                is_missing=answers.earliest_join_date is None,
                fix_path="/settings#application-answers",
            ),
            ApplyChecklistItem(
                key="willing_to_relocate",
                label="Willing to relocate",
                category="contact_and_logistics",
                value=reloc_text,
                is_missing=reloc_text is None,
                fix_path="/settings#application-answers",
            ),
            ApplyChecklistItem(
                key="cgpa_scale_10",
                label="Verified CGPA (/10)",
                category="contact_and_logistics",
                value=cgpa_text,
                is_missing=cgpa_text is None,
                fix_path="/settings#application-answers",
            ),
            ApplyChecklistItem(
                key="linkedin_url",
                label="LinkedIn URL",
                category="links",
                value=linkedin,
                is_missing=linkedin is None,
                fix_path="/settings#application-answers",
            ),
            ApplyChecklistItem(
                key="github_url",
                label="GitHub URL",
                category="links",
                value=github,
                is_missing=github is None,
                fix_path="/settings#application-answers",
            ),
            ApplyChecklistItem(
                key="portfolio_url",
                label="Portfolio URL",
                category="links",
                value=portfolio,
                is_missing=portfolio is None,
                fix_path="/settings#application-answers",
            ),
        ]

        for qa in answers.custom_answers:
            items.append(
                ApplyChecklistItem(
                    key=f"custom_qa:{qa.id}",
                    label=qa.question_label,
                    category="custom_qa",
                    value=qa.answer_text,
                    is_sensitive=True,
                    is_missing=False,
                )
            )
        return items

    async def _require_visible_job(self, *, user_id: UUID, job_id: UUID) -> Job:
        job = await self.repo.get_visible_job(user_id, job_id)
        if job is None:
            raise NotFoundError("Job not found.", code="JOB_NOT_FOUND")
        return job

    def compute_approval_hmac(
        self,
        *,
        user_id: UUID,
        application: Application,
        job_id: UUID,
        event_type: ApprovalEventType,
        answers: ApplicationAnswersPublic,
        checked_keys: list[str],
        cover_note: str | None,
        note: str | None,
        explicit_consent_version: str,
    ) -> str:
        # Digest sensitive fields via keyed HMAC first so raw phone/address never appear in logs.
        answers_digest = compute_canonical_hmac_sha256(
            {
                "phone": answers.phone,
                "mailing_address": answers.mailing_address,
                "city": answers.city,
                "postal_code": answers.postal_code,
                "work_authorization": answers.work_authorization,
                "notice_period_days": answers.notice_period_days,
                "earliest_join_date": (
                    answers.earliest_join_date.isoformat() if answers.earliest_join_date else None
                ),
                "willing_to_relocate": answers.willing_to_relocate,
                "cgpa_scale_10": str(answers.cgpa_scale_10) if answers.cgpa_scale_10 else None,
                "linkedin_url": answers.linkedin_url,
                "github_url": answers.github_url,
                "portfolio_url": answers.portfolio_url,
                "custom_answers": [c.model_dump(mode="json") for c in answers.custom_answers],
            },
            settings=self.settings,
        )
        return compute_canonical_hmac_sha256(
            {
                "application_id": str(application.id),
                "user_id": str(user_id),
                "job_id": str(job_id),
                "event_type": event_type,
                "profile_id": str(application.profile_id) if application.profile_id else None,
                "resume_id": str(application.resume_id) if application.resume_id else None,
                "target_apply_url": application.target_apply_url,
                "answers_hmac": answers_digest,
                "checked_keys": sorted(set(checked_keys)),
                "cover_note": cover_note,
                "note": note,
                "explicit_consent_version": explicit_consent_version,
            },
            settings=self.settings,
        )

    async def get_apply_kit(self, *, user_id: UUID, job_id: UUID) -> ApplyKitResponse:
        """Load deterministic Apply Kit checklist, existing application draft, and approval logs."""
        user = await self.repo.get_user_by_id(user_id)
        if user is None:
            raise NotFoundError("User not found.", code="USER_NOT_FOUND")
        job = await self._require_visible_job(user_id=user_id, job_id=job_id)
        profile, skills, resume = await self.repo.load_confirmed_profile_context(user_id)
        ans_row = await self.repo.get_application_answers(user_id)
        answers = self.decrypt_answers_row(user_id=user_id, row=ans_row)
        checklist = self._build_checklist(
            user=user,
            profile=profile,
            skills=skills,
            resume=resume,
            answers=answers,
        )
        app_row = await self.repo.get_application_for_job(user_id, job_id)
        logs = (
            await self.repo.list_approval_logs(user_id=user_id, application_id=app_row.id)
            if app_row is not None
            else []
        )
        return ApplyKitResponse(
            job_id=job.id,
            job_title=job.title,
            company=job.company,
            apply_url=job.apply_url,
            source_attribution=job.source_attribution,
            source_label=job.source_label,
            deadline=job.deadline,
            has_confirmed_profile=profile is not None,
            answers_configured=answers.configured,
            required_consent_version=self.settings.apply_kit_consent_version,
            undecipherable_fields=answers.undecipherable_fields,
            checklist=checklist,
            application=_to_record_public(app_row) if app_row is not None else None,
            approval_logs=[_to_approval_log_public(lg) for lg in logs],
        )

    async def update_apply_kit(
        self,
        *,
        user_id: UUID,
        job_id: UUID,
        payload: ApplyKitUpdateRequest,
    ) -> ApplyKitResponse:
        """Save student checklist progress or draft/ready/cancelled status (zero LLM)."""
        job = await self._require_visible_job(user_id=user_id, job_id=job_id)
        profile, _, resume = await self.repo.load_confirmed_profile_context(user_id)
        app_row = await self.repo.get_or_create_application(
            user_id=user_id,
            job_id=job.id,
            profile_id=profile.id if profile else None,
            resume_id=resume.id if resume else None,
            target_apply_url=job.apply_url,
        )
        if app_row.status == "submitted":
            raise ConflictError(
                "This application is already marked as applied. Use Undo before editing.",
                code="APPLICATION_ALREADY_SUBMITTED",
            )
        app_row.profile_id = profile.id if profile else app_row.profile_id
        app_row.resume_id = resume.id if resume else app_row.resume_id
        app_row.target_apply_url = job.apply_url
        app_row.status = payload.status
        app_row.cancelled_at = datetime.now(UTC) if payload.status == "cancelled" else None
        app_row.answers_snapshot_json = {
            "checked_keys": list(dict.fromkeys(payload.checked_keys)),
            "cover_note": _clean_multiline_str(payload.cover_note),
        }
        await self.repo.session.commit()
        return await self.get_apply_kit(user_id=user_id, job_id=job_id)

    async def mark_applied(
        self,
        *,
        user_id: UUID,
        job_id: UUID,
        payload: MarkAppliedRequest,
    ) -> ApplyKitResponse:
        """Record human confirmation, append HMAC approval log, and sync user_job_status."""
        if not payload.confirmed_review:
            raise ValidationDomainError(
                "Explicit confirmation is required before marking this job as applied.",
                code="CONFIRMATION_REQUIRED",
            )
        if payload.explicit_consent_version != self.settings.apply_kit_consent_version:
            raise ValidationDomainError(
                f"Consent version must be {self.settings.apply_kit_consent_version}.",
                code="CONSENT_VERSION_MISMATCH",
            )

        job = await self._require_visible_job(user_id=user_id, job_id=job_id)
        profile, _, resume = await self.repo.load_confirmed_profile_context(user_id)
        ans_row = await self.repo.get_application_answers(user_id)
        answers = self.decrypt_answers_row(user_id=user_id, row=ans_row)

        app_row = await self.repo.get_or_create_application(
            user_id=user_id,
            job_id=job.id,
            profile_id=profile.id if profile else None,
            resume_id=resume.id if resume else None,
            target_apply_url=job.apply_url,
        )
        if app_row.status == "submitted":
            raise ConflictError(
                "This opening is already marked as applied.",
                code="APPLICATION_ALREADY_SUBMITTED",
            )

        now = datetime.now(UTC)
        clean_note = _clean_opt_str(payload.note)
        clean_cover = _clean_multiline_str(payload.cover_note)
        clean_keys = list(dict.fromkeys(payload.checked_keys))

        app_row.profile_id = profile.id if profile else app_row.profile_id
        app_row.resume_id = resume.id if resume else app_row.resume_id
        app_row.target_apply_url = job.apply_url
        app_row.answers_snapshot_json = {
            "checked_keys": clean_keys,
            "cover_note": clean_cover,
        }
        # Explicit state transition sequence: draft/awaiting_approval -> approved -> submitted.
        app_row.status = "approved"
        app_row.approved_at = now
        app_row.cancelled_at = None
        await self.repo.session.flush()

        digest = self.compute_approval_hmac(
            user_id=user_id,
            application=app_row,
            job_id=job.id,
            event_type="manual_applied_confirmation",
            answers=answers,
            checked_keys=clean_keys,
            cover_note=clean_cover,
            note=clean_note,
            explicit_consent_version=payload.explicit_consent_version,
        )
        log_row = ApplicationApprovalLog(
            application_id=app_row.id,
            user_id=user_id,
            event_type="manual_applied_confirmation",
            profile_id=app_row.profile_id,
            resume_id=app_row.resume_id,
            target_apply_url=app_row.target_apply_url,
            payload_hmac_sha256=digest,
            explicit_consent_version=payload.explicit_consent_version,
            note=clean_note,
            approved_at=now,
        )
        await self.repo.append_approval_log(log_row)

        app_row.status = "submitted"
        app_row.submitted_at = now
        await self.repo.upsert_user_job_status(
            user_id=user_id,
            job_id=job.id,
            status="applied",
            now=now,
        )
        await self.repo.add_audit_event(
            user_id=user_id,
            event="application_marked_applied",
            meta_json={"application_id": str(app_row.id), "job_id": str(job.id)},
        )
        await self.repo.session.commit()
        return await self.get_apply_kit(user_id=user_id, job_id=job_id)

    async def undo_mark_applied(
        self,
        *,
        user_id: UUID,
        job_id: UUID,
        payload: UndoAppliedRequest,
    ) -> ApplyKitResponse:
        """Undo mark-applied by appending a new undo event without mutating prior logs."""
        job = await self._require_visible_job(user_id=user_id, job_id=job_id)
        app_row = await self.repo.get_application_for_job(user_id, job.id)
        if app_row is None or app_row.status != "submitted":
            raise ConflictError(
                "Only a submitted application can be undone.",
                code="APPLICATION_NOT_SUBMITTED",
            )

        ans_row = await self.repo.get_application_answers(user_id)
        answers = self.decrypt_answers_row(user_id=user_id, row=ans_row)
        now = datetime.now(UTC)
        clean_reason = _clean_opt_str(payload.reason)
        snap = dict(app_row.answers_snapshot_json or {})
        checked = [str(k) for k in snap.get("checked_keys", []) if isinstance(k, str)]
        cover = snap.get("cover_note") if isinstance(snap.get("cover_note"), str) else None

        digest = self.compute_approval_hmac(
            user_id=user_id,
            application=app_row,
            job_id=job.id,
            event_type="manual_applied_undone",
            answers=answers,
            checked_keys=checked,
            cover_note=cover,
            note=clean_reason,
            explicit_consent_version=self.settings.apply_kit_consent_version,
        )
        undo_log = ApplicationApprovalLog(
            application_id=app_row.id,
            user_id=user_id,
            event_type="manual_applied_undone",
            profile_id=app_row.profile_id,
            resume_id=app_row.resume_id,
            target_apply_url=app_row.target_apply_url,
            payload_hmac_sha256=digest,
            explicit_consent_version=self.settings.apply_kit_consent_version,
            note=clean_reason,
            approved_at=now,
        )
        await self.repo.append_approval_log(undo_log)

        app_row.status = "draft"
        app_row.submitted_at = None
        await self.repo.upsert_user_job_status(
            user_id=user_id,
            job_id=job.id,
            status="saved",
            now=now,
        )
        await self.repo.add_audit_event(
            user_id=user_id,
            event="application_mark_applied_undone",
            meta_json={"application_id": str(app_row.id), "job_id": str(job.id)},
        )
        await self.repo.session.commit()
        return await self.get_apply_kit(user_id=user_id, job_id=job_id)

    async def list_applications(
        self,
        *,
        user_id: UUID,
        status_filter: str | None = None,
    ) -> ApplicationsListResponse:
        """List user's Apply Kit records scoped by visible_jobs_filter."""
        rows = await self.repo.list_applications_with_jobs(
            user_id=user_id,
            status_filter=status_filter,
        )
        items = [
            ApplicationsListItem(
                application=_to_record_public(app_row),
                job_title=job.title,
                company=job.company,
                latest_event_type=_normalize_event_type(log.event_type) if log else None,
                latest_approved_at=log.approved_at if log else None,
            )
            for app_row, job, log in rows
        ]
        return ApplicationsListResponse(total=len(items), items=items)

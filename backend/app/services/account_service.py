"""Account portability (JSON export) and permanent self-deletion service."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.core.config import Settings, get_settings
from app.core.crypto import ApplicationDataDecryptionError, decrypt_application_secret
from app.core.errors import UnauthorizedError, ValidationDomainError
from app.core.logging import get_logger
from app.core.security import verify_password
from app.db.repositories.account_repo import AccountRepository
from app.schemas.auth import AccountExportResponse
from app.services.apply_kit_service import _decode_custom_answers_json
from app.storage.base import StorageBackend

logger = get_logger(__name__)


class AccountService:
    """Coordinates right-to-portability export and re-authenticated account erasure."""

    def __init__(self, repo: AccountRepository, settings: Settings | None = None) -> None:
        self.repo = repo
        self.settings = settings or get_settings()

    async def export_user_data(self, user_id: UUID) -> AccountExportResponse:
        """Assemble JSON export of all personal data owned by user_id without secrets."""
        bundle = await self.repo.load_export_bundle(user_id)
        if bundle is None:
            raise UnauthorizedError("Account is unavailable.")

        u = bundle.user
        pref = bundle.preference
        pref_dict = (
            {
                "id": str(pref.id),
                "opportunity_types": list(pref.opportunity_types),
                "desired_roles": list(pref.desired_roles),
                "locations": list(pref.locations),
                "remote_ok": pref.remote_ok,
                "min_stipend_inr": pref.min_stipend_inr,
                "min_salary_inr": pref.min_salary_inr,
                "graduation_year": pref.graduation_year,
                "notification_channels": list(pref.notification_channels),
                "digest_time_local": pref.digest_time_local.isoformat(),
                "deadline_reminder_days": list(pref.deadline_reminder_days),
                "quiet_hours_start": (
                    pref.quiet_hours_start.isoformat() if pref.quiet_hours_start else None
                ),
                "quiet_hours_end": (
                    pref.quiet_hours_end.isoformat() if pref.quiet_hours_end else None
                ),
                "created_at": pref.created_at.isoformat(),
                "updated_at": pref.updated_at.isoformat(),
            }
            if pref is not None
            else None
        )

        resumes_out = [
            {
                "id": str(r.id),
                "original_filename": r.original_filename,
                "mime_type": r.mime_type,
                "size_bytes": r.size_bytes,
                "file_sha256": r.file_sha256,
                "extracted_text": r.extracted_text,
                "extracted_links": r.extracted_links,
                "extraction_method": r.extraction_method,
                "status": r.status,
                "version_number": r.version_number,
                "is_active": r.is_active,
                "uploaded_at": r.uploaded_at.isoformat(),
                "updated_at": r.updated_at.isoformat(),
            }
            for r in bundle.resumes
        ]

        profiles_out = [
            {
                "id": str(p.id),
                "resume_id": str(p.resume_id),
                "version_number": p.version_number,
                "profile_json": p.profile_json,
                "profile_text": p.profile_text,
                "confirmed_by_user": p.confirmed_by_user,
                "confirmed_at": p.confirmed_at.isoformat() if p.confirmed_at else None,
                "is_active": p.is_active,
                "created_at": p.created_at.isoformat(),
                "updated_at": p.updated_at.isoformat(),
                "skills": [
                    {
                        "raw_name": sk.raw_name,
                        "normalized_name": sk.normalized_name,
                        "category": sk.category,
                        "evidence": sk.evidence,
                        "source": sk.source,
                        "confidence": sk.confidence,
                        "user_confirmed": sk.user_confirmed,
                    }
                    for sk in bundle.profile_skills_by_profile.get(p.id, [])
                ],
            }
            for p in bundle.profiles
        ]

        statuses_out = [
            {
                "job_id": str(st.job_id),
                "job_title": job.title,
                "company": job.company,
                "apply_url": job.apply_url,
                "status": st.status,
                "created_at": st.created_at.isoformat(),
                "updated_at": st.updated_at.isoformat(),
            }
            for st, job in bundle.job_statuses
        ]

        matches_out = [
            {
                "id": str(m.id),
                "profile_id": str(m.profile_id),
                "job_id": str(m.job_id),
                "job_title": job.title,
                "company": job.company,
                "apply_url": job.apply_url,
                "skill_overlap_score": m.skill_overlap_score,
                "semantic_score": m.semantic_score,
                "candidate_score": m.candidate_score,
                "llm_fit_score": m.llm_fit_score,
                "final_score": m.final_score,
                "priority": m.priority,
                "matched_skills": list(m.matched_skills),
                "missing_skills": list(m.missing_skills),
                "reasons": list(m.reasons),
                "red_flags": list(m.red_flags),
                "created_at": m.created_at.isoformat(),
                "updated_at": m.updated_at.isoformat(),
            }
            for m, job in bundle.matches
        ]

        notifications_out = [
            {
                "id": str(n.id),
                "job_id": str(n.job_id) if n.job_id else None,
                "kind": n.kind,
                "channel": n.channel,
                "status": n.status,
                "payload_json": n.payload_json,
                "sent_at": n.sent_at.isoformat() if n.sent_at else None,
                "read_at": n.read_at.isoformat() if n.read_at else None,
                "created_at": n.created_at.isoformat(),
            }
            for n in bundle.notifications
        ]

        captured_jobs_out = [
            {
                "id": str(j.id),
                "title": j.title,
                "company": j.company,
                "location": j.location,
                "location_raw": j.location_raw,
                "country": j.country,
                "is_remote": j.is_remote,
                "opportunity_type": j.opportunity_type,
                "apply_url": j.apply_url,
                "origin": j.origin,
                "source_label": j.source_label,
                "visibility": j.visibility,
                "deadline": j.deadline.isoformat() if j.deadline else None,
                "deadline_source": j.deadline_source,
                "stipend_min": j.stipend_min,
                "stipend_max": j.stipend_max,
                "salary_min": j.salary_min,
                "salary_max": j.salary_max,
                "currency": j.currency,
                "compensation_period": j.compensation_period,
                "required_skills": list(j.required_skills),
                "preferred_skills": list(j.preferred_skills),
                "description_text": j.description_text,
                "is_active": j.is_active,
                "created_at": j.created_at.isoformat(),
                "updated_at": j.updated_at.isoformat(),
            }
            for j in bundle.captured_jobs
        ]

        app_answers_out: dict[str, Any] | None = None
        if bundle.application_answers is not None:
            aa = bundle.application_answers
            phone_dec: str | None = None
            addr_dec: str | None = None
            custom_dec: list[dict[str, Any]] = []
            undecipherable: list[str] = []
            if aa.phone_encrypted:
                try:
                    phone_dec = decrypt_application_secret(
                        aa.phone_encrypted,
                        user_id=user_id,
                        field_name="phone",
                        settings=self.settings,
                    )
                except ApplicationDataDecryptionError:
                    undecipherable.append("phone")
            if aa.mailing_address_encrypted:
                try:
                    addr_dec = decrypt_application_secret(
                        aa.mailing_address_encrypted,
                        user_id=user_id,
                        field_name="mailing_address",
                        settings=self.settings,
                    )
                except ApplicationDataDecryptionError:
                    undecipherable.append("mailing_address")
            if aa.custom_answers_encrypted:
                try:
                    raw_c = decrypt_application_secret(
                        aa.custom_answers_encrypted,
                        user_id=user_id,
                        field_name="custom_answers",
                        settings=self.settings,
                    )
                    decoded_custom = _decode_custom_answers_json(raw_c)
                    custom_dec = [c.model_dump(mode="json") for c in decoded_custom]
                except (ApplicationDataDecryptionError, ValueError, TypeError):
                    undecipherable.append("custom_answers")

            app_answers_out = {
                "id": str(aa.id),
                "phone": phone_dec,
                "mailing_address": addr_dec,
                "city": aa.city,
                "postal_code": aa.postal_code,
                "work_authorization": aa.work_authorization,
                "work_authorization_note": aa.work_authorization_note,
                "notice_period_days": aa.notice_period_days,
                "earliest_join_date": (
                    aa.earliest_join_date.isoformat() if aa.earliest_join_date else None
                ),
                "willing_to_relocate": aa.willing_to_relocate,
                "cgpa_scale_10": str(aa.cgpa_scale_10) if aa.cgpa_scale_10 is not None else None,
                "linkedin_url": aa.linkedin_url,
                "github_url": aa.github_url,
                "portfolio_url": aa.portfolio_url,
                "custom_answers": custom_dec,
                "consent_version": aa.consent_version,
                "consent_at": aa.consent_at.isoformat(),
                "last_confirmed_at": aa.last_confirmed_at.isoformat(),
                "undecipherable_fields": undecipherable,
            }

        applications_out = [
            {
                "id": str(app_row.id),
                "job_id": str(app_row.job_id),
                "job_title": job.title,
                "company": job.company,
                "status": app_row.status,
                "provider_kind": app_row.provider_kind,
                "target_apply_url": app_row.target_apply_url,
                "answers_snapshot_json": dict(app_row.answers_snapshot_json or {}),
                "approved_at": app_row.approved_at.isoformat() if app_row.approved_at else None,
                "submitted_at": app_row.submitted_at.isoformat() if app_row.submitted_at else None,
                "cancelled_at": app_row.cancelled_at.isoformat() if app_row.cancelled_at else None,
                "created_at": app_row.created_at.isoformat(),
                "updated_at": app_row.updated_at.isoformat(),
            }
            for app_row, job in bundle.applications
        ]

        approval_logs_out = [
            {
                "id": str(lg.id),
                "application_id": str(lg.application_id),
                "event_type": lg.event_type,
                "target_apply_url": lg.target_apply_url,
                "payload_hmac_sha256": lg.payload_hmac_sha256,
                "explicit_consent_version": lg.explicit_consent_version,
                "note": lg.note,
                "approved_at": lg.approved_at.isoformat(),
            }
            for lg in bundle.approval_logs
        ]

        email_dispatches_out = [
            {
                "id": str(d.id),
                "job_id": str(d.job_id),
                "application_id": str(d.application_id),
                "recipient_email_norm": d.recipient_email_norm,
                "recipient_source": d.recipient_source,
                "recipient_unverified": d.recipient_unverified,
                "subject": d.subject,
                "payload_hmac_sha256": d.payload_hmac_sha256,
                "attachment_filename": d.attachment_filename,
                "attachment_sha256": d.attachment_sha256,
                "attachment_size_bytes": d.attachment_size_bytes,
                "status": d.status,
                "approved_at": d.approved_at.isoformat() if d.approved_at else None,
                "sent_at": d.sent_at.isoformat() if d.sent_at else None,
                "created_at": d.created_at.isoformat(),
            }
            for d in bundle.email_dispatches
        ]
        saved_searches_out = [
            {
                "id": str(s.id),
                "name": s.name,
                "query_text": s.query_text,
                "filters": dict(s.filters_json or {}),
                "is_active": s.is_active,
                "last_run_at": s.last_run_at.isoformat() if s.last_run_at else None,
                "created_at": s.created_at.isoformat(),
                "updated_at": s.updated_at.isoformat(),
            }
            for s in bundle.saved_searches
        ]
        tailored_documents_out = [
            {
                "id": str(td.id),
                "job_id": str(td.job_id),
                "profile_id": str(td.profile_id),
                "profile_hash": td.profile_hash,
                "job_hash": td.job_hash,
                "prompt_version": td.prompt_version,
                "model": td.model,
                "provider": td.provider,
                "ats_before": td.ats_before,
                "ats_after": td.ats_after,
                "resume_lines": list(td.resume_lines_json or []),
                "cover_letter_greeting": td.cover_letter_greeting,
                "cover_letter_body_lines": list(td.cover_letter_lines_json or []),
                "cover_letter_closing": td.cover_letter_closing,
                "blocked_lines": list(td.blocked_lines_json or []),
                "used_fallback": td.used_fallback,
                "created_at": td.created_at.isoformat(),
                "updated_at": td.updated_at.isoformat(),
            }
            for td in bundle.tailored_documents
        ]
        stage_events_out = [
            {
                "id": str(se.id),
                "job_id": str(se.job_id),
                "from_stage": se.from_stage,
                "to_stage": se.to_stage,
                "at": se.at.isoformat(),
            }
            for se in bundle.stage_events
        ]
        interview_preps_out = [
            {
                "id": str(ip.id),
                "job_id": str(ip.job_id),
                "profile_id": str(ip.profile_id),
                "model": ip.model,
                "provider": ip.provider,
                "questions": list(ip.questions_json or []),
                "used_fallback": ip.used_fallback,
                "created_at": ip.created_at.isoformat(),
                "updated_at": ip.updated_at.isoformat(),
            }
            for ip in bundle.interview_preps
        ]

        await self.repo.add_audit_event(
            user_id=user_id,
            event="account_exported",
            meta_json={
                "resumes": len(resumes_out),
                "profiles": len(profiles_out),
                "matches": len(matches_out),
                "captured_jobs": len(captured_jobs_out),
                "applications": len(applications_out),
                "saved_searches": len(saved_searches_out),
                "tailored_documents": len(tailored_documents_out),
                "stage_events": len(stage_events_out),
                "interview_preps": len(interview_preps_out),
            },
        )
        await self.repo.session.commit()
        logger.info("User account data exported", extra={"extra_fields": {"user_id": str(user_id)}})

        return AccountExportResponse(
            exported_at=datetime.now(UTC),
            user={
                "id": str(u.id),
                "email": u.email,
                "full_name": u.full_name,
                "timezone": u.timezone,
                "role": u.role,
                "ui_language": u.ui_language,
                "onboarding_completed_at": (
                    u.onboarding_completed_at.isoformat() if u.onboarding_completed_at else None
                ),
                "email_verified": u.email_verified,
                "consent_version": u.consent_version,
                "consent_at": u.consent_at.isoformat(),
                "created_at": u.created_at.isoformat(),
                "updated_at": u.updated_at.isoformat(),
            },
            preferences=pref_dict,
            resumes=resumes_out,
            profiles=profiles_out,
            job_statuses=statuses_out,
            matches=matches_out,
            notifications=notifications_out,
            captured_jobs=captured_jobs_out,
            application_answers=app_answers_out,
            applications=applications_out,
            application_approval_logs=approval_logs_out,
            application_email_dispatches=email_dispatches_out,
            saved_searches=saved_searches_out,
            tailored_documents=tailored_documents_out,
            stage_events=stage_events_out,
            interview_preps=interview_preps_out,
        )

    async def delete_account(
        self,
        *,
        user_id: UUID,
        password: str,
        confirmation: str,
        storage: StorageBackend,
    ) -> int:
        """Verify password + explicit confirmation, delete DB data & stored resumes."""
        user = await self.repo.get_user_by_id(user_id)
        if user is None or not user.is_active:
            raise UnauthorizedError("Account is unavailable.")

        if not verify_password(password, user.password_hash):
            await self.repo.add_audit_event(user_id=user_id, event="account_delete_failed_auth")
            await self.repo.session.commit()
            raise UnauthorizedError("Incorrect password.", code="INVALID_CREDENTIALS")

        if confirmation.strip() != "DELETE":
            raise ValidationDomainError(
                "Please type DELETE to confirm permanent account deletion.",
                details={"field": "confirmation"},
            )

        storage_keys = await self.repo.list_resume_storage_keys(user_id)
        await self.repo.add_audit_event(
            user_id=None,
            event="account_deleted",
            meta_json={"resumes_deleted": len(storage_keys)},
        )
        await self.repo.delete_user_cascade(user_id)
        await self.repo.session.commit()

        for key in storage_keys:
            try:
                await storage.delete(key)
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Failed to unlink stored resume file after account deletion",
                    extra={"extra_fields": {"storage_key": key, "err": type(exc).__name__}},
                )

        logger.info(
            "User account permanently deleted",
            extra={"extra_fields": {"user_id": str(user_id), "files_removed": len(storage_keys)}},
        )
        return len(storage_keys)

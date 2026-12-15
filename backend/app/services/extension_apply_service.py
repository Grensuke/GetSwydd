"""Service orchestrating P2-M5 scoped Chrome extension Apply Kit autofill & confirmation."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.apply_kit.host_policy import validate_supported_autofill_target
from app.apply_kit.semantic_matcher import (
    ApplySemanticMatcher,
    build_allowlisted_key_catalog,
)
from app.core.config import Settings
from app.core.errors import (
    ConflictError,
    NotFoundError,
    PolicyViolationError,
    RateLimitExceededError,
    ValidationDomainError,
)
from app.db.models.application import ApplicationApprovalLog
from app.db.models.job import Job
from app.db.repositories.apply_kit_repo import ApplyKitRepository
from app.db.repositories.job_repo import JobRepository
from app.db.repositories.job_scope import visible_jobs_filter
from app.db.repositories.profile_repo import ProfileRepository
from app.llm.local_embedder import LocalEmbeddingClient
from app.llm.rate_limit import PostgresDailyBudgetStore
from app.llm.router import LLMRouter
from app.schemas.apply_kit_extension import (
    ExtensionApplyPayloadRequest,
    ExtensionApplyPayloadResponse,
    ExtensionApplyResolveResponse,
    ExtensionConfirmSubmittedRequest,
    ExtensionConfirmSubmittedResponse,
    SemanticFieldMatchRequest,
    SemanticFieldMatchResponse,
)
from app.services.apply_kit_service import (
    ApplyKitService,
    _clean_opt_str,
    _to_approval_log_public,
    extract_profile_apply_context,
)


def _canon_url(raw: str) -> str:
    parsed = urlsplit(raw.strip())
    path = parsed.path.rstrip("/") or "/"
    return f"{parsed.scheme.lower()}://{(parsed.hostname or '').lower()}{path}"


def _urls_match_opportunity(tab_canon: str, job_apply_url: str | None) -> bool:
    if not job_apply_url:
        return False
    job_canon = _canon_url(job_apply_url)
    if tab_canon == job_canon:
        return True
    return bool(tab_canon == f"{job_canon}/apply" or job_canon == f"{tab_canon}/apply")


def _split_full_name(full_name: str | None) -> tuple[str | None, str | None]:
    cleaned = _clean_opt_str(full_name)
    if not cleaned:
        return None, None
    parts = cleaned.split(None, 1)
    first = parts[0]
    last = parts[1] if len(parts) > 1 else ""
    return first, (last or None)


class ExtensionApplyService:
    """Strictly scoped Apply Kit resolution, zero-PII semantic match & HITL confirm."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
        router_override: LLMRouter | None = None,
        local_embedder_override: LocalEmbeddingClient | None = None,
        budget_store_override: PostgresDailyBudgetStore | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.settings = settings
        self._router_override = router_override
        self._local_embedder_override = local_embedder_override
        self._budget_store_override = budget_store_override

    def _allow_localhost(self) -> bool:
        return self.settings.app_env != "production"

    async def _find_matching_visible_job(
        self,
        db: AsyncSession,
        *,
        user_id: UUID,
        canonical_tab_url: str,
    ) -> Job | None:
        stmt = (
            select(Job)
            .where(
                visible_jobs_filter(user_id),
                Job.is_active.is_(True),
                Job.apply_url.is_not(None),
            )
            .order_by(Job.visibility.desc(), Job.updated_at.desc())
        )
        candidates = list((await db.execute(stmt)).scalars().all())
        for job in candidates:
            if _urls_match_opportunity(canonical_tab_url, job.apply_url):
                return job
        return None

    async def resolve_tab(
        self,
        *,
        user_id: UUID,
        tab_url: str,
        frame_origins: Sequence[str] = (),
    ) -> ExtensionApplyResolveResponse:
        """Inspect host policy & GetSwydd job presence without exposing decrypted PII."""
        req_ver = self.settings.apply_kit_consent_version
        try:
            target = validate_supported_autofill_target(
                tab_url,
                frame_origins=frame_origins,
                allow_localhost=self._allow_localhost(),
            )
        except (PolicyViolationError, ValidationDomainError) as exc:
            return ExtensionApplyResolveResponse(
                supported=False,
                blocked_reason=exc.message,
                required_consent_version=req_ver,
            )

        async with self.session_factory() as db:
            apply_repo = ApplyKitRepository(db)
            ans_row = await apply_repo.get_application_answers(user_id)
            answers_pub = ApplyKitService(apply_repo, self.settings).decrypt_answers_row(
                user_id=user_id, row=ans_row
            )
            profile, _, _ = await apply_repo.load_confirmed_profile_context(user_id)
            matched_job = await self._find_matching_visible_job(
                db,
                user_id=user_id,
                canonical_tab_url=target.canonical_match_url,
            )
            app_status: str | None = None
            if matched_job is not None:
                app_row = await apply_repo.get_application_for_job(user_id, matched_job.id)
                app_status = app_row.status if app_row is not None else None

        return ExtensionApplyResolveResponse(
            supported=True,
            site_family=target.site_family,
            job_matched=matched_job is not None,
            job_id=matched_job.id if matched_job else None,
            job_title=matched_job.title if matched_job else None,
            company=matched_job.company if matched_job else None,
            apply_url=matched_job.apply_url if matched_job else None,
            application_status=app_status,
            has_confirmed_profile=profile is not None,
            answers_configured=answers_pub.configured,
            has_phone=bool(answers_pub.phone),
            has_mailing_address=bool(answers_pub.mailing_address),
            custom_qa_count=len(answers_pub.custom_answers),
            undecipherable_fields=list(answers_pub.undecipherable_fields),
            required_consent_version=req_ver,
        )

    async def get_autofill_payload(
        self,
        *,
        user_id: UUID,
        payload: ExtensionApplyPayloadRequest,
    ) -> ExtensionApplyPayloadResponse:
        """Return decrypted Apply Kit answers strictly to volatile popup memory on allowed hosts."""
        target = validate_supported_autofill_target(
            payload.target_url,
            frame_origins=payload.frame_origins,
            allow_localhost=self._allow_localhost(),
        )
        async with self.session_factory() as db, db.begin():
            apply_repo = ApplyKitRepository(db)
            user = await apply_repo.get_user_by_id(user_id)
            if user is None:
                raise NotFoundError("User not found.", code="USER_NOT_FOUND")
            profile, skills, _ = await apply_repo.load_confirmed_profile_context(user_id)
            ans_row = await apply_repo.get_application_answers(user_id)
            kit_svc = ApplyKitService(apply_repo, self.settings)
            answers = kit_svc.decrypt_answers_row(user_id=user_id, row=ans_row)
            edu_summary, skills_text, contact_links = extract_profile_apply_context(profile, skills)

            linkedin = answers.linkedin_url or _clean_opt_str(
                str(contact_links.get("linkedin")) if contact_links.get("linkedin") else None
            )
            github = answers.github_url or _clean_opt_str(
                str(contact_links.get("github")) if contact_links.get("github") else None
            )
            portfolio = answers.portfolio_url or _clean_opt_str(
                str(contact_links.get("portfolio")) if contact_links.get("portfolio") else None
            )
            first_name, last_name = _split_full_name(user.full_name)

            include_sens = bool(payload.include_sensitive_contact)
            await apply_repo.add_audit_event(
                user_id=user_id,
                event="extension_apply_payload_read",
                meta_json={
                    "site_family": target.site_family,
                    "sensitive_included": include_sens,
                },
            )

        return ExtensionApplyPayloadResponse(
            site_family=target.site_family,
            normalized_host=target.normalized_host,
            full_name=_clean_opt_str(user.full_name),
            first_name=first_name,
            last_name=last_name,
            email=user.email,
            education_summary=edu_summary,
            skills_summary=skills_text,
            city=answers.city,
            postal_code=answers.postal_code,
            work_authorization=answers.work_authorization,
            work_authorization_note=answers.work_authorization_note,
            notice_period_days=answers.notice_period_days,
            earliest_join_date=answers.earliest_join_date,
            willing_to_relocate=answers.willing_to_relocate,
            cgpa_scale_10=str(answers.cgpa_scale_10) if answers.cgpa_scale_10 is not None else None,
            linkedin_url=linkedin,
            github_url=github,
            portfolio_url=portfolio,
            phone=answers.phone if include_sens else None,
            mailing_address=answers.mailing_address if include_sens else None,
            custom_answers=list(answers.custom_answers) if include_sens else [],
            sensitive_included=include_sens,
            required_consent_version=self.settings.apply_kit_consent_version,
            undecipherable_fields=list(answers.undecipherable_fields),
        )

    async def semantic_match_fields(
        self,
        *,
        user_id: UUID,
        payload: SemanticFieldMatchRequest,
    ) -> SemanticFieldMatchResponse:
        """Run zero-PII semantic classification on unmatched form fields with shared budget cap."""
        target = validate_supported_autofill_target(
            payload.target_url,
            frame_origins=payload.frame_origins,
            allow_localhost=self._allow_localhost(),
        )
        if len(payload.fields) > self.settings.apply_semantic_max_fields_per_call:
            raise ValidationDomainError(
                f"At most {self.settings.apply_semantic_max_fields_per_call} fields can be "
                "matched per call.",
                code="TOO_MANY_FIELDS",
            )

        since_24h = datetime.now(UTC) - timedelta(hours=24)
        async with self.session_factory() as db, db.begin():
            j_repo = JobRepository(db)
            used_today = await j_repo.count_user_audit_events_since(
                user_id=user_id,
                event="extension_apply_semantic_match",
                since_utc=since_24h,
            )
            if used_today >= self.settings.apply_semantic_user_daily_limit:
                raise RateLimitExceededError(
                    "Daily AI field-matching limit reached; remaining fields stay manual today."
                )

            apply_repo = ApplyKitRepository(db)
            user = await apply_repo.get_user_by_id(user_id)
            profile, skills, _ = await apply_repo.load_confirmed_profile_context(user_id)
            ans_row = await apply_repo.get_application_answers(user_id)
            answers = ApplyKitService(apply_repo, self.settings).decrypt_answers_row(
                user_id=user_id, row=ans_row
            )
            edu_summary, skills_text, contact_links = extract_profile_apply_context(profile, skills)
            effective_answers = answers.model_copy(
                update={
                    "linkedin_url": answers.linkedin_url
                    or _clean_opt_str(
                        str(contact_links.get("linkedin"))
                        if contact_links.get("linkedin")
                        else None
                    ),
                    "github_url": answers.github_url
                    or _clean_opt_str(
                        str(contact_links.get("github")) if contact_links.get("github") else None
                    ),
                    "portfolio_url": answers.portfolio_url
                    or _clean_opt_str(
                        str(contact_links.get("portfolio"))
                        if contact_links.get("portfolio")
                        else None
                    ),
                }
            )
            catalog = build_allowlisted_key_catalog(
                answers=effective_answers,
                has_full_name=bool(user and _clean_opt_str(user.full_name)),
                has_email=bool(user and user.email),
                has_education=bool(edu_summary),
                has_skills=bool(skills_text),
            )
            matcher = ApplySemanticMatcher(
                settings=self.settings,
                budget_store=self._budget_store_override
                or PostgresDailyBudgetStore(lambda: self.session_factory),
                router_override=self._router_override,
                local_embedder_override=self._local_embedder_override,
                profile_repo=ProfileRepository(db),
            )
            result = await matcher.match_fields(
                site_family=target.site_family,
                fields=payload.fields,
                catalog=catalog,
            )
            await apply_repo.add_audit_event(
                user_id=user_id,
                event="extension_apply_semantic_match",
                meta_json={
                    "site_family": target.site_family,
                    "field_count": len(payload.fields),
                    "provider_used": result.provider_used,
                    "cached": result.cached,
                },
            )
            return result

    async def confirm_submitted(
        self,
        *,
        user_id: UUID,
        payload: ExtensionConfirmSubmittedRequest,
    ) -> ExtensionConfirmSubmittedResponse:
        """Record human submission for an existing visible job with immutable HMAC approval log."""
        validate_supported_autofill_target(
            payload.target_url,
            frame_origins=payload.frame_origins,
            allow_localhost=self._allow_localhost(),
        )
        if not payload.confirmed_review:
            raise ValidationDomainError(
                "Please confirm that you reviewed and submitted your application on the website.",
                code="CONFIRMATION_REQUIRED",
            )
        if payload.explicit_consent_version != self.settings.apply_kit_consent_version:
            raise ValidationDomainError(
                f"Consent version must be {self.settings.apply_kit_consent_version}.",
                code="CONSENT_VERSION_MISMATCH",
            )

        async with self.session_factory() as db, db.begin():
            apply_repo = ApplyKitRepository(db)
            job = await apply_repo.get_visible_job(user_id, payload.job_id)
            if job is None:
                raise NotFoundError(
                    "Save this opening in GetSwydd before confirming your application.",
                    code="JOB_NOT_SAVED_REQUIRED",
                )

            profile, _, resume = await apply_repo.load_confirmed_profile_context(user_id)
            ans_row = await apply_repo.get_application_answers(user_id)
            kit_svc = ApplyKitService(apply_repo, self.settings)
            answers = kit_svc.decrypt_answers_row(user_id=user_id, row=ans_row)

            app_row = await apply_repo.get_or_create_application(
                user_id=user_id,
                job_id=job.id,
                profile_id=profile.id if profile else None,
                resume_id=resume.id if resume else None,
                target_apply_url=job.apply_url or payload.target_url,
            )
            if app_row.status == "submitted":
                raise ConflictError(
                    "This application is already marked as submitted.",
                    code="APPLICATION_ALREADY_SUBMITTED",
                )

            now = datetime.now(UTC)
            clean_note = _clean_opt_str(payload.note)
            clean_checked = list(dict.fromkeys(payload.checked_keys))
            clean_ai_approved = list(dict.fromkeys(payload.ai_approved_keys))

            app_row.profile_id = profile.id if profile else app_row.profile_id
            app_row.resume_id = resume.id if resume else app_row.resume_id
            app_row.target_apply_url = job.apply_url or payload.target_url
            app_row.answers_snapshot_json = {
                "checked_keys": clean_checked,
                "ai_approved_keys": clean_ai_approved,
                "via_extension": True,
            }
            app_row.status = "approved"
            app_row.approved_at = now
            app_row.cancelled_at = None
            await db.flush()

            digest = kit_svc.compute_approval_hmac(
                user_id=user_id,
                application=app_row,
                job_id=job.id,
                event_type="extension_autofill_confirmed",
                answers=answers,
                checked_keys=sorted(set([*clean_checked, *clean_ai_approved])),
                cover_note=None,
                note=clean_note,
                explicit_consent_version=payload.explicit_consent_version,
            )
            log_row = ApplicationApprovalLog(
                application_id=app_row.id,
                user_id=user_id,
                event_type="extension_autofill_confirmed",
                profile_id=app_row.profile_id,
                resume_id=app_row.resume_id,
                target_apply_url=app_row.target_apply_url,
                payload_hmac_sha256=digest,
                explicit_consent_version=payload.explicit_consent_version,
                note=clean_note,
                approved_at=now,
            )
            await apply_repo.append_approval_log(log_row)

            app_row.status = "submitted"
            app_row.submitted_at = now
            await apply_repo.upsert_user_job_status(
                user_id=user_id,
                job_id=job.id,
                status="applied",
                now=now,
            )
            await apply_repo.add_audit_event(
                user_id=user_id,
                event="extension_application_confirmed",
                meta_json={
                    "application_id": str(app_row.id),
                    "job_id": str(job.id),
                    "ai_approved_count": len(clean_ai_approved),
                },
            )
            await db.flush()
            await db.refresh(log_row)

        return ExtensionConfirmSubmittedResponse(
            job_id=job.id,
            application_id=app_row.id,
            status=app_row.status,
            user_job_status="applied",
            approval_log=_to_approval_log_public(log_row),
        )

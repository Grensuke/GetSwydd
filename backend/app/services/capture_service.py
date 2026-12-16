"""Service orchestrating private student job capture preview, confirmation, and deletion."""

import hashlib
import re
from collections.abc import Sequence
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.errors import AppError, NotFoundError, RateLimitExceededError, ValidationDomainError
from app.core.locations import parse_job_location
from app.db.models.job import Job
from app.db.repositories.job_repo import JobRepository
from app.db.repositories.match_repo import MatchRepository
from app.db.repositories.profile_repo import ProfileRepository
from app.db.repositories.skill_repo import SkillRepository
from app.jobs.capture import (
    build_capture_canonical_keys,
    check_capture_platform_policy,
    clean_capture_text,
    extract_deterministic_capture_fields,
    normalize_url_candidates,
    scrub_capture_text_for_llm,
    validate_capture_apply_url,
)
from app.jobs.capture_reasons import (
    describe_capture_filter_action,
    describe_capture_filter_reason,
)
from app.jobs.embedder import JOB_PUBLIC_PRIVACY_CTX, build_job_embedding_text, embed_job_text_batch
from app.jobs.enrich import DeterministicSkillMatcher
from app.jobs.http import redact_sensitive_text
from app.jobs.models import DeadlineSource, OpportunityType
from app.jobs.normalize import compute_canonical_key, compute_content_hash, parse_deadline_date
from app.jobs.policy import SourcePolicy
from app.llm.base import LLMCallContext, LLMError
from app.llm.prompts.capture_extract_v1 import (
    PROMPT_VERSION as CAPTURE_PROMPT_VERSION,
)
from app.llm.prompts.capture_extract_v1 import (
    SYSTEM_PROMPT as CAPTURE_SYSTEM_PROMPT,
)
from app.llm.prompts.capture_extract_v1 import (
    build_capture_extract_user_content,
)
from app.llm.prompts.job_enrich_v1 import build_job_excerpt_for_llm
from app.llm.rate_limit import estimate_tokens, llm_run_scope
from app.llm.router import LLMRouter, build_default_clients
from app.schemas.capture import (
    CaptureConfirmRequest,
    CaptureConfirmResponse,
    CaptureDeleteResponse,
    CaptureDuplicateMatch,
    CaptureLLMExtraction,
    CapturePreviewRequest,
    CapturePreviewResponse,
)
from app.services.match_service import MatchService

_CAPTURE_PURPOSE = "capture_extract"


class CaptureService:
    """Private student-capture preview (rate-limited/budgeted) and LLM-free confirmation."""

    def __init__(
        self,
        *,
        engine: AsyncEngine,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
        router_override: LLMRouter | None = None,
        policy_override: SourcePolicy | None = None,
    ) -> None:
        self.engine = engine
        self.session_factory = session_factory
        self.settings = settings
        self._router_override = router_override
        self._policy_override = policy_override

    def _policy(self) -> SourcePolicy:
        return self._policy_override or SourcePolicy.load(self.settings)

    def _ist_day_bounds(self, now_utc: datetime) -> tuple[date, datetime]:
        tz = ZoneInfo(self.settings.default_timezone)
        today_ist = now_utc.astimezone(tz).date()
        day_start_utc = datetime.combine(today_ist, datetime.min.time(), tzinfo=tz).astimezone(UTC)
        return today_ist, day_start_utc

    def _build_router(self, session: AsyncSession) -> LLMRouter:
        if self._router_override is not None:
            return self._router_override
        primary, _ = build_default_clients(self.settings)
        # Keep fallback=None on preview extraction so unvetted text stays in primary budget.
        return LLMRouter(
            self.settings,
            primary=primary,
            fallback=None,
            profile_repo=ProfileRepository(session),
        )

    def _build_embed_router(self, session: AsyncSession) -> LLMRouter:
        if self._router_override is not None:
            return self._router_override
        primary, fallback = build_default_clients(self.settings)
        return LLMRouter(
            self.settings,
            primary=primary,
            fallback=fallback,
            profile_repo=ProfileRepository(session),
        )

    def _secrets(self) -> tuple[str, ...]:
        out: list[str] = []
        for s in (
            self.settings.groq_api_key.get_secret_value(),
            self.settings.gemini_api_key.get_secret_value(),
        ):
            if s:
                out.append(s)
        return tuple(out)

    async def preview_capture(
        self,
        *,
        user_id: UUID,
        payload: CapturePreviewRequest,
    ) -> CapturePreviewResponse:
        """Validate text/link, enforce platform gate & quotas, extract fields without persisting."""
        now_utc = datetime.now(UTC)
        today_ist, day_start_utc = self._ist_day_bounds(now_utc)

        apply_url = validate_capture_apply_url(payload.apply_url)
        # Refuse excluded platforms before length/DB/LLM steps so blocked links leave no trace.
        check_capture_platform_policy(
            policy=self._policy(),
            apply_url=apply_url,
            pasted_text=payload.pasted_text or "",
        )
        cleaned_text = clean_capture_text(
            payload.pasted_text,
            min_chars=self.settings.capture_min_text_chars,
            max_chars=self.settings.capture_max_text_chars,
        )
        source_label = check_capture_platform_policy(
            policy=self._policy(),
            apply_url=apply_url,
            pasted_text=cleaned_text,
        )

        async with self.session_factory() as db, db.begin():
            repo = JobRepository(db)
            m_repo = MatchRepository(db)
            s_repo = SkillRepository(db)

            used_previews = await repo.count_user_audit_events_since(
                user_id=user_id,
                event="capture_preview",
                since_utc=day_start_utc,
            )
            preview_limit = max(1, self.settings.capture_preview_daily_user_limit)
            if used_previews >= preview_limit:
                raise RateLimitExceededError(
                    f"You have reached today's preview limit ({preview_limit}/day). "
                    "Try again tomorrow."
                )

            used_captures = await repo.count_user_audit_events_since(
                user_id=user_id,
                event="capture_created",
                since_utc=day_start_utc,
            )
            capture_limit = max(1, self.settings.capture_daily_user_limit)
            await repo.add_audit_event(
                user_id=user_id,
                event="capture_preview",
                meta_json={"text_len": len(cleaned_text), "has_url": 1 if apply_url else 0},
            )

            taxonomy_skills = await s_repo.list_all()
            skill_matcher = DeterministicSkillMatcher(taxonomy_skills) if taxonomy_skills else None
            det = extract_deterministic_capture_fields(
                cleaned_text,
                settings=self.settings,
                taxonomy=taxonomy_skills,
                skill_matcher=skill_matcher,
            )

            # Check capture LLM daily budget (20k default) + rolling Groq 24h ceiling cleanly.
            scrubbed_excerpt = scrub_capture_text_for_llm(
                build_job_excerpt_for_llm(
                    cleaned_text, max_chars=self.settings.job_enrich_max_input_chars
                )
            )
            est_tokens = (
                estimate_tokens(
                    scrubbed_excerpt,
                    chars_per_token=self.settings.llm_chars_per_token_estimate,
                )
                + 900
            )
            capture_tokens_24h = await repo.get_purpose_rolling_24h_tokens(
                purpose=_CAPTURE_PURPOSE,
                now=now_utc,
            )
            groq_tokens_24h, _ = await m_repo.get_provider_rolling_24h_tokens(
                provider="groq",
                now=now_utc,
            )

            llm_data: CaptureLLMExtraction | None = None
            llm_fallback_reason: str | None = None
            if capture_tokens_24h + est_tokens > self.settings.capture_daily_llm_tokens:
                llm_fallback_reason = (
                    "Daily AI capture extraction budget reached; "
                    "review auto-filled fields manually."
                )
            elif (
                self.settings.llm_primary_provider == "groq"
                and groq_tokens_24h + est_tokens > self.settings.groq_tpd_limit
            ):
                llm_fallback_reason = (
                    "Daily AI token limit reached; review auto-filled fields manually."
                )
            else:
                try:
                    router = self._build_router(db)
                    ctx = LLMCallContext(
                        purpose=_CAPTURE_PURPOSE,
                        prompt_version=CAPTURE_PROMPT_VERSION,
                        privacy_ctx=JOB_PUBLIC_PRIVACY_CTX,
                        model_tier="fast",
                        timeout_seconds=min(25.0, self.settings.job_enrich_timeout_seconds),
                        max_output_tokens=700,
                        estimated_reasoning_tokens=400,
                    )
                    async with llm_run_scope(
                        groq_limit=self.settings.groq_max_calls_per_run,
                        gemini_limit=self.settings.gemini_max_calls_per_run,
                    ):
                        res = await router.extract_structured(
                            system_prompt=CAPTURE_SYSTEM_PROMPT,
                            user_content=build_capture_extract_user_content(scrubbed_excerpt),
                            schema=CaptureLLMExtraction,
                            ctx=ctx,
                        )
                        llm_data = res.data
                except (LLMError, TimeoutError, ValueError, AppError) as exc:
                    llm_fallback_reason = (
                        "AI extractor unavailable right now; using deterministic field parsing."
                    )
                    _ = redact_sensitive_text(str(exc), self._secrets())

            # Merge deterministic-first + LLM extraction safely
            title = (
                _clean_short(det.title or (llm_data.title if llm_data else None), 300)
                or "Untitled Opportunity"
            )
            company = (
                _clean_short(det.company or (llm_data.company if llm_data else None), 200)
                or "Company"
            )
            loc_raw = (
                det.location_raw
                or _clean_short(llm_data.location_raw if llm_data else None, 200)
                or ""
            )
            parsed_loc = parse_job_location(loc_raw)
            is_remote = bool(
                det.parsed_location.is_remote or (llm_data.is_remote if llm_data else False)
            )
            opp_type: OpportunityType = (
                det.opportunity_type
                if llm_data is None
                else (
                    llm_data.opportunity_type
                    if det.opportunity_type == "job"
                    else det.opportunity_type
                )
            )
            if llm_data and re.search(r"\bintern", title, flags=re.IGNORECASE):
                opp_type = "internship"

            merged_skills = _merge_skills(
                det.required_skills,
                llm_data.required_skills if llm_data else (),
                limit=20,
            )
            pref_skills = _merge_skills(
                det.preferred_skills,
                llm_data.preferred_skills if llm_data else (),
                limit=15,
            )

            deadline = det.deadline
            deadline_source: DeadlineSource = det.deadline_source
            if deadline is None and llm_data and llm_data.deadline_kind == "explicit_date":
                parsed_dl = parse_deadline_date(
                    llm_data.explicit_date_iso,
                    target_timezone=self.settings.default_timezone,
                )
                if (
                    parsed_dl is not None
                    and llm_data.deadline_confidence
                    >= self.settings.deadline_high_confidence_threshold
                ):
                    deadline = parsed_dl
                    deadline_source = "llm_extracted"

            stipend_min, stipend_max = det.stipend_min, det.stipend_max
            salary_min, salary_max = det.salary_min, det.salary_max
            currency = det.currency
            comp_period = det.compensation_period
            if (
                stipend_min is None
                and salary_min is None
                and llm_data is not None
                and llm_data.compensation_kind != "none"
                and llm_data.min_amount is not None
            ):
                if llm_data.compensation_kind == "stipend":
                    stipend_min = llm_data.min_amount
                    stipend_max = llm_data.max_amount
                else:
                    salary_min = llm_data.min_amount
                    salary_max = llm_data.max_amount
                currency = (llm_data.currency or "INR")[:8]
                comp_period = llm_data.compensation_period

            min_grad = (
                det.min_grad_year
                if det.min_grad_year is not None
                else (llm_data.min_grad_year if llm_data else None)
            )
            max_grad = (
                det.max_grad_year
                if det.max_grad_year is not None
                else (llm_data.max_grad_year if llm_data else None)
            )
            min_exp = (
                det.min_experience_years
                if det.min_experience_years is not None
                else (llm_data.min_experience_years if llm_data else None)
            )

            dup = await _detect_capture_duplicate(
                repo=repo,
                user_id=user_id,
                title=title,
                company=company,
                location=parsed_loc.city,
                country=parsed_loc.country or "India",
                opportunity_type=opp_type,
                apply_url=apply_url,
                description_text=cleaned_text,
            )

        return CapturePreviewResponse(
            title=title,
            company=company,
            location=parsed_loc.city,
            location_raw=loc_raw,
            is_remote=is_remote,
            opportunity_type=opp_type,
            apply_url=apply_url,
            source_label=source_label,
            description_text=cleaned_text,
            deadline=deadline,
            deadline_source=deadline_source,
            stipend_min=stipend_min,
            stipend_max=stipend_max,
            salary_min=salary_min,
            salary_max=salary_max,
            currency=currency,
            compensation_period=comp_period,
            required_skills=merged_skills,
            preferred_skills=pref_skills,
            min_grad_year=min_grad,
            max_grad_year=max_grad,
            min_experience_years=min_exp,
            used_llm=llm_data is not None,
            llm_fallback_reason=llm_fallback_reason,
            duplicate_match=dup,
            preview_remaining_today=max(0, preview_limit - used_previews - 1),
            captures_remaining_today=max(0, capture_limit - used_captures),
        )

    async def confirm_capture(
        self,
        *,
        user_id: UUID,
        payload: CaptureConfirmRequest,
    ) -> CaptureConfirmResponse:
        """Persist confirmed private captured job (NO chat LLM calls) and match for owner."""
        now_utc = datetime.now(UTC)
        today_ist, day_start_utc = self._ist_day_bounds(now_utc)

        apply_url = validate_capture_apply_url(payload.apply_url)
        cleaned_desc = clean_capture_text(
            payload.description_text,
            min_chars=20,
            max_chars=self.settings.capture_max_text_chars,
        )
        title = _clean_short(payload.title, 300)
        company = _clean_short(payload.company, 200)
        if not title or not company:
            raise ValidationDomainError("Both title and company are required.")

        source_label = check_capture_platform_policy(
            policy=self._policy(),
            apply_url=apply_url,
            pasted_text=cleaned_desc,
        )

        location_raw = _clean_short(payload.location, 200) or ""
        parsed_loc = parse_job_location(location_raw)
        is_remote = bool(payload.is_remote or parsed_loc.is_remote)

        req_skills = _merge_skills(payload.required_skills, (), limit=25)
        pref_skills = _merge_skills(payload.preferred_skills, (), limit=20)
        elig: dict[str, Any] = {}
        if payload.min_grad_year is not None:
            elig["min_grad_year"] = payload.min_grad_year
        if payload.max_grad_year is not None:
            elig["max_grad_year"] = payload.max_grad_year
        if payload.min_experience_years is not None:
            elig["min_experience_years"] = payload.min_experience_years

        canonical_key = compute_canonical_key(
            company=company,
            title=title,
            city=parsed_loc.city,
            country=parsed_loc.country or "India",
            opportunity_type=payload.opportunity_type,
        )
        content_hash = compute_content_hash(
            title=title,
            company=company,
            location=parsed_loc.city,
            country=parsed_loc.country or "India",
            is_remote=is_remote,
            opportunity_type=payload.opportunity_type,
            description_text=cleaned_desc,
            description_truncated=False,
            apply_url=apply_url or "",
            deadline=payload.deadline,
            stipend_min=payload.stipend_min,
            stipend_max=payload.stipend_max,
            salary_min=payload.salary_min,
            salary_max=payload.salary_max,
            currency=payload.currency,
            compensation_period=payload.compensation_period,
            is_estimated=False,
        )

        deadline_source: DeadlineSource = (
            "user_provided" if payload.deadline is not None else "none"
        )
        deadline_conf = 1.0 if payload.deadline is not None else None
        expired_immediately = payload.deadline is not None and payload.deadline < today_ist

        async with self.session_factory() as db, db.begin():
            repo = JobRepository(db)
            m_repo = MatchRepository(db)

            used_captures = await repo.count_user_audit_events_since(
                user_id=user_id,
                event="capture_created",
                since_utc=day_start_utc,
            )
            capture_limit = max(1, self.settings.capture_daily_user_limit)

            # Check shared duplicate first, then own private duplicate (never inspect other users).
            dup = await _detect_capture_duplicate(
                repo=repo,
                user_id=user_id,
                title=title,
                company=company,
                location=parsed_loc.city,
                country=parsed_loc.country or "India",
                opportunity_type=payload.opportunity_type,
                apply_url=apply_url,
                description_text=cleaned_desc,
            )
            if dup is not None:
                return CaptureConfirmResponse(
                    job_id=dup.job_id,
                    title=dup.title,
                    company=dup.company,
                    source_label=source_label,
                    visibility=dup.visibility,
                    origin="user_capture" if dup.visibility == "private" else "official_api",
                    matched_immediately=False,
                    saved_to_tracker=False,
                    already_existed=True,
                    duplicate_kind="shared" if dup.visibility == "shared" else "private_own",
                    message=dup.message,
                    captures_remaining_today=max(0, capture_limit - used_captures),
                )

            if used_captures >= capture_limit:
                raise RateLimitExceededError(
                    f"You have reached today's capture limit ({capture_limit}/day). "
                    "Try again tomorrow."
                )

            source_row = await repo.ensure_job_source(
                name="user_capture",
                kind="user_capture",
                base_url="local://user_capture",
                enabled=True,
            )
            ext_digest = hashlib.sha256(
                f"{canonical_key}|{apply_url or ''}|{content_hash}".encode()
            ).hexdigest()[:24]
            external_id = f"capture:{user_id}:{ext_digest}"

            job = Job(
                source_id=source_row.id,
                external_id=external_id,
                canonical_key=canonical_key,
                title=title,
                company=company,
                location=parsed_loc.city,
                location_raw=location_raw,
                country=parsed_loc.country or "India",
                is_remote=is_remote,
                opportunity_type=payload.opportunity_type,
                description_text=cleaned_desc,
                description_truncated=False,
                apply_url=apply_url,
                source_attribution=None,
                origin="user_capture",
                source_label=source_label,
                visibility="private",
                owner_user_id=user_id,
                posted_at=now_utc,
                deadline=payload.deadline,
                deadline_source=deadline_source,
                deadline_confidence=deadline_conf,
                stipend_min=payload.stipend_min,
                stipend_max=payload.stipend_max,
                salary_min=payload.salary_min,
                salary_max=payload.salary_max,
                currency=payload.currency[:8] if payload.currency else None,
                compensation_period=payload.compensation_period,
                is_estimated=False,
                required_skills=req_skills,
                preferred_skills=pref_skills,
                eligibility_json=elig,
                raw_json={},
                content_hash=content_hash,
                enrichment_content_hash=content_hash,
                enriched_at=now_utc,
                enrichment_model="user_confirmed",
                enrichment_prompt_version=CAPTURE_PROMPT_VERSION,
                first_seen_at=now_utc,
                last_seen_at=now_utc,
                is_active=not expired_immediately,
                deactivation_reason="expired" if expired_immediately else None,
            )
            db.add(job)
            await db.flush()

            # Embed third-party job text under ADR-033 public privacy context; never block confirm.
            try:
                embed_text = scrub_capture_text_for_llm(
                    build_job_embedding_text(job, max_chars=self.settings.job_embed_text_max_chars)
                )
                embed_router = self._build_embed_router(db)
                async with llm_run_scope(
                    groq_limit=self.settings.groq_max_calls_per_run,
                    gemini_limit=self.settings.gemini_max_calls_per_run,
                ):
                    embed_outcome = await embed_job_text_batch(
                        [embed_text],
                        router=embed_router,
                        settings=self.settings,
                    )
                if embed_outcome.vectors:
                    job.embedding = embed_outcome.vectors[0]
                    job.embedding_model = embed_outcome.model
                    job.embedding_dim = embed_outcome.dimension
                    job.embedding_content_hash = content_hash
            except (LLMError, TimeoutError, ValueError, AppError) as exc:
                _ = redact_sensitive_text(str(exc), self._secrets())

            saved_to_tracker = False
            if payload.auto_save:
                await m_repo.upsert_user_job_status(
                    user_id=user_id,
                    job_id=job.id,
                    status="saved",
                )
                saved_to_tracker = True

            matcher = MatchService(
                engine=self.engine,
                session_factory=self.session_factory,
                settings=self.settings,
            )
            matched_outcome = await matcher.score_single_captured_job_in_session(
                db=db,
                user_id=user_id,
                job=job,
            )
            matched_now = matched_outcome.matched
            filter_reason = None if matched_now else matched_outcome.rejection_reason
            filter_message = None if matched_now else describe_capture_filter_reason(filter_reason)
            filter_action = None if matched_now else describe_capture_filter_action(filter_reason)

            await repo.add_audit_event(
                user_id=user_id,
                event="capture_created",
                meta_json={
                    "has_url": 1 if apply_url else 0,
                    "has_deadline": 1 if payload.deadline is not None else 0,
                    "matched": 1 if matched_now else 0,
                },
            )

        return CaptureConfirmResponse(
            job_id=job.id,
            title=job.title,
            company=job.company,
            source_label=source_label,
            visibility="private",
            origin="user_capture",
            matched_immediately=matched_now,
            filter_rejection_reason=filter_reason,
            filter_rejection_message=filter_message,
            filter_rejection_action=filter_action,
            saved_to_tracker=saved_to_tracker,
            already_existed=False,
            duplicate_kind=None,
            message="Added privately to your GetSwydd workspace.",
            captures_remaining_today=max(0, capture_limit - used_captures - 1),
        )

    async def delete_captured_job(self, *, user_id: UUID, job_id: UUID) -> CaptureDeleteResponse:
        """Permanently delete a private captured listing iff owned by user_id."""
        async with self.session_factory() as db, db.begin():
            repo = JobRepository(db)
            deleted = await repo.delete_private_captured_job(user_id=user_id, job_id=job_id)
            if not deleted:
                raise NotFoundError("Captured job posting not found.")
            await repo.add_audit_event(
                user_id=user_id,
                event="capture_deleted",
                meta_json={"deleted": 1},
            )
        return CaptureDeleteResponse(
            deleted=True,
            job_id=job_id,
            message="Captured opening deleted.",
        )


async def _detect_capture_duplicate(
    *,
    repo: JobRepository,
    user_id: UUID,
    title: str,
    company: str,
    location: str | None,
    country: str | None,
    opportunity_type: str,
    apply_url: str | None,
    description_text: str,
) -> CaptureDuplicateMatch | None:
    url_candidates = normalize_url_candidates(apply_url)
    canonical_keys = build_capture_canonical_keys(
        title=title,
        company=company,
        location=location,
        country=country,
        opportunity_type=opportunity_type,
    )

    shared = await repo.find_shared_duplicate(
        apply_url_candidates=url_candidates,
        canonical_keys=canonical_keys,
    )
    if shared is not None:
        return CaptureDuplicateMatch(
            job_id=shared.id,
            title=shared.title,
            company=shared.company,
            visibility="shared",
            message="This opening is already in GetSwydd.",
        )

    # Also compute exact content fingerprint so paste-without-URL matches own previous copy cleanly.
    fp_hash = compute_content_hash(
        title=title,
        company=company,
        location=location,
        country="India",
        is_remote=False,
        opportunity_type="internship",
        description_text=description_text,
        description_truncated=False,
        apply_url=apply_url or "",
        deadline=None,
        stipend_min=None,
        stipend_max=None,
        salary_min=None,
        salary_max=None,
        currency=None,
        compensation_period="unknown",
        is_estimated=False,
    )
    primary_key = canonical_keys[0] if canonical_keys else ""
    ext_digest = hashlib.sha256(f"{primary_key}|{apply_url or ''}|{fp_hash}".encode()).hexdigest()[
        :24
    ]
    own_ext_id = f"capture:{user_id}:{ext_digest}"

    own = await repo.find_owner_private_duplicate(
        user_id=user_id,
        apply_url_candidates=url_candidates,
        canonical_keys=canonical_keys,
        external_id=own_ext_id,
    )
    if own is not None:
        return CaptureDuplicateMatch(
            job_id=own.id,
            title=own.title,
            company=own.company,
            visibility="private",
            message="You already added this opening.",
        )
    return None


def _clean_short(val: str | None, max_len: int) -> str | None:
    if not val:
        return None
    cleaned = re.sub(r"\s+", " ", val).strip()
    return cleaned[:max_len] if cleaned else None


def _merge_skills(
    primary: Sequence[str],
    secondary: Sequence[str],
    *,
    limit: int,
) -> list[str]:
    merged: list[str] = []
    seen: set[str] = set()
    for src in (primary, secondary):
        for item in src:
            clean = re.sub(r"\s+", " ", (item or "")).strip()[:80]
            if not clean:
                continue
            low = clean.lower()
            if low in seen:
                continue
            seen.add(low)
            merged.append(clean)
            if len(merged) >= limit:
                return merged
    return merged

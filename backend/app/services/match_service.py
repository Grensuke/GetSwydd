"""M7 matching orchestration, async refresh queue, rolling TPD guard, and startup recovery."""

import asyncio
from contextlib import AsyncExitStack
from dataclasses import dataclass
from datetime import UTC, date, datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.errors import AppError, PrivacyGateError
from app.core.logging import get_logger
from app.db.locks import acquire_pipeline_advisory_lock
from app.db.models.job import Job
from app.db.models.match import Match, MatchRun
from app.db.models.preference import Preference
from app.db.models.profile import Profile, ProfileSkill
from app.db.models.user import User
from app.db.repositories.match_repo import MatchRepository, MatchWriteRecord
from app.db.repositories.profile_repo import ProfileRepository
from app.jobs.capture_reasons import (
    CaptureRejectionAction,
    describe_capture_filter_action,
    describe_capture_filter_reason,
)
from app.jobs.http import redact_sensitive_text
from app.jobs.models import JobOrigin
from app.llm.base import LLMBudgetExceededError, LLMError, LLMRateLimitError
from app.llm.privacy import resolve_privacy_context
from app.llm.rate_limit import estimate_tokens, llm_run_scope
from app.llm.router import LLMRouter, build_default_clients
from app.matching.filters import (
    FilterDecision,
    build_job_dedupe_key,
    dedupe_scored_candidates,
    evaluate_job_filters,
)
from app.matching.rerank import (
    CAP_REACHED_REASON,
    build_deterministic_tier2_outcome,
    build_rerank_cache_key,
    effective_rerank_content_hash,
    rerank_candidate_job,
)
from app.matching.scoring import (
    CandidateScoreBreakdown,
    compute_apply_priority,
    is_hybrid_scoring_active,
    is_sparse_job_listing,
    score_candidate_job,
)
from app.schemas.match import (
    JobStatusUpdateResponse,
    MatchDetailPublic,
    MatchItemPublic,
    MatchJobSummaryPublic,
    MatchListResponse,
    MatchRefreshAcceptedResponse,
    MatchRunPublic,
    SavedJobItemPublic,
    SavedJobsListResponse,
)

logger = get_logger(__name__)

# Track spawned background matching tasks cleanly so tests or shutdown hooks can await them.
_BACKGROUND_TASKS: set[asyncio.Task[None]] = set()


async def wait_for_pending_match_tasks(max_wait_seconds: float = 15.0) -> None:
    """Await any active background match refresh tasks cleanly (primarily for integration tests)."""
    pending = [t for t in _BACKGROUND_TASKS if not t.done()]
    if pending:
        async with asyncio.timeout(max_wait_seconds):
            await asyncio.gather(*pending, return_exceptions=True)


async def recover_stuck_match_runs_on_startup(
    session_factory: async_sessionmaker[AsyncSession],
) -> int:
    """Sweep any queued/running match_runs left orphaned by process restart to failed."""
    now = datetime.now(UTC)
    async with session_factory() as session:
        repo = MatchRepository(session)
        recovered = await repo.recover_stuck_match_runs(now=now)
        await session.commit()
        return recovered


def _normalize_origin(raw_origin: str | None) -> JobOrigin:
    if raw_origin == "user_capture":
        return "user_capture"
    if raw_origin == "manual_csv":
        return "manual_csv"
    return "official_api"


def _to_job_summary(job: Job) -> MatchJobSummaryPublic:
    return MatchJobSummaryPublic(
        id=job.id,
        title=job.title,
        company=job.company,
        location=job.location,
        location_raw=job.location_raw,
        country=job.country,
        is_remote=job.is_remote,
        opportunity_type=job.opportunity_type,
        apply_url=job.apply_url,
        source_attribution=job.source_attribution,
        origin=_normalize_origin(getattr(job, "origin", None)),
        source_label=getattr(job, "source_label", None),
        visibility="private" if getattr(job, "visibility", "shared") == "private" else "shared",
        posted_at=job.posted_at,
        deadline=job.deadline,
        deadline_source=job.deadline_source,
        stipend_min=job.stipend_min,
        stipend_max=job.stipend_max,
        salary_min=job.salary_min,
        salary_max=job.salary_max,
        currency=job.currency,
        compensation_period=job.compensation_period,
        is_estimated=job.is_estimated,
        required_skills=list(job.required_skills or []),
        preferred_skills=list(job.preferred_skills or []),
        is_active=job.is_active,
    )


def _to_match_item(match: Match, job: Job, user_status: str) -> MatchItemPublic:
    return MatchItemPublic(
        id=match.id,
        job_id=match.job_id,
        profile_id=match.profile_id,
        run_id=match.run_id,
        skill_overlap_score=match.skill_overlap_score,
        semantic_score=match.semantic_score,
        candidate_score=match.candidate_score,
        llm_fit_score=match.llm_fit_score,
        final_score=match.final_score,
        llm_reranked=match.llm_reranked,
        llm_unavailable_reason=match.llm_unavailable_reason,
        matched_skills=list(match.matched_skills or []),
        missing_skills=list(match.missing_skills or []),
        reasons=list(match.reasons or []),
        red_flags=list(match.red_flags or []),
        priority=match.priority,
        user_status=user_status,
        updated_at=match.updated_at,
        job=_to_job_summary(job),
    )


def _to_run_public(run: MatchRun) -> MatchRunPublic:
    return MatchRunPublic(
        id=run.id,
        user_id=run.user_id,
        profile_id=run.profile_id,
        trigger=run.trigger,
        status=run.status,
        total_candidates=run.total_candidates,
        passed_filter=run.passed_filter,
        unembedded_isolated_count=run.unembedded_isolated_count,
        reranked_count=run.reranked_count,
        llm_tokens_used=run.llm_tokens_used,
        llm_unavailable_reason=run.llm_unavailable_reason,
        error_code=run.error_code,
        error_message=run.error_message,
        started_at=run.started_at,
        finished_at=run.finished_at,
    )


class MatchService:
    """Coordinates filtering, hybrid scoring, top-N LLM re-ranking, and API queries."""

    def __init__(
        self,
        *,
        engine: AsyncEngine,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
        router_override: LLMRouter | None = None,
    ) -> None:
        self.engine = engine
        self.session_factory = session_factory
        self.settings = settings
        self._router_override = router_override

    def _secrets(self) -> tuple[str, ...]:
        secrets: list[str] = []
        for s in (self.settings.groq_api_key, self.settings.gemini_api_key):
            val = s.get_secret_value().strip()
            if val:
                secrets.append(val)
        return tuple(secrets)

    def _expected_provider_model(self) -> tuple[str, str]:
        prov = (self.settings.llm_primary_provider or "groq").strip().lower()
        if prov == "gemini":
            return "gemini", self.settings.llm_fallback_model_fast
        if prov == "fake":
            return "fake", "fake-structured-v1"
        return "groq", self.settings.llm_primary_model_fast

    async def enqueue_match_run(
        self,
        *,
        user_id: UUID,
        trigger: str,
        top_n_override: int | None = None,
    ) -> MatchRefreshAcceptedResponse:
        """Create a queued match_runs entry and launch background execution immediately."""
        async with self.session_factory() as db, db.begin():
            repo = MatchRepository(db)
            _, profile, _, _ = await repo.load_user_matching_context(user_id=user_id)
            if profile is None:
                raise AppError(
                    code="PROFILE_NOT_CONFIRMED",
                    message="Confirm your profile before refreshing job matches.",
                    status_code=404,
                )
            run = await repo.create_match_run(
                user_id=user_id,
                profile_id=profile.id,
                trigger=trigger,
                status="queued",
            )
            run_id = run.id

        async def _bg() -> None:
            try:
                await self.execute_match_run(
                    user_id=user_id,
                    run_id=run_id,
                    trigger=trigger,
                    top_n_override=top_n_override,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Background match run exited with error",
                    extra={
                        "extra_fields": {
                            "user_id": str(user_id),
                            "run_id": str(run_id),
                            "error": redact_sensitive_text(str(exc), self._secrets()),
                        }
                    },
                )

        task = asyncio.create_task(_bg())
        _BACKGROUND_TASKS.add(task)
        task.add_done_callback(_BACKGROUND_TASKS.discard)
        return MatchRefreshAcceptedResponse(
            run_id=run_id,
            status="queued",
            trigger=trigger,
        )

    async def execute_match_run(
        self,
        *,
        user_id: UUID,
        run_id: UUID | None = None,
        trigger: str = "cli",
        top_n_override: int | None = None,
        skip_llm: bool = False,
    ) -> MatchRunPublic:
        """Execute filter, hybrid/skill-only score, budget-guarded top-N rerank, and sync."""
        now_utc = datetime.now(UTC)
        ist_tz = ZoneInfo(self.settings.default_timezone)
        today_ist = now_utc.astimezone(ist_tz).date()
        ist_day_start_utc = datetime.combine(
            today_ist, datetime.min.time(), tzinfo=ist_tz
        ).astimezone(UTC)

        async with self.session_factory() as db, db.begin():
            repo = MatchRepository(db)
            user, profile, profile_skills, pref = await repo.load_user_matching_context(
                user_id=user_id
            )
            if profile is None or user is None:
                if run_id is not None:
                    await repo.update_match_run(
                        run_id=run_id,
                        values={
                            "status": "failed",
                            "error_code": "PROFILE_NOT_CONFIRMED",
                            "error_message": "No active confirmed profile for matching.",
                            "finished_at": datetime.now(UTC),
                        },
                    )
                raise AppError(
                    code="PROFILE_NOT_CONFIRMED",
                    message="Confirm your profile before refreshing job matches.",
                    status_code=404,
                )
            if run_id is None:
                run = await repo.create_match_run(
                    user_id=user_id,
                    profile_id=profile.id,
                    trigger=trigger,
                    status="running",
                    started_at=now_utc,
                )
                run_id = run.id
            else:
                await repo.update_match_run(
                    run_id=run_id,
                    values={"status": "running", "profile_id": profile.id},
                )

        async with acquire_pipeline_advisory_lock(self.engine, f"match:{user_id}") as acquired:
            if not acquired:
                async with self.session_factory() as db, db.begin():
                    repo = MatchRepository(db)
                    await repo.update_match_run(
                        run_id=run_id,
                        values={
                            "status": "skipped_locked",
                            "finished_at": datetime.now(UTC),
                        },
                    )
                    locked_run = await repo.get_match_run_for_user(run_id=run_id, user_id=user_id)
                assert locked_run is not None
                return _to_run_public(locked_run)

            try:
                async with self.session_factory() as ro_db:
                    ro_repo = MatchRepository(ro_db)
                    user, profile, profile_skills, pref = await ro_repo.load_user_matching_context(
                        user_id=user_id
                    )
                    assert user is not None and profile is not None
                    active_jobs = await ro_repo.list_active_jobs(user_id=user_id)
                    status_map = await ro_repo.list_user_job_statuses_map(user_id=user_id)
                    cached_map = await ro_repo.get_cached_reranks_for_profile(
                        user_id=user_id, profile_id=profile.id
                    )
                    rolling_groq_tokens, _ = await ro_repo.get_provider_rolling_24h_tokens(
                        provider="groq", now=now_utc
                    )
                    user_calls_today, user_tokens_today = await ro_repo.get_user_daily_rerank_usage(
                        user_id=user_id, since_utc=ist_day_start_utc
                    )

                passing: list[tuple[Job, FilterDecision]] = []
                # Track full-text sibling rejections (batch/GET/3+yr) so truncated snippets cannot
                # bypass stricter exclusions held by a sibling posting for the same role & city.
                authoritative_excluded_keys: set[tuple[str, str, str]] = set()
                _PROPAGATED_REASONS = frozenset(
                    {
                        "grad_year_below_min",
                        "grad_year_above_max",
                        "grad_year_batch_mismatch",
                        "requires_recent_graduate_or_get",
                        "experience_min_3plus_years",
                    }
                )
                for job in active_jobs:
                    dec = evaluate_job_filters(
                        job,
                        profile_json=profile.profile_json or {},
                        preference=pref,
                        today_ist=today_ist,
                        user_status=status_map.get(job.id),
                    )
                    if dec.passed:
                        passing.append((job, dec))
                    elif (
                        dec.rejection_reason in _PROPAGATED_REASONS
                        and not job.description_truncated
                        and len(job.description_text or "") >= 600
                    ):
                        authoritative_excluded_keys.add(
                            build_job_dedupe_key(job, dec.parsed_location)
                        )

                if authoritative_excluded_keys:
                    passing = [
                        (job, dec)
                        for job, dec in passing
                        if build_job_dedupe_key(job, dec.parsed_location)
                        not in authoritative_excluded_keys
                    ]

                hybrid_mode = is_hybrid_scoring_active(
                    profile.embedding, [item[0] for item in passing]
                )
                unembedded_isolated = 0
                eligible_for_scoring: list[tuple[Job, FilterDecision]] = []
                if hybrid_mode:
                    for job, dec in passing:
                        if job.embedding is None and job.origin != "user_capture":
                            unembedded_isolated += 1
                        else:
                            eligible_for_scoring.append((job, dec))
                else:
                    eligible_for_scoring = passing

                profile_skill_names = [
                    (ps.normalized_name or ps.raw_name or "").strip()
                    for ps in profile_skills
                    if (ps.normalized_name or ps.raw_name)
                ]
                graduation_year = (pref.graduation_year if pref is not None else None) or (
                    profile.profile_json or {}
                ).get("graduation_year")
                if not isinstance(graduation_year, int):
                    graduation_year = None

                scored_triples: list[tuple[Job, FilterDecision, CandidateScoreBreakdown]] = []
                for job, dec in eligible_for_scoring:
                    bd = score_candidate_job(
                        job=job,
                        profile_skills=profile_skills,
                        profile_skill_names=profile_skill_names,
                        profile_embedding=profile.embedding,
                        preference=pref,
                        experience=dec.experience,
                        settings=self.settings,
                        today_ist=today_ist,
                        hybrid_mode=hybrid_mode,
                        graduation_year=graduation_year,
                    )
                    if bd.candidate_score >= self.settings.match_min_candidate_score:
                        scored_triples.append((job, dec, bd))

                deduped_triples = dedupe_scored_candidates(
                    scored_triples,
                    status_map=status_map,
                )
                scored = [(job, bd) for job, _dec, bd in deduped_triples]
                scored.sort(key=lambda pair: pair[1].candidate_score, reverse=True)
                raw_top_n = (
                    top_n_override
                    if top_n_override is not None
                    else self.settings.match_rerank_top_n
                )
                top_n = max(0, raw_top_n)

                unavailable_reason: str | None = None
                remaining_user_calls = max(
                    0, self.settings.match_max_rerank_calls_per_user_per_day - user_calls_today
                )
                remaining_user_tokens = max(
                    0, self.settings.match_max_llm_tokens_per_user_per_day - user_tokens_today
                )
                effective_prov, effective_model = self._expected_provider_model()
                groq_headroom = max(
                    0,
                    self.settings.groq_tpd_limit
                    - self.settings.match_tpd_shared_reserve_tokens
                    - rolling_groq_tokens,
                )
                gemini_fallback_allowed = self.settings.llm_fallback_provider == "gemini" and (
                    self.settings.gemini_tier == "paid"
                    or user.email.lower() in self.settings.owner_user_emails
                )
                if (
                    skip_llm
                    or remaining_user_calls <= 0
                    or remaining_user_tokens < 600
                    or (
                        effective_prov == "groq"
                        and groq_headroom < 1000
                        and not gemini_fallback_allowed
                    )
                ):
                    unavailable_reason = CAP_REACHED_REASON

                privacy_ctx = resolve_privacy_context(user_email=user.email, settings=self.settings)

                write_records: list[MatchWriteRecord] = []
                reranked_count = 0
                llm_tokens_used = 0
                budget_stop = unavailable_reason is not None

                async with AsyncExitStack() as stack:
                    router = self._router_override
                    p_sess: AsyncSession | None = None
                    if router is None and unavailable_reason is None and top_n > 0:
                        primary, fallback = build_default_clients(self.settings)
                        p_sess = await stack.enter_async_context(self.session_factory())
                        router = LLMRouter(
                            self.settings,
                            primary=primary,
                            fallback=fallback,
                            profile_repo=ProfileRepository(p_sess),
                        )

                    async with llm_run_scope(
                        groq_limit=self.settings.groq_max_calls_per_run,
                        gemini_limit=self.settings.gemini_max_calls_per_run,
                    ):
                        for idx, (job, bd) in enumerate(scored):
                            if (
                                idx < top_n
                                and not skip_llm
                                and bd.candidate_score
                                >= self.settings.match_min_tier1_candidate_score
                            ):
                                cache_key = build_rerank_cache_key(
                                    profile_id=profile.id,
                                    job_id=job.id,
                                    job_content_hash=effective_rerank_content_hash(job),
                                    provider=effective_prov,
                                    model=effective_model,
                                )
                                cached = cached_map.get(cache_key)
                                if cached is not None:
                                    w_sum = max(
                                        1e-6,
                                        self.settings.match_candidate_weight
                                        + self.settings.match_llm_weight,
                                    )
                                    cached_llm_fit = float(
                                        cached.llm_fit_score
                                        if cached.llm_fit_score is not None
                                        else bd.candidate_score
                                    )
                                    blended = round(
                                        max(
                                            0.0,
                                            min(
                                                100.0,
                                                (
                                                    self.settings.match_candidate_weight
                                                    * bd.candidate_score
                                                    + self.settings.match_llm_weight
                                                    * cached_llm_fit
                                                )
                                                / w_sum,
                                            ),
                                        ),
                                        2,
                                    )
                                    eff_priority = cached.priority
                                    if is_sparse_job_listing(job, self.settings):
                                        cap = float(self.settings.match_sparse_job_max_score)
                                        cached_llm_fit = min(cached_llm_fit, cap)
                                        blended = min(blended, cap)
                                        eff_priority = compute_apply_priority(
                                            blended,
                                            deadline=job.deadline,
                                            deadline_source=job.deadline_source,
                                            today_ist=today_ist,
                                            apply_soon_threshold=(
                                                self.settings.match_apply_soon_threshold
                                            ),
                                            deadline_days=(
                                                self.settings.match_apply_soon_deadline_days
                                            ),
                                        )
                                    write_records.append(
                                        MatchWriteRecord(
                                            job_id=job.id,
                                            skill_overlap_score=bd.skill_overlap_score,
                                            semantic_score=bd.semantic_score,
                                            candidate_score=bd.candidate_score,
                                            llm_fit_score=cached_llm_fit,
                                            final_score=blended,
                                            llm_reranked=True,
                                            llm_unavailable_reason=None,
                                            matched_skills=list(cached.matched_skills),
                                            missing_skills=list(cached.missing_skills),
                                            reasons=list(cached.reasons),
                                            red_flags=list(cached.red_flags),
                                            priority=eff_priority,
                                            rerank_cache_key=cached.rerank_cache_key,
                                            rerank_provider=cached.rerank_provider,
                                            rerank_model=cached.rerank_model,
                                        )
                                    )
                                    reranked_count += 1
                                    continue

                                raw_desc_slice = (job.description_text or "")[
                                    : self.settings.match_rerank_max_input_chars
                                ]
                                est_needed = (
                                    estimate_tokens(
                                        raw_desc_slice,
                                        chars_per_token=self.settings.llm_chars_per_token_estimate,
                                    )
                                    + self.settings.match_rerank_max_output_tokens
                                    + self.settings.match_rerank_max_reasoning_tokens
                                )
                                if (
                                    budget_stop
                                    or remaining_user_calls <= 0
                                    or (llm_tokens_used + est_needed) > remaining_user_tokens
                                    or (
                                        effective_prov == "groq"
                                        and (llm_tokens_used + est_needed) > groq_headroom
                                        and not gemini_fallback_allowed
                                    )
                                ):
                                    if unavailable_reason is None:
                                        unavailable_reason = CAP_REACHED_REASON
                                    fb = build_deterministic_tier2_outcome(
                                        breakdown=bd,
                                        unavailable_reason=unavailable_reason,
                                    )
                                    write_records.append(
                                        MatchWriteRecord(
                                            job_id=job.id,
                                            skill_overlap_score=bd.skill_overlap_score,
                                            semantic_score=bd.semantic_score,
                                            candidate_score=bd.candidate_score,
                                            llm_fit_score=None,
                                            final_score=fb.final_score,
                                            llm_reranked=False,
                                            llm_unavailable_reason=fb.llm_unavailable_reason,
                                            matched_skills=fb.matched_skills,
                                            missing_skills=fb.missing_skills,
                                            reasons=fb.reasons,
                                            red_flags=fb.red_flags,
                                            priority=fb.priority,
                                            rerank_cache_key=None,
                                            rerank_provider=None,
                                            rerank_model=None,
                                        )
                                    )
                                    continue

                                assert router is not None
                                try:
                                    out = await rerank_candidate_job(
                                        profile_id=profile.id,
                                        profile_text=profile.profile_text,
                                        profile_skills=profile_skill_names,
                                        preference=pref,
                                        graduation_year=graduation_year,
                                        job=job,
                                        breakdown=bd,
                                        router=router,
                                        privacy_ctx=privacy_ctx,
                                        settings=self.settings,
                                        today_ist=today_ist,
                                    )
                                    remaining_user_calls -= 1
                                    llm_tokens_used += out.tokens_used
                                    reranked_count += 1
                                    write_records.append(
                                        MatchWriteRecord(
                                            job_id=job.id,
                                            skill_overlap_score=bd.skill_overlap_score,
                                            semantic_score=bd.semantic_score,
                                            candidate_score=bd.candidate_score,
                                            llm_fit_score=out.llm_fit_score,
                                            final_score=out.final_score,
                                            llm_reranked=True,
                                            llm_unavailable_reason=None,
                                            matched_skills=out.matched_skills,
                                            missing_skills=out.missing_skills,
                                            reasons=out.reasons,
                                            red_flags=out.red_flags,
                                            priority=out.priority,
                                            rerank_cache_key=out.cache_key,
                                            rerank_provider=out.provider,
                                            rerank_model=out.model,
                                        )
                                    )
                                    continue
                                except (
                                    LLMBudgetExceededError,
                                    LLMRateLimitError,
                                    PrivacyGateError,
                                ):
                                    budget_stop = True
                                    if unavailable_reason is None:
                                        unavailable_reason = CAP_REACHED_REASON
                                except LLMError:
                                    if unavailable_reason is None:
                                        unavailable_reason = CAP_REACHED_REASON

                            fb = build_deterministic_tier2_outcome(
                                breakdown=bd,
                                unavailable_reason=(
                                    unavailable_reason
                                    if (
                                        idx < top_n
                                        and bd.candidate_score
                                        >= self.settings.match_min_tier1_candidate_score
                                    )
                                    else None
                                ),
                            )
                            write_records.append(
                                MatchWriteRecord(
                                    job_id=job.id,
                                    skill_overlap_score=bd.skill_overlap_score,
                                    semantic_score=bd.semantic_score,
                                    candidate_score=bd.candidate_score,
                                    llm_fit_score=None,
                                    final_score=fb.final_score,
                                    llm_reranked=False,
                                    llm_unavailable_reason=fb.llm_unavailable_reason,
                                    matched_skills=fb.matched_skills,
                                    missing_skills=fb.missing_skills,
                                    reasons=fb.reasons,
                                    red_flags=fb.red_flags,
                                    priority=fb.priority,
                                    rerank_cache_key=None,
                                    rerank_provider=None,
                                    rerank_model=None,
                                )
                            )
                    if p_sess is not None:
                        await p_sess.commit()

                async with self.session_factory() as db, db.begin():
                    repo = MatchRepository(db)
                    await repo.sync_profile_matches(
                        user_id=user_id,
                        profile_id=profile.id,
                        run_id=run_id,
                        records=write_records,
                    )
                    await repo.update_match_run(
                        run_id=run_id,
                        values={
                            "status": "success",
                            "total_candidates": len(active_jobs),
                            "passed_filter": len(deduped_triples),
                            "unembedded_isolated_count": unembedded_isolated,
                            "reranked_count": reranked_count,
                            "llm_tokens_used": llm_tokens_used,
                            "llm_unavailable_reason": unavailable_reason,
                            "finished_at": datetime.now(UTC),
                        },
                    )
                    done_run = await repo.get_match_run_for_user(run_id=run_id, user_id=user_id)
                assert done_run is not None
                return _to_run_public(done_run)
            except Exception as exc:  # noqa: BLE001
                safe_err = redact_sensitive_text(str(exc), self._secrets())[:1000]
                async with self.session_factory() as err_db, err_db.begin():
                    err_repo = MatchRepository(err_db)
                    await err_repo.update_match_run(
                        run_id=run_id,
                        values={
                            "status": "failed",
                            "error_code": type(exc).__name__[:64],
                            "error_message": safe_err,
                            "finished_at": datetime.now(UTC),
                        },
                    )
                raise

    async def list_matches(
        self,
        *,
        user_id: UUID,
        limit: int = 20,
        offset: int = 0,
        priority: str | None = None,
        opportunity_type: str | None = None,
        min_score: float | None = None,
    ) -> MatchListResponse:
        """Return paginated ranked matches plus latest run metadata for the user."""
        async with self.session_factory() as db:
            repo = MatchRepository(db)
            _, profile, _, _ = await repo.load_user_matching_context(user_id=user_id)
            latest_run = await repo.get_latest_match_run_for_user(user_id=user_id)
            if profile is None:
                return MatchListResponse(
                    items=[],
                    total=0,
                    limit=limit,
                    offset=offset,
                    scoring_mode="skill_only",
                    unembedded_isolated_count=0,
                    llm_unavailable_reason=None,
                    latest_run=_to_run_public(latest_run) if latest_run else None,
                )
            rows, total = await repo.list_matches_for_user(
                user_id=user_id,
                profile_id=profile.id,
                limit=limit,
                offset=offset,
                priority=priority,
                opportunity_type=opportunity_type,
                min_score=min_score,
            )
        items = [_to_match_item(m, j, st) for m, j, st in rows]
        scoring_mode = "hybrid" if profile.embedding is not None else "skill_only"
        cap_reason = latest_run.llm_unavailable_reason if latest_run else None
        return MatchListResponse(
            items=items,
            total=total,
            limit=limit,
            offset=offset,
            scoring_mode=scoring_mode,
            unembedded_isolated_count=(latest_run.unembedded_isolated_count if latest_run else 0),
            llm_unavailable_reason=cap_reason,
            latest_run=_to_run_public(latest_run) if latest_run else None,
        )

    async def get_match_run_status(self, *, user_id: UUID, run_id: UUID) -> MatchRunPublic:
        """Fetch status of one match_runs row strictly owned by user_id."""
        async with self.session_factory() as db:
            run = await MatchRepository(db).get_match_run_for_user(run_id=run_id, user_id=user_id)
        if run is None:
            raise AppError(
                code="MATCH_RUN_NOT_FOUND",
                message="Match refresh run not found.",
                status_code=404,
            )
        return _to_run_public(run)

    async def get_latest_status(self, *, user_id: UUID) -> MatchRunPublic | None:
        """Fetch most recent match_runs row for the user."""
        async with self.session_factory() as db:
            run = await MatchRepository(db).get_latest_match_run_for_user(user_id=user_id)
        return _to_run_public(run) if run is not None else None

    async def update_job_status(
        self,
        *,
        user_id: UUID,
        job_id: UUID,
        status: str,
    ) -> JobStatusUpdateResponse:
        """Persist user action state (saved/dismissed/applied/new) independently of matches."""
        async with self.session_factory() as db, db.begin():
            repo = MatchRepository(db)
            detail = await repo.get_job_detail_for_user(
                user_id=user_id, job_id=job_id, active_profile_id=None
            )
            if detail is None:
                raise AppError(
                    code="JOB_NOT_FOUND",
                    message="Job posting not found.",
                    status_code=404,
                )
            row = await repo.upsert_user_job_status(user_id=user_id, job_id=job_id, status=status)
            return JobStatusUpdateResponse(
                job_id=row.job_id,
                status=row.status,
                updated_at=row.updated_at,
            )

    async def list_saved_jobs(
        self,
        *,
        user_id: UUID,
        status_filter: str | None = None,
    ) -> SavedJobsListResponse:
        """List saved and/or applied jobs strictly from user_job_status JOIN jobs."""
        statuses = (
            [status_filter]
            if status_filter in {"saved", "applied", "dismissed"}
            else ["saved", "applied"]
        )
        async with self.session_factory() as db:
            repo = MatchRepository(db)
            user, profile, profile_skills, pref = await repo.load_user_matching_context(
                user_id=user_id
            )
            rows = await repo.list_user_jobs_by_status(
                user_id=user_id,
                statuses=statuses,
                active_profile_id=profile.id if profile is not None else None,
            )

        ist_tz = ZoneInfo(self.settings.default_timezone)
        today_ist = datetime.now(UTC).astimezone(ist_tz).date()

        items: list[SavedJobItemPublic] = []
        for st, job, match in rows:
            rej_reason: str | None = None
            rej_msg: str | None = None
            rej_action: CaptureRejectionAction | None = None
            if match is None and job.origin == "user_capture" and st.status == "saved":
                eval_outcome = self._evaluate_captured_job_candidate(
                    job=job,
                    user=user,
                    profile=profile,
                    profile_skills=profile_skills,
                    pref=pref,
                    user_status=st.status,
                    today_ist=today_ist,
                )
                if not eval_outcome.matched:
                    rej_reason = eval_outcome.rejection_reason
                    rej_msg = describe_capture_filter_reason(rej_reason)
                    rej_action = describe_capture_filter_action(rej_reason)

            items.append(
                SavedJobItemPublic(
                    job=_to_job_summary(job),
                    user_status=st.status,
                    status_updated_at=st.updated_at,
                    match_score=match.final_score if match is not None else None,
                    match_priority=match.priority if match is not None else None,
                    matched_skills=list(match.matched_skills) if match is not None else [],
                    missing_skills=list(match.missing_skills) if match is not None else [],
                    reasons=list(match.reasons) if match is not None else [],
                    red_flags=list(match.red_flags) if match is not None else [],
                    filter_rejection_reason=rej_reason,
                    filter_rejection_message=rej_msg,
                    filter_rejection_action=rej_action,
                )
            )
        return SavedJobsListResponse(items=items, total=len(items))

    async def get_job_detail(self, *, user_id: UUID, job_id: UUID) -> MatchDetailPublic:
        """Fetch full job details + optional match breakdown strictly for user_id."""
        async with self.session_factory() as db:
            repo = MatchRepository(db)
            _, profile, _, _ = await repo.load_user_matching_context(user_id=user_id)
            detail = await repo.get_job_detail_for_user(
                user_id=user_id,
                job_id=job_id,
                active_profile_id=profile.id if profile is not None else None,
            )
        if detail is None:
            raise AppError(
                code="JOB_NOT_FOUND",
                message="Job posting not found.",
                status_code=404,
            )
        job, user_status, match = detail
        return MatchDetailPublic(
            job=_to_job_summary(job),
            description_text=job.description_text,
            eligibility_json=dict(job.eligibility_json or {}),
            user_status=user_status,
            match=_to_match_item(match, job, user_status) if match is not None else None,
        )

    def _evaluate_captured_job_candidate(
        self,
        *,
        job: Job,
        user: User | None,
        profile: Profile | None,
        profile_skills: list[ProfileSkill],
        pref: Preference | None,
        user_status: str | None,
        today_ist: date,
    ) -> "CapturedJobEvaluation":
        """Evaluate M7 filter and deterministic score without altering existing rules."""
        if not job.is_active:
            if job.deadline is not None and job.deadline < today_ist:
                return CapturedJobEvaluation(matched=False, rejection_reason="deadline_passed")
            return CapturedJobEvaluation(matched=False, rejection_reason="inactive_job")
        if user is None or profile is None:
            return CapturedJobEvaluation(matched=False, rejection_reason="no_confirmed_profile")

        dec = evaluate_job_filters(
            job,
            profile_json=profile.profile_json or {},
            preference=pref,
            today_ist=today_ist,
            user_status=user_status,
        )
        if not dec.passed:
            return CapturedJobEvaluation(matched=False, rejection_reason=dec.rejection_reason)

        profile_skill_names = [
            (ps.normalized_name or ps.raw_name or "").strip()
            for ps in profile_skills
            if (ps.normalized_name or ps.raw_name)
        ]
        graduation_year = (pref.graduation_year if pref is not None else None) or (
            profile.profile_json or {}
        ).get("graduation_year")
        if not isinstance(graduation_year, int):
            graduation_year = None

        hybrid_mode = is_hybrid_scoring_active(profile.embedding, [job])
        bd = score_candidate_job(
            job=job,
            profile_skills=profile_skills,
            profile_skill_names=profile_skill_names,
            profile_embedding=profile.embedding,
            preference=pref,
            experience=dec.experience,
            settings=self.settings,
            today_ist=today_ist,
            hybrid_mode=hybrid_mode,
            graduation_year=graduation_year,
        )
        if bd.candidate_score < self.settings.match_min_candidate_score:
            return CapturedJobEvaluation(
                matched=False, rejection_reason="candidate_score_below_min"
            )
        return CapturedJobEvaluation(matched=True, rejection_reason=None, breakdown=bd)

    async def score_single_captured_job_in_session(
        self,
        *,
        db: AsyncSession,
        user_id: UUID,
        job: Job,
    ) -> "CapturedJobScoreOutcome":
        """Deterministically filter and score one owner-captured job inside an open session."""
        repo = MatchRepository(db)
        user, profile, profile_skills, pref = await repo.load_user_matching_context(user_id=user_id)
        ist_tz = ZoneInfo(self.settings.default_timezone)
        today_ist = datetime.now(UTC).astimezone(ist_tz).date()
        status_map = await repo.list_user_job_statuses_map(user_id=user_id)
        eval_res = self._evaluate_captured_job_candidate(
            job=job,
            user=user,
            profile=profile,
            profile_skills=profile_skills,
            pref=pref,
            user_status=status_map.get(job.id),
            today_ist=today_ist,
        )
        if not eval_res.matched or eval_res.breakdown is None or profile is None:
            return CapturedJobScoreOutcome(
                matched=False,
                rejection_reason=eval_res.rejection_reason,
            )

        bd = eval_res.breakdown
        rec = MatchWriteRecord(
            job_id=job.id,
            skill_overlap_score=bd.skill_overlap_score,
            semantic_score=bd.semantic_score,
            candidate_score=bd.candidate_score,
            llm_fit_score=None,
            final_score=bd.candidate_score,
            llm_reranked=False,
            llm_unavailable_reason=None,
            matched_skills=bd.matched_skills,
            missing_skills=bd.missing_skills,
            reasons=bd.reasons,
            red_flags=bd.red_flags,
            priority=bd.priority,
            rerank_cache_key=None,
            rerank_provider=None,
            rerank_model=None,
        )
        await repo.upsert_single_match(
            user_id=user_id,
            profile_id=profile.id,
            rec=rec,
            run_id=None,
        )
        return CapturedJobScoreOutcome(matched=True, rejection_reason=None)


@dataclass(frozen=True, slots=True)
class CapturedJobEvaluation:
    """Internal outcome from deterministic filter/score check on a captured listing."""

    matched: bool
    rejection_reason: str | None = None
    breakdown: CandidateScoreBreakdown | None = None


@dataclass(frozen=True, slots=True)
class CapturedJobScoreOutcome:
    """Exposed capture scoring outcome with optional filter rejection reason."""

    matched: bool
    rejection_reason: str | None = None

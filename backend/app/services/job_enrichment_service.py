"""Orchestration service for M6 job enrichment (deterministic-first + LLM) and embeddings."""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.logging import get_logger
from app.db.locks import acquire_pipeline_advisory_lock
from app.db.models.job import Job
from app.db.models.profile import Skill
from app.db.repositories.job_repo import JobRepository
from app.db.repositories.profile_repo import ProfileRepository
from app.db.repositories.skill_repo import SkillRepository
from app.jobs.deadlines import scan_deadline_cues
from app.jobs.embedder import (
    build_job_embedding_text,
    embed_job_text_batch,
    plan_token_spaced_batches,
)
from app.jobs.enrich import (
    DeterministicSkillMatcher,
    enrich_single_job,
    extract_deterministic_job_skills,
    should_call_llm_for_job,
)
from app.jobs.experience import (
    enrichment_priority_bucket,
    extract_experience_requirements,
    is_hard_excluded_experience,
)
from app.jobs.http import redact_sensitive_text
from app.llm.base import (
    EmbeddingResult,
    LLMBudgetExceededError,
    LLMCallContext,
    LLMClient,
    LLMError,
    LLMRateLimitError,
    LLMResult,
    MultimodalTextResult,
    TModel,
)
from app.llm.prompts.job_enrich_v1 import (
    PROMPT_VERSION as JOB_ENRICH_PROMPT_VERSION,
)
from app.llm.prompts.job_enrich_v1 import (
    SYSTEM_PROMPT as JOB_ENRICH_SYSTEM_PROMPT,
)
from app.llm.prompts.job_enrich_v1 import (
    build_job_excerpt_for_llm,
)
from app.llm.rate_limit import estimate_cost_usd, estimate_tokens, llm_run_scope
from app.llm.router import LLMRouter, build_default_clients
from app.resume.normalizer import SkillNormalizer
from app.resume.taxonomy_seed import load_taxonomy_entries, seed_taxonomy

logger = get_logger(__name__)


class RunTokenBudgetExceededError(LLMBudgetExceededError):
    """Raised before launching an LLM call when remaining run token budget is insufficient."""


@dataclass
class TokenBudgetReservation:
    """In-flight per-call reservation deducted atomically against run token capacity."""

    reservation_id: UUID
    estimated_tokens: int
    finalized: bool = False


class RunTokenBudget:
    """Concurrency-safe token budget reserving input + output/reasoning estimates upfront."""

    def __init__(self, *, max_tokens: int) -> None:
        self.max_tokens = max(0, max_tokens)
        self.used_tokens = 0
        self.reserved_tokens = 0
        self._lock = asyncio.Lock()

    async def reserve(self, estimated_tokens: int) -> TokenBudgetReservation:
        """Reserve estimated tokens atomically or raise before starting a provider call."""
        est = max(1, estimated_tokens)
        async with self._lock:
            projected = self.used_tokens + self.reserved_tokens + est
            if projected > self.max_tokens:
                raise RunTokenBudgetExceededError(
                    f"Run token budget exceeded: needed={est}, used={self.used_tokens}, "
                    f"reserved={self.reserved_tokens}, limit={self.max_tokens}."
                )
            self.reserved_tokens += est
            return TokenBudgetReservation(reservation_id=uuid4(), estimated_tokens=est)

    async def settle(self, reservation: TokenBudgetReservation, *, actual_tokens: int) -> None:
        """Reconcile a completed call reservation with exact provider token usage once."""
        actual = max(0, actual_tokens)
        async with self._lock:
            if reservation.finalized:
                return
            reservation.finalized = True
            self.reserved_tokens = max(0, self.reserved_tokens - reservation.estimated_tokens)
            self.used_tokens += actual

    async def release(
        self, reservation: TokenBudgetReservation, *, partial_tokens: int = 0
    ) -> None:
        """Release an unused reservation back into headroom after a failed/aborted call once."""
        partial = max(0, partial_tokens)
        async with self._lock:
            if reservation.finalized:
                return
            reservation.finalized = True
            self.reserved_tokens = max(0, self.reserved_tokens - reservation.estimated_tokens)
            if partial > 0:
                self.used_tokens += partial

    async def snapshot(self) -> tuple[int, int, int]:
        """Return ``(used_tokens, reserved_tokens, remaining_tokens)`` atomically."""
        async with self._lock:
            rem = max(0, self.max_tokens - self.used_tokens - self.reserved_tokens)
            return self.used_tokens, self.reserved_tokens, rem


class _BudgetedLLMClient:
    """Decorator enforcing RunTokenBudget reservations around every primary/fallback call."""

    def __init__(
        self,
        inner: LLMClient,
        *,
        budget: RunTokenBudget,
        chars_per_token: float,
    ) -> None:
        self._inner = inner
        self._budget = budget
        self._chars_per_token = chars_per_token
        self.provider_name: str = inner.provider_name

    def _estimate_call_tokens(
        self,
        *,
        system_prompt: str,
        user_content: str,
        ctx: LLMCallContext,
    ) -> int:
        in_tok = estimate_tokens(system_prompt, chars_per_token=self._chars_per_token) + (
            estimate_tokens(user_content, chars_per_token=self._chars_per_token)
        )
        out_tok = max(0, ctx.max_output_tokens) + max(0, ctx.estimated_reasoning_tokens)
        return max(1, in_tok + out_tok)

    async def extract_structured(
        self,
        *,
        system_prompt: str,
        user_content: str,
        schema: type[TModel],
        ctx: LLMCallContext,
        model_override: str | None = None,
    ) -> LLMResult[TModel]:
        est = self._estimate_call_tokens(
            system_prompt=system_prompt, user_content=user_content, ctx=ctx
        )
        reservation = await self._budget.reserve(est)
        try:
            res = await self._inner.extract_structured(
                system_prompt=system_prompt,
                user_content=user_content,
                schema=schema,
                ctx=ctx,
                model_override=model_override,
            )
        except Exception:
            await self._budget.release(reservation)
            raise
        actual = res.usage.input_tokens + res.usage.output_tokens
        await self._budget.settle(reservation, actual_tokens=actual)
        return res

    async def judge_structured(
        self,
        *,
        system_prompt: str,
        user_content: str,
        schema: type[TModel],
        ctx: LLMCallContext,
        model_override: str | None = None,
    ) -> LLMResult[TModel]:
        est = self._estimate_call_tokens(
            system_prompt=system_prompt, user_content=user_content, ctx=ctx
        )
        reservation = await self._budget.reserve(est)
        try:
            res = await self._inner.judge_structured(
                system_prompt=system_prompt,
                user_content=user_content,
                schema=schema,
                ctx=ctx,
                model_override=model_override,
            )
        except Exception:
            await self._budget.release(reservation)
            raise
        actual = res.usage.input_tokens + res.usage.output_tokens
        await self._budget.settle(reservation, actual_tokens=actual)
        return res

    async def embed(
        self,
        *,
        texts: Sequence[str],
        ctx: LLMCallContext,
        task_type: str = "RETRIEVAL_DOCUMENT",
    ) -> EmbeddingResult:
        return await self._inner.embed(texts=texts, ctx=ctx, task_type=task_type)

    async def extract_multimodal(
        self,
        *,
        system_prompt: str,
        pdf_bytes: bytes,
        ctx: LLMCallContext,
    ) -> MultimodalTextResult:
        return await self._inner.extract_multimodal(
            system_prompt=system_prompt, pdf_bytes=pdf_bytes, ctx=ctx
        )


@dataclass(slots=True)
class EnrichmentRunResult:
    """Aggregate summary returned by a M6 enrich/embed pipeline execution."""

    status: str
    dry_run: bool
    lock_acquired: bool
    candidates_enrich: int = 0
    enriched_total: int = 0
    enriched_deterministic: int = 0
    enriched_llm: int = 0
    expired_on_enrich: int = 0
    enrich_errors: int = 0
    llm_tokens_used: int = 0
    candidates_embed: int = 0
    embedded_total: int = 0
    embed_batches: int = 0
    embed_tokens_used: int = 0
    estimated_cost_usd: str = "0.000000"
    groq_tpd_used: int = 0
    groq_tpd_limit: int = 200_000
    groq_tpd_remaining: int = 200_000
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def to_stats_dict(self) -> dict[str, Any]:
        """Serialize run metrics into pipeline_runs.stats_json cleanly."""
        return {
            "dry_run": self.dry_run,
            "lock_acquired": self.lock_acquired,
            "candidates_enrich": self.candidates_enrich,
            "enriched_total": self.enriched_total,
            "enriched_deterministic": self.enriched_deterministic,
            "enriched_llm": self.enriched_llm,
            "expired_on_enrich": self.expired_on_enrich,
            "enrich_errors": self.enrich_errors,
            "llm_tokens_used": self.llm_tokens_used,
            "candidates_embed": self.candidates_embed,
            "embedded_total": self.embedded_total,
            "embed_batches": self.embed_batches,
            "embed_tokens_used": self.embed_tokens_used,
            "estimated_cost_usd": self.estimated_cost_usd,
            "groq_tpd_used": self.groq_tpd_used,
            "groq_tpd_limit": self.groq_tpd_limit,
            "groq_tpd_remaining": self.groq_tpd_remaining,
            "warnings": list(self.warnings),
            "errors": list(self.errors[:20]),
        }


def _partition_and_prioritize_pending_jobs(
    jobs: Sequence[Any],
    *,
    single_job_mode: bool,
) -> tuple[list[Any], list[Any]]:
    """Separate >=3yr deterministic exclusions and sort survivors by M7 priority tier."""
    if single_job_mode:
        return [], list(jobs)

    excluded: list[Any] = []
    scored_survivors: list[tuple[int, int, float, Any]] = []
    for job in jobs:
        exp = extract_experience_requirements(
            job.title,
            job.description_text,
            opportunity_type=job.opportunity_type,
        )
        if is_hard_excluded_experience(job.opportunity_type, exp):
            excluded.append(job)
            continue
        bucket = enrichment_priority_bucket(job.opportunity_type, exp)
        seniority_rank = 1 if (exp.has_seniority_manager or exp.has_seniority_associate) else 0
        ref_dt = job.posted_at or job.first_seen_at
        neg_ts = -ref_dt.timestamp() if ref_dt is not None else 0.0
        scored_survivors.append((bucket, seniority_rank, neg_ts, job))

    scored_survivors.sort(key=lambda item: (item[0], item[1], item[2]))
    return excluded, [item[3] for item in scored_survivors]


class JobEnrichmentService:
    """Coordinate deterministic-first LLM enrichment and token-spaced job embeddings."""

    def __init__(
        self,
        *,
        engine: AsyncEngine,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
        primary_client: LLMClient | None = None,
        fallback_client: LLMClient | None = None,
    ) -> None:
        self.engine = engine
        self.session_factory = session_factory
        self.settings = settings
        self._primary_override = primary_client
        self._fallback_override = fallback_client

    def _resolve_clients(self) -> tuple[LLMClient, LLMClient | None]:
        if self._primary_override is not None or self._fallback_override is not None:
            default_primary, default_fallback = build_default_clients(self.settings)
            return (
                self._primary_override or default_primary,
                self._fallback_override
                if self._fallback_override is not None
                else default_fallback,
            )
        return build_default_clients(self.settings)

    def _secrets(self) -> tuple[str, ...]:
        secrets: list[str] = []
        for s in (self.settings.groq_api_key, self.settings.gemini_api_key):
            val = s.get_secret_value().strip()
            if val:
                secrets.append(val)
        return tuple(secrets)

    async def _load_taxonomy_and_normalizer(
        self, *, dry_run: bool = False
    ) -> tuple[list[Skill], SkillNormalizer]:
        async with self.session_factory() as sess:
            skill_repo = SkillRepository(sess)
            taxonomy = await skill_repo.list_all()
            if not taxonomy:
                if dry_run:
                    taxonomy = [
                        Skill(
                            canonical_name=entry.canonical_name,
                            category=entry.category,
                            aliases=list(entry.aliases),
                        )
                        for entry in load_taxonomy_entries()
                    ]
                else:
                    await seed_taxonomy(sess)
                    taxonomy = await skill_repo.list_all()
        normalizer = SkillNormalizer(taxonomy, fuzzy_threshold=self.settings.skill_fuzzy_threshold)
        return taxonomy, normalizer

    async def run_enrich(
        self,
        *,
        limit: int | None = None,
        embed_limit: int | None = None,
        skip_embed: bool = False,
        embed_only: bool = False,
        job_id: UUID | None = None,
        dry_run: bool = False,
    ) -> EnrichmentRunResult:
        """Run M6 job enrichment and/or batch embedding under a dedicated advisory lock."""
        now_utc = datetime.now(UTC)
        today_ist = now_utc.astimezone(ZoneInfo(self.settings.default_timezone)).date()
        secrets = self._secrets()
        enrich_cap = max(1, limit or self.settings.job_enrich_max_jobs_per_run)
        embed_cap = max(1, embed_limit or self.settings.job_embed_max_jobs_per_run)

        async with acquire_pipeline_advisory_lock(self.engine, "pipeline:enrich") as acquired:
            if not acquired:
                if not dry_run:
                    async with self.session_factory() as sess, sess.begin():
                        repo = JobRepository(sess)
                        run = await repo.create_pipeline_run(
                            kind="enrich",
                            status="running",
                            started_at=now_utc,
                        )
                        await repo.finish_pipeline_run(
                            run_id=run.id,
                            status="skipped_locked",
                            finished_at=datetime.now(UTC),
                            stats_json={"reason": "advisory_lock_busy"},
                        )
                return EnrichmentRunResult(
                    status="skipped_locked",
                    dry_run=dry_run,
                    lock_acquired=False,
                )

            taxonomy, normalizer = await self._load_taxonomy_and_normalizer(dry_run=dry_run)
            det_matcher = DeterministicSkillMatcher(taxonomy)

            if dry_run:
                async with self.session_factory() as ro_sess:
                    repo = JobRepository(ro_sess)
                    raw_pending_enrich = (
                        []
                        if embed_only
                        else await repo.list_jobs_pending_enrichment(
                            prompt_version=JOB_ENRICH_PROMPT_VERSION,
                            max_attempts=self.settings.job_enrich_max_attempts,
                            limit=1 if job_id is not None else None,
                            job_id=job_id,
                        )
                    )
                    excluded_enrich, survivor_enrich = _partition_and_prioritize_pending_jobs(
                        raw_pending_enrich, single_job_mode=(job_id is not None)
                    )
                    pending_enrich = survivor_enrich[:enrich_cap]
                    pending_embed = (
                        []
                        if skip_embed
                        else await repo.list_jobs_pending_embedding(
                            embedding_model=self.settings.embedding_model,
                            embedding_dim=self.settings.embedding_dim,
                            limit=embed_cap,
                            job_id=job_id,
                        )
                    )
                    groq_used_today, _ = await repo.get_provider_daily_tokens(
                        provider="groq", utc_day=now_utc.date()
                    )

                det_only = len(excluded_enrich)
                llm_needed = 0
                est_enrich_in = 0
                sys_toks = estimate_tokens(
                    JOB_ENRICH_SYSTEM_PROMPT,
                    chars_per_token=self.settings.llm_chars_per_token_estimate,
                )
                for j in pending_enrich:
                    det_req, det_pref = extract_deterministic_job_skills(
                        title=j.title,
                        description_text=j.description_text,
                        taxonomy=taxonomy,
                        matcher=det_matcher,
                    )
                    dl_scan = scan_deadline_cues(j.title, j.description_text)
                    if should_call_llm_for_job(
                        j,
                        det_required=det_req,
                        det_preferred=det_pref,
                        deadline_scan=dl_scan,
                    ):
                        llm_needed += 1
                        excerpt = build_job_excerpt_for_llm(
                            j.description_text,
                            max_chars=self.settings.job_enrich_max_input_chars,
                            extra_anchor_sentences=dl_scan.anchor_sentences,
                        )
                        est_enrich_in += sys_toks + estimate_tokens(
                            excerpt, chars_per_token=self.settings.llm_chars_per_token_estimate
                        )
                    else:
                        det_only += 1

                est_enrich_out = llm_needed * 260
                est_embed_in = sum(
                    estimate_tokens(
                        build_job_embedding_text(
                            j, max_chars=self.settings.job_embed_text_max_chars
                        ),
                        chars_per_token=self.settings.llm_chars_per_token_estimate,
                    )
                    for j in pending_embed
                )
                llm_model = (
                    self.settings.llm_primary_model_strong
                    if self.settings.job_enrich_model_tier == "strong"
                    else self.settings.llm_primary_model_fast
                )
                cost_usd = estimate_cost_usd(
                    llm_model, est_enrich_in, est_enrich_out
                ) + estimate_cost_usd(self.settings.embedding_model, est_embed_in, 0)
                tpd_limit = max(1, self.settings.groq_tpd_limit)
                est_total_llm = est_enrich_in + est_enrich_out
                projected_used = groq_used_today + est_total_llm
                return EnrichmentRunResult(
                    status="success",
                    dry_run=True,
                    lock_acquired=True,
                    candidates_enrich=len(excluded_enrich) + len(pending_enrich),
                    enriched_deterministic=det_only,
                    enriched_llm=llm_needed,
                    llm_tokens_used=est_total_llm,
                    candidates_embed=len(pending_embed),
                    embed_tokens_used=est_embed_in,
                    estimated_cost_usd=str(cost_usd),
                    groq_tpd_used=groq_used_today,
                    groq_tpd_limit=tpd_limit,
                    groq_tpd_remaining=max(0, tpd_limit - projected_used),
                )

            # Live run path
            run_id: UUID | None = None
            async with self.session_factory() as run_sess, run_sess.begin():
                run_repo = JobRepository(run_sess)
                run_row = await run_repo.create_pipeline_run(
                    kind="enrich",
                    status="running",
                    started_at=now_utc,
                )
                run_id = run_row.id

            primary_client, fallback_client = self._resolve_clients()
            run_token_budget = RunTokenBudget(
                max_tokens=self.settings.job_enrich_max_llm_tokens_per_run
            )
            budgeted_primary = _BudgetedLLMClient(
                primary_client,
                budget=run_token_budget,
                chars_per_token=self.settings.llm_chars_per_token_estimate,
            )
            budgeted_fallback = (
                _BudgetedLLMClient(
                    fallback_client,
                    budget=run_token_budget,
                    chars_per_token=self.settings.llm_chars_per_token_estimate,
                )
                if fallback_client is not None
                else None
            )
            res = EnrichmentRunResult(status="success", dry_run=False, lock_acquired=True)
            total_cost = Decimal("0")
            stopped_by_budget = False

            async with llm_run_scope(
                groq_limit=self.settings.groq_max_calls_per_run,
                gemini_limit=self.settings.gemini_max_calls_per_run,
            ):
                if not embed_only:
                    async with self.session_factory() as sel_sess:
                        raw_pending_jobs = await JobRepository(
                            sel_sess
                        ).list_jobs_pending_enrichment(
                            prompt_version=JOB_ENRICH_PROMPT_VERSION,
                            max_attempts=self.settings.job_enrich_max_attempts,
                            limit=1 if job_id is not None else None,
                            job_id=job_id,
                        )
                    excluded_jobs, survivor_jobs = _partition_and_prioritize_pending_jobs(
                        raw_pending_jobs, single_job_mode=(job_id is not None)
                    )
                    pending_jobs = [*excluded_jobs, *survivor_jobs[:enrich_cap]]
                    res.candidates_enrich = len(pending_jobs)

                    state_lock = asyncio.Lock()
                    token_cap_hit = False
                    provider_quota_hit = False
                    concurrency = max(1, self.settings.job_enrich_concurrency)
                    sem = asyncio.Semaphore(concurrency)

                    async def _process_one(job: Any) -> None:
                        nonlocal total_cost, stopped_by_budget, token_cap_hit, provider_quota_hit
                        async with sem:
                            if provider_quota_hit:
                                return
                            det_req, det_pref = extract_deterministic_job_skills(
                                title=job.title,
                                description_text=job.description_text,
                                taxonomy=taxonomy,
                                matcher=det_matcher,
                            )
                            dl_scan = scan_deadline_cues(job.title, job.description_text)
                            needs_llm = job_id is not None or should_call_llm_for_job(
                                job,
                                det_required=det_req,
                                det_preferred=det_pref,
                                deadline_scan=dl_scan,
                            )
                            if token_cap_hit and needs_llm:
                                return

                            try:
                                async with self.session_factory() as job_sess, job_sess.begin():
                                    j_repo = JobRepository(job_sess)
                                    p_repo = ProfileRepository(job_sess)
                                    router = LLMRouter(
                                        self.settings,
                                        primary=budgeted_primary,
                                        fallback=budgeted_fallback,
                                        profile_repo=p_repo,
                                    )
                                    outcome = await enrich_single_job(
                                        job,
                                        taxonomy=taxonomy,
                                        normalizer=normalizer,
                                        router=router,
                                        settings=self.settings,
                                        today_ist=today_ist,
                                        matcher=det_matcher,
                                        force_llm=(job_id is not None),
                                    )
                                    expired_now = await j_repo.save_job_enrichment_result(
                                        job.id,
                                        content_hash=job.content_hash,
                                        outcome=outcome,
                                        enriched_at=datetime.now(UTC),
                                        today_ist=today_ist,
                                        high_conf_threshold=(
                                            self.settings.deadline_high_confidence_threshold
                                        ),
                                    )
                                async with state_lock:
                                    res.enriched_total += 1
                                    if outcome.llm_called:
                                        res.enriched_llm += 1
                                        total_cost += estimate_cost_usd(
                                            outcome.enrichment_model,
                                            max(0, outcome.tokens_used - 260),
                                            min(260, outcome.tokens_used),
                                        )
                                    else:
                                        res.enriched_deterministic += 1
                                    if expired_now:
                                        res.expired_on_enrich += 1
                            except RunTokenBudgetExceededError:
                                async with state_lock:
                                    if not token_cap_hit:
                                        token_cap_hit = True
                                        res.warnings.append(
                                            "enrich_token_budget_cap_reached: "
                                            "preserving shared M7 TPD headroom"
                                        )
                            except (LLMBudgetExceededError, LLMRateLimitError) as exc:
                                msg = redact_sensitive_text(f"{type(exc).__name__}: {exc}", secrets)
                                async with state_lock:
                                    stopped_by_budget = True
                                    provider_quota_hit = True
                                    res.warnings.append(f"enrich_paused_on_quota: {msg}")
                            except (LLMError, Exception) as exc:
                                safe_msg = redact_sensitive_text(f"{job.id}: {exc}", secrets)
                                async with state_lock:
                                    res.enrich_errors += 1
                                    res.errors.append(safe_msg)
                                async with self.session_factory() as err_sess, err_sess.begin():
                                    await JobRepository(err_sess).record_job_enrichment_error(
                                        job.id,
                                        error_message=safe_msg,
                                    )

                    if concurrency == 1:
                        for job in pending_jobs:
                            await _process_one(job)
                            if provider_quota_hit:
                                break
                    else:
                        await asyncio.gather(*(_process_one(job) for job in pending_jobs))

                    res.llm_tokens_used = run_token_budget.used_tokens

                if not skip_embed:
                    async with self.session_factory() as emb_sel_sess:
                        pending_emb = await JobRepository(emb_sel_sess).list_jobs_pending_embedding(
                            embedding_model=self.settings.embedding_model,
                            embedding_dim=self.settings.embedding_dim,
                            limit=embed_cap,
                            job_id=job_id,
                        )
                    res.candidates_embed = len(pending_emb)

                    if pending_emb:
                        pairs = [
                            (
                                j,
                                build_job_embedding_text(
                                    j, max_chars=self.settings.job_embed_text_max_chars
                                ),
                            )
                            for j in pending_emb
                        ]
                        batches = plan_token_spaced_batches(
                            pairs,
                            max_batch_size=self.settings.job_embed_batch_size,
                            max_batch_tokens=self.settings.job_embed_batch_max_tokens,
                            chars_per_token=self.settings.llm_chars_per_token_estimate,
                        )
                        for batch in batches:
                            batch_jobs = [item[0] for item in batch]
                            batch_texts = [item[1] for item in batch]
                            try:
                                async with self.session_factory() as b_sess, b_sess.begin():
                                    j_repo = JobRepository(b_sess)
                                    p_repo = ProfileRepository(b_sess)
                                    router = LLMRouter(
                                        self.settings,
                                        primary=primary_client,
                                        fallback=fallback_client,
                                        profile_repo=p_repo,
                                    )
                                    emb_out = await embed_job_text_batch(
                                        batch_texts,
                                        router=router,
                                        settings=self.settings,
                                    )
                                    updates = [
                                        (
                                            j.id,
                                            j.content_hash,
                                            vec,
                                            emb_out.model,
                                            emb_out.dimension,
                                        )
                                        for j, vec in zip(batch_jobs, emb_out.vectors, strict=True)
                                    ]
                                    await j_repo.save_job_embeddings_batch(updates)
                                    res.embedded_total += len(updates)
                                    res.embed_batches += 1
                                    res.embed_tokens_used += emb_out.tokens_used
                                    total_cost += estimate_cost_usd(
                                        emb_out.model, emb_out.tokens_used, 0
                                    )
                            except (LLMBudgetExceededError, LLMRateLimitError, LLMError) as exc:
                                stopped_by_budget = True
                                safe_err = redact_sensitive_text(str(exc), secrets)
                                res.errors.append(f"embed_batch: {safe_err}")
                                break

            res.estimated_cost_usd = str(total_cost.quantize(Decimal("0.000001")))
            async with self.session_factory() as tpd_sess:
                groq_used_today, _ = await JobRepository(tpd_sess).get_provider_daily_tokens(
                    provider="groq", utc_day=now_utc.date()
                )
            res.groq_tpd_used = groq_used_today
            res.groq_tpd_limit = max(1, self.settings.groq_tpd_limit)
            res.groq_tpd_remaining = max(0, res.groq_tpd_limit - groq_used_today)
            any_work = res.enriched_total > 0 or res.embedded_total > 0
            any_fail = res.enrich_errors > 0 or bool(res.errors) or stopped_by_budget
            if any_fail and any_work:
                res.status = "partial_success"
            elif any_fail and (res.candidates_enrich > 0 or res.candidates_embed > 0):
                res.status = "failed"
            else:
                res.status = "success"

            if run_id is not None:
                async with self.session_factory() as fin_sess, fin_sess.begin():
                    await JobRepository(fin_sess).finish_pipeline_run(
                        run_id=run_id,
                        status=res.status,
                        finished_at=datetime.now(UTC),
                        stats_json=res.to_stats_dict(),
                    )

            logger.info("Job enrichment run finished", extra={"extra_fields": res.to_stats_dict()})
            return res

    async def populate_deterministic_skills(self, *, dry_run: bool = False) -> dict[str, int]:
        """Populate deterministic skills and experience metadata on unenriched survivors cleanly."""
        taxonomy, _ = await self._load_taxonomy_and_normalizer(dry_run=dry_run)
        det_matcher = DeterministicSkillMatcher(taxonomy)
        updated = 0
        excluded_skipped = 0
        async with self.session_factory() as db:
            jobs = list(
                (
                    await db.execute(
                        select(Job).where(
                            Job.is_active.is_(True),
                            Job.enrichment_content_hash.is_(None),
                        )
                    )
                )
                .scalars()
                .all()
            )
            for job in jobs:
                exp = extract_experience_requirements(
                    job.title or "",
                    job.description_text or "",
                    opportunity_type=job.opportunity_type,
                )
                if is_hard_excluded_experience(job.opportunity_type, exp):
                    excluded_skipped += 1
                    continue
                det_req, det_pref = extract_deterministic_job_skills(
                    title=job.title or "",
                    description_text=job.description_text or "",
                    taxonomy=taxonomy,
                    matcher=det_matcher,
                )
                elig = dict(job.eligibility_json or {})
                if exp.min_experience_years is not None:
                    elig["min_experience_years"] = exp.min_experience_years
                if exp.max_experience_years is not None and "max_experience_years" not in elig:
                    elig["max_experience_years"] = exp.max_experience_years
                if exp.preferred_experience_years is not None:
                    elig["preferred_experience_years"] = exp.preferred_experience_years
                if exp.has_fresher_cue:
                    elig["has_fresher_cue"] = True
                sigs = exp.seniority_signals()
                if sigs:
                    elig["seniority_review_signals"] = sigs
                elig["deterministic_skills_populated"] = True
                if not dry_run:
                    job.required_skills = det_req
                    job.preferred_skills = det_pref
                    job.eligibility_json = elig
                updated += 1
            if not dry_run:
                await db.commit()
        return {"candidates": len(jobs), "updated": updated, "excluded_skipped": excluded_skipped}

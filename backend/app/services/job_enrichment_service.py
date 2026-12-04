"""Orchestration service for M6 job enrichment (deterministic-first + LLM) and embeddings."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.logging import get_logger
from app.db.locks import acquire_pipeline_advisory_lock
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
from app.jobs.http import redact_sensitive_text
from app.llm.base import (
    LLMBudgetExceededError,
    LLMClient,
    LLMError,
    LLMRateLimitError,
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
                    pending_enrich = (
                        []
                        if embed_only
                        else await repo.list_jobs_pending_enrichment(
                            prompt_version=JOB_ENRICH_PROMPT_VERSION,
                            max_attempts=self.settings.job_enrich_max_attempts,
                            limit=enrich_cap,
                            job_id=job_id,
                        )
                    )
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

                det_only = 0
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
                    candidates_enrich=len(pending_enrich),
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
            res = EnrichmentRunResult(status="success", dry_run=False, lock_acquired=True)
            total_cost = Decimal("0")
            stopped_by_budget = False

            async with llm_run_scope(
                groq_limit=self.settings.groq_max_calls_per_run,
                gemini_limit=self.settings.gemini_max_calls_per_run,
            ):
                if not embed_only:
                    async with self.session_factory() as sel_sess:
                        pending_jobs = await JobRepository(sel_sess).list_jobs_pending_enrichment(
                            prompt_version=JOB_ENRICH_PROMPT_VERSION,
                            max_attempts=self.settings.job_enrich_max_attempts,
                            limit=enrich_cap,
                            job_id=job_id,
                        )
                    res.candidates_enrich = len(pending_jobs)

                    for job in pending_jobs:
                        if res.llm_tokens_used >= self.settings.job_enrich_max_llm_tokens_per_run:
                            res.warnings.append(
                                "enrich_token_budget_cap_reached: preserving shared M7 TPD headroom"
                            )
                            break

                        try:
                            async with self.session_factory() as job_sess, job_sess.begin():
                                j_repo = JobRepository(job_sess)
                                p_repo = ProfileRepository(job_sess)
                                router = LLMRouter(
                                    self.settings,
                                    primary=primary_client,
                                    fallback=fallback_client,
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
                                    high_conf_threshold=self.settings.deadline_high_confidence_threshold,
                                )
                                res.enriched_total += 1
                                if outcome.llm_called:
                                    res.enriched_llm += 1
                                    res.llm_tokens_used += outcome.tokens_used
                                    total_cost += estimate_cost_usd(
                                        outcome.enrichment_model,
                                        max(0, outcome.tokens_used - 260),
                                        min(260, outcome.tokens_used),
                                    )
                                else:
                                    res.enriched_deterministic += 1
                                if expired_now:
                                    res.expired_on_enrich += 1
                        except (LLMBudgetExceededError, LLMRateLimitError) as exc:
                            stopped_by_budget = True
                            msg = redact_sensitive_text(f"{type(exc).__name__}: {exc}", secrets)
                            res.warnings.append(f"enrich_paused_on_quota: {msg}")
                            break
                        except (LLMError, Exception) as exc:
                            res.enrich_errors += 1
                            safe_msg = redact_sensitive_text(f"{job.id}: {exc}", secrets)
                            res.errors.append(safe_msg)
                            async with self.session_factory() as err_sess, err_sess.begin():
                                await JobRepository(err_sess).record_job_enrichment_error(
                                    job.id,
                                    error_message=safe_msg,
                                )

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

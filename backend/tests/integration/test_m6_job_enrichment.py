"""PostgreSQL integration tests for M6 enrichment, reversible expiry, retries, and 200-job embed."""

import asyncio
import os
import subprocess
import sys
from collections.abc import Sequence
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from app.core.config import get_settings
from app.db.locks import acquire_pipeline_advisory_lock
from app.db.models.job import Job, PipelineRun
from app.db.models.profile import LLMCall
from app.db.repositories.job_repo import JobRepository
from app.db.session import validate_test_database_name
from app.jobs.models import NormalizedJob
from app.jobs.normalize import compute_canonical_key, compute_content_hash
from app.llm.base import EmbeddingResult, LLMCallContext, LLMError, LLMResult, LLMUsage, TModel
from app.llm.fake_client import FakeLLMClient
from app.llm.gemini_client import l2_normalize_vector
from app.llm.prompts.job_enrich_v1 import PROMPT_VERSION as JOB_ENRICH_PROMPT_VERSION
from app.llm.rate_limit import (
    InMemoryDailyBudgetStore,
    ProviderRateLimiter,
    estimate_tokens,
    set_budget_session_factory_override,
)
from app.services.job_enrichment_service import JobEnrichmentService
from pydantic import SecretStr
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

_BACKEND_DIR = Path(__file__).resolve().parents[2]


async def test_alembic_0010_upgrade_downgrade_upgrade_cycle(db_session: AsyncSession) -> None:
    """Verify migration 0010 adds enrichment/embedding tracking columns and downgrades cleanly."""
    test_db_url = get_settings().test_database_url
    validate_test_database_name(test_db_url)
    env = {**os.environ, "DATABASE_URL": test_db_url}

    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    async with bind.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))

    def _run_alembic(*args: str) -> None:
        proc = subprocess.run(
            [sys.executable, "-m", "alembic", *args],
            cwd=_BACKEND_DIR,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr + proc.stdout

    _run_alembic("upgrade", "head")
    _run_alembic("downgrade", "0009_jobs_m5_review_fixes")
    _run_alembic("upgrade", "head")

    async with bind.connect() as conn:
        cols = set(
            (
                await conn.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_name = 'jobs'"
                    )
                )
            )
            .scalars()
            .all()
        )
        assert {
            "preferred_skills",
            "enrichment_content_hash",
            "enriched_at",
            "enrichment_model",
            "enrichment_prompt_version",
            "enrichment_attempts",
            "enrichment_error",
            "embedding_content_hash",
            "embedding_dim",
        } <= cols


def _build_norm_job(
    *,
    ext_id: str,
    title: str = "Software Engineer Intern",
    desc: str = "Python and FastAPI.\nApplication deadline: December 28, 2026.",
    deadline: date | None = None,
    deadline_source: str = "none",
    deadline_conf: float | None = None,
    salary_min: int | None = None,
    is_estimated: bool = False,
) -> NormalizedJob:
    ck = compute_canonical_key("Razorpay", title, "Bengaluru", country="India")
    ch = compute_content_hash(
        title=title,
        company="Razorpay",
        location="Bengaluru",
        country="India",
        is_remote=False,
        opportunity_type="internship",
        description_text=desc,
        description_truncated=False,
        apply_url=f"https://razorpay.com/jobs/{ext_id}",
        deadline=deadline,
        stipend_min=None,
        stipend_max=None,
        salary_min=salary_min,
        salary_max=salary_min,
        currency="INR" if salary_min is not None else None,
        compensation_period="annual" if salary_min is not None else "unknown",
        is_estimated=is_estimated,
    )
    return NormalizedJob(
        external_id=ext_id,
        canonical_key=ck,
        title=title,
        company="Razorpay",
        location="Bengaluru",
        location_raw="Bengaluru, India",
        country="India",
        is_remote=False,
        india_eligible=True,
        opportunity_type="internship",
        description_text=desc,
        description_truncated=False,
        apply_url=f"https://razorpay.com/jobs/{ext_id}",
        source_attribution=None,
        posted_at=datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
        deadline=deadline,
        deadline_source=deadline_source,  # type: ignore[arg-type]
        deadline_confidence=deadline_conf,
        stipend_min=None,
        stipend_max=None,
        salary_min=salary_min,
        salary_max=salary_min,
        currency="INR" if salary_min is not None else None,
        compensation_period="annual" if salary_min is not None else "unknown",
        is_estimated=is_estimated,
        raw_json={},
        content_hash=ch,
    )


class _FlakyClient(FakeLLMClient):
    """Raises LLMError when job contains FLAKY_TRIGGER to verify retry cap and redaction."""

    def __init__(self, settings: object, *, secret: str = "") -> None:
        super().__init__(settings)  # type: ignore[arg-type]
        self._secret = secret

    async def extract_structured(
        self,
        *,
        system_prompt: str,
        user_content: str,
        schema: type[TModel],
        ctx: LLMCallContext,
        model_override: str | None = None,
    ) -> LLMResult[TModel]:
        if "FLAKY_TRIGGER" in user_content:
            raise LLMError(f"upstream parse failure secret={self._secret}")
        return await super().extract_structured(
            system_prompt=system_prompt,
            user_content=user_content,
            schema=schema,
            ctx=ctx,
            model_override=model_override,
        )


async def test_enrichment_idempotency_retry_cap_reversible_expiry_and_cli_dry_run(
    db_session: AsyncSession,
    tmp_path: Path,
) -> None:
    """Verify hash/prompt invalidation, max 3 attempts, expiry reversibility, and CLI dry-run."""
    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    session_factory = async_sessionmaker(bind=bind, expire_on_commit=False, autoflush=False)
    set_budget_session_factory_override(session_factory)
    try:
        settings = get_settings().model_copy(
            update={
                "llm_primary_provider": "fake",
                "llm_fallback_provider": "",
                "groq_api_key": SecretStr("sk-test-secret-1234"),
                "job_enrich_max_attempts": 3,
            }
        )
        now = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)
        today_ist = date(2026, 12, 4)

        async with session_factory() as sess, sess.begin():
            repo = JobRepository(sess)
            src = await repo.ensure_job_source(
                name="greenhouse:razorpay",
                kind="greenhouse",
                base_url="https://boards-api.greenhouse.io/v1/boards/razorpay/jobs",
            )
            # Job 1: past verified deadline -> expires after M6 enrich, then reverses if updated
            await repo.upsert_job(
                source_id=src.id,
                source_kind="greenhouse",
                payload=_build_norm_job(
                    ext_id="exp-1",
                    desc=("Python and FastAPI backend.\nApplication deadline: 20 November 2026."),
                ),
                seen_at=now,
                today_ist=today_ist,
                high_conf_threshold=0.80,
            )
            # Job 2: ambiguous numeric date 05/12/2026 (<0.80 confidence -> stays active)
            await repo.upsert_job(
                source_id=src.id,
                source_kind="greenhouse",
                payload=_build_norm_job(
                    ext_id="ambig-2",
                    desc="Python and Docker.\nApply by 01/12/2026.",
                ),
                seen_at=now,
                today_ist=today_ist,
                high_conf_threshold=0.80,
            )
            # Job 3: flaky failing job to exercise enrichment_attempts = 3 max cap + redaction
            await repo.upsert_job(
                source_id=src.id,
                source_kind="greenhouse",
                payload=_build_norm_job(
                    ext_id="flaky-3",
                    title="FLAKY_TRIGGER Intern",
                    desc="Apply within 10 days of posting. Python and Redis.",
                ),
                seen_at=now,
                today_ist=today_ist,
                high_conf_threshold=0.80,
            )

        svc = JobEnrichmentService(
            engine=bind,
            session_factory=session_factory,
            settings=settings,
            primary_client=_FlakyClient(settings, secret="sk-test-secret-1234"),
        )

        # CLI --dry-run must write zero rows & zero llm_calls
        test_env = {
            **os.environ,
            "DATABASE_URL": get_settings().test_database_url,
        }
        dry_proc = await asyncio.to_thread(
            subprocess.run,
            [sys.executable, "-m", "app.cli", "enrich", "--dry-run"],
            cwd=_BACKEND_DIR,
            env=test_env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert dry_proc.returncode == 0, dry_proc.stderr
        assert "dry_run=True" in dry_proc.stdout
        assert "candidates_enrich=3" in dry_proc.stdout
        assert "groq_tpd_report used_today=" in dry_proc.stdout

        # Advisory lock contention guard returns skipped_locked cleanly
        async with acquire_pipeline_advisory_lock(bind, "pipeline:enrich") as held:
            assert held is True
            locked_res = await svc.run_enrich()
            assert locked_res.status == "skipped_locked"
            assert locked_res.lock_acquired is False

        # Run 1: exp-1 expires cleanly, ambig-2 stays active (<0.80), flaky-3 attempts=1
        r1 = await svc.run_enrich()
        assert r1.status == "partial_success"
        assert r1.enriched_total == 2
        assert r1.expired_on_enrich == 1
        assert r1.enrich_errors == 1
        assert r1.embedded_total == 2  # exp-1 is inactive so 2 active jobs embedded

        async with session_factory() as check_sess:
            exp1 = (
                await check_sess.execute(select(Job).where(Job.external_id == "exp-1"))
            ).scalar_one()
            ambig2 = (
                await check_sess.execute(select(Job).where(Job.external_id == "ambig-2"))
            ).scalar_one()
            flaky3 = (
                await check_sess.execute(select(Job).where(Job.external_id == "flaky-3"))
            ).scalar_one()

            assert exp1.is_active is False
            assert exp1.deactivation_reason == "expired"
            assert exp1.deadline == date(2026, 11, 20)
            assert exp1.enrichment_content_hash == exp1.content_hash
            assert exp1.enrichment_prompt_version == JOB_ENRICH_PROMPT_VERSION

            assert ambig2.is_active is True  # ambiguous numeric dates never guess or auto-expire!
            assert ambig2.deadline is None
            assert ambig2.deadline_source == "none"
            assert ambig2.eligibility_json.get("deadline_review_required") is True
            assert ambig2.eligibility_json.get("unverified_deadline_candidate") == "01/12/2026"
            assert ambig2.embedding is not None and ambig2.embedding_dim == 384

            assert flaky3.enrichment_attempts == 1
            assert flaky3.enrichment_error is not None
            assert "sk-test-secret-1234" not in flaky3.enrichment_error

        # Run 2 & 3 finish remaining retry attempts for flaky-3 (ambig-2 is skipped idempotently)
        r2 = await svc.run_enrich()
        assert r2.candidates_enrich == 1 and r2.enrich_errors == 1
        r3 = await svc.run_enrich()
        assert r3.candidates_enrich == 1 and r3.enrich_errors == 1

        # Run 4: flaky-3 reached enrichment_attempts == 3 -> 0 pending enrichment candidates!
        r4 = await svc.run_enrich()
        assert r4.candidates_enrich == 0 and r4.status == "success"

        # M5 re-ingest UNCHANGED exp-1 -> must stay expired!
        async with session_factory() as sess, sess.begin():
            repo = JobRepository(sess)
            src = await repo.get_source_by_name("greenhouse:razorpay")  # type: ignore[assignment]
            assert src is not None
            await repo.upsert_job(
                source_id=src.id,
                source_kind="greenhouse",
                payload=_build_norm_job(
                    ext_id="exp-1",
                    desc="Python and FastAPI backend.\nApplication deadline: 20 November 2026.",
                ),
                seen_at=now,
                today_ist=today_ist,
                high_conf_threshold=0.80,
            )
        async with session_factory() as check_sess:
            exp1_unchanged = (
                await check_sess.execute(select(Job).where(Job.external_id == "exp-1"))
            ).scalar_one()
            assert (
                exp1_unchanged.is_active is False
                and exp1_unchanged.deactivation_reason == "expired"
            )

        # M5 re-ingest CHANGED exp-1 (deadline extended) -> reverses expiry & clears hash!
        async with session_factory() as sess, sess.begin():
            repo = JobRepository(sess)
            await repo.upsert_job(
                source_id=src.id,
                source_kind="greenhouse",
                payload=_build_norm_job(
                    ext_id="exp-1",
                    desc="Python and FastAPI backend.\nApplication deadline: 20 January 2027.",
                ),
                seen_at=now,
                today_ist=today_ist,
                high_conf_threshold=0.80,
            )
        r5 = await svc.run_enrich()
        assert r5.candidates_enrich == 1 and r5.enriched_total == 1
        async with session_factory() as check_sess:
            exp1_reopened = (
                await check_sess.execute(select(Job).where(Job.external_id == "exp-1"))
            ).scalar_one()
            assert exp1_reopened.is_active is True
            assert exp1_reopened.deactivation_reason is None
            assert exp1_reopened.deadline == date(2027, 1, 20)
            assert exp1_reopened.embedding is not None

        # Verify llm_calls recorded non-PII enrichment & embedding calls
        async with session_factory() as check_sess:
            call_count = (
                await check_sess.execute(select(func.count()).select_from(LLMCall))
            ).scalar_one()
            assert int(call_count) >= 4
    finally:
        set_budget_session_factory_override(None)


class _Strict429IntegrationEmbedder(FakeLLMClient):
    """Integration mock enforcing 100 RPM / 30k TPM on Gemini embed batches."""

    def __init__(self, settings: object, *, limiter: ProviderRateLimiter, clock_fn: object) -> None:
        super().__init__(settings)  # type: ignore[arg-type]
        self._limiter = limiter
        self._clock = clock_fn
        self._window: list[tuple[float, int, int]] = []
        self.batches_seen = 0

    async def embed(
        self,
        *,
        texts: Sequence[str],
        ctx: LLMCallContext,
        task_type: str = "RETRIEVAL_DOCUMENT",
    ) -> EmbeddingResult:
        est = sum(estimate_tokens(t, chars_per_token=3.5) for t in texts)
        lease = await self._limiter.acquire(
            estimated_tokens=est,
            estimated_cost_usd=Decimal("0.001"),
            request_count=len(texts),
            max_wait_seconds=ctx.rate_limit_max_wait_seconds,
        )
        try:
            now = self._clock()  # type: ignore[operator]
            self._window = [w for w in self._window if w[0] >= now - 60.0]
            reqs = sum(w[1] for w in self._window) + len(texts)
            toks = sum(w[2] for w in self._window) + est
            if reqs > 100 or toks > 30_000:
                raise AssertionError(f"429 quota exceeded: reqs={reqs}, toks={toks}")
            self._window.append((now, len(texts), est))
            self.batches_seen += 1
            vecs = [l2_normalize_vector([0.2] * 384) for _ in texts]
            await self._limiter.commit_lease(
                lease, actual_tokens=est, actual_cost_usd=Decimal("0.001")
            )
            return EmbeddingResult(
                vectors=vecs,
                provider="gemini",
                model="gemini-embedding-001",
                dimension=384,
                usage=LLMUsage(input_tokens=est, latency_ms=1),
            )
        except Exception:
            await self._limiter.release_lease(lease)
            raise


async def test_200_job_postgres_embedding_run_without_429(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Persist 200 jobs in PostgreSQL, run token-spaced embedding with 0 429s, verify pgvector."""
    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    session_factory = async_sessionmaker(bind=bind, expire_on_commit=False, autoflush=False)
    set_budget_session_factory_override(session_factory)
    sim_time = [2000.0]

    def fake_monotonic() -> float:
        return sim_time[0]

    async def fast_sleep(seconds: float) -> None:
        sim_time[0] += seconds

    monkeypatch.setattr("app.llm.rate_limit.time.monotonic", fake_monotonic)
    monkeypatch.setattr("app.llm.rate_limit.asyncio.sleep", fast_sleep)

    try:
        settings = get_settings().model_copy(
            update={
                "llm_primary_provider": "gemini",
                "llm_fallback_provider": "",
                "embedding_provider": "gemini",
                "embedding_model": "gemini-embedding-001",
                "embedding_dim": 384,
                "job_embed_batch_size": 20,
                "job_embed_batch_max_tokens": 10_000,
                "job_embed_max_jobs_per_run": 200,
                "job_embed_rate_limit_wait_seconds": 90.0,
            }
        )
        now = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)
        async with session_factory() as sess, sess.begin():
            repo = JobRepository(sess)
            src = await repo.ensure_job_source(
                name="lever:paytm",
                kind="lever",
                base_url="https://api.lever.co/v0/postings/paytm",
            )
            for idx in range(200):
                sess.add(
                    Job(
                        source_id=src.id,
                        external_id=f"paytm-{idx}",
                        canonical_key=f"ck-paytm-{idx}",
                        title=f"Backend Intern {idx}",
                        company="Paytm",
                        location="Noida",
                        location_raw="Noida, India",
                        country="India",
                        is_remote=False,
                        opportunity_type="internship",
                        description_text="Python FastAPI PostgreSQL microservices engineering. "
                        * 25,
                        apply_url=f"https://jobs.lever.co/paytm/{idx}",
                        content_hash=f"hash-{idx}",
                        first_seen_at=now,
                        last_seen_at=now,
                        is_active=True,
                    )
                )

        limiter = ProviderRateLimiter(
            provider="gemini",
            rpm_limit=100,
            tpm_limit=30_000,
            max_calls_per_run=200,
            daily_budget_usd=Decimal("10.00"),
            budget_store=InMemoryDailyBudgetStore(),
        )
        embedder = _Strict429IntegrationEmbedder(settings, limiter=limiter, clock_fn=fake_monotonic)
        svc = JobEnrichmentService(
            engine=bind,
            session_factory=session_factory,
            settings=settings,
            primary_client=embedder,
        )
        run_res = await svc.run_enrich(embed_only=True, embed_limit=200)
        assert run_res.status == "success"
        assert run_res.embedded_total == 200
        assert run_res.embed_batches >= 10

        async with session_factory() as check_sess:
            stored = (
                await check_sess.execute(
                    select(func.count())
                    .select_from(Job)
                    .where(
                        Job.embedding.is_not(None),
                        Job.embedding_model == "gemini-embedding-001",
                        Job.embedding_dim == 384,
                    )
                )
            ).scalar_one()
            assert int(stored) == 200
            run_row = (
                await check_sess.execute(select(PipelineRun).where(PipelineRun.kind == "enrich"))
            ).scalar_one()
            assert run_row.status == "success"
            assert run_row.stats_json["embedded_total"] == 200
            assert "groq_tpd_limit" in run_row.stats_json
            assert run_res.groq_tpd_limit == settings.groq_tpd_limit
    finally:
        set_budget_session_factory_override(None)


async def test_run_enrich_enforces_token_budget_reservations_concurrency_and_fallback(
    db_session: AsyncSession,
) -> None:
    """Verify reservation budget under concurrency & fallback without corrupting attempts."""
    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    session_factory = async_sessionmaker(bind=bind, expire_on_commit=False, autoflush=False)
    set_budget_session_factory_override(session_factory)
    try:
        # Budget=2,700; call reserves ~2,200 upfront and settles 1,600 actual -> max 1 LLM job!
        settings = get_settings().model_copy(
            update={
                "llm_primary_provider": "groq",
                "llm_fallback_provider": "fake",
                "job_enrich_max_llm_tokens_per_run": 2_700,
                "job_enrich_concurrency": 2,
                "job_enrich_max_output_tokens": 900,
                "job_enrich_max_reasoning_tokens": 500,
            }
        )
        now = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)
        today_ist = date(2026, 12, 4)

        async with session_factory() as sess, sess.begin():
            repo = JobRepository(sess)
            src = await repo.ensure_job_source(
                name="greenhouse:budgetco",
                kind="greenhouse",
                base_url="https://boards-api.greenhouse.io/v1/boards/budgetco/jobs",
            )
            for idx in range(3):
                await repo.upsert_job(
                    source_id=src.id,
                    source_kind="greenhouse",
                    payload=_build_norm_job(
                        ext_id=f"llm-{idx}",
                        desc=f"Python FastAPI role {idx}.\nApplication deadline: 20 December 2026.",
                    ),
                    seen_at=now,
                    today_ist=today_ist,
                    high_conf_threshold=0.80,
                )
            # Clean deterministic-only job should still enrich with 0 LLM tokens!
            await repo.upsert_job(
                source_id=src.id,
                source_kind="greenhouse",
                payload=_build_norm_job(
                    ext_id="det-only",
                    desc="Build Python, FastAPI, PostgreSQL and Docker backend services cleanly.",
                ),
                seen_at=now,
                today_ist=today_ist,
                high_conf_threshold=0.80,
            )

        from app.llm.base import LLMRateLimitError

        class _RateLimitedGroq(FakeLLMClient):
            provider_name = "groq"

            async def extract_structured(
                self,
                *,
                system_prompt: str,
                user_content: str,
                schema: type[TModel],
                ctx: LLMCallContext,
                model_override: str | None = None,
            ) -> LLMResult[TModel]:
                raise LLMRateLimitError("429 groq")

        class _RealisticFallback(FakeLLMClient):
            async def extract_structured(
                self,
                *,
                system_prompt: str,
                user_content: str,
                schema: type[TModel],
                ctx: LLMCallContext,
                model_override: str | None = None,
            ) -> LLMResult[TModel]:
                await asyncio.sleep(0.02)
                out = await super().extract_structured(
                    system_prompt=system_prompt,
                    user_content=user_content,
                    schema=schema,
                    ctx=ctx,
                    model_override=model_override,
                )
                return LLMResult(
                    data=out.data,
                    provider=out.provider,
                    model=out.model,
                    prompt_version=out.prompt_version,
                    usage=LLMUsage(
                        input_tokens=1_200,
                        output_tokens=400,
                        latency_ms=out.usage.latency_ms,
                        estimated_cost_usd=out.usage.estimated_cost_usd,
                    ),
                )

        svc = JobEnrichmentService(
            engine=bind,
            session_factory=session_factory,
            settings=settings,
            primary_client=_RateLimitedGroq(settings),
            fallback_client=_RealisticFallback(settings),
        )
        run_res = await svc.run_enrich(skip_embed=True)
        assert run_res.status == "success"
        assert run_res.enriched_llm == 1
        assert run_res.llm_tokens_used == 1_600
        assert run_res.enriched_deterministic == 1
        assert run_res.enrich_errors == 0
        assert any("enrich_token_budget_cap_reached" in w for w in run_res.warnings)

        # Unattempted LLM jobs must NOT have enrichment_attempts incremented!
        async with session_factory() as check_sess:
            jobs = list(
                (await check_sess.execute(select(Job).where(Job.external_id.like("llm-%"))))
                .scalars()
                .all()
            )
            assert sum(1 for j in jobs if j.enriched_at is not None) == 1
            assert all(j.enrichment_attempts == 0 for j in jobs if j.enriched_at is None)
    finally:
        set_budget_session_factory_override(None)

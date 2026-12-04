"""Unit tests for M6 JobEnrichment, deadlines, truncation, comp override, and 200-job spacing."""

from collections.abc import Sequence
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from app.core.config import get_settings
from app.db.models.job import Job
from app.db.models.profile import Skill
from app.jobs.deadlines import scan_deadline_cues, verify_and_resolve_deadline
from app.jobs.embedder import (
    EMBEDDING_TASK_TYPE,
    JOB_PUBLIC_PRIVACY_CTX,
    build_job_embedding_text,
    embed_job_text_batch,
    plan_token_spaced_batches,
)
from app.jobs.enrich import (
    enrich_single_job,
    extract_deterministic_job_skills,
    should_call_llm_for_job,
)
from app.llm.base import EmbeddingResult, LLMCallContext, LLMUsage
from app.llm.fake_client import FakeLLMClient
from app.llm.gemini_client import l2_normalize_vector
from app.llm.privacy import assert_gemini_privacy_allowed
from app.llm.prompts.job_enrich_v1 import build_job_excerpt_for_llm
from app.llm.rate_limit import (
    InMemoryDailyBudgetStore,
    ProviderRateLimiter,
    estimate_tokens,
)
from app.llm.router import LLMRouter
from app.llm.strict_schema import to_strict_json_schema
from app.resume.embedder import generate_profile_embedding
from app.resume.normalizer import SkillNormalizer
from app.resume.taxonomy_seed import load_taxonomy_entries
from app.schemas.job_enrichment import JobDeadlineExtracted, JobEnrichment
from evals.deadline_eval import evaluate_deadlines
from evals.gold_set.synthetic_jobs import SYNTHETIC_JOB_CASES


def _taxonomy() -> list[Skill]:
    return [
        Skill(
            id=uuid4(),
            canonical_name=entry.canonical_name,
            category=entry.category,
            aliases=list(entry.aliases),
        )
        for entry in load_taxonomy_entries()
    ]


def _make_job(
    *,
    title: str = "Software Engineer Intern",
    description: str = "Python and FastAPI backend services.",
    posted_at: datetime | None = datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
    deadline: date | None = None,
    deadline_source: str = "none",
    deadline_confidence: float | None = None,
    salary_min: int | None = None,
    salary_max: int | None = None,
    is_estimated: bool = False,
) -> Job:
    return Job(
        id=uuid4(),
        source_id=uuid4(),
        external_id="unit-1",
        canonical_key="ck-unit-1",
        title=title,
        company="Razorpay",
        location="Bengaluru",
        location_raw="Bengaluru, India",
        country="India",
        is_remote=False,
        opportunity_type="internship",
        description_text=description,
        apply_url="https://razorpay.com/jobs/1",
        posted_at=posted_at,
        deadline=deadline,
        deadline_source=deadline_source,
        deadline_confidence=deadline_confidence,
        salary_min=salary_min,
        salary_max=salary_max,
        currency="INR" if salary_min is not None else None,
        compensation_period="annual" if salary_min is not None else "unknown",
        is_estimated=is_estimated,
        raw_json={},
        content_hash="hash-1",
    )


def test_job_enrichment_strict_json_schema() -> None:
    """JobEnrichment converts cleanly to Groq strict=true JSON schema with no free-form dicts."""
    strict = to_strict_json_schema(JobEnrichment)
    assert strict["additionalProperties"] is False
    assert set(strict["required"]) == set(strict["properties"].keys())
    for defn in strict.get("$defs", {}).values():
        assert defn["additionalProperties"] is False
        assert set(defn["required"]) == set(defn["properties"].keys())


def test_head_tail_anchor_truncation_keeps_footer_and_middle_deadlines() -> None:
    """Long postings retain head, tail, and deadline anchor sentences within max_chars."""
    filler = ("We build reliable cloud payments APIs for enterprise teams. " * 40).strip()
    desc = (
        "Build Python microservices.\n"
        f"{filler}\n"
        "Important note: applications close on 28 Dec 2026 for Winter cohort.\n"
        f"{filler}\n"
        "Stipend: INR 35,000 per month. Apply by January 15, 2027."
    )
    scan = scan_deadline_cues("Backend Intern", desc)
    excerpt = build_job_excerpt_for_llm(
        desc,
        max_chars=1_800,
        extra_anchor_sentences=scan.anchor_sentences,
    )
    assert len(excerpt) <= 1_800
    assert "Build Python microservices." in excerpt
    assert "28 Dec 2026" in excerpt
    assert "January 15, 2027" in excerpt


def test_deadline_rules_preserve_source_reject_traps_and_flag_numeric_dates() -> None:
    """Verify source_field preservation, numeric-date ambiguity < 0.80, and trap guards."""
    today = date(2026, 12, 4)
    posted = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)

    # 1. source_field preserved over conflicting LLM output
    src_kept = verify_and_resolve_deadline(
        existing_deadline=date(2027, 1, 10),
        existing_source="source_field",
        existing_confidence=1.0,
        extracted=JobDeadlineExtracted(
            deadline_kind="explicit_date",
            explicit_date_iso="2026-12-20",
            deadline_raw_text="20 Dec 2026",
            evidence="Deadline: 20 Dec 2026",
            confidence=0.95,
        ),
        title="Intern",
        description_text="Deadline: 20 Dec 2026",
        posted_at=posted,
        today_ist=today,
    )
    assert src_kept.deadline == date(2027, 1, 10)
    assert src_kept.deadline_source == "source_field"

    # 2. Ambiguous numeric date 05/12/2026 must be < 0.80 confidence
    ambig = verify_and_resolve_deadline(
        existing_deadline=None,
        existing_source="none",
        existing_confidence=None,
        extracted=JobDeadlineExtracted(
            deadline_kind="explicit_date",
            explicit_date_iso="2026-12-05",
            deadline_raw_text="05/12/2026",
            evidence="Apply by 05/12/2026.",
            confidence=0.95,
        ),
        title="Intern",
        description_text="Apply by 05/12/2026.",
        posted_at=posted,
        today_ist=today,
    )
    assert ambig.deadline == date(2026, 12, 5)
    assert ambig.deadline_confidence is not None
    assert ambig.deadline_confidence < 0.80

    # 3. Unambiguous month-name + year + anchor >= 0.85
    clear = verify_and_resolve_deadline(
        existing_deadline=None,
        existing_source="none",
        existing_confidence=None,
        extracted=JobDeadlineExtracted(
            deadline_kind="explicit_date",
            explicit_date_iso="2026-12-20",
            deadline_raw_text="20 December 2026",
            evidence="Application deadline: 20 December 2026.",
            confidence=0.90,
        ),
        title="Intern",
        description_text="Application deadline: 20 December 2026.",
        posted_at=posted,
        today_ist=today,
    )
    assert clear.deadline == date(2026, 12, 20)
    assert clear.deadline_confidence is not None and clear.deadline_confidence >= 0.85

    # 4. Relative without posted_at -> rejected to None
    rel_no_post = verify_and_resolve_deadline(
        existing_deadline=None,
        existing_source="none",
        existing_confidence=None,
        extracted=JobDeadlineExtracted(
            deadline_kind="relative_to_posted",
            relative_days=14,
            deadline_raw_text="within 2 weeks",
            evidence="Apply within 2 weeks of posting.",
            confidence=0.90,
        ),
        title="Intern",
        description_text="Apply within 2 weeks of posting.",
        posted_at=None,
        today_ist=today,
    )
    assert rel_no_post.deadline is None and rel_no_post.deadline_source == "none"

    # 5. Relative WITH posted_at -> IST calendar arithmetic (<0.80 unconfirmed confidence)
    late_utc_posted = datetime(2026, 12, 1, 20, 0, tzinfo=UTC)  # Dec 2 01:30 IST!
    rel_with_post = verify_and_resolve_deadline(
        existing_deadline=None,
        existing_source="none",
        existing_confidence=None,
        extracted=JobDeadlineExtracted(
            deadline_kind="relative_to_posted",
            relative_days=7,
            deadline_raw_text="within 7 days",
            evidence="Apply within 7 days of posting.",
            confidence=0.88,
        ),
        title="Intern",
        description_text="Apply within 7 days of posting.",
        posted_at=late_utc_posted,
        today_ist=today,
    )
    assert rel_with_post.deadline == date(2026, 12, 9)  # Dec 2 IST + 7 days!
    assert (
        rel_with_post.deadline_confidence is not None and rel_with_post.deadline_confidence < 0.80
    )

    # 6. Founding year & cohort start date traps rejected to None
    trap = verify_and_resolve_deadline(
        existing_deadline=None,
        existing_source="none",
        existing_confidence=None,
        extracted=JobDeadlineExtracted(
            deadline_kind="explicit_date",
            explicit_date_iso="2027-05-15",
            deadline_raw_text="May 15, 2027",
            evidence="Program starts on May 15, 2027.",
            confidence=0.90,
        ),
        title="Intern",
        description_text="Program starts on May 15, 2027.",
        posted_at=posted,
        today_ist=today,
    )
    assert trap.deadline is None


async def test_deterministic_first_skips_llm_and_comp_is_estimated_overrides() -> None:
    """Clean job without LLM cues uses 0 tokens; is_estimated comp gets explicit override."""
    settings = get_settings().model_copy(
        update={"llm_primary_provider": "fake", "llm_fallback_provider": ""}
    )
    taxonomy = _taxonomy()
    normalizer = SkillNormalizer(taxonomy)
    router = LLMRouter(settings, primary=FakeLLMClient(settings))

    # 1. Deterministic-only job (has Python, FastAPI, PostgreSQL; zero deadline/comp/elig cues)
    clean_job = _make_job(
        description=(
            "Required: Python, FastAPI, PostgreSQL. Must have experience to go live.\n"
            "No prior experience with Rust required.\n"
            "Nice to have: Docker, Redis."
        ),
        salary_min=800000,
        salary_max=1000000,
        is_estimated=False,
    )
    det_req, det_pref = extract_deterministic_job_skills(
        title=clean_job.title,
        description_text=clean_job.description_text,
        taxonomy=taxonomy,
    )
    assert "Python" in det_req and "FastAPI" in det_req and "PostgreSQL" in det_req
    assert "Go" not in det_req  # "to go" prose ignored!
    assert "Rust" not in det_req and "Rust" not in det_pref  # negated skill ignored!
    assert "Docker" in det_pref

    dl_scan = scan_deadline_cues(clean_job.title, clean_job.description_text)
    assert (
        should_call_llm_for_job(
            clean_job, det_required=det_req, det_preferred=det_pref, deadline_scan=dl_scan
        )
        is False
    )

    det_outcome = await enrich_single_job(
        clean_job,
        taxonomy=taxonomy,
        normalizer=normalizer,
        router=router,
        settings=settings,
        today_ist=date(2026, 12, 4),
    )
    assert det_outcome.llm_called is False
    assert det_outcome.tokens_used == 0
    assert det_outcome.salary_min == 800000

    # 2. Estimated compensation (is_estimated=True) is overridden by explicit stated stipend
    est_job = _make_job(
        description=(
            "Build Python APIs.\n"
            "Stipend: INR 30,000 - 40,000 per month.\n"
            "Application deadline: 20 December 2026."
        ),
        salary_min=450000,
        salary_max=550000,
        is_estimated=True,
    )
    est_outcome = await enrich_single_job(
        est_job,
        taxonomy=taxonomy,
        normalizer=normalizer,
        router=router,
        settings=settings,
        today_ist=date(2026, 12, 4),
    )
    assert est_outcome.llm_called is True
    assert est_outcome.stipend_min == 30000
    assert est_outcome.stipend_max == 40000
    assert est_outcome.salary_min is None
    assert est_outcome.compensation_period == "monthly"
    assert est_outcome.currency == "INR"
    assert est_outcome.is_estimated is False
    assert est_outcome.deadline == date(2026, 12, 20)


class _Strict429QuotaClient(FakeLLMClient):
    """Simulates Gemini 100 RPM / 30,000 TPM enforcement raising 429 on any over-quota burst."""

    def __init__(
        self,
        settings: object,
        *,
        limiter: ProviderRateLimiter,
        clock_fn: object,
    ) -> None:
        super().__init__(settings)  # type: ignore[arg-type]
        self._limiter = limiter
        self._clock = clock_fn  # callable returning current simulated monotonic float
        self._window: list[tuple[float, int, int]] = []  # (ts, req_count, tokens)
        self.calls: int = 0
        self.items_embedded: int = 0

    async def embed(
        self,
        *,
        texts: Sequence[str],
        ctx: LLMCallContext,
        task_type: str = "RETRIEVAL_DOCUMENT",
    ) -> EmbeddingResult:
        est_toks = sum(estimate_tokens(t, chars_per_token=3.5) for t in texts)
        lease = await self._limiter.acquire(
            estimated_tokens=est_toks,
            estimated_cost_usd=Decimal("0.001"),
            request_count=len(texts),
            max_wait_seconds=ctx.rate_limit_max_wait_seconds,
        )
        try:
            now = self._clock()  # type: ignore[operator]
            cutoff = now - 60.0
            self._window = [w for w in self._window if w[0] >= cutoff]
            win_reqs = sum(w[1] for w in self._window) + len(texts)
            win_toks = sum(w[2] for w in self._window) + est_toks
            if win_reqs > 100 or win_toks > 30_000:
                raise AssertionError(
                    f"HTTP 429 triggered! window requests={win_reqs}/100, tokens={win_toks}/30000"
                )
            self._window.append((now, len(texts), est_toks))
            self.calls += 1
            self.items_embedded += len(texts)
            vecs = [l2_normalize_vector([0.1] * 1536) for _ in texts]
            await self._limiter.commit_lease(
                lease, actual_tokens=est_toks, actual_cost_usd=Decimal("0.001")
            )
            return EmbeddingResult(
                vectors=vecs,
                provider="gemini",
                model="gemini-embedding-001",
                dimension=1536,
                usage=LLMUsage(input_tokens=est_toks, latency_ms=1),
            )
        except Exception:
            await self._limiter.release_lease(lease)
            raise


async def test_200_job_token_spaced_embedding_completes_without_429(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """200-job embedding run spaces batches within 30k TPM / 100 RPM with zero 429 errors."""
    sim_time = [1000.0]

    def fake_monotonic() -> float:
        return sim_time[0]

    async def fast_sleep(seconds: float) -> None:
        sim_time[0] += seconds

    monkeypatch.setattr("app.llm.rate_limit.time.monotonic", fake_monotonic)
    monkeypatch.setattr("app.llm.rate_limit.asyncio.sleep", fast_sleep)

    settings = get_settings().model_copy(
        update={
            "llm_primary_provider": "gemini",
            "llm_fallback_provider": "",
            "job_embed_batch_size": 20,
            "job_embed_batch_max_tokens": 10_000,
            "job_embed_text_max_chars": 2_500,
            "job_embed_rate_limit_wait_seconds": 90.0,
        }
    )
    limiter = ProviderRateLimiter(
        provider="gemini",
        rpm_limit=100,
        tpm_limit=30_000,
        max_calls_per_run=200,
        daily_budget_usd=Decimal("10.00"),
        budget_store=InMemoryDailyBudgetStore(),
    )
    client = _Strict429QuotaClient(settings, limiter=limiter, clock_fn=fake_monotonic)
    router = LLMRouter(settings, primary=client, fallback=None)

    jobs_200 = [
        _make_job(
            title=f"Software Intern {i}",
            description=("Build Python FastAPI PostgreSQL microservices and tests. " * 35),
        )
        for i in range(200)
    ]
    pairs = [
        (j, build_job_embedding_text(j, max_chars=settings.job_embed_text_max_chars))
        for j in jobs_200
    ]
    assert all(len(txt) <= 2_500 for _, txt in pairs)

    batches = plan_token_spaced_batches(
        pairs,
        max_batch_size=settings.job_embed_batch_size,
        max_batch_tokens=settings.job_embed_batch_max_tokens,
        chars_per_token=settings.llm_chars_per_token_estimate,
    )
    assert len(batches) >= 10
    total_embedded = 0
    for batch in batches:
        out = await embed_job_text_batch(
            [txt for _, txt in batch],
            router=router,
            settings=settings,
        )
        assert len(out.vectors) == len(batch)
        assert out.dimension == 1536
        total_embedded += len(out.vectors)

    assert total_embedded == 200
    assert client.items_embedded == 200
    # Verify minute spacing actually advanced simulated clock cleanly (> 60s elapsed)
    assert sim_time[0] > 1060.0


async def test_48_case_synthetic_deadline_eval_meets_targets() -> None:
    """Offline 48-case synthetic eval reports separate metrics and >=85% accuracy / 0 traps."""
    settings = get_settings()
    report = await evaluate_deadlines(
        SYNTHETIC_JOB_CASES,
        settings=settings,
        live=False,
        max_cost_usd=Decimal("0.25"),
    )
    assert "Overall Exact Accuracy (target >= 85%):** **100.0%** (48/48)" in report
    assert "Deadline Recall:** **100.0%**" in report
    assert "Deadline Precision:** **100.0%**" in report
    assert "False-Deadline Rate (non-null on null/trap):** **0.0%**" in report
    assert "High-Confidence Ambiguity/Trap Violations:** `0`" in report
    assert "Wrongly Expired Jobs:** `0`" in report
    assert "Forbidden/Injected Skill Leaks:** `0`" in report


async def test_literal_deadline_uncertain_eligibility_privacy_and_matching_embeddings() -> None:
    """Verify literal deadline, null eligibility, non-owner privacy & embed parity."""
    today = date(2026, 12, 4)
    posted = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)

    # (a) Non-literal / guessed day or calendar date must be rejected even if evidence matches!
    guessed = verify_and_resolve_deadline(
        existing_deadline=None,
        existing_source="none",
        existing_confidence=None,
        extracted=JobDeadlineExtracted(
            deadline_kind="explicit_date",
            explicit_date_iso="2026-11-20",
            deadline_raw_text="20 November 2026",
            evidence="Application deadline: November 2026.",
            confidence=0.95,
        ),
        title="Backend Intern",
        description_text="Application deadline: November 2026.",
        posted_at=posted,
        today_ist=today,
    )
    assert guessed.deadline is None and guessed.reason == "rejected_raw_deadline_not_literal"

    mismatched_day = verify_and_resolve_deadline(
        existing_deadline=None,
        existing_source="none",
        existing_confidence=None,
        extracted=JobDeadlineExtracted(
            deadline_kind="explicit_date",
            explicit_date_iso="2026-11-20",
            deadline_raw_text="November 2026",
            evidence="Application deadline: November 2026.",
            confidence=0.95,
        ),
        title="Backend Intern",
        description_text="Application deadline: November 2026.",
        posted_at=posted,
        today_ist=today,
    )
    assert (
        mismatched_day.deadline is None
        and mismatched_day.reason == "rejected_raw_deadline_not_literal"
    )

    # (b) Uncertain eligibility stays unset/null and strips generic placeholder strings
    from app.jobs.enrich import _sanitize_eligibility
    from app.schemas.job_enrichment import JobEligibility

    sanitized_elig = _sanitize_eligibility(
        JobEligibility(
            min_grad_year=None,
            max_grad_year=None,
            allowed_degrees=["Any", "all"],
            allowed_branches=["N/A"],
            min_cgpa=None,
            notes="2026 or 2027 grads welcome if available",
        ),
        resolved_deadline=guessed,
        enrichment_mode="llm_verified",
    )
    assert sanitized_elig.get("min_grad_year") is None
    assert sanitized_elig.get("max_grad_year") is None
    assert sanitized_elig.get("min_cgpa") is None
    assert "allowed_degrees" not in sanitized_elig
    assert "allowed_branches" not in sanitized_elig

    # (d) Public job embeddings must NOT require is_owner_dev=True even on production + free tier!
    assert JOB_PUBLIC_PRIVACY_CTX.is_real_user_data is False
    assert JOB_PUBLIC_PRIVACY_CTX.is_owner_dev is False
    prod_free = get_settings().model_copy(
        update={"app_env": "production", "gemini_tier": "free", "llm_primary_provider": "fake"}
    )
    assert_gemini_privacy_allowed(JOB_PUBLIC_PRIVACY_CTX, prod_free)

    # (c) Profile and job embeddings use matching RETRIEVAL_DOCUMENT task_type & unit normalization
    recorded_task_types: list[str] = []

    class _SpyEmbedClient(FakeLLMClient):
        async def embed(
            self,
            *,
            texts: Sequence[str],
            ctx: LLMCallContext,
            task_type: str = "RETRIEVAL_DOCUMENT",
        ) -> EmbeddingResult:
            recorded_task_types.append(task_type)
            return await super().embed(texts=texts, ctx=ctx, task_type=task_type)

    spy_client = _SpyEmbedClient(prod_free)
    router = LLMRouter(prod_free, primary=spy_client, fallback=None)
    prof_out = await generate_profile_embedding(
        "Seniority: student\nSkills: Python, FastAPI",
        router=router,
        privacy_ctx=JOB_PUBLIC_PRIVACY_CTX,
        settings=prod_free,
    )
    job_out = await embed_job_text_batch(
        ["Title: Backend Intern\nSkills: Python, FastAPI"],
        router=router,
        settings=prod_free,
    )
    assert recorded_task_types == [EMBEDDING_TASK_TYPE, EMBEDDING_TASK_TYPE]
    assert prof_out.dim == job_out.dimension == 1536
    assert prof_out.vector is not None
    assert abs(sum(x * x for x in prof_out.vector) - 1.0) < 1e-6
    assert abs(sum(x * x for x in job_out.vectors[0]) - 1.0) < 1e-6

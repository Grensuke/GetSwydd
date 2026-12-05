"""Unit tests for M6 JobEnrichment, deadlines, truncation, comp override, and 200-job spacing."""

from collections.abc import Sequence
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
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
from app.llm.base import (
    EmbeddingResult,
    LLMCallContext,
    LLMRateLimitError,
    LLMResult,
    LLMUsage,
    TModel,
)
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
from app.resume.embedder import PROFILE_EMBEDDING_TASK_TYPE, generate_profile_embedding
from app.resume.normalizer import SkillNormalizer
from app.resume.taxonomy_seed import load_taxonomy_entries
from app.schemas.job_enrichment import JobDeadlineExtracted, JobEnrichment
from app.services.job_enrichment_service import (
    RunTokenBudget,
    RunTokenBudgetExceededError,
    _BudgetedLLMClient,
)
from evals.deadline_eval import (
    build_labeling_row,
    evaluate_deadlines,
    evaluate_set1_false_deadlines,
    load_private_deadline_dataset,
)
from evals.deadline_eval import main as deadline_eval_main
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

    # 2. Ambiguous numeric date 05/12/2026 without format label stays null & flagged for review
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
    assert ambig.deadline is None
    assert ambig.deadline_source == "none"
    assert ambig.review_required is True
    assert ambig.unverified_candidate == "05/12/2026"
    assert ambig.reason == "rejected_ambiguous_numeric_date"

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

    # (c) Asymmetric Gemini embedding task types:
    # RETRIEVAL_QUERY (profile) vs RETRIEVAL_DOCUMENT (job)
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
    assert PROFILE_EMBEDDING_TASK_TYPE == "RETRIEVAL_QUERY"
    assert EMBEDDING_TASK_TYPE == "RETRIEVAL_DOCUMENT"
    assert recorded_task_types == ["RETRIEVAL_QUERY", "RETRIEVAL_DOCUMENT"]
    assert prof_out.dim == job_out.dimension == 1536
    assert prof_out.vector is not None
    assert abs(sum(x * x for x in prof_out.vector) - 1.0) < 1e-6
    assert abs(sum(x * x for x in job_out.vectors[0]) - 1.0) < 1e-6


def test_deadline_evidence_traps_colocation_and_no_confidence_floor() -> None:
    """Reject invoice/non-app/uncolocated dates and preserve weak LLM confidence < 0.80."""
    today = date(2026, 12, 4)
    posted = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)

    # 1. Invoice 'due date' without application context is NOT flagged by scanner or accepted
    invoice_scan = scan_deadline_cues(
        "Accounts Payable Analyst",
        "Validate invoice coding and prioritize invoices by due date and urgency.",
    )
    assert invoice_scan.has_cues is False
    assert invoice_scan.has_strong_anchor is False

    app_due_scan = scan_deadline_cues(
        "Backend Intern",
        "Application due date: 20 December 2026.",
    )
    assert app_due_scan.has_cues is True and app_due_scan.has_strong_anchor is True

    for bad_desc, raw_date, iso_date in [
        ("Invoice due date: 20 December 2026.", "20 December 2026", "2026-12-20"),
        ("Payment due date is January 15, 2027.", "January 15, 2027", "2027-01-15"),
        ("Tight project deadline on December 22, 2026.", "December 22, 2026", "2026-12-22"),
        ("Interview date: December 18, 2026.", "December 18, 2026", "2026-12-18"),
        ("Online test date scheduled for 28 Dec 2026.", "28 Dec 2026", "2026-12-28"),
        ("Expected joining date: 10 January 2027.", "10 January 2027", "2027-01-10"),
        ("Internship period from January 2027 to May 2027.", "January 2027", "2027-01-01"),
        ("Fortune 500 rankings published in June 2026.", "June 2026", "2026-06-01"),
    ]:
        rejected = verify_and_resolve_deadline(
            existing_deadline=None,
            existing_source="none",
            existing_confidence=None,
            extracted=JobDeadlineExtracted(
                deadline_kind="explicit_date",
                explicit_date_iso=iso_date,
                deadline_raw_text=raw_date,
                evidence=bad_desc,
                confidence=0.95,
            ),
            title="Intern",
            description_text=bad_desc,
            posted_at=posted,
            today_ist=today,
        )
        assert rejected.deadline is None, f"Trap should be rejected: {bad_desc}"

    # 2. Evidence and extracted date from different sentences/paragraphs MUST be rejected
    uncolocated = verify_and_resolve_deadline(
        existing_deadline=None,
        existing_source="none",
        existing_confidence=None,
        extracted=JobDeadlineExtracted(
            deadline_kind="explicit_date",
            explicit_date_iso="2026-12-20",
            deadline_raw_text="December 20, 2026",
            evidence="Application deadline will be shared soon.",
            confidence=0.92,
        ),
        title="Backend Intern",
        description_text=(
            "Application deadline will be shared soon.\n\n"
            "Selected candidates begin onboarding on December 20, 2026."
        ),
        posted_at=posted,
        today_ist=today,
    )
    assert (
        uncolocated.deadline is None
        and uncolocated.reason == "rejected_date_evidence_not_colocated"
    )

    # 3. Multi-clause line: interview date clause rejected even alongside real deadline clause
    multi = "Application deadline: 15 December 2026; Interview date: 22 December 2026."
    bad_clause = verify_and_resolve_deadline(
        existing_deadline=None,
        existing_source="none",
        existing_confidence=None,
        extracted=JobDeadlineExtracted(
            deadline_kind="explicit_date",
            explicit_date_iso="2026-12-22",
            deadline_raw_text="22 December 2026",
            evidence=multi,
            confidence=0.95,
        ),
        title="Intern",
        description_text=multi,
        posted_at=posted,
        today_ist=today,
    )
    assert bad_clause.deadline is None

    # 4. Generic 'due date' without application context is never elevated to auto-expiry (>=0.80)
    generic_due = verify_and_resolve_deadline(
        existing_deadline=None,
        existing_source="none",
        existing_confidence=None,
        extracted=JobDeadlineExtracted(
            deadline_kind="explicit_date",
            explicit_date_iso="2026-12-20",
            deadline_raw_text="20 December 2026",
            evidence="Due date: 20 December 2026.",
            confidence=0.95,
        ),
        title="Intern",
        description_text="Due date: 20 December 2026.",
        posted_at=posted,
        today_ist=today,
    )
    assert generic_due.deadline_confidence is not None
    assert generic_due.deadline_confidence < 0.80

    # 5. Weak LLM confidence (0.45) is NOT floored upward to 0.85!
    weak = verify_and_resolve_deadline(
        existing_deadline=None,
        existing_source="none",
        existing_confidence=None,
        extracted=JobDeadlineExtracted(
            deadline_kind="explicit_date",
            explicit_date_iso="2026-12-20",
            deadline_raw_text="20 December 2026",
            evidence="Application deadline: 20 December 2026.",
            confidence=0.45,
        ),
        title="Intern",
        description_text="Application deadline: 20 December 2026.",
        posted_at=posted,
        today_ist=today,
    )
    assert weak.deadline == date(2026, 12, 20)
    assert weak.deadline_confidence is not None
    assert weak.deadline_confidence == pytest.approx(0.45)
    assert weak.deadline_confidence < 0.80


async def test_private_label_validation_negative_only_set1_and_url_exports(
    tmp_path: object,
) -> None:
    """Verify unavailable exclusion, human_verified gate, Set 1 N/A metrics, and URL exports."""
    import json
    from pathlib import Path

    assert isinstance(tmp_path, Path)

    # URL export preserves distinct Lever hostedUrl vs Greenhouse single absolute_url
    lever_job = _make_job(title="Lever Intern")
    lever_job.apply_url = "https://jobs.lever.co/paytm/123/apply"
    lever_job.raw_json = {
        "applyUrl": "https://jobs.lever.co/paytm/123/apply",
        "hostedUrl": "https://jobs.lever.co/paytm/123",
    }
    lever_job.is_active = True
    lever_row = build_labeling_row(lever_job, "lever:paytm")
    assert lever_row["apply_url"] == "https://jobs.lever.co/paytm/123/apply"
    assert lever_row["original_listing_url"] == "https://jobs.lever.co/paytm/123"
    assert lever_row["url_status"] == "distinct_listing_url_available"
    assert lever_row["job_status"] == "active"
    assert lever_row["page_status"] == "not_checked"
    assert lever_row["human_verified"] is False
    assert "note" not in lever_row and lever_row["notes"] == ""

    # Inactive DB job must NOT infer page_status="page_unavailable"; unchecked stays "not_checked"
    gh_job = _make_job(title="Greenhouse Intern")
    gh_job.apply_url = "https://job-boards.greenhouse.io/zscaler/jobs/999"
    gh_job.raw_json = {"absolute_url": "https://job-boards.greenhouse.io/zscaler/jobs/999"}
    gh_job.is_active = False
    gh_row = build_labeling_row(gh_job, "greenhouse:zscaler")
    assert gh_row["apply_url"] == "https://job-boards.greenhouse.io/zscaler/jobs/999"
    assert gh_row["original_listing_url"] is None
    assert gh_row["url_status"] == "unavailable_no_distinct_listing_url"
    assert gh_row["job_status"] == "inactive"
    assert gh_row["page_status"] == "not_checked"

    # Manually recorded page_status is preserved regardless of job.is_active
    preserved_inactive = build_labeling_row(
        gh_job,
        "greenhouse:zscaler",
        existing_page_status="available",
    )
    assert preserved_inactive["job_status"] == "inactive"
    assert preserved_inactive["page_status"] == "available"

    preserved_active_unavail = build_labeling_row(
        lever_job,
        "lever:paytm",
        existing_page_status="page_unavailable",
    )
    assert preserved_active_unavail["job_status"] == "active"
    assert preserved_active_unavail["page_status"] == "page_unavailable"

    # Unverified label refusal, unchecked status non-exclusion, and active/inactive combinations
    labels_file = tmp_path / "deadline_labels.json"
    sample_payload = [
        {
            "case_id": "inactive-but-accessible-1",
            "source_name": "greenhouse:stripe",
            "title": "Engineer",
            "company": "Stripe",
            "location_raw": "Bengaluru",
            "description_text": "Python and SQL.",
            "expected_deadline": None,
            "must_be_low_confidence": False,
            "job_status": "inactive",
            "page_status": "available",
            "human_verified": False,
            "notes": "",
        },
        {
            "case_id": "unchecked-status-2",
            "source_name": "lever:paytm",
            "title": "Analyst",
            "company": "Paytm",
            "location_raw": "Noida",
            "description_text": "SQL and Excel.",
            "expected_deadline": None,
            "must_be_low_confidence": False,
            "job_status": "inactive",
            "page_status": "not_checked",
            "human_verified": True,
            "notes": "",
        },
        {
            "case_id": "unknown-status-3",
            "source_name": "lever:meesho",
            "title": "Developer",
            "company": "Meesho",
            "location_raw": "Bengaluru",
            "description_text": "Java and Spring Boot.",
            "expected_deadline": None,
            "must_be_low_confidence": False,
            "job_status": "active",
            "page_status": "unknown",
            "human_verified": True,
            "notes": "",
        },
        {
            "case_id": "active-but-unavailable-4",
            "source_name": "greenhouse:coinbase",
            "title": "Support",
            "company": "Coinbase",
            "location_raw": "Remote",
            "description_text": "Support role.",
            "expected_deadline": None,
            "must_be_low_confidence": False,
            "job_status": "active",
            "page_status": "page_unavailable",
            "human_verified": False,
            "notes": "Sorry not found",
        },
    ]
    labels_file.write_text(json.dumps(sample_payload), encoding="utf-8")
    with pytest.raises(ValueError, match="unverified private label"):
        load_private_deadline_dataset(tmp_path, require_verified=True)

    # Verify inactive+available, not_checked, and unknown stay included; active+unavailable excluded
    sample_payload[0]["human_verified"] = True
    labels_file.write_text(json.dumps(sample_payload), encoding="utf-8")
    ds = load_private_deadline_dataset(tmp_path, require_verified=True)
    assert [c.case_id for c in ds.cases] == [
        "inactive-but-accessible-1",
        "unchecked-status-2",
        "unknown-status-3",
    ]
    assert ds.excluded_unavailable == 1

    # Negative-only Set 1 report uses N/A Precision/Recall & omits 85% target
    settings = get_settings()
    set1_report = await evaluate_set1_false_deadlines(
        ds.cases,
        excluded_unavailable=ds.excluded_unavailable,
        settings=settings,
        live=False,
        max_cost_usd=Decimal("0.25"),
    )
    assert "Evaluated Cases: **3** | Excluded (`page_unavailable`): **1**" in set1_report
    assert "**Deadline Precision:** **N/A**" in set1_report
    assert "**Deadline Recall:** **N/A**" in set1_report
    assert "False Deadlines:** `0`" in set1_report
    assert "target >= 85%" not in set1_report

    # Prevent implicit private/synthetic combination
    with pytest.raises(ValueError, match="Do not combine private Set 1 labels"):
        deadline_eval_main(["--mode", "fake", "--include-private"])

    # Set 2 dataset loading requires human_verified=True & computes real precision/recall metrics
    set2_file = tmp_path / "deadline_set2_labels.json"
    set2_payload: list[dict[str, Any]] = [
        {
            "case_id": "set2-pos-1",
            "source_name": "adzuna_in",
            "title": "Software Engineer",
            "company": "Telstra",
            "location_raw": "Bengaluru",
            "description_text": "Python and SQL.\nClosing Date: 30 Dec 2026 11:59pm.",
            "expected_deadline": "2026-12-30",
            "must_be_low_confidence": False,
            "job_status": "active",
            "page_status": "ok",
            "human_verified": False,
            "notes": "",
        },
        {
            "case_id": "set2-trap-2",
            "source_name": "adzuna_in",
            "title": "Developer",
            "company": "Husqvarna",
            "location_raw": "Bengaluru",
            "description_text": "Last date to apply: We are continuously accepting applications.",
            "expected_deadline": None,
            "must_be_low_confidence": True,
            "job_status": "active",
            "page_status": "ok",
            "human_verified": True,
            "notes": "",
        },
    ]
    set2_file.write_text(json.dumps(set2_payload), encoding="utf-8")
    with pytest.raises(ValueError, match="unverified private label"):
        load_private_deadline_dataset(
            tmp_path,
            labels_filename="deadline_set2_labels.json",
            require_verified=True,
        )

    set2_payload[0]["human_verified"] = True
    set2_file.write_text(json.dumps(set2_payload), encoding="utf-8")
    ds2 = load_private_deadline_dataset(
        tmp_path,
        labels_filename="deadline_set2_labels.json",
        require_verified=True,
    )
    assert [c.case_id for c in ds2.cases] == ["set2-pos-1", "set2-trap-2"]
    set2_report = await evaluate_deadlines(
        ds2.cases,
        settings=settings,
        live=False,
        max_cost_usd=Decimal("0.25"),
    )
    assert "Deadline Recall:** **100.0%** (1/1)" in set2_report
    assert "Deadline Precision:** **100.0%** (1/1)" in set2_report
    assert "False-Deadline Rate (non-null on null/trap):** **0.0%** (0/1)" in set2_report


async def test_run_token_budget_reservations_concurrency_and_fallback() -> None:
    """Verify upfront reservation, reconciliation, failure release, concurrency & fallback caps."""
    import asyncio

    settings = get_settings().model_copy(update={"llm_primary_provider": "fake"})

    # 1. Pre-call reservation blocks start when est > remaining & reconciles on completion
    budget = RunTokenBudget(max_tokens=3_000)
    r1 = await budget.reserve(2_000)
    with pytest.raises(RunTokenBudgetExceededError):
        await budget.reserve(1_500)  # 2000 reserved + 1500 needed > 3000 (cannot start!)
    await budget.settle(r1, actual_tokens=900)
    used, reserved, remaining = await budget.snapshot()
    assert (used, reserved, remaining) == (900, 0, 2_100)

    # Failed call releases reservation cleanly
    r2 = await budget.reserve(2_000)
    await budget.release(r2)
    assert await budget.snapshot() == (900, 0, 2_100)

    # 2. Concurrent workers respect reservations atomically without overshooting
    concurrent_budget = RunTokenBudget(max_tokens=4_000)
    started_calls = 0

    class _SlowFake(FakeLLMClient):
        async def extract_structured(
            self,
            *,
            system_prompt: str,
            user_content: str,
            schema: type[TModel],
            ctx: LLMCallContext,
            model_override: str | None = None,
        ) -> LLMResult[TModel]:
            nonlocal started_calls
            started_calls += 1
            await asyncio.sleep(0.02)
            return await super().extract_structured(
                system_prompt=system_prompt,
                user_content=user_content,
                schema=schema,
                ctx=ctx,
                model_override=model_override,
            )

    wrapped = _BudgetedLLMClient(_SlowFake(settings), budget=concurrent_budget, chars_per_token=3.5)
    ctx = LLMCallContext(
        purpose="job_enrich",
        prompt_version="job_enrich_v1",
        privacy_ctx=JOB_PUBLIC_PRIVACY_CTX,
        max_output_tokens=1_800,
        estimated_reasoning_tokens=500,
    )
    outcomes = await asyncio.gather(
        wrapped.extract_structured(
            system_prompt="sys", user_content="user1", schema=JobEnrichment, ctx=ctx
        ),
        wrapped.extract_structured(
            system_prompt="sys", user_content="user2", schema=JobEnrichment, ctx=ctx
        ),
        return_exceptions=True,
    )
    assert started_calls == 1
    assert sum(1 for o in outcomes if isinstance(o, RunTokenBudgetExceededError)) == 1

    # 3. Primary failure -> fallback reserves & is prevented when fallback est > remaining
    class _FailingPrimary(FakeLLMClient):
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

    fallback_budget = RunTokenBudget(max_tokens=1_500)
    bp = _BudgetedLLMClient(_FailingPrimary(settings), budget=fallback_budget, chars_per_token=3.5)
    bf = _BudgetedLLMClient(FakeLLMClient(settings), budget=fallback_budget, chars_per_token=3.5)
    router = LLMRouter(settings, primary=bp, fallback=bf)
    # Needed ~2,300 > 1,500 -> refused BEFORE primary even executes
    with pytest.raises(RunTokenBudgetExceededError):
        await router.extract_structured(
            system_prompt="sys", user_content="user", schema=JobEnrichment, ctx=ctx
        )

    # With headroom=2,600 (primary est ~2,310): primary releases on failure, fallback runs
    ok_budget = RunTokenBudget(max_tokens=2_600)
    bp2 = _BudgetedLLMClient(_FailingPrimary(settings), budget=ok_budget, chars_per_token=3.5)
    bf2 = _BudgetedLLMClient(FakeLLMClient(settings), budget=ok_budget, chars_per_token=3.5)
    router2 = LLMRouter(settings, primary=bp2, fallback=bf2)
    fb_res = await router2.extract_structured(
        system_prompt="sys", user_content="user", schema=JobEnrichment, ctx=ctx
    )
    assert fb_res.usage.input_tokens + fb_res.usage.output_tokens > 0
    assert ok_budget.reserved_tokens == 0 and ok_budget.used_tokens > 0


def test_git_privacy_ignores_private_eval_labels() -> None:
    """Ensure .gitignore excludes data/private/ and private labels are untracked."""
    from pathlib import Path

    repo_root = Path(__file__).resolve().parents[3]
    gitignore = (repo_root / ".gitignore").read_text(encoding="utf-8")
    assert "data/private/" in gitignore


def test_set2_deadline_regression_fixes_and_set1_safeguards() -> None:
    """Verify HSBC traps, chronology preservation, UTC->IST rollover, ambiguous numeric & Set 1."""
    from app.jobs.enrich import _sanitize_eligibility

    today = date(2026, 12, 5)
    posted_dec = datetime(2026, 12, 4, 12, 44, tzinfo=UTC)

    # 1. Empty Closing Date: headers must not capture subsequent Date: fields (HSBC traps)
    hsbc_texts = (
        "Location: Bangalore, KA, IN, 560103 Brand: HSBC Area of Interest: "
        "Closing Date: Hybrid Worker Date: 18 Nov 2026 Job description Some careers...",
        "Fullstack developer- Python Location: Bangalore, KA, IN, 560103 Brand: HSBC "
        "Area of Interest: Closing Date: Hybrid Worker Date: 27 Nov 2026 Job description...",
        "Closing Date: N/A Posted Date: 18 Nov 2026. Apply online.",
        "Application Deadline: Hybrid Worker 18 Nov 2026",
    )
    for raw_text, dt_str, dt_iso in zip(
        hsbc_texts,
        ("18 Nov 2026", "27 Nov 2026", "18 Nov 2026", "18 Nov 2026"),
        ("2026-11-18", "2026-11-27", "2026-11-18", "2026-11-18"),
        strict=True,
    ):
        rejected = verify_and_resolve_deadline(
            existing_deadline=None,
            existing_source="none",
            existing_confidence=None,
            extracted=JobDeadlineExtracted(
                deadline_kind="explicit_date",
                explicit_date_iso=dt_iso,
                deadline_raw_text=dt_str,
                evidence=raw_text[:200],
                confidence=0.95,
            ),
            title="Role",
            description_text=raw_text,
            posted_at=posted_dec,
            today_ist=today,
        )
        assert rejected.deadline is None
        assert rejected.deadline_source == "none"
        assert rejected.deadline_confidence is None

    # 2. posted_at chronology: preserve explicit deadlines older than aggregator posted_at
    marsh_desc = (
        "Designation : Manager - Global Sourcing (D2) Location : Pune "
        "Last date to apply : 27th Oct 2026 We will count on you."
    )
    marsh_res = verify_and_resolve_deadline(
        existing_deadline=None,
        existing_source="none",
        existing_confidence=None,
        extracted=JobDeadlineExtracted(
            deadline_kind="explicit_date",
            explicit_date_iso="2026-10-27",
            deadline_raw_text="27th Oct 2026",
            evidence="Last date to apply : 27th Oct 2026",
            confidence=0.95,
        ),
        title="Manager - Global Sourcing",
        description_text=marsh_desc,
        posted_at=datetime(2026, 12, 3, 22, 28, tzinfo=UTC),
        today_ist=today,
    )
    assert marsh_res.deadline == date(2026, 10, 27)
    assert marsh_res.deadline_source == "llm_extracted"
    assert marsh_res.chronology_anomaly is True
    assert marsh_res.review_required is True
    assert marsh_res.evidence == "Last date to apply : 27th Oct 2026"
    marsh_elig = _sanitize_eligibility(
        None, resolved_deadline=marsh_res, enrichment_mode="llm_verified"
    )
    assert marsh_elig["chronology_anomaly"] is True
    assert marsh_elig["deadline_review_required"] is True

    nexus_desc = (
        "Job Title: Frontend Developer Application Deadline: 2 March 2026 "
        "About the Opportunity Job Nexus India is hiring."
    )
    nexus_res = verify_and_resolve_deadline(
        existing_deadline=None,
        existing_source="none",
        existing_confidence=None,
        extracted=JobDeadlineExtracted(
            deadline_kind="explicit_date",
            explicit_date_iso="2026-03-02",
            deadline_raw_text="2 March 2026",
            evidence="Application Deadline: 2 March 2026",
            confidence=0.95,
        ),
        title="Frontend Developer",
        description_text=nexus_desc,
        posted_at=datetime(2026, 11, 12, 9, 29, tzinfo=UTC),
        today_ist=today,
    )
    assert nexus_res.deadline == date(2026, 3, 2)
    assert nexus_res.chronology_anomaly is True
    assert nexus_res.review_required is True

    # Never infer deadline from posted_at alone
    no_dl = verify_and_resolve_deadline(
        existing_deadline=None,
        existing_source="none",
        existing_confidence=None,
        extracted=JobDeadlineExtracted(deadline_kind="none", confidence=0.0),
        title="Frontend Developer",
        description_text="Great engineering team working with React.",
        posted_at=datetime(2026, 12, 3, 22, 28, tzinfo=UTC),
        today_ist=today,
    )
    assert no_dl.deadline is None

    # 3. UTC-to-IST rollover and explicit (MM/DD/YYYY) recognition (World Bank + boundaries)
    wb_desc = (
        "Investment Officer Location: Mumbai,India "
        "Closing Date: 12/17/2026 (MM/DD/YYYY) at 11:59pm UTC "
        "Description At the International Finance Corporation..."
    )
    for model_iso in ("2026-12-17", "2026-12-18"):
        wb_res = verify_and_resolve_deadline(
            existing_deadline=None,
            existing_source="none",
            existing_confidence=None,
            extracted=JobDeadlineExtracted(
                deadline_kind="explicit_date",
                explicit_date_iso=model_iso,
                deadline_raw_text="12/17/2026",
                evidence="Closing Date: 12/17/2026 (MM/DD/YYYY) at 11:59pm UTC",
                confidence=0.92,
            ),
            title="Investment Officer",
            description_text=wb_desc,
            posted_at=posted_dec,
            today_ist=today,
        )
        assert wb_res.deadline == date(2026, 12, 18)
        assert wb_res.deadline_confidence is not None and wb_res.deadline_confidence >= 0.85
        assert wb_res.reason == "explicit_verified_high_conf"

    year_end_desc = "Application deadline: December 31, 2026 at 11:59pm UTC."
    year_end_res = verify_and_resolve_deadline(
        existing_deadline=None,
        existing_source="none",
        existing_confidence=None,
        extracted=JobDeadlineExtracted(
            deadline_kind="explicit_date",
            explicit_date_iso="2026-12-31",
            deadline_raw_text="December 31, 2026",
            evidence=year_end_desc,
            confidence=0.90,
        ),
        title="Analyst",
        description_text=year_end_desc,
        posted_at=posted_dec,
        today_ist=today,
    )
    assert year_end_res.deadline == date(2027, 1, 1)

    same_day_desc = "Closing Date: 17 Dec 2026 at 18:00 UTC."
    same_day_res = verify_and_resolve_deadline(
        existing_deadline=None,
        existing_source="none",
        existing_confidence=None,
        extracted=JobDeadlineExtracted(
            deadline_kind="explicit_date",
            explicit_date_iso="2026-12-17",
            deadline_raw_text="17 Dec 2026",
            evidence=same_day_desc,
            confidence=0.90,
        ),
        title="Analyst",
        description_text=same_day_desc,
        posted_at=posted_dec,
        today_ist=today,
    )
    assert same_day_res.deadline == date(2026, 12, 17)

    # 4. Ambiguous numeric date without format label (Cisco 12/08/2026): stay null & review-flagged
    cisco_desc = (
        "The application window is expected to close on: 12/08/2026\n"
        "Job posting may be removed earlier if filled."
    )
    cisco_res = verify_and_resolve_deadline(
        existing_deadline=None,
        existing_source="none",
        existing_confidence=None,
        extracted=JobDeadlineExtracted(
            deadline_kind="explicit_date",
            explicit_date_iso="2026-12-08",
            deadline_raw_text="12/08/2026",
            evidence="The application window is expected to close on: 12/08/2026",
            confidence=0.65,
        ),
        title="Software Engineer",
        description_text=cisco_desc,
        posted_at=posted_dec,
        today_ist=today,
    )
    assert cisco_res.deadline is None
    assert cisco_res.deadline_source == "none"
    assert cisco_res.review_required is True
    assert cisco_res.unverified_candidate == "12/08/2026"
    cisco_elig = _sanitize_eligibility(
        None, resolved_deadline=cisco_res, enrichment_mode="llm_verified"
    )
    assert cisco_elig["deadline_review_required"] is True
    assert cisco_elig["unverified_deadline_candidate"] == "12/08/2026"

    # 5. Existing Set 1 false-deadline safeguards remain intact
    for set1_trap in (
        "Process invoices due by 20 December 2026 accurately.",
        "Available from 15 Jan 2027 in our Bengaluru office.",
        "Featured in Fortune 500 report published in Dec 2026.",
    ):
        assert scan_deadline_cues("Finance Analyst", set1_trap).has_cues is False

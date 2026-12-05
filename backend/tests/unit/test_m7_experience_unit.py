"""Unit tests for Task 1.1 deterministic experience guard, seniority signals, and backfill."""

from datetime import UTC, date, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from app.core.config import get_settings
from app.db.models.job import Job
from app.db.models.profile import Skill
from app.jobs.deadlines import scan_deadline_cues
from app.jobs.enrich import enrich_single_job, should_call_llm_for_job
from app.jobs.experience import (
    enrichment_priority_bucket,
    extract_experience_requirements,
    is_hard_excluded_experience,
)
from app.jobs.normalize import should_drop_by_seniority
from app.llm.fake_client import FakeLLMClient
from app.llm.router import LLMRouter
from app.resume.normalizer import SkillNormalizer
from app.services.job_enrichment_service import _partition_and_prioritize_pending_jobs


def _make_job(
    *,
    title: str,
    description: str,
    opportunity_type: str = "job",
    posted_at: datetime | None = None,
) -> Job:
    now = datetime(2026, 12, 5, 10, 0, tzinfo=UTC)
    return Job(
        id=uuid4(),
        source_id=uuid4(),
        external_id=str(uuid4()),
        canonical_key=str(uuid4()),
        title=title,
        company="TestCorp",
        location="Bengaluru",
        location_raw="Bengaluru, India",
        country="India",
        is_remote=False,
        opportunity_type=opportunity_type,
        description_text=description,
        description_truncated=False,
        apply_url="https://example.com/jobs/1",
        posted_at=posted_at or now,
        first_seen_at=now,
        last_seen_at=now,
        deadline=None,
        deadline_source="none",
        deadline_confidence=None,
        required_skills=[],
        preferred_skills=[],
        eligibility_json={},
        raw_json={},
        content_hash="abc123",
    )


def test_real_ats_experience_patterns_and_title_signals() -> None:
    """Verify Rubrik 2+, Paytm 2-4, Elastic 3+ yrs, Zscaler Manager 8-9, non-intern associate."""
    rubrik = extract_experience_requirements(
        "Software Engineer - Systems",
        "- Minimum Qualifications:\n- 2+ years of software engineering experience with Go or C++.",
    )
    assert rubrik.min_experience_years == 2
    assert rubrik.max_experience_years is None
    assert is_hard_excluded_experience("job", rubrik) is False
    assert enrichment_priority_bucket("job", rubrik) == 2

    paytm = extract_experience_requirements(
        "Backend Engineer",
        "Requirements:\n- 2-4 years of relevant experience building REST APIs.",
    )
    assert paytm.min_experience_years == 2
    assert paytm.max_experience_years == 4
    assert is_hard_excluded_experience("job", paytm) is False
    assert enrichment_priority_bucket("job", paytm) == 2

    elastic = extract_experience_requirements(
        "Associate, Marketing Operations",
        "Proven marketing automation experience (3+ yrs).\n3+ yrs of CRM experience required.",
    )
    assert elastic.min_experience_years == 3
    assert is_hard_excluded_experience("job", elastic) is True
    assert elastic.has_seniority_associate is True

    zscaler = extract_experience_requirements(
        "Manager, Cloud Operations",
        "Requires 8-9 years of experience leading cloud infrastructure teams.",
    )
    assert zscaler.min_experience_years == 8
    assert zscaler.max_experience_years == 9
    assert zscaler.has_seniority_manager is True
    assert zscaler.seniority_signals() == ["manager"]
    assert is_hard_excluded_experience("job", zscaler) is True

    # Seniority review terms must NOT blind-drop bare "Manager" / "Associate" at ingest
    assert should_drop_by_seniority("Manager, Cloud Operations") is False
    assert should_drop_by_seniority("Associate Product Manager") is False
    assert should_drop_by_seniority("Customer Support Associate") is False

    # Internships containing "Associate" do NOT carry a non-intern associate penalty signal
    intern_assoc = extract_experience_requirements(
        "Associate Software Development Engineer (SDE) Intern",
        "0-1 years of experience with Python.",
        opportunity_type="internship",
    )
    assert intern_assoc.has_seniority_associate is False
    assert intern_assoc.min_experience_years == 0
    assert intern_assoc.has_fresher_cue is True
    assert enrichment_priority_bucket("internship", intern_assoc) == 0


def test_experience_context_rejects_business_history_and_isolates_preferred() -> None:
    """Company tenure/history is ignored; preferred experience never triggers hard exclusion."""
    biz = extract_experience_requirements(
        "Junior Developer",
        (
            "About Us: Acme has 10+ years in business serving banking clients globally.\n"
            "With minimum 5+ years of history in cloud tooling and a 4-year B.Tech degree.\n"
            "Required skills: Python, FastAPI."
        ),
    )
    assert biz.min_experience_years is None
    assert biz.preferred_experience_years is None
    assert is_hard_excluded_experience("job", biz) is False

    pref_inline = extract_experience_requirements(
        "Graduate Backend Engineer",
        "Fresh graduates welcome.\n3+ years preferred in distributed systems.",
    )
    assert pref_inline.min_experience_years is None
    assert pref_inline.preferred_experience_years == 3
    assert is_hard_excluded_experience("job", pref_inline) is False
    assert enrichment_priority_bucket("job", pref_inline) == 1

    pref_section = extract_experience_requirements(
        "SDE-1",
        (
            "Minimum Qualifications:\n"
            "- Minimum 1 year of software development experience.\n"
            "Preferred Qualifications:\n"
            "- 4+ years of experience with Kubernetes and Kafka."
        ),
    )
    assert pref_section.min_experience_years == 1
    assert pref_section.preferred_experience_years == 4
    assert is_hard_excluded_experience("job", pref_section) is False
    assert enrichment_priority_bucket("job", pref_section) == 1


@pytest.mark.asyncio
async def test_hard_excluded_experience_skips_llm_and_backfill_prioritizes_correctly() -> None:
    """Jobs >=3yr skip LLM with 0 tokens; backfill orders intern -> <=1yr -> 2yr -> rest."""
    settings = get_settings().model_copy(
        update={"llm_primary_provider": "fake", "llm_fallback_provider": ""}
    )
    taxonomy = [Skill(canonical_name="Python", category="language", aliases=[])]
    router = LLMRouter(settings, primary=FakeLLMClient(settings))
    normalizer = SkillNormalizer(taxonomy)

    senior_exp_job = _make_job(
        title="Platform Security Engineer",
        description=(
            "Requires 3+ yrs of experience in cloud security.\n"
            "Application deadline: 20 December 2026.\nSkills: Python."
        ),
    )
    dl_scan = scan_deadline_cues(senior_exp_job.title, senior_exp_job.description_text)
    assert (
        should_call_llm_for_job(
            senior_exp_job, det_required=["Python"], det_preferred=[], deadline_scan=dl_scan
        )
        is False
    )

    outcome = await enrich_single_job(
        senior_exp_job,
        taxonomy=taxonomy,
        normalizer=normalizer,
        router=router,
        settings=settings,
        today_ist=date(2026, 12, 5),
    )
    assert outcome.llm_called is False
    assert outcome.tokens_used == 0
    assert outcome.eligibility_json.get("enrichment_mode") == "deterministic_exp_excluded"
    assert outcome.eligibility_json.get("min_experience_years") == 3

    intern_j = SimpleNamespace(
        id="intern",
        title="Software Engineer Intern",
        description_text="Summer internship in backend Python.",
        opportunity_type="internship",
        posted_at=datetime(2026, 12, 1, tzinfo=UTC),
        first_seen_at=datetime(2026, 12, 1, tzinfo=UTC),
    )
    one_yr_j = SimpleNamespace(
        id="1yr",
        title="Backend Engineer",
        description_text="Minimum 1 year of experience with APIs.",
        opportunity_type="job",
        posted_at=datetime(2026, 12, 2, tzinfo=UTC),
        first_seen_at=datetime(2026, 12, 2, tzinfo=UTC),
    )
    two_yr_j = SimpleNamespace(
        id="2yr",
        title="Systems Engineer",
        description_text="Requires 2-4 years of relevant experience.",
        opportunity_type="job",
        posted_at=datetime(2026, 12, 4, tzinfo=UTC),
        first_seen_at=datetime(2026, 12, 4, tzinfo=UTC),
    )
    unstated_j = SimpleNamespace(
        id="rest",
        title="Software Engineer",
        description_text="Build microservices.",
        opportunity_type="job",
        posted_at=datetime(2026, 12, 5, tzinfo=UTC),
        first_seen_at=datetime(2026, 12, 5, tzinfo=UTC),
    )
    excluded_j = SimpleNamespace(
        id="3yr",
        title="Cloud Engineer",
        description_text="3+ years of experience required.",
        opportunity_type="job",
        posted_at=datetime(2026, 12, 5, tzinfo=UTC),
        first_seen_at=datetime(2026, 12, 5, tzinfo=UTC),
    )

    excluded, prioritized = _partition_and_prioritize_pending_jobs(
        [excluded_j, unstated_j, two_yr_j, one_yr_j, intern_j],
        single_job_mode=False,
    )
    assert [j.id for j in excluded] == ["3yr"]
    assert [j.id for j in prioritized] == ["intern", "1yr", "2yr", "rest"]

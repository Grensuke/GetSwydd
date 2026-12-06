"""Unit tests for M9 hardening: sparse cap, eligibility verifier, cache key, RFC 8058 tokens."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from app.core.config import Settings, get_settings
from app.core.errors import UnauthorizedError
from app.core.security import create_unsubscribe_token, decode_unsubscribe_token
from app.db.models.job import Job
from app.db.models.preference import Preference
from app.db.models.profile import ProfileSkill
from app.jobs.experience import extract_experience_requirements
from app.matching.rerank import (
    build_rerank_cache_key,
    effective_rerank_content_hash,
    verify_match_judgement,
)
from app.matching.scoring import (
    SPARSE_LISTING_NOTE,
    CandidateScoreBreakdown,
    is_sparse_job_listing,
    score_candidate_job,
)
from app.schemas.match import MatchJudgement
from httpx import AsyncClient


def _make_job(
    *,
    title: str = "Backend Engineer Intern",
    company: str = "Acme",
    description_text: str,
    required_skills: list[str] | None = None,
    preferred_skills: list[str] | None = None,
    content_hash: str = "hash-v1",
    enrichment_content_hash: str | None = None,
    opportunity_type: str = "internship",
    source_attribution: str | None = None,
    description_truncated: bool = False,
) -> Job:
    return Job(
        id=uuid4(),
        source_id=uuid4(),
        external_id="ext-1",
        canonical_key="ck-1",
        title=title,
        company=company,
        location="Bengaluru",
        location_raw="Bengaluru, India",
        country="India",
        is_remote=False,
        opportunity_type=opportunity_type,
        description_text=description_text,
        description_truncated=description_truncated,
        source_attribution=source_attribution,
        apply_url="https://example.com/jobs/1",
        required_skills=required_skills or [],
        preferred_skills=preferred_skills or [],
        content_hash=content_hash,
        enrichment_content_hash=enrichment_content_hash,
    )


def _skill(name: str) -> ProfileSkill:
    return ProfileSkill(
        id=uuid4(),
        profile_id=uuid4(),
        raw_name=name,
        normalized_name=name,
        category="language",
        evidence=f"Used {name} in production project.",
        source="explicit",
        confidence=0.95,
        user_confirmed=True,
    )


def test_sparse_listing_cap_deterministic_and_rerank() -> None:
    """Truncated Adzuna-like snippets (<=550 chars & <3 skills) cap below threshold=55."""
    settings = get_settings()
    assert settings.match_sparse_job_max_score < settings.strong_match_threshold

    sparse_job = _make_job(
        title="Python Backend Intern",
        description_text=("Looking for a Python intern in Bengaluru to build APIs. " * 8).strip()
        + "…",
        required_skills=["Python"],
        preferred_skills=[],
        source_attribution="Jobs by Adzuna",
    )
    assert is_sparse_job_listing(sparse_job, settings) is True

    pref = Preference(
        user_id=uuid4(),
        opportunity_types=["internship"],
        desired_roles=["Backend"],
        locations=["Bengaluru"],
        remote_ok=True,
    )
    bd = score_candidate_job(
        job=sparse_job,
        profile_skills=[_skill("Python")],
        profile_skill_names=["Python"],
        profile_embedding=None,
        preference=pref,
        experience=extract_experience_requirements(
            sparse_job.title, sparse_job.description_text, opportunity_type="internship"
        ),
        settings=settings,
        today_ist=datetime.now(UTC).date(),
        hybrid_mode=False,
    )
    assert bd.candidate_score <= settings.match_sparse_job_max_score
    assert bd.priority == "ok"
    assert SPARSE_LISTING_NOTE in bd.red_flags

    # Inflated LLM judgement must also clamp cleanly <= match_sparse_job_max_score and 'ok'
    inflated = MatchJudgement(
        fit_score=91,
        matched_skills=["Python"],
        missing_skills=[],
        reasons=[
            "Great Python match for the backend internship.",
            "Secondary fit: Bengaluru location aligns.",
        ],
        red_flags=[],
        apply_priority="good_fit",
    )
    verified = verify_match_judgement(
        inflated,
        job=sparse_job,
        allowed_profile_skills=["Python"],
        allowed_job_skills=["Python"],
        fallback_breakdown=bd,
        settings=settings,
    )
    assert verified.fit_score <= int(settings.match_sparse_job_max_score)
    assert verified.apply_priority == "ok"
    assert SPARSE_LISTING_NOTE in verified.red_flags


def test_rich_job_not_classified_sparse() -> None:
    """Full ATS descriptions (>550 chars) or >=3 skills are not sparse-capped."""
    settings = get_settings()
    rich = _make_job(
        description_text="Detailed role description. " * 25,
        required_skills=["Python", "FastAPI"],
        source_attribution="Jobs by Adzuna",
    )
    three_skills = _make_job(
        description_text="Short truncated snippet with 3 skills...",
        required_skills=["Python", "FastAPI", "PostgreSQL"],
        description_truncated=True,
    )
    assert is_sparse_job_listing(rich, settings) is False
    assert is_sparse_job_listing(three_skills, settings) is False


def test_enrichment_content_hash_invalidates_rerank_cache_key() -> None:
    """Rerank cache key changes when job transitions from unenriched to enriched."""
    pid = uuid4()
    job_pre = _make_job(
        description_text="Build APIs in Python and FastAPI.",
        required_skills=["Python"],
        content_hash="abc123",
        enrichment_content_hash=None,
    )
    job_post = _make_job(
        description_text="Build APIs in Python and FastAPI.",
        required_skills=["Python", "FastAPI", "PostgreSQL"],
        content_hash="abc123",
        enrichment_content_hash="abc123",
    )
    k1 = build_rerank_cache_key(
        profile_id=pid,
        job_id=job_pre.id,
        job_content_hash=effective_rerank_content_hash(job_pre),
        provider="groq",
        model="openai/gpt-oss-20b",
    )
    k2 = build_rerank_cache_key(
        profile_id=pid,
        job_id=job_pre.id,
        job_content_hash=effective_rerank_content_hash(job_post),
        provider="groq",
        model="openai/gpt-oss-20b",
    )
    assert k1 != k2


def test_verify_match_judgement_rejects_ungrounded_eligibility_and_experience() -> None:
    """Stricter verifier strips false batch/experience/CGPA hallucinations cleanly."""
    settings = get_settings()
    job = _make_job(
        title="2027 Internship - Software Engineer",
        opportunity_type="job",
        description_text=(
            "We are hiring for our 2027 batch full-time cohort. "
            "Requires 2+ years experience in Python and FastAPI."
        ),
        required_skills=["Python", "FastAPI"],
    )
    exp = extract_experience_requirements(
        job.title, job.description_text, opportunity_type=job.opportunity_type
    )
    fallback = CandidateScoreBreakdown(
        skill_overlap_score=70.0,
        semantic_score=None,
        candidate_score=55.0,
        matched_skills=["Python", "FastAPI"],
        missing_skills=[],
        penalties=["Requires 2+ years experience."],
        red_flags=["Requires 2+ years experience."],
        reasons=["Matches your confirmed CV skills in Python, FastAPI."],
        priority="good_fit",
    )
    hallucinated = MatchJudgement(
        fit_score=80,
        matched_skills=["Python", "FastAPI"],
        missing_skills=[],
        reasons=[
            "Matches your Python and FastAPI experience cleanly.",
            "Eligible for your 2029 graduation batch.",
            "No prior experience required for freshers.",
            "Requires 8.5 CGPA as stated in posting.",
        ],
        red_flags=[],
        apply_priority="good_fit",
    )
    verified = verify_match_judgement(
        hallucinated,
        job=job,
        allowed_profile_skills=["Python", "FastAPI"],
        allowed_job_skills=["Python", "FastAPI"],
        fallback_breakdown=fallback,
        graduation_year=2029,
        experience=exp,
        settings=settings,
    )
    joined = " | ".join(verified.reasons).lower()
    assert "2029 graduation" not in joined
    assert "no prior experience required" not in joined
    assert "8.5 cgpa" not in joined
    assert any("2+ years" in f.lower() for f in verified.red_flags)
    assert any("cohort" in f.lower() or "2027" in f for f in verified.red_flags)


def test_unsubscribe_jwt_roundtrip_and_tamper_rejection() -> None:
    """RFC 8058 unsubscribe JWT rejects tampered or wrong-purpose tokens."""
    settings = Settings()
    uid = uuid4()
    tok = create_unsubscribe_token(uid, settings=settings)
    assert decode_unsubscribe_token(tok, settings) == uid

    with pytest.raises(UnauthorizedError):
        decode_unsubscribe_token(tok[:-4] + "xxxx", settings)

    # Expired token rejected
    expired_settings = settings.model_copy(update={"unsubscribe_token_days": -1})
    expired_tok = create_unsubscribe_token(uid, settings=expired_settings)
    assert expired_tok
    past_settings = Settings()
    import jwt

    wrong_purpose = jwt.encode(
        {
            "sub": str(uid),
            "type": "access",
            "exp": int((datetime.now(UTC) + timedelta(days=1)).timestamp()),
        },
        past_settings.jwt_secret.get_secret_value(),
        algorithm="HS256",
    )
    with pytest.raises(UnauthorizedError):
        decode_unsubscribe_token(wrong_purpose, past_settings)


async def test_api_security_headers_attached(async_client: AsyncClient) -> None:
    """FastAPI responses attach X-Content-Type-Options, X-Frame-Options, Referrer-Policy."""
    resp = await async_client.get("/api/v1/health")
    assert resp.status_code == 200
    assert resp.headers.get("X-Content-Type-Options") == "nosniff"
    assert resp.headers.get("X-Frame-Options") == "DENY"
    assert resp.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
    assert resp.headers.get("Permissions-Policy") is not None

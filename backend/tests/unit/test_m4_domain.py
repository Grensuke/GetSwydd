"""Unit tests for M4 domain helpers: spans, skills, URL/sanitizer warnings, and city aliases."""

from uuid import uuid4

import pytest
from app.core.locations import normalize_city_list, normalize_city_name
from app.db.models.profile import Skill
from app.resume.evidence import MANUAL_SKILL_EVIDENCE_DEFAULT, find_evidence_span
from app.resume.normalizer import SkillNormalizer
from app.resume.sanitizer import sanitize_resume_profile
from app.schemas.preference import PreferencesUpdate
from app.schemas.profile import (
    ContactInfo,
    ExtractedSkill,
    ProfileUpdateRequest,
    Project,
    ResumeProfile,
)
from pydantic import ValidationError


def test_find_evidence_span_handles_exact_whitespace_wrap_and_missing() -> None:
    """Verify server-side evidence span offsets across whitespace/hyphenation wraps and fallback."""
    resume_text = (
        "EXPERIENCE\n"
        "Built asynchronous APIs using FastAPI and PostgreSQL.\n"
        "Deployed micro-\nservices on Kubernetes clusters."
    )

    s1, e1 = find_evidence_span(resume_text, "FastAPI and PostgreSQL") or (-1, -1)
    assert (s1, e1) != (-1, -1)
    assert resume_text[s1:e1] == "FastAPI and PostgreSQL"

    # Case-insensitive & newline collapse
    s2, e2 = find_evidence_span(resume_text, "EXPERIENCE Built asynchronous APIs") or (-1, -1)
    assert (s2, e2) != (-1, -1)
    assert "Built asynchronous APIs" in resume_text[s2:e2]

    # Hyphenated PDF line wrap
    s3, e3 = find_evidence_span(resume_text, "Deployed microservices on Kubernetes") or (-1, -1)
    assert (s3, e3) != (-1, -1)
    assert resume_text[s3:e3] == "Deployed micro-\nservices on Kubernetes"

    # Manual-review placeholder or absent snippet returns None
    assert find_evidence_span(resume_text, MANUAL_SKILL_EVIDENCE_DEFAULT) is None
    assert find_evidence_span(resume_text, "GraphQL Federation across teams") is None


def test_skill_normalizer_deterministic_respects_short_tokens_and_aliases() -> None:
    """Verify deterministic normalization maps aliases/fuzzy safely without LLM calls."""
    taxonomy = [
        Skill(
            id=uuid4(),
            canonical_name="JavaScript",
            category="language",
            aliases=["JS", "ECMAScript"],
        ),
        Skill(id=uuid4(), canonical_name="PostgreSQL", category="database", aliases=["Postgres"]),
        Skill(id=uuid4(), canonical_name="Go", category="language", aliases=["Golang"]),
        Skill(id=uuid4(), canonical_name="C", category="language", aliases=[]),
    ]
    normalizer = SkillNormalizer(taxonomy)

    skills = [
        ExtractedSkill(
            name="JS", category="language", evidence="JS apps", source="explicit", confidence=0.9
        ),
        ExtractedSkill(
            name="PostgreSql",
            category="database",
            evidence="Postgres DB",
            source="explicit",
            confidence=0.9,
        ),
        ExtractedSkill(
            name="Golang",
            category="language",
            evidence="Golang services",
            source="explicit",
            confidence=0.9,
        ),
        # Short unknown token must NOT fuzzy-match "C" or "Go"
        ExtractedSkill(
            name="X", category="other", evidence="X tool", source="explicit", confidence=0.9
        ),
        # Unmapped custom skill stays skill_id=None
        ExtractedSkill(
            name="CustomInternalDSL",
            category="other",
            evidence="CustomInternalDSL",
            source="explicit",
            confidence=1.0,
        ),
    ]
    results = normalizer.normalize_deterministic(skills)

    assert [r.normalized_name for r in results] == [
        "JavaScript",
        "PostgreSQL",
        "Go",
        None,
        None,
    ]
    assert results[0].match_tier == "exact_alias"
    assert results[3].skill_id is None
    assert results[4].skill_id is None
    assert results[4].match_tier == "unknown"


def test_manual_https_urls_allowed_and_warnings_emitted() -> None:
    """Allow student-added https links on manual edit and strip unsafe schemes with warnings."""
    profile = ResumeProfile(
        contact=ContactInfo(
            full_name="Aarav Sharma",
            email="bad-email",
            phone="999999999999",
            links={
                "portfolio": "https://aarav.dev",
                "resume_http": "http://legacy.example.edu/aarav",
                "xss": "javascript:alert(1)",
                "insecure_manual": "http://unverified-site.com",
            },
        ),
        summary="Backend dev DOB: 2002-05-01 working on distributed APIs.",
        projects=[
            Project(
                name="CampusPulse",
                description="Built FastAPI portal",
                tech=["FastAPI"],
                links=[
                    "https://github.com/aarav/campuspulse",
                    "https://campuspulse.vercel.app",
                    "https://linkedin.com/in/aarav",  # contact URL disallowed inside project
                    "data:text/html,<h1>x</h1>",
                ],
            )
        ],
    )
    sanitized, report = sanitize_resume_profile(
        profile,
        extracted_links=[
            {"url": "http://legacy.example.edu/aarav", "label": "Site", "is_contact": True}
        ],
        extracted_text="Resume text without manual links",
        allow_manual_https=True,
    )

    assert sanitized.contact.links == {
        "portfolio": "https://aarav.dev",
        "resume_http": "http://legacy.example.edu/aarav",
    }
    assert sanitized.projects[0].links == [
        "https://github.com/aarav/campuspulse",
        "https://campuspulse.vercel.app",
    ]
    assert sanitized.contact.email is None
    assert sanitized.contact.phone is None
    assert "[REDACTED]" in (sanitized.summary or "")

    joined_warnings = " ".join(report.warnings).lower()
    assert "javascript" not in joined_warnings  # unsafe payload not echoed back
    assert "contact links" in joined_warnings
    assert "project 'campuspulse'" in joined_warnings
    assert "email" in joined_warnings
    assert "phone" in joined_warnings
    assert "redacted" in joined_warnings


def test_canonical_city_aliases_and_preference_validation() -> None:
    """Verify city alias resolution and Pydantic preference guardrails."""
    assert normalize_city_name("Bangalore") == "Bengaluru"
    assert normalize_city_name("Bombay") == "Mumbai"
    assert normalize_city_name("Gurgaon") == "Gurugram"
    assert normalize_city_list(["Bangalore", "blr", "Bengaluru", "New Delhi", "Surampalem"]) == [
        "Bengaluru",
        "Delhi NCR",
        "Surampalem",
    ]

    valid = PreferencesUpdate(
        opportunity_types=["internship"],
        desired_roles=[" Backend Intern ", "backend intern", "SDE Intern"],
        locations=["Bangalore", "Mumbai", "NCR"],
        remote_ok=True,
        min_stipend_inr=25000,
        graduation_year=2027,
        notification_channels=["inapp", "email"],
        digest_time_local="8:30",
        deadline_reminder_days=[1, 7, 1],
        quiet_hours_start="22:00",
        quiet_hours_end="07:00",
    )
    assert valid.desired_roles == ["Backend Intern", "SDE Intern"]
    assert valid.locations == ["Bengaluru", "Mumbai", "Delhi NCR"]
    assert valid.digest_time_local == "08:30"
    assert valid.deadline_reminder_days == [7, 1]

    with pytest.raises(ValidationError):
        PreferencesUpdate(opportunity_types=[])

    with pytest.raises(ValidationError):
        PreferencesUpdate(
            opportunity_types=["job"], quiet_hours_start="22:00", quiet_hours_end=None
        )

    with pytest.raises(ValidationError):
        PreferencesUpdate(opportunity_types=["job"], digest_time_local="25:99")

    for bad_remote in (["Remote"], ["wfh"], ["Work from Home"], ["anywhere"]):
        with pytest.raises(ValidationError, match="remote_ok"):
            PreferencesUpdate(opportunity_types=["job"], locations=bad_remote)

    with pytest.raises(ValidationError):
        ProfileUpdateRequest.model_validate({"contact": {"links": {}}})

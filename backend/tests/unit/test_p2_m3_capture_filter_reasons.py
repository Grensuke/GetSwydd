"""Exhaustive tests covering every M7 filter/match rejection reason for captured jobs."""

from __future__ import annotations

import ast
import uuid
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from app.core.config import get_settings
from app.db.models.job import Job
from app.db.models.preference import Preference
from app.db.models.profile import Profile, ProfileSkill
from app.jobs.capture_reasons import (
    CAPTURE_FILTER_REASON_MESSAGES,
    describe_capture_filter_action,
    describe_capture_filter_reason,
)
from app.services.match_service import MatchService
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

FILTERS_PATH = Path(__file__).resolve().parents[2] / "app" / "matching" / "filters.py"


def _make_job(**overrides: object) -> Job:
    today = date.today()
    defaults: dict[str, object] = {
        "id": uuid.uuid4(),
        "source_id": uuid.uuid4(),
        "external_id": "capture:test:1",
        "canonical_key": "k" * 64,
        "title": "Backend Engineering Intern",
        "company": "RiverMesh Labs",
        "location": "Bengaluru",
        "location_raw": "Bengaluru, Karnataka, India",
        "country": "India",
        "is_remote": False,
        "opportunity_type": "internship",
        "description_text": (
            "Build Python FastAPI PostgreSQL REST services in Bengaluru for 2027 BTech batch."
        ),
        "description_truncated": False,
        "apply_url": "https://unstop.com/internships/rivermesh-1",
        "origin": "user_capture",
        "source_label": "Source: Unstop",
        "visibility": "private",
        "owner_user_id": uuid.uuid4(),
        "deadline": today + timedelta(days=10),
        "deadline_source": "user_provided",
        "deadline_confidence": 1.0,
        "stipend_min": 35000,
        "stipend_max": 45000,
        "salary_min": None,
        "salary_max": None,
        "currency": "INR",
        "compensation_period": "monthly",
        "is_estimated": False,
        "required_skills": ["python", "fastapi", "postgresql"],
        "preferred_skills": [],
        "eligibility_json": {},
        "raw_json": {},
        "content_hash": "h" * 64,
        "embedding": None,
        "is_active": True,
    }
    defaults.update(overrides)
    return Job(**defaults)


def _make_pref(**overrides: object) -> Preference:
    defaults: dict[str, object] = {
        "id": uuid.uuid4(),
        "user_id": uuid.uuid4(),
        "opportunity_types": ["internship", "job"],
        "desired_roles": ["Backend Engineer"],
        "locations": ["Bengaluru"],
        "remote_ok": True,
        "min_stipend_inr": 20000,
        "min_salary_inr": 600000,
        "graduation_year": 2027,
        "notification_channels": ["inapp"],
    }
    defaults.update(overrides)
    return Preference(**defaults)


def _make_profile(*, graduation_year: int = 2027, inferred_seniority: str = "student") -> Profile:
    return Profile(
        id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        resume_id=uuid.uuid4(),
        version_number=1,
        generation_key="g1",
        profile_json={
            "inferred_seniority": inferred_seniority,
            "graduation_year": graduation_year,
            "target_roles_suggested": ["Software Engineer"],
        },
        profile_text="B.Tech CSE 2027 student with Python FastAPI PostgreSQL",
        confirmed_by_user=True,
        is_active=True,
    )


def _make_skills() -> list[ProfileSkill]:
    return [
        ProfileSkill(
            id=uuid.uuid4(),
            profile_id=uuid.uuid4(),
            raw_name=name,
            normalized_name=name.lower(),
            category="tool",
            evidence=name,
            source="explicit",
            confidence=0.95,
            user_confirmed=True,
        )
        for name in ("Python", "FastAPI", "PostgreSQL")
    ]


def test_every_filters_py_rejection_literal_has_friendly_mapping() -> None:
    tree = ast.parse(FILTERS_PATH.read_text(encoding="utf-8"))
    literals: set[str] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "FilterDecision"
            and len(node.args) >= 2
        ):
            second = node.args[1]
            if isinstance(second, ast.Constant) and isinstance(second.value, str):
                literals.add(second.value)

    assert literals
    for key in literals:
        assert key in CAPTURE_FILTER_REASON_MESSAGES, f"Unmapped filter reason: {key}"
        friendly = describe_capture_filter_reason(key)
        assert friendly is not None
        assert friendly != key

    assert describe_capture_filter_reason(None) is None
    assert describe_capture_filter_reason("   ") is None
    assert "custom_future_reason" in (describe_capture_filter_reason("custom_future_reason") or "")


@pytest.mark.parametrize(
    "expected_reason",
    [
        "inactive_job",
        "deadline_passed",
        "user_status_dismissed",
        "user_status_applied",
        "not_india_eligible",
        "opportunity_type_mismatch",
        "role_family_mismatch",
        "experience_min_3plus_years",
        "location_mismatch",
        "remote_not_accepted",
        "grad_year_below_min",
        "grad_year_above_max",
        "grad_year_batch_mismatch",
        "requires_recent_graduate_or_get",
        "stipend_below_min",
        "salary_below_min",
        "candidate_score_below_min",
        "no_confirmed_profile",
    ],
)
def test_capture_evaluator_exposes_each_rejection_reason_cleanly(
    expected_reason: str,
) -> None:
    today = date.today()
    settings = get_settings()
    dummy_engine = SimpleNamespace()
    svc = MatchService(
        engine=dummy_engine,  # type: ignore[arg-type]
        session_factory=async_sessionmaker(bind=None, class_=AsyncSession),
        settings=settings,
    )

    user: object | None = SimpleNamespace(id=uuid.uuid4())
    profile: Profile | None = _make_profile()
    skills: list[ProfileSkill] = _make_skills()
    pref: Preference | None = _make_pref()
    user_status: str | None = None
    job = _make_job()

    if expected_reason == "inactive_job":
        job = _make_job(is_active=False, deadline=today + timedelta(days=3))
    elif expected_reason == "deadline_passed":
        job = _make_job(deadline=today - timedelta(days=1))
    elif expected_reason == "user_status_dismissed":
        user_status = "dismissed"
    elif expected_reason == "user_status_applied":
        user_status = "applied"
    elif expected_reason == "not_india_eligible":
        job = _make_job(
            location=None,
            location_raw="San Francisco, CA, United States",
            country="United States",
        )
    elif expected_reason == "opportunity_type_mismatch":
        pref = _make_pref(opportunity_types=["internship"])
        job = _make_job(
            opportunity_type="job",
            stipend_min=None,
            stipend_max=None,
            salary_min=900000,
            salary_max=1100000,
        )
    elif expected_reason == "role_family_mismatch":
        job = _make_job(title="Digital Marketing Intern")
    elif expected_reason == "experience_min_3plus_years":
        job = _make_job(
            opportunity_type="job",
            description_text="Minimum 4+ years of backend engineering experience required.",
        )
    elif expected_reason == "location_mismatch":
        pref = _make_pref(locations=["Bengaluru"], remote_ok=False)
        job = _make_job(
            location="Mumbai", location_raw="Mumbai, Maharashtra, India", is_remote=False
        )
    elif expected_reason == "remote_not_accepted":
        pref = _make_pref(locations=[], remote_ok=False)
        job = _make_job(location=None, location_raw="Remote, India", is_remote=True)
    elif expected_reason == "grad_year_below_min":
        pref = _make_pref(graduation_year=2025)
        job = _make_job(eligibility_json={"min_grad_year": 2027, "max_grad_year": 2028})
    elif expected_reason == "grad_year_above_max":
        pref = _make_pref(graduation_year=2028)
        job = _make_job(eligibility_json={"min_grad_year": 2024, "max_grad_year": 2026})
    elif expected_reason == "grad_year_batch_mismatch":
        pref = _make_pref(graduation_year=2027)
        job = _make_job(description_text="Only for 2025 & 2028 batch BTech students in Bengaluru.")
    elif expected_reason == "requires_recent_graduate_or_get":
        pref = _make_pref(graduation_year=today.year + 2)
        job = _make_job(eligibility_json={"requires_graduated_only": True})
    elif expected_reason == "stipend_below_min":
        pref = _make_pref(min_stipend_inr=40000)
        job = _make_job(stipend_min=10000, stipend_max=15000)
    elif expected_reason == "salary_below_min":
        pref = _make_pref(min_salary_inr=1200000)
        job = _make_job(
            opportunity_type="job",
            stipend_min=None,
            stipend_max=None,
            salary_min=400000,
            salary_max=500000,
            compensation_period="annual",
        )
    elif expected_reason == "candidate_score_below_min":
        pref = _make_pref(desired_roles=["Quantum Hardware Lead"], min_stipend_inr=None)
        job = _make_job(
            title="Entry Operations Coordinator",
            required_skills=["sap", "tally", "excel", "erp", "salesforce"],
            stipend_min=None,
            stipend_max=None,
        )
    elif expected_reason == "no_confirmed_profile":
        profile = None

    outcome = svc._evaluate_captured_job_candidate(
        job=job,
        user=user,  # type: ignore[arg-type]
        profile=profile,
        profile_skills=skills,
        pref=pref,
        user_status=user_status,
        today_ist=today,
    )
    assert outcome.matched is False
    assert outcome.rejection_reason == expected_reason
    friendly = describe_capture_filter_reason(outcome.rejection_reason)
    assert friendly == CAPTURE_FILTER_REASON_MESSAGES[expected_reason]
    assert friendly and expected_reason not in friendly

    action = describe_capture_filter_action(outcome.rejection_reason)
    if expected_reason in {
        "deadline_passed",
        "inactive_job",
        "user_status_dismissed",
        "user_status_applied",
        "not_india_eligible",
    }:
        assert action == "none"
    elif expected_reason == "no_confirmed_profile":
        assert action == "profile"
    else:
        assert action == "preferences"


def test_capture_evaluator_matched_job_has_no_rejection_reason() -> None:
    today = date.today()
    settings = get_settings()
    svc = MatchService(
        engine=SimpleNamespace(),  # type: ignore[arg-type]
        session_factory=async_sessionmaker(bind=None, class_=AsyncSession),
        settings=settings,
    )
    outcome = svc._evaluate_captured_job_candidate(
        job=_make_job(),
        user=SimpleNamespace(id=uuid.uuid4()),  # type: ignore[arg-type]
        profile=_make_profile(),
        profile_skills=_make_skills(),
        pref=_make_pref(),
        user_status=None,
        today_ist=today,
    )
    assert outcome.matched is True
    assert outcome.rejection_reason is None
    assert describe_capture_filter_reason(outcome.rejection_reason) is None
    assert describe_capture_filter_action(outcome.rejection_reason) is None
    assert isinstance(AsyncEngine, type)  # keep unused import referenced cleanly

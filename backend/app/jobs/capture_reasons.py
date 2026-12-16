"""Plain-text mapping and action hints from M7 filter rejection reasons."""

from __future__ import annotations

from typing import Literal

CaptureRejectionAction = Literal["preferences", "profile", "none"]

CAPTURE_FILTER_REASON_MESSAGES: dict[str, str] = {
    "inactive_job": "Hidden from your feed because this opening is inactive or expired.",
    "deadline_passed": "Hidden from your feed because the application deadline has already passed.",
    "user_status_dismissed": "Hidden from your feed because you dismissed this opening.",
    "user_status_applied": "Hidden from your feed because you marked this opening as applied.",
    "not_india_eligible": "Hidden from your feed because it appears outside India eligibility.",
    "opportunity_type_mismatch": (
        "Filtered out by your opportunity-type preference (internship vs entry job)."
    ),
    "role_family_mismatch": (
        "Filtered out because the role title looks outside your target technical roles."
    ),
    "experience_min_3plus_years": (
        "Filtered out because the role requires 3+ years of experience."
    ),
    "location_mismatch": "Filtered out by your preferred cities or remote settings.",
    "remote_not_accepted": (
        "Filtered out because your preferences currently exclude remote-only roles."
    ),
    "grad_year_below_min": (
        "Filtered out because your graduation year is earlier than the eligible batch."
    ),
    "grad_year_above_max": (
        "Filtered out because your graduation year is later than the eligible batch."
    ),
    "grad_year_batch_mismatch": (
        "Filtered out because your graduation year is outside the stated batch window."
    ),
    "requires_recent_graduate_or_get": (
        "Filtered out because the role requires an already-graduated candidate."
    ),
    "stipend_below_min": "Filtered out because the stipend is below your minimum INR preference.",
    "salary_below_min": "Filtered out because the salary is below your minimum INR preference.",
    "candidate_score_below_min": (
        "Held from your main feed because deterministic skill/profile overlap was below threshold."
    ),
    "no_confirmed_profile": (
        "Confirm your resume profile first so GetSwydd can score and rank this opening."
    ),
}

_NON_PREFERENCE_REASONS: frozenset[str] = frozenset(
    {
        "inactive_job",
        "deadline_passed",
        "user_status_dismissed",
        "user_status_applied",
        "not_india_eligible",
    }
)


def describe_capture_filter_reason(reason: str | None) -> str | None:
    """Return friendly plain-text guidance for an M7 filter/match rejection reason."""
    if reason is None:
        return None
    cleaned = reason.strip()
    if not cleaned:
        return None
    mapped = CAPTURE_FILTER_REASON_MESSAGES.get(cleaned)
    if mapped is not None:
        return mapped
    return f"Filtered out by your matching preferences ({cleaned})."


def describe_capture_filter_action(reason: str | None) -> CaptureRejectionAction | None:
    """Return UI navigation target ('preferences', 'profile', or 'none') for a filter reason."""
    if reason is None:
        return None
    cleaned = reason.strip()
    if not cleaned:
        return None
    if cleaned == "no_confirmed_profile":
        return "profile"
    if cleaned in _NON_PREFERENCE_REASONS:
        return "none"
    return "preferences"

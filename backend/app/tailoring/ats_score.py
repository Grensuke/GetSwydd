"""Deterministic alias-aware ATS keyword proxy scorer (Method B)."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from app.tailoring.taxonomy import extract_taxonomy_skills, normalize_skill_token


@dataclass(frozen=True, slots=True)
class AtsScoreResult:
    """Deterministic keyword-proxy breakdown (not a commercial ATS parser)."""

    score: float
    matched_required: tuple[str, ...]
    matched_preferred: tuple[str, ...]
    missing_required: tuple[str, ...]
    missing_preferred: tuple[str, ...]
    matched_keywords: tuple[str, ...]
    missing_keywords: tuple[str, ...]
    earned_weight: int
    total_weight: int


def _text_contains_literal_keyword(document_text: str, canonical_or_raw: str) -> bool:
    escaped = re.escape(canonical_or_raw.strip())
    if not escaped:
        return False
    return bool(re.search(rf"(?i)(?<![A-Za-z0-9_+.#]){escaped}(?![A-Za-z0-9_+.#])", document_text))


def compute_ats_score(
    *,
    document_text: str,
    required_skills: Sequence[str],
    preferred_skills: Sequence[str],
    fallback_description: str = "",
) -> AtsScoreResult:
    """Compute weighted deterministic share of required (2x) and preferred (1x) keywords."""
    req_canon: list[str] = []
    seen_req_low: set[str] = set()
    for raw in required_skills:
        norm = normalize_skill_token(raw)
        if not norm:
            continue
        low = norm.lower()
        if low not in seen_req_low:
            seen_req_low.add(low)
            req_canon.append(norm)

    pref_canon: list[str] = []
    seen_pref_low: set[str] = set(seen_req_low)
    for raw in preferred_skills:
        norm = normalize_skill_token(raw)
        if not norm:
            continue
        low = norm.lower()
        if low not in seen_pref_low:
            seen_pref_low.add(low)
            pref_canon.append(norm)

    if not req_canon and not pref_canon and fallback_description.strip():
        pref_canon = extract_taxonomy_skills(fallback_description)[:8]

    total_weight = (2 * len(req_canon)) + len(pref_canon)
    if total_weight == 0:
        return AtsScoreResult(
            score=0.0,
            matched_required=(),
            matched_preferred=(),
            missing_required=(),
            missing_preferred=(),
            matched_keywords=(),
            missing_keywords=(),
            earned_weight=0,
            total_weight=0,
        )

    doc_taxonomy_skills = {s.lower() for s in extract_taxonomy_skills(document_text)}

    matched_req: list[str] = []
    missing_req: list[str] = []
    for kw in req_canon:
        if kw.lower() in doc_taxonomy_skills or _text_contains_literal_keyword(document_text, kw):
            matched_req.append(kw)
        else:
            missing_req.append(kw)

    matched_pref: list[str] = []
    missing_pref: list[str] = []
    for kw in pref_canon:
        if kw.lower() in doc_taxonomy_skills or _text_contains_literal_keyword(document_text, kw):
            matched_pref.append(kw)
        else:
            missing_pref.append(kw)

    earned_weight = (2 * len(matched_req)) + len(matched_pref)
    pct = round(100.0 * earned_weight / total_weight, 1)

    return AtsScoreResult(
        score=pct,
        matched_required=tuple(matched_req),
        matched_preferred=tuple(matched_pref),
        missing_required=tuple(missing_req),
        missing_preferred=tuple(missing_pref),
        matched_keywords=tuple([*matched_req, *matched_pref]),
        missing_keywords=tuple([*missing_req, *missing_pref]),
        earned_weight=earned_weight,
        total_weight=total_weight,
    )

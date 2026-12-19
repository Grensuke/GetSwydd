"""Deterministic ATS keyword proxy scorer with primary literal + secondary alias metrics."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from app.tailoring.taxonomy import extract_taxonomy_skills, normalize_skill_token


@dataclass(frozen=True, slots=True)
class AtsScoreResult:
    """Two-tier deterministic keyword-proxy breakdown (not a commercial ATS parser).

    - Primary (`score`, `matched_*`, `missing_*`): case-insensitive exact whole-word/phrase
      match against the job's literal keyword strings with NO aliases.
    - Secondary (`alias_*`): canonical taxonomy alias-aware match.
    """

    score: float
    matched_required: tuple[str, ...]
    matched_preferred: tuple[str, ...]
    missing_required: tuple[str, ...]
    missing_preferred: tuple[str, ...]
    matched_keywords: tuple[str, ...]
    missing_keywords: tuple[str, ...]
    matched_count: int
    total_count: int
    earned_weight: int
    total_weight: int

    alias_score: float = 0.0
    alias_matched_required: tuple[str, ...] = ()
    alias_matched_preferred: tuple[str, ...] = ()
    alias_missing_required: tuple[str, ...] = ()
    alias_missing_preferred: tuple[str, ...] = ()
    alias_matched_keywords: tuple[str, ...] = ()
    alias_missing_keywords: tuple[str, ...] = ()
    alias_matched_count: int = 0
    alias_earned_weight: int = 0


def _text_contains_literal_keyword(document_text: str, canonical_or_raw: str) -> bool:
    kw = re.sub(r"\s+", " ", canonical_or_raw.strip())
    escaped = re.escape(kw)
    if not escaped:
        return False
    norm_doc = re.sub(r"\s+", " ", document_text or "")
    left_bound = r"(?<![A-Za-z0-9_+#])" if kw.startswith(".") else r"(?<![A-Za-z0-9_+#.])"
    right_bound = r"(?![A-Za-z0-9_+#]|\.[A-Za-z0-9])"
    return bool(re.search(rf"(?i){left_bound}{escaped}{right_bound}", norm_doc))


def compute_ats_score(
    *,
    document_text: str,
    required_skills: Sequence[str],
    preferred_skills: Sequence[str],
    fallback_description: str = "",
) -> AtsScoreResult:
    """Compute weighted share of required (2x) and preferred (1x) keywords.

    Returns both primary literal whole-word scores and secondary alias-aware scores
    over the same job keyword list.
    """
    req_raw: list[str] = []
    seen_req_raw: set[str] = set()
    for raw in required_skills:
        cleaned = re.sub(r"\s+", " ", raw.strip())
        if not cleaned:
            continue
        low = cleaned.lower()
        if low not in seen_req_raw:
            seen_req_raw.add(low)
            req_raw.append(cleaned)

    pref_raw: list[str] = []
    seen_pref_raw: set[str] = set(seen_req_raw)
    for raw in preferred_skills:
        cleaned = re.sub(r"\s+", " ", raw.strip())
        if not cleaned:
            continue
        low = cleaned.lower()
        if low not in seen_pref_raw:
            seen_pref_raw.add(low)
            pref_raw.append(cleaned)

    if not req_raw and not pref_raw and fallback_description.strip():
        pref_raw = extract_taxonomy_skills(fallback_description)[:8]

    total_count = len(req_raw) + len(pref_raw)
    total_weight = (2 * len(req_raw)) + len(pref_raw)
    if total_weight == 0:
        return AtsScoreResult(
            score=0.0,
            matched_required=(),
            matched_preferred=(),
            missing_required=(),
            missing_preferred=(),
            matched_keywords=(),
            missing_keywords=(),
            matched_count=0,
            total_count=0,
            earned_weight=0,
            total_weight=0,
            alias_score=0.0,
        )

    # 1. PRIMARY: exact literal case-insensitive whole-word/phrase match (no aliases).
    lit_matched_req: list[str] = []
    lit_missing_req: list[str] = []
    for kw in req_raw:
        if _text_contains_literal_keyword(document_text, kw):
            lit_matched_req.append(kw)
        else:
            lit_missing_req.append(kw)

    lit_matched_pref: list[str] = []
    lit_missing_pref: list[str] = []
    for kw in pref_raw:
        if _text_contains_literal_keyword(document_text, kw):
            lit_matched_pref.append(kw)
        else:
            lit_missing_pref.append(kw)

    lit_earned = (2 * len(lit_matched_req)) + len(lit_matched_pref)
    lit_pct = round(100.0 * lit_earned / total_weight, 1)

    # 2. SECONDARY: alias-aware match via canonical skill taxonomy on same keywords.
    doc_taxonomy_skills = {s.lower() for s in extract_taxonomy_skills(document_text)}

    alias_matched_req: list[str] = []
    alias_missing_req: list[str] = []
    for kw in req_raw:
        canon = normalize_skill_token(kw).lower()
        if canon in doc_taxonomy_skills or _text_contains_literal_keyword(document_text, kw):
            alias_matched_req.append(kw)
        else:
            alias_missing_req.append(kw)

    alias_matched_pref: list[str] = []
    alias_missing_pref: list[str] = []
    for kw in pref_raw:
        canon = normalize_skill_token(kw).lower()
        if canon in doc_taxonomy_skills or _text_contains_literal_keyword(document_text, kw):
            alias_matched_pref.append(kw)
        else:
            alias_missing_pref.append(kw)

    alias_earned = (2 * len(alias_matched_req)) + len(alias_matched_pref)
    alias_pct = round(100.0 * alias_earned / total_weight, 1)

    return AtsScoreResult(
        score=lit_pct,
        matched_required=tuple(lit_matched_req),
        matched_preferred=tuple(lit_matched_pref),
        missing_required=tuple(lit_missing_req),
        missing_preferred=tuple(lit_missing_pref),
        matched_keywords=tuple([*lit_matched_req, *lit_matched_pref]),
        missing_keywords=tuple([*lit_missing_req, *lit_missing_pref]),
        matched_count=len(lit_matched_req) + len(lit_matched_pref),
        total_count=total_count,
        earned_weight=lit_earned,
        total_weight=total_weight,
        alias_score=alias_pct,
        alias_matched_required=tuple(alias_matched_req),
        alias_matched_preferred=tuple(alias_matched_pref),
        alias_missing_required=tuple(alias_missing_req),
        alias_missing_preferred=tuple(alias_missing_pref),
        alias_matched_keywords=tuple([*alias_matched_req, *alias_matched_pref]),
        alias_missing_keywords=tuple([*alias_missing_req, *alias_missing_pref]),
        alias_matched_count=len(alias_matched_req) + len(alias_matched_pref),
        alias_earned_weight=alias_earned,
    )

"""Canonical skill taxonomy and alias-aware span matcher for ATS scoring and verification."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from app.resume.taxonomy_seed import load_taxonomy_entries

# Single-word English aliases skipped unless accompanied by explicit tech syntax.
_CONTEXTUAL_ENGLISH_ALIASES: frozenset[str] = frozenset({"sh", "c", "r", "go", "next"})
_COMMON_LOWER_FALSE_POSITIVES: frozenset[str] = frozenset({"spring", "express", "spark", "make"})


@dataclass(frozen=True, slots=True)
class TaxonomyMatcherData:
    """Pre-compiled alias-aware canonical taxonomy index."""

    patterns: tuple[tuple[str, str, re.Pattern[str]], ...]
    canonical_by_lower: dict[str, str]
    alias_to_canonical: dict[str, str]
    category_by_canonical_lower: dict[str, str]


CATEGORY_DISPLAY_LABELS: dict[str, str] = {
    "language": "Languages",
    "framework": "Frameworks & Libraries",
    "database": "Databases",
    "tool": "Tools",
    "cloud": "Cloud",
    "concept": "Concepts",
    "soft_skill": "Soft Skills",
    "other": "Other",
}

CATEGORY_DISPLAY_ORDER: tuple[str, ...] = (
    "Languages",
    "Frameworks & Libraries",
    "Databases",
    "Tools",
    "Cloud",
    "Concepts",
    "Soft Skills",
    "Other",
)


@lru_cache(maxsize=1)
def get_taxonomy_matcher() -> TaxonomyMatcherData:
    """Build and cache alias-aware patterns sorted longest-surface-first."""
    entries = load_taxonomy_entries()
    term_pairs: list[tuple[str, str]] = []
    canonical_by_lower: dict[str, str] = {}
    alias_to_canonical: dict[str, str] = {}
    category_by_canonical_lower: dict[str, str] = {}

    for entry in entries:
        canon = entry.canonical_name
        canon_low = canon.lower()
        canonical_by_lower[canon_low] = canon
        alias_to_canonical[canon_low] = canon
        category_by_canonical_lower[canon_low] = entry.category
        term_pairs.append((canon, canon))
        for raw_alias in entry.aliases:
            alias = raw_alias.strip()
            a_low = alias.lower()
            if not a_low:
                continue
            alias_to_canonical.setdefault(a_low, canon)
            if a_low not in _CONTEXTUAL_ENGLISH_ALIASES:
                term_pairs.append((alias, canon))

    # Add safe contextual aliases for Go, C, and R.
    term_pairs.extend(
        [
            ("c language", "C"),
            ("ansi c", "C"),
            ("golang", "Go"),
            ("r language", "R"),
            ("rstats", "R"),
        ]
    )

    compiled: list[tuple[str, str, re.Pattern[str]]] = []
    seen_surface: set[str] = set()
    for surface, canon in sorted(term_pairs, key=lambda pair: len(pair[0]), reverse=True):
        s_low = surface.lower()
        if s_low in seen_surface:
            continue
        seen_surface.add(s_low)
        escaped = re.escape(surface)
        left_bound = r"(?<![A-Za-z0-9_+#])" if surface.startswith(".") else r"(?<![A-Za-z0-9_+#.])"
        right_bound = r"(?![A-Za-z0-9_+#]|\.[A-Za-z0-9])"
        if s_low == "go":
            pat = re.compile(
                rf"{left_bound}Go"
                r"(?=\s*(?:,|/|lang|language|and\b|with\b|microservices?\b|backend\b|"
                r"developer\b|engineer\b)|\.\s|\.$|$)"
            )
        elif s_low in {"c", "r"}:
            pat = re.compile(
                rf"{left_bound}{re.escape(canon)}"
                r"(?=\s*(?:,|/|programming\b|language\b|\band\b|\bdeveloper\b)|\.\s|\.$|$)"
            )
        elif s_low in _COMMON_LOWER_FALSE_POSITIVES:
            # Match capitalized framework names ("Spring", "Express", "Spark", "Make") only.
            pat = re.compile(rf"{left_bound}{re.escape(surface.title())}{right_bound}")
        else:
            pat = re.compile(rf"(?i){left_bound}{escaped}{right_bound}")
        compiled.append((surface, canon, pat))

    return TaxonomyMatcherData(
        patterns=tuple(compiled),
        canonical_by_lower=canonical_by_lower,
        alias_to_canonical=alias_to_canonical,
        category_by_canonical_lower=category_by_canonical_lower,
    )


def get_skill_category(raw_or_canonical: str) -> str | None:
    """Return raw taxonomy category ('language', 'framework', ...) if present, else None."""
    norm = normalize_skill_token(raw_or_canonical)
    if not norm:
        return None
    data = get_taxonomy_matcher()
    return data.category_by_canonical_lower.get(norm.lower())


def get_skill_category_label(raw_or_canonical: str) -> str | None:
    """Return human-readable grouped category label if skill exists in taxonomy."""
    raw_cat = get_skill_category(raw_or_canonical)
    if raw_cat is None:
        return None
    return CATEGORY_DISPLAY_LABELS.get(raw_cat, "Other")


_SOFT_SKILL_LOWERS: frozenset[str] = frozenset(
    {
        "leadership",
        "communication",
        "teamwork",
        "collaboration",
        "problem solving",
        "time management",
        "mentoring",
        "ownership",
        "adaptability",
        "project management",
        "product management",
        "stakeholder management",
        "agile",
        "scrum",
        "public speaking",
        "analytical thinking",
        "critical thinking",
        "presentation",
        "conflict resolution",
        "technical writing",
        "cross-functional collaboration",
    }
)


def is_soft_skill(raw_or_canonical: str) -> bool:
    """Return True if token is a soft/non-technical skill rather than a technical tool."""
    cleaned = re.sub(r"\s+", " ", raw_or_canonical.strip()).lower()
    if not cleaned:
        return False
    if cleaned in _SOFT_SKILL_LOWERS:
        return True
    raw_cat = get_skill_category(raw_or_canonical)
    return raw_cat == "soft_skill"


def normalize_skill_token(raw: str) -> str:
    """Resolve an explicit skill token or alias to its canonical taxonomy name."""
    cleaned = re.sub(r"\s+", " ", raw.strip())
    if not cleaned:
        return ""
    data = get_taxonomy_matcher()
    low = cleaned.lower()
    if low in data.canonical_by_lower:
        return data.canonical_by_lower[low]
    if low in data.alias_to_canonical:
        return data.alias_to_canonical[low]
    return cleaned


def extract_taxonomy_skills(text: str) -> list[str]:
    """Scan text using non-overlapping longest-match spans and return canonical skill names."""
    normalized_text = re.sub(r"\s+", " ", text or "").strip()
    if not normalized_text:
        return []
    data = get_taxonomy_matcher()
    occupied = bytearray(len(normalized_text))
    found: dict[str, None] = {}

    for _surface, canon, pattern in data.patterns:
        for match in pattern.finditer(normalized_text):
            start, end = match.span()
            if start >= end:
                continue
            if any(occupied[pos] for pos in range(start, end)):
                continue
            for pos in range(start, end):
                occupied[pos] = 1
            found.setdefault(canon, None)

    return list(found.keys())

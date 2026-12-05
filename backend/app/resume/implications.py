"""Deterministic explicit CV skill recall, taxonomy implication map, and CP -> DSA inference."""

import json
import re
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path

from app.db.models.profile import Skill
from app.jobs.enrich import DeterministicSkillMatcher
from app.resume.evidence import MAX_EVIDENCE_CHARS, _has_disqualifying_claim, verify_snippet_in_text
from app.resume.normalizer import NormalizedSkillRecord
from app.resume.sanitizer import scrub_narrative_text
from app.resume.taxonomy_seed import DEFAULT_TAXONOMY_PATH

_CP_PLATFORM_RE = re.compile(
    r"(?i)\b(?:leetcode|codeforces|codechef|atcoder|hackerrank)\b"
)
_SKILLS_HEADER_RE = re.compile(
    r"^\s*(?:technical\s+skills|core\s+skills|skills(?:\s+&\s+tools)?|technologies|tech\s+stack)\s*:?\s*$",
    re.IGNORECASE,
)
_NON_SKILLS_HEADER_RE = re.compile(
    r"^\s*(?:experience|work\s+experience|projects|education|achievements|certifications|"
    r"publications|summary|objective|awards|extracurriculars?|languages)\s*:?\s*$",
    re.IGNORECASE,
)
_SKILL_CATEGORY_LINE_RE = re.compile(
    r"^\s*(?:skills|programming(?:\s+languages)?|languages|front\s?-?end|back\s?-?end|"
    r"ai\s*/?\s*ml(?:\s*&\s*data)?|ml\s*/?\s*ai|data|databases?|tools(?:\s*&\s*platforms)?|"
    r"frameworks?|libraries|cloud|devops|coursework|relevant\s+coursework)\s*:",
    re.IGNORECASE,
)
_DSA_CANONICAL = "Data Structures & Algorithms"


@lru_cache(maxsize=4)
def load_skill_implication_map(
    path: Path = DEFAULT_TAXONOMY_PATH,
) -> dict[str, tuple[str, ...]]:
    """Load canonical_name.lower() -> tuple of implied canonical skill names from taxonomy."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    out: dict[str, tuple[str, ...]] = {}
    for entry in raw:
        canon = str(entry.get("canonical_name", "")).strip()
        implies = tuple(
            str(target).strip()
            for target in (entry.get("implies") or [])
            if str(target).strip()
        )
        if canon and implies:
            out[canon.lower()] = implies
    return out


def augment_profile_skills_with_taxonomy_and_implications(
    *,
    extracted_text: str,
    existing_records: Sequence[NormalizedSkillRecord],
    taxonomy_skills: Sequence[Skill],
    implication_map: dict[str, tuple[str, ...]] | None = None,
) -> list[NormalizedSkillRecord]:
    """Backstop missed explicit CV skills deterministically and infer verified implications."""
    by_canon_lower: dict[str, Skill] = {
        sk.canonical_name.lower(): sk for sk in taxonomy_skills if sk.canonical_name
    }
    out = list(existing_records)
    present_keys: set[str] = {
        (rec.normalized_name or rec.raw_name).strip().lower()
        for rec in out
        if (rec.normalized_name or rec.raw_name).strip()
    }

    # 1. Deterministic scan on CV skills/stack lines so comma-listed explicit skills are kept.
    if extracted_text.strip() and taxonomy_skills:
        matcher = DeterministicSkillMatcher(taxonomy_skills)
        in_skills_section = False
        for raw_line in extracted_text.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            if _SKILLS_HEADER_RE.match(line):
                in_skills_section = True
                continue
            if _NON_SKILLS_HEADER_RE.match(line):
                in_skills_section = False
                continue
            if not (in_skills_section or _SKILL_CATEGORY_LINE_RE.match(line)):
                continue
            if len(line) < 3 or _has_disqualifying_claim(line):
                continue
            verified = verify_snippet_in_text(line[:MAX_EVIDENCE_CHARS], source_text=extracted_text)
            if verified is None:
                continue
            verified_ev, clause = verified
            if _has_disqualifying_claim(clause):
                continue
            scrubbed_ev = scrub_narrative_text(verified_ev)[:MAX_EVIDENCE_CHARS]
            if len(scrubbed_ev) < 3:
                continue
            for canon in matcher.match_line(line):
                key = canon.lower()
                if key in present_keys:
                    continue
                tax_sk = by_canon_lower.get(key)
                out.append(
                    NormalizedSkillRecord(
                        skill_id=tax_sk.id if tax_sk is not None else None,
                        raw_name=canon,
                        normalized_name=canon if tax_sk is not None else None,
                        category=tax_sk.category if tax_sk is not None else "other",
                        evidence=scrubbed_ev,
                        source="explicit",
                        confidence=0.85,
                        match_tier="exact_alias",
                    )
                )
                present_keys.add(key)

    # 2. Apply deterministic skill implications (tagged source="inferred", grounded in evidence).
    imp_map = implication_map if implication_map is not None else load_skill_implication_map()
    snapshot = list(out)
    for rec in snapshot:
        src_canon = (rec.normalized_name or rec.raw_name).strip()
        targets = imp_map.get(src_canon.lower())
        if not targets:
            continue
        for target_name in targets:
            t_key = target_name.lower()
            if t_key in present_keys:
                continue
            tax_sk = by_canon_lower.get(t_key)
            inferred_ev = scrub_narrative_text(
                f"Implied by {src_canon}: {rec.evidence}"
            )[:MAX_EVIDENCE_CHARS]
            out.append(
                NormalizedSkillRecord(
                    skill_id=tax_sk.id if tax_sk is not None else None,
                    raw_name=target_name,
                    normalized_name=tax_sk.canonical_name if tax_sk is not None else None,
                    category=tax_sk.category if tax_sk is not None else "concept",
                    evidence=inferred_ev or f"Implied by {src_canon}",
                    source="inferred",
                    confidence=0.75,
                    match_tier="exact_alias",
                )
            )
            present_keys.add(t_key)

    # 3. Competitive programming evidence -> Data Structures & Algorithms (source="inferred").
    if extracted_text.strip() and _DSA_CANONICAL.lower() not in present_keys:
        for raw_line in extracted_text.splitlines():
            line = raw_line.strip()
            if not line or not _CP_PLATFORM_RE.search(line):
                continue
            if _has_disqualifying_claim(line):
                continue
            verified = verify_snippet_in_text(line[:MAX_EVIDENCE_CHARS], source_text=extracted_text)
            if verified is None:
                continue
            verified_ev, clause = verified
            if _has_disqualifying_claim(clause):
                continue
            scrubbed_ev = scrub_narrative_text(verified_ev)[:MAX_EVIDENCE_CHARS]
            if len(scrubbed_ev) < 3:
                continue
            tax_sk = by_canon_lower.get(_DSA_CANONICAL.lower())
            out.append(
                NormalizedSkillRecord(
                    skill_id=tax_sk.id if tax_sk is not None else None,
                    raw_name=_DSA_CANONICAL,
                    normalized_name=tax_sk.canonical_name if tax_sk is not None else None,
                    category=tax_sk.category if tax_sk is not None else "concept",
                    evidence=scrubbed_ev,
                    source="inferred",
                    confidence=0.75,
                    match_tier="exact_alias",
                )
            )
            present_keys.add(_DSA_CANONICAL.lower())
            break

    return out

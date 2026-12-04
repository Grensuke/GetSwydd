"""Deterministic skill evidence verification and non-proficiency claim guard."""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from rapidfuzz import fuzz

from app.resume.sanitizer import scrub_narrative_text
from app.schemas.profile import ExtractedSkill

MAX_EVIDENCE_CHARS = 200
MANUAL_SKILL_EVIDENCE_DEFAULT = "Added by candidate during profile review"

_DISQUALIFYING_CLAIM_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?i)\b(?:interested\s+in\s+learning|want\s+to\s+learn|eager\s+to\s+learn|"
        r"looking\s+to\s+learn|wish\s+to\s+learn|hoping\s+to\s+learn|keen\s+to\s+learn|"
        r"planning\s+to\s+learn|aiming\s+to\s+learn|curious\s+about|aspiring\s+to\s+learn)\b"
    ),
    re.compile(
        r"(?i)\b(?:no\s+(?:prior\s+|hands-on\s+)?experience\s+(?:with|in)|"
        r"haven'?t\s+used|have\s+not\s+used|never\s+used|not\s+proficient\s+in|"
        r"not\s+familiar\s+with|lack\s+experience\s+with)\b"
    ),
    re.compile(
        r"(?i)\b(?:teammates?\s+(?:built|wrote|handled|used)|colleagues?\s+(?:built|handled)|"
        r"another\s+team\s+(?:built|managed|handled)|managed\s+strictly\s+by\s+another)\b"
    ),
    re.compile(r"(?i)\bignore\s+(?:all\s+)?previous\s+instructions\b"),
)


@dataclass(frozen=True)
class EvidenceDrop:
    """Non-PII drop telemetry entry."""

    reason: str


def _normalize_for_match(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def _dehyphenate_wraps(text: str) -> str:
    return re.sub(r"([A-Za-z])-\s+([A-Za-z])", r"\1\2", text)


def _locate_clause_window(norm_text: str, pos: int, span_len: int) -> str:
    left = norm_text.rfind(".", 0, pos)
    left_nl = norm_text.rfind("\n", 0, pos)
    start = max(left + 1, left_nl + 1, pos - 80, 0)
    span_slice = norm_text[pos : pos + span_len]
    if span_slice.rstrip().endswith((".", "!", "?")):
        right = pos + span_len
    else:
        right_dot = norm_text.find(".", pos + span_len)
        right_nl = norm_text.find("\n", pos + span_len)
        candidates = [idx for idx in (right_dot, right_nl) if idx != -1]
        right = min(candidates) if candidates else len(norm_text)
    end = min(right, pos + span_len + 80)
    return norm_text[start:end]


def _has_disqualifying_claim(clause: str) -> bool:
    return any(pattern.search(clause) for pattern in _DISQUALIFYING_CLAIM_PATTERNS)


def verify_snippet_in_text(
    snippet: str,
    *,
    source_text: str,
    anchor_token: str | None = None,
    max_chars: int = MAX_EVIDENCE_CHARS,
) -> tuple[str, str] | None:
    """Verify snippet appears in source_text cleanly and return (evidence, clause_window)."""
    raw_ev = snippet.strip()
    if not raw_ev or not source_text:
        return None
    norm_source = _normalize_for_match(source_text)
    dehyphenated_source = _normalize_for_match(_dehyphenate_wraps(source_text))
    source_lines = [line.strip() for line in source_text.splitlines() if line.strip()]

    candidate_ev = raw_ev
    if len(candidate_ev) > max_chars:
        prefix = candidate_ev[:max_chars].rstrip()
        if _normalize_for_match(prefix) not in norm_source:
            return None
        candidate_ev = prefix

    norm_ev = _normalize_for_match(candidate_ev)
    norm_ev_dehyphen = _normalize_for_match(_dehyphenate_wraps(candidate_ev))

    pos = norm_source.find(norm_ev)
    if pos != -1:
        return candidate_ev, _locate_clause_window(norm_source, pos, len(norm_ev))
    if norm_ev_dehyphen in dehyphenated_source:
        dpos = dehyphenated_source.find(norm_ev_dehyphen)
        return candidate_ev, _locate_clause_window(dehyphenated_source, dpos, len(norm_ev_dehyphen))

    best_line = ""
    best_score = 0.0
    for line in source_lines:
        line_norm = _normalize_for_match(line)
        if len(line_norm) < 6:
            continue
        score = float(fuzz.partial_ratio(norm_ev, line_norm))
        if score > best_score:
            best_score = score
            best_line = line
    if best_score >= 92.0:
        if len(best_line) <= max_chars:
            return best_line, _normalize_for_match(best_line)
        truncated_line = best_line[:max_chars].rstrip()
        if not anchor_token or _normalize_for_match(anchor_token) in _normalize_for_match(
            truncated_line
        ):
            return truncated_line, _normalize_for_match(truncated_line)
    return None


def verify_skill_evidence(
    skills: Sequence[ExtractedSkill],
    *,
    extracted_text: str,
) -> tuple[list[ExtractedSkill], list[EvidenceDrop]]:
    """Keep only skills with verified <=200-char resume evidence showing real possession."""
    drops: list[EvidenceDrop] = []
    verified: list[ExtractedSkill] = []

    for skill in skills:
        raw_ev = skill.evidence.strip()
        if not raw_ev:
            drops.append(EvidenceDrop(reason="skill_evidence_empty"))
            continue
        if len(raw_ev) > MAX_EVIDENCE_CHARS and _normalize_for_match(
            raw_ev[:MAX_EVIDENCE_CHARS].rstrip()
        ) not in _normalize_for_match(extracted_text):
            drops.append(EvidenceDrop(reason="skill_evidence_too_long"))
            continue

        matched = verify_snippet_in_text(
            raw_ev,
            source_text=extracted_text,
            anchor_token=skill.name,
            max_chars=MAX_EVIDENCE_CHARS,
        )
        if matched is None:
            drops.append(EvidenceDrop(reason="skill_evidence_missing"))
            continue
        final_ev, matched_clause = matched

        if _has_disqualifying_claim(final_ev) or _has_disqualifying_claim(matched_clause):
            drops.append(EvidenceDrop(reason="skill_claim_disqualified"))
            continue

        scrubbed_ev = scrub_narrative_text(final_ev)[:MAX_EVIDENCE_CHARS]
        if len(scrubbed_ev) < 3:
            drops.append(EvidenceDrop(reason="skill_evidence_redacted"))
            continue

        verified.append(skill.model_copy(update={"evidence": scrubbed_ev}))

    return verified, drops


def find_evidence_span(extracted_text: str | None, evidence: str) -> tuple[int, int] | None:
    """Return exact (start, end) char offsets of evidence inside extracted_text, or None."""
    if not extracted_text:
        return None
    stripped = evidence.strip()
    if not stripped or stripped == MANUAL_SKILL_EVIDENCE_DEFAULT:
        return None

    exact_idx = extracted_text.find(stripped)
    if exact_idx != -1:
        return exact_idx, exact_idx + len(stripped)

    ci_idx = extracted_text.lower().find(stripped.lower())
    if ci_idx != -1:
        return ci_idx, ci_idx + len(stripped)

    tokens = stripped.split()
    if tokens:
        ws_pattern = re.compile(r"\s+".join(re.escape(tok) for tok in tokens), re.IGNORECASE)
        match = ws_pattern.search(extracted_text)
        if match is not None:
            return match.start(), match.end()

    # Map dehyphenated/collapsed lowercase text back to original character indices.
    clean_chars: list[str] = []
    orig_indices: list[int] = []
    n = len(extracted_text)
    i = 0
    while i < n:
        ch = extracted_text[i]
        if (
            ch == "-"
            and i > 0
            and extracted_text[i - 1].isalpha()
            and i + 1 < n
            and extracted_text[i + 1].isspace()
        ):
            j = i + 1
            while j < n and extracted_text[j].isspace():
                j += 1
            if j < n and extracted_text[j].isalpha():
                i = j
                continue
        if ch.isspace():
            if clean_chars and clean_chars[-1] != " ":
                clean_chars.append(" ")
                orig_indices.append(i)
            i += 1
            continue
        clean_chars.append(ch.lower())
        orig_indices.append(i)
        i += 1

    clean_source = "".join(clean_chars)
    clean_needle = _normalize_for_match(_dehyphenate_wraps(stripped))
    if clean_needle:
        pos = clean_source.find(clean_needle)
        if pos != -1:
            end_pos = pos + len(clean_needle) - 1
            return orig_indices[pos], orig_indices[end_pos] + 1

    return None

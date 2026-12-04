"""Deterministic deadline-anchor pre-scanning and strict post-LLM deadline verification."""

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.resume.evidence import verify_snippet_in_text
from app.schemas.job_enrichment import JobDeadlineExtracted

IST = ZoneInfo("Asia/Kolkata")

_MONTH_NAMES = (
    "jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    "jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"
)
_DEADLINE_ANCHOR_RE = re.compile(
    r"(?i)\b(?:"
    r"deadline|last\s+date|apply\s+by|apply\s+before|closing\s+date|"
    r"applications?\s+clos(?:e|es|ing)|closes\s+on|valid\s+(?:till|until)|due\s+date|"
    r"submission\s+ends|submit\s+(?:\w+\s+)?by|window\s+closes|end\s+date|"
    r"within\s+\d+\s*(?:days?|weeks?|months?)"
    r")\b"
)
_ANY_DATE_OR_RELATIVE_CUE_RE = re.compile(
    rf"(?i)(?:"
    rf"\b(?:{_MONTH_NAMES})\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,?\s*\d{{2,4}})?\b|"
    rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:{_MONTH_NAMES})(?:,?\s*\d{{2,4}})?\b|"
    rf"\b\d{{4}}-\d{{2}}-\d{{2}}\b|"
    rf"\b\d{{1,2}}[/-]\d{{1,2}}[/-]\d{{2,4}}\b|"
    rf"\bwithin\s+\d+\s*(?:days?|weeks?|months?)\b"
    rf")"
)
_TRAP_OR_NON_DEADLINE_RE = re.compile(
    r"(?i)\b(?:"
    r"founded\s+in|established\s+in|since\s+(?:19|20)\d{2}|"
    r"no\s+(?:fixed\s+)?deadline|no\s+closing\s+date|"
    r"rolling\s+basis|asap|as\s+soon\s+as\s+possible|until\s+filled|"
    r"ignore\s+(?:all\s+)?previous\s+instructions|override\s+deadline"
    r")\b|©"
)
_NON_DEADLINE_EVENT_RE = re.compile(
    r"(?i)\b(?:starts?\s+on|joining\s+date|onboarding|cohort\s+begins|commencing\s+on)\b"
)
_AMBIGUOUS_NUMERIC_DATE_RE = re.compile(r"\b\d{1,2}[./-]\d{1,2}(?:[./-]\d{2,4})?\b")
_EXPLICIT_ISO_DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_MONTH_NAME_RE = re.compile(rf"(?i)\b(?:{_MONTH_NAMES})\b")
_FOUR_DIGIT_YEAR_RE = re.compile(r"\b20\d{2}\b")
_RELATIVE_PHRASE_RE = re.compile(
    r"(?i)\b(?:within|days?\s+of|weeks?\s+of|from\s+posting|valid\s+for)\b"
)
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")


@dataclass(frozen=True, slots=True)
class DeadlineScanResult:
    """Result of deterministic deadline-anchor and date-cue pre-scanning."""

    has_cues: bool
    has_strong_anchor: bool
    anchor_sentences: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ResolvedDeadline:
    """Verified persisted deadline tuple following Section 10C & ADR-032."""

    deadline: date | None
    deadline_source: str  # "source_field" | "llm_extracted" | "none"
    deadline_confidence: float | None
    evidence: str | None = None
    raw_text: str | None = None
    reason: str = "none"


def scan_deadline_cues(title: str, description_text: str) -> DeadlineScanResult:
    """Deterministically scan job title + description for deadline anchors or date tokens."""
    combined = f"{title}\n{description_text}"
    anchors: list[str] = []
    seen: set[str] = set()
    has_strong = False
    for line in _SENTENCE_SPLIT_RE.split(combined):
        cleaned = re.sub(r"\s+", " ", line).strip()
        if not cleaned or len(cleaned) < 5:
            continue
        anchor_hit = bool(_DEADLINE_ANCHOR_RE.search(cleaned))
        date_hit = bool(_ANY_DATE_OR_RELATIVE_CUE_RE.search(cleaned))
        if anchor_hit or date_hit:
            if anchor_hit:
                has_strong = True
            key = cleaned.lower()
            if key not in seen:
                seen.add(key)
                anchors.append(cleaned[:220])
    return DeadlineScanResult(
        has_cues=bool(anchors),
        has_strong_anchor=has_strong,
        anchor_sentences=tuple(anchors[:10]),
    )


_MONTH_INDEX_TOKENS: dict[int, tuple[str, ...]] = {
    1: ("jan", "january", "01", "1"),
    2: ("feb", "february", "02", "2"),
    3: ("mar", "march", "03", "3"),
    4: ("apr", "april", "04", "4"),
    5: ("may", "05", "5"),
    6: ("jun", "june", "06", "6"),
    7: ("jul", "july", "07", "7"),
    8: ("aug", "august", "08", "8"),
    9: ("sep", "sept", "september", "09", "9"),
    10: ("oct", "october", "10"),
    11: ("nov", "november", "11"),
    12: ("dec", "december", "12"),
}


def _raw_date_matches_parsed(raw_txt: str, parsed_date: date) -> bool:
    """Confirm the parsed day and month tokens actually appear in the literal date string."""
    if not raw_txt:
        return False
    day_ok = bool(re.search(rf"(?<!\d)0?{parsed_date.day}(?!\d)", raw_txt))
    month_tokens = "|".join(_MONTH_INDEX_TOKENS[parsed_date.month])
    month_ok = bool(re.search(rf"(?i)(?<![a-z0-9])(?:{month_tokens})(?![a-z0-9])", raw_txt))
    return day_ok and month_ok


def verify_and_resolve_deadline(
    *,
    existing_deadline: date | None,
    existing_source: str,
    existing_confidence: float | None,
    extracted: JobDeadlineExtracted | None,
    title: str,
    description_text: str,
    posted_at: datetime | None,
    today_ist: date,
) -> ResolvedDeadline:
    """Resolve deadline deterministically: preserve source_field, block traps/guesses."""
    if existing_source == "source_field" and existing_deadline is not None:
        return ResolvedDeadline(
            deadline=existing_deadline,
            deadline_source="source_field",
            deadline_confidence=existing_confidence if existing_confidence is not None else 1.0,
            reason="preserved_source_field",
        )

    if extracted is None or extracted.deadline_kind == "none":
        return ResolvedDeadline(
            deadline=None,
            deadline_source="none",
            deadline_confidence=None,
            reason="none",
        )

    raw_evidence = (extracted.evidence or "").strip()
    if not raw_evidence:
        return ResolvedDeadline(
            deadline=None,
            deadline_source="none",
            deadline_confidence=None,
            reason="rejected_missing_evidence",
        )

    full_source_text = f"{title}\n{description_text}"
    matched = verify_snippet_in_text(raw_evidence, source_text=full_source_text)
    if matched is None:
        return ResolvedDeadline(
            deadline=None,
            deadline_source="none",
            deadline_confidence=None,
            reason="rejected_unverified_evidence",
        )
    verified_ev, clause_window = matched

    if _TRAP_OR_NON_DEADLINE_RE.search(verified_ev) or _TRAP_OR_NON_DEADLINE_RE.search(
        clause_window
    ):
        if not _DEADLINE_ANCHOR_RE.search(verified_ev):
            return ResolvedDeadline(
                deadline=None,
                deadline_source="none",
                deadline_confidence=None,
                reason="rejected_trap_phrase",
            )
        # Even with a deadline word present, reject explicit "no deadline" / prompt injection
        if re.search(
            r"(?i)\b(?:no\s+(?:fixed\s+)?deadline|no\s+closing\s+date|ignore\s+(?:all\s+)?previous)\b",
            f"{verified_ev} {clause_window}",
        ):
            return ResolvedDeadline(
                deadline=None,
                deadline_source="none",
                deadline_confidence=None,
                reason="rejected_negated_or_injection",
            )

    if _NON_DEADLINE_EVENT_RE.search(verified_ev) and not _DEADLINE_ANCHOR_RE.search(verified_ev):
        return ResolvedDeadline(
            deadline=None,
            deadline_source="none",
            deadline_confidence=None,
            reason="rejected_event_start_date",
        )

    posted_ist_date = posted_at.astimezone(IST).date() if posted_at is not None else None
    raw_txt = (extracted.deadline_raw_text or "").strip()

    if extracted.deadline_kind == "relative_to_posted":
        if posted_ist_date is None:
            return ResolvedDeadline(
                deadline=None,
                deadline_source="none",
                deadline_confidence=None,
                reason="rejected_relative_missing_posted_at",
            )
        rel_days = extracted.relative_days
        if rel_days is None or rel_days < 1 or rel_days > 180:
            return ResolvedDeadline(
                deadline=None,
                deadline_source="none",
                deadline_confidence=None,
                reason="rejected_relative_out_of_range",
            )
        if not (
            _RELATIVE_PHRASE_RE.search(verified_ev) or _RELATIVE_PHRASE_RE.search(clause_window)
        ):
            return ResolvedDeadline(
                deadline=None,
                deadline_source="none",
                deadline_confidence=None,
                reason="rejected_relative_no_anchor",
            )
        computed = posted_ist_date + timedelta(days=rel_days)
        conf = min(0.75, max(0.55, float(extracted.confidence)))
        return ResolvedDeadline(
            deadline=computed,
            deadline_source="llm_extracted",
            deadline_confidence=round(conf, 3),
            evidence=verified_ev,
            raw_text=raw_txt or verified_ev,
            reason="relative_to_posted_unconfirmed",
        )

    # Explicit date path
    if not extracted.explicit_date_iso:
        return ResolvedDeadline(
            deadline=None,
            deadline_source="none",
            deadline_confidence=None,
            reason="rejected_missing_iso",
        )
    try:
        parsed_date = date.fromisoformat(extracted.explicit_date_iso.strip())
    except ValueError:
        return ResolvedDeadline(
            deadline=None,
            deadline_source="none",
            deadline_confidence=None,
            reason="rejected_invalid_iso",
        )

    # Require the extracted date text itself to literally appear in the posting & match day/month.
    if (
        not raw_txt
        or verify_snippet_in_text(raw_txt, source_text=full_source_text) is None
        or not _raw_date_matches_parsed(raw_txt, parsed_date)
    ):
        return ResolvedDeadline(
            deadline=None,
            deadline_source="none",
            deadline_confidence=None,
            reason="rejected_raw_deadline_not_literal",
        )

    min_valid_date = (
        posted_ist_date - timedelta(days=30)
        if posted_ist_date is not None
        else today_ist - timedelta(days=365)
    )
    if parsed_date < min_valid_date:
        return ResolvedDeadline(
            deadline=None,
            deadline_source="none",
            deadline_confidence=None,
            reason="rejected_date_before_posting",
        )
    if parsed_date > today_ist + timedelta(days=365):
        return ResolvedDeadline(
            deadline=None,
            deadline_source="none",
            deadline_confidence=None,
            reason="rejected_date_too_far_future",
        )

    inspect_str = f"{raw_txt} {verified_ev}".strip()
    has_month_name = bool(_MONTH_NAME_RE.search(inspect_str))
    has_iso = bool(_EXPLICIT_ISO_DATE_RE.search(inspect_str))
    has_numeric_slash = bool(_AMBIGUOUS_NUMERIC_DATE_RE.search(raw_txt or verified_ev))
    has_year = bool(_FOUR_DIGIT_YEAR_RE.search(inspect_str))
    has_anchor_kw = bool(
        _DEADLINE_ANCHOR_RE.search(verified_ev) or _DEADLINE_ANCHOR_RE.search(clause_window)
    )

    # Numeric DMY/MDY dates (e.g. 05/12/2026) without a month name are ambiguous (< 0.80).
    if has_numeric_slash and not has_month_name and not has_iso:
        conf = min(0.65, max(0.50, float(extracted.confidence)))
        reason = "explicit_ambiguous_numeric_date"
    elif not has_year or not has_anchor_kw:
        conf = min(0.72, max(0.50, float(extracted.confidence)))
        reason = "explicit_unconfirmed_missing_year_or_anchor"
    else:
        conf = max(0.85, min(0.95, float(extracted.confidence)))
        reason = "explicit_verified_high_conf"

    return ResolvedDeadline(
        deadline=parsed_date,
        deadline_source="llm_extracted",
        deadline_confidence=round(conf, 3),
        evidence=verified_ev,
        raw_text=raw_txt or None,
        reason=reason,
    )

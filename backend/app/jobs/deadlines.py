"""Deterministic deadline-anchor pre-scanning and strict post-LLM deadline verification."""

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.resume.evidence import verify_snippet_in_text
from app.schemas.job_enrichment import JobDeadlineExtracted

IST = ZoneInfo("Asia/Kolkata")

_MONTH_NAMES = (
    "jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    "jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"
)
_APPLICATION_DEADLINE_ANCHOR_RE = re.compile(
    r"(?i)\b(?:"
    r"application\s+deadlines?|"
    r"apply\s+(?:by|before|on\s+or\s+before|till|until)|"
    r"last\s+date(?:\s+(?:to\s+apply|for\s+applications?|for\s+submission|of\s+submission))?|"
    r"closing\s+date(?:\s+for\s+applications?)?|"
    r"applications?\s+clos(?:e|es|ing)|"
    r"registration\s+clos(?:e|es|ing)|"
    r"application\s+window\s+(?:is\s+expected\s+to\s+)?clos(?:e|es|ing)(?:\s+on)?|"
    r"submission\s+ends|"
    r"submit\s+(?:your\s+)?(?:application|applications|portfolio|resume)\s+by|"
    r"(?:application\s+|apply\s+)due\s+date|"
    r"due\s+date\s+(?:to\s+apply|for\s+applications?|for\s+submission)|"
    r"valid\s+(?:till|until)\s+(?:(?:" + _MONTH_NAMES + r")|\d)"
    r")\b"
)
# Bare 'deadline:' / 'closes on' only counts as an anchor when NOT tied to non-application work.
_GENERIC_DEADLINE_LABEL_RE = re.compile(
    r"(?i)(?:^|\b)(?:deadline|closes\s+on|valid\s+(?:till|until)|within\s+\d+\s*(?:days?|weeks?|months?))\b"
)
_APPLICATION_CONTEXT_HINT_RE = re.compile(
    r"(?i)\b(?:apply|application|applying|applicant|candidate|registration|"
    r"submission|internship|role|job|posting|opening|position|portal|form)\b"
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
_NON_APPLICATION_CONTEXT_RE = re.compile(
    r"(?i)\b(?:"
    r"invoices?|billing|payments?|accounts\s+payable|accounts\s+receivable|payouts?|"
    r"project\s+deadlines?|deliverables?|milestones?|deadline[- ]driven|tight\s+deadlines?|"
    r"meet\s+(?:accuracy|turnaround|project|client)?\s*deadlines?|sprints?|"
    r"interviews?(?:\s+date)?|online\s+test|coding\s+test|assessment(?:\s+date)?|"
    r"exam(?:ination)?(?:\s+date)?|test\s+date|results?\s+date|shortlist|"
    r"starts?\s+on|starting\s+on|joining\s+date|immediate\s+joining|onboarding|"
    r"cohort\s+begins|commencing\s+on|expected\s+graduation|"
    r"internship\s+(?:period|duration)|program\s+(?:period|duration|dates?)|"
    r"available\s+from|"
    r"published\s+(?:in|on)|fortune\s+500|"
    r"reapply\b|reply\s+to\s+your\s+request|respond\s+within"
    r")\b"
)
_AMBIGUOUS_NUMERIC_DATE_RE = re.compile(r"\b\d{1,2}[./-]\d{1,2}(?:[./-]\d{2,4})?\b")
_NUMERIC_DATE_PARTS_RE = re.compile(r"(?<!\d)(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})(?!\d)")
_EXPLICIT_MDY_HINT_RE = re.compile(r"(?i)\bmm[./-]dd(?:[./-]yy(?:yy)?)?\b")
_EXPLICIT_DMY_HINT_RE = re.compile(r"(?i)\bdd[./-]mm(?:[./-]yy(?:yy)?)?\b")
_EXPLICIT_ISO_DATE_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_MONTH_NAME_RE = re.compile(rf"(?i)\b(?:{_MONTH_NAMES})\b")
_FOUR_DIGIT_YEAR_RE = re.compile(r"\b20\d{2}\b")
_RELATIVE_PHRASE_RE = re.compile(
    r"(?i)\b(?:within|days?\s+of|weeks?\s+of|from\s+posting|valid\s+for)\b"
)
# Split flattened metadata headers (e.g. "Closing Date: Hybrid Worker Date: 18 Nov 2026")
# before field labels or Title-Case "Key:" headers without breaking times or URLs.
_FIELD_HEADER_SPLIT_RE = re.compile(
    r"(?<=\s)(?=(?:"
    r"Closing\s+[Dd]ate|Application\s+[Dd]eadline|Last\s+[Dd]ate(?:\s+to\s+apply)?|"
    r"Deadline(?:\s+for\s+Applications)?|Due\s+[Dd]ate|Posting\s+[Dd]ate|Posted\s+(?:[Dd]ate|[Oo]n)|"
    r"Date\s+of\s+Last\s+Update|Last\s+Update(?:d)?|Target\s+Start\s+[Dd]ate|"
    r"Start\s+[Dd]ate|End\s+[Dd]ate|Job\s+[Tt]itle|Employment\s+[Tt]ype|"
    r"Area\s+of\s+Interest|Role\s+Workstyle|Brand|Location|"
    r"(?<!Closing\s)(?<!Application\s)(?<!Due\s)(?<!Last\s)(?<!Start\s)(?<!End\s)"
    r"(?<!Posting\s)(?<!Posted\s)(?<!Target\s)(?<!Joining\s)(?<!Interview\s)"
    r"(?<!Test\s)(?<!Exam\s)(?<!Expiry\s)Date"
    r")\s*:(?!\d|//))"
)
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")
_CLAUSE_SPLIT_RE = re.compile(r"[;\n]+|(?<=[.!?])\s+")
_INTERVENING_HEADER_RE = re.compile(r"[A-Za-z][A-Za-z0-9 &/()-]{0,35}\s*:(?!\d|//)")
_EMPTY_FIELD_NOISE_RE = re.compile(
    r"(?i)\b(?:n/?a|tbd|tba|nil|none|not\s+applicable|hybrid\s+worker|workstyle|"
    r"role\s+workstyle|posted|posting\s+date|published|updated|job\s+description)\b"
)
_ALLOWED_GAP_CONNECTORS = frozenset(
    {
        "on",
        "by",
        "before",
        "is",
        "at",
        "till",
        "until",
        "for",
        "to",
        "of",
        "the",
        "no",
        "later",
        "than",
        "or",
        "expected",
        "close",
        "apply",
        "application",
        "applications",
        "submit",
        "submitted",
        "received",
        "please",
        "online",
        "portal",
        "mm",
        "dd",
        "yyyy",
        "yy",
    }
)
_UTC_TIMESTAMP_RE = re.compile(
    r"(?i)\b(?:(\d{1,2}):(\d{2})\s*(am|pm)?|(\d{1,2})\s*(am|pm))\s*(?:\(\s*)?(?:UTC|GMT)(?:\s*\))?\b"
    r"|\b(\d{1,2}):(\d{2})(?::\d{2})?Z\b"
)
_DMY_MONTH_RE = re.compile(
    rf"(?i)\b(\d{{1,2}})(?!\d)(?:st|nd|rd|th)?\s+(?:of\s+)?({_MONTH_NAMES})(?:,?\s*(\d{{2,4}})(?!\d))?\b"
)
_MDY_MONTH_RE = re.compile(
    rf"(?i)\b({_MONTH_NAMES})\s+(\d{{1,2}})(?!\d)(?:st|nd|rd|th)?(?:,?\s*(\d{{2,4}})(?!\d))?\b"
)
_MONTH_LOOKUP: dict[str, int] = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}


def _has_application_deadline_anchor(text: str) -> bool:
    """Return True only when text states an application-specific deadline anchor."""
    if _APPLICATION_DEADLINE_ANCHOR_RE.search(text):
        return True
    if _NON_APPLICATION_CONTEXT_RE.search(text):
        return False
    return bool(_GENERIC_DEADLINE_LABEL_RE.search(text))


def _norm_ws_lower(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def _split_clauses_with_fields(text: str) -> list[str]:
    """Split text at sentence/clause delimiters AND flattened metadata Key: boundaries."""
    out: list[str] = []
    for piece in _CLAUSE_SPLIT_RE.split(text):
        for seg in _FIELD_HEADER_SPLIT_RE.split(piece):
            cleaned = seg.strip()
            if cleaned:
                out.append(cleaned)
    return out


def _has_empty_or_intervening_field_gap(text: str, target_token: str) -> bool:
    """Reject empty deadline headers that capture a separate subsequent field's date."""
    norm_text = re.sub(r"\s+", " ", text).strip()
    norm_lower = norm_text.lower()
    norm_tok = _norm_ws_lower(target_token)
    if not norm_tok:
        return True
    tok_pos = norm_lower.find(norm_tok)
    if tok_pos == -1:
        return False

    prefix = norm_text[:tok_pos]
    anchors = list(_APPLICATION_DEADLINE_ANCHOR_RE.finditer(prefix))
    if not anchors:
        anchors = list(_GENERIC_DEADLINE_LABEL_RE.finditer(prefix))

    if not anchors:
        return bool(
            re.search(
                r"(?i)(?:^|\b)(?:"
                r"(?<!Closing\s)(?<!Application\s)(?<!Due\s)(?<!Last\s)date|"
                r"posted\s+(?:date|on)|posting\s+date|"
                r"published(?:\s+date|\s+on)?|last\s+update(?:d)?|updated(?:\s+date|\s+on)?"
                r")\s*:\s*$",
                prefix,
            )
        )

    last_anchor = anchors[-1]
    gap = prefix[last_anchor.end() :]
    has_colon = gap.lstrip().startswith(":")
    gap_body = gap.lstrip(": \t-–—")
    if not gap_body:
        return False
    if _INTERVENING_HEADER_RE.search(gap_body) or _EMPTY_FIELD_NOISE_RE.search(gap_body):
        return True
    if has_colon:
        cleaned_gap = re.sub(r"(?i)\((?:mm|dd)[./-](?:dd|mm)(?:[./-]y{2,4})?\)", " ", gap_body)
        words = [w.lower() for w in re.findall(r"[A-Za-z]{2,}", cleaned_gap)]
        non_connectors = [
            w for w in words if w not in _ALLOWED_GAP_CONNECTORS and w not in {"utc", "gmt", "ist"}
        ]
        if len(non_connectors) >= 2:
            return True
    return False


def _parse_utc_time(context_text: str) -> tuple[int, int] | None:
    """Extract (hour_24, minute) when context explicitly states a UTC/GMT/Z clock time."""
    m = _UTC_TIMESTAMP_RE.search(context_text)
    if m is None:
        return None
    if m.group(1) is not None:
        hour, minute, ampm = int(m.group(1)), int(m.group(2)), (m.group(3) or "").lower()
    elif m.group(4) is not None:
        hour, minute, ampm = int(m.group(4)), 0, m.group(5).lower()
    else:
        hour, minute, ampm = int(m.group(6)), int(m.group(7)), ""

    if minute < 0 or minute > 59:
        return None
    if ampm:
        if hour < 1 or hour > 12:
            return None
        if ampm == "am":
            hour = 0 if hour == 12 else hour
        elif ampm == "pm":
            hour = 12 if hour == 12 else hour + 12
    elif hour < 0 or hour > 23:
        return None
    return hour, minute


def _extract_non_numeric_source_date(raw_txt: str, *, fallback_year: int) -> date | None:
    """Extract calendar source date from ISO or month-name literal text before TZ shifting."""
    iso_m = _EXPLICIT_ISO_DATE_RE.search(raw_txt)
    if iso_m:
        try:
            return date(int(iso_m.group(1)), int(iso_m.group(2)), int(iso_m.group(3)))
        except ValueError:
            return None

    dmy_m = _DMY_MONTH_RE.search(raw_txt)
    if dmy_m:
        month_num = _MONTH_LOOKUP.get(dmy_m.group(2).lower())
        if month_num is not None:
            y_str = dmy_m.group(3)
            year = (
                (2000 + int(y_str) if len(y_str) == 2 else int(y_str)) if y_str else fallback_year
            )
            try:
                return date(year, month_num, int(dmy_m.group(1)))
            except ValueError:
                return None

    mdy_m = _MDY_MONTH_RE.search(raw_txt)
    if mdy_m:
        month_num = _MONTH_LOOKUP.get(mdy_m.group(1).lower())
        if month_num is not None:
            y_str = mdy_m.group(3)
            year = (
                (2000 + int(y_str) if len(y_str) == 2 else int(y_str)) if y_str else fallback_year
            )
            try:
                return date(year, month_num, int(mdy_m.group(2)))
            except ValueError:
                return None
    return None


def _date_in_same_sentence_as_evidence(
    *,
    full_source_text: str,
    verified_ev: str,
    clause_window: str,
    target_token: str,
) -> tuple[bool, str | None]:
    """Verify target_token and verified_ev share a single sentence/field without trap context.

    Returns ``(is_colocated, matched_clause)``. Splits flattened metadata headers (e.g.
    ``Closing Date: ... Date: ...``) alongside sentence delimiters so unrelated adjacent fields
    cannot borrow an empty deadline label.
    """
    norm_ev = _norm_ws_lower(verified_ev)
    norm_tok = _norm_ws_lower(target_token)
    if not norm_ev or not norm_tok:
        return False, None

    # 1. Exact same sentence & field segment check on full_source_text
    for sent in _SENTENCE_SPLIT_RE.split(full_source_text):
        norm_sent = _norm_ws_lower(sent)
        if not norm_sent:
            continue
        if (norm_ev in norm_sent or norm_sent in norm_ev) and norm_tok in norm_sent:
            for sub in _split_clauses_with_fields(sent):
                sub_norm = _norm_ws_lower(sub)
                if norm_tok in sub_norm:
                    return True, sub.strip()
            return True, sent.strip()

    # 2. Same clause_window check (already bounded by sentence/newline delimiters in evidence.py)
    norm_win = _norm_ws_lower(clause_window)
    if norm_tok in norm_win:
        for sub in _split_clauses_with_fields(clause_window):
            sub_norm = _norm_ws_lower(sub)
            if norm_tok in sub_norm:
                return True, sub.strip()
        return True, clause_window.strip()
    if norm_tok in norm_ev:
        for sub in _split_clauses_with_fields(verified_ev):
            sub_norm = _norm_ws_lower(sub)
            if norm_tok in sub_norm:
                return True, sub.strip()
        return True, verified_ev.strip()
    return False, None


@dataclass(frozen=True, slots=True)
class DeadlineScanResult:
    """Result of deterministic deadline-anchor and date-cue pre-scanning."""

    has_cues: bool
    has_strong_anchor: bool
    anchor_sentences: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ResolvedDeadline:
    """Verified persisted deadline tuple following Section 10C & ADR-032/033/034."""

    deadline: date | None
    deadline_source: str  # "source_field" | "llm_extracted" | "none"
    deadline_confidence: float | None
    evidence: str | None = None
    raw_text: str | None = None
    reason: str = "none"
    review_required: bool = False
    unverified_candidate: str | None = None
    chronology_anomaly: bool = False


def scan_deadline_cues(title: str, description_text: str) -> DeadlineScanResult:
    """Deterministically scan job title + description for application-deadline anchors/cues."""
    combined = f"{title}\n{description_text}"
    anchors: list[str] = []
    seen: set[str] = set()
    has_strong = False
    for sent in _SENTENCE_SPLIT_RE.split(combined):
        for seg in _FIELD_HEADER_SPLIT_RE.split(sent):
            cleaned = re.sub(r"\s+", " ", seg).strip()
            if not cleaned or len(cleaned) < 5:
                continue
            is_non_app = bool(_NON_APPLICATION_CONTEXT_RE.search(cleaned))
            explicit_app_hit = bool(_APPLICATION_DEADLINE_ANCHOR_RE.search(cleaned))
            generic_anchor_hit = bool(_GENERIC_DEADLINE_LABEL_RE.search(cleaned)) and not is_non_app
            anchor_hit = explicit_app_hit or generic_anchor_hit
            date_hit = bool(_ANY_DATE_OR_RELATIVE_CUE_RE.search(cleaned)) and not (
                is_non_app and not explicit_app_hit
            )
            if anchor_hit or date_hit:
                if (
                    explicit_app_hit
                    and (bool(_ANY_DATE_OR_RELATIVE_CUE_RE.search(cleaned)) or ":" not in cleaned)
                ) or (
                    generic_anchor_hit
                    and (
                        _APPLICATION_CONTEXT_HINT_RE.search(cleaned)
                        or bool(_ANY_DATE_OR_RELATIVE_CUE_RE.search(cleaned))
                    )
                ):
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
        if not _APPLICATION_DEADLINE_ANCHOR_RE.search(verified_ev):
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

    if _NON_APPLICATION_CONTEXT_RE.search(
        verified_ev
    ) and not _APPLICATION_DEADLINE_ANCHOR_RE.search(verified_ev):
        return ResolvedDeadline(
            deadline=None,
            deadline_source="none",
            deadline_confidence=None,
            reason="rejected_non_application_context",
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
        rel_target = raw_txt or verified_ev
        rel_colocated, rel_clause = _date_in_same_sentence_as_evidence(
            full_source_text=full_source_text,
            verified_ev=verified_ev,
            clause_window=clause_window,
            target_token=rel_target,
        )
        if not rel_colocated or (
            rel_clause
            and _NON_APPLICATION_CONTEXT_RE.search(rel_clause)
            and not _APPLICATION_DEADLINE_ANCHOR_RE.search(rel_clause)
        ):
            return ResolvedDeadline(
                deadline=None,
                deadline_source="none",
                deadline_confidence=None,
                reason="rejected_relative_non_application_or_uncolocated",
            )
        computed = posted_ist_date + timedelta(days=rel_days)
        conf = min(0.75, max(0.0, float(extracted.confidence)))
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

    # Require extracted date text to literally appear in posting AND share the same sentence/field
    # as the supporting application-deadline evidence.
    if not raw_txt or verify_snippet_in_text(raw_txt, source_text=full_source_text) is None:
        return ResolvedDeadline(
            deadline=None,
            deadline_source="none",
            deadline_confidence=None,
            reason="rejected_raw_deadline_not_literal",
        )

    colocated, date_clause = _date_in_same_sentence_as_evidence(
        full_source_text=full_source_text,
        verified_ev=verified_ev,
        clause_window=clause_window,
        target_token=raw_txt,
    )
    if not colocated or date_clause is None:
        return ResolvedDeadline(
            deadline=None,
            deadline_source="none",
            deadline_confidence=None,
            reason="rejected_date_evidence_not_colocated",
        )
    if _NON_APPLICATION_CONTEXT_RE.search(
        date_clause
    ) and not _APPLICATION_DEADLINE_ANCHOR_RE.search(date_clause):
        return ResolvedDeadline(
            deadline=None,
            deadline_source="none",
            deadline_confidence=None,
            reason="rejected_non_application_clause",
        )
    if _has_empty_or_intervening_field_gap(
        verified_ev, raw_txt
    ) or _has_empty_or_intervening_field_gap(date_clause, raw_txt):
        return ResolvedDeadline(
            deadline=None,
            deadline_source="none",
            deadline_confidence=None,
            reason="rejected_empty_or_unrelated_deadline_field",
        )

    # Disallow guessing between DD/MM and MM/DD when numeric date lacks an explicit format hint.
    context_scope = f"{raw_txt} {date_clause} {verified_ev}"
    has_month_name = bool(_MONTH_NAME_RE.search(raw_txt))
    has_iso = bool(_EXPLICIT_ISO_DATE_RE.search(raw_txt))
    numeric_m = (
        _NUMERIC_DATE_PARTS_RE.search(raw_txt) if not has_month_name and not has_iso else None
    )
    explicit_numeric_confirmed = False
    source_date: date | None = None
    if numeric_m is not None:
        n1, n2, y_raw = int(numeric_m.group(1)), int(numeric_m.group(2)), int(numeric_m.group(3))
        year = 2000 + y_raw if len(numeric_m.group(3)) == 2 else y_raw
        mdy_hint = bool(_EXPLICIT_MDY_HINT_RE.search(context_scope))
        dmy_hint = bool(_EXPLICIT_DMY_HINT_RE.search(context_scope))
        if not mdy_hint and not dmy_hint and 1 <= n1 <= 12 and 1 <= n2 <= 12 and n1 != n2:
            return ResolvedDeadline(
                deadline=None,
                deadline_source="none",
                deadline_confidence=None,
                evidence=verified_ev,
                raw_text=raw_txt,
                reason="rejected_ambiguous_numeric_date",
                review_required=True,
                unverified_candidate=raw_txt,
            )
        try:
            if mdy_hint and not dmy_hint:
                source_date = date(year, n1, n2)
            elif dmy_hint and not mdy_hint:
                source_date = date(year, n2, n1)
            elif n2 > 12 >= n1 >= 1:
                source_date = date(year, n1, n2)
            else:
                source_date = date(year, n2, n1)
        except ValueError:
            return ResolvedDeadline(
                deadline=None,
                deadline_source="none",
                deadline_confidence=None,
                reason="rejected_invalid_numeric_date",
            )
        explicit_numeric_confirmed = True
    else:
        source_date = _extract_non_numeric_source_date(raw_txt, fallback_year=parsed_date.year)

    # Apply deterministic UTC/GMT -> IST rollover when the deadline clause states a UTC time.
    utc_hm = _parse_utc_time(date_clause) or _parse_utc_time(raw_txt)
    if utc_hm is not None and source_date is not None:
        hour24, minute = utc_hm
        ist_date = (
            datetime(
                source_date.year, source_date.month, source_date.day, hour24, minute, tzinfo=UTC
            )
            .astimezone(IST)
            .date()
        )
        if parsed_date not in {source_date, ist_date}:
            return ResolvedDeadline(
                deadline=None,
                deadline_source="none",
                deadline_confidence=None,
                reason="rejected_raw_deadline_not_literal",
            )
        final_date = ist_date
    else:
        if source_date is not None and parsed_date != source_date:
            return ResolvedDeadline(
                deadline=None,
                deadline_source="none",
                deadline_confidence=None,
                reason="rejected_raw_deadline_not_literal",
            )
        if source_date is None and not _raw_date_matches_parsed(raw_txt, parsed_date):
            return ResolvedDeadline(
                deadline=None,
                deadline_source="none",
                deadline_confidence=None,
                reason="rejected_raw_deadline_not_literal",
            )
        final_date = parsed_date

    # Preserve genuine deadlines older than aggregator posted_at (chronology anomaly for review),
    # while still rejecting ancient copyright/founding dates (> 540 days old).
    if final_date < today_ist - timedelta(days=540):
        return ResolvedDeadline(
            deadline=None,
            deadline_source="none",
            deadline_confidence=None,
            reason="rejected_date_too_far_past",
        )
    if final_date > today_ist + timedelta(days=365):
        return ResolvedDeadline(
            deadline=None,
            deadline_source="none",
            deadline_confidence=None,
            reason="rejected_date_too_far_future",
        )

    chronology_anomaly = posted_ist_date is not None and final_date < posted_ist_date
    inspect_str = f"{raw_txt} {verified_ev}".strip()
    has_year = bool(_FOUR_DIGIT_YEAR_RE.search(inspect_str))
    has_anchor_kw = _has_application_deadline_anchor(date_clause)

    raw_model_conf = max(0.0, float(extracted.confidence))
    if not has_year or not has_anchor_kw:
        conf = min(0.72, raw_model_conf)
        reason = "explicit_unconfirmed_missing_year_or_anchor"
    elif explicit_numeric_confirmed or has_month_name or has_iso:
        # Clamp upward to 0.95 only; never floor weak predictions above auto-expiry threshold.
        conf = min(0.95, raw_model_conf)
        reason = (
            "explicit_verified_chronology_anomaly"
            if chronology_anomaly
            else "explicit_verified_high_conf"
        )
    else:
        conf = min(0.72, raw_model_conf)
        reason = "explicit_unconfirmed_missing_year_or_anchor"

    return ResolvedDeadline(
        deadline=final_date,
        deadline_source="llm_extracted",
        deadline_confidence=round(conf, 3),
        evidence=verified_ev,
        raw_text=raw_txt or None,
        reason=reason,
        review_required=chronology_anomaly,
        chronology_anomaly=chronology_anomaly,
    )

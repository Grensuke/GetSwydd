"""Deterministic-first NL query parser with cached anonymous LLM fallback (ADR-053)."""

import hashlib
import re
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Literal

from app.core.config import Settings
from app.core.locations import CITY_ALIASES, INDIAN_HUB_TO_CITY, normalize_city_name
from app.core.logging import get_logger
from app.llm.base import LLMCallContext, LLMError
from app.llm.privacy import QUERY_ANON_PRIVACY_CTX
from app.llm.prompts.search_parse_v1 import (
    PROMPT_VERSION as SEARCH_PARSE_PROMPT_VERSION,
)
from app.llm.prompts.search_parse_v1 import (
    SYSTEM_PROMPT as SEARCH_PARSE_SYSTEM_PROMPT,
)
from app.llm.router import LLMRouter
from app.resume.taxonomy_seed import load_taxonomy_entries
from app.schemas.search import (
    ParsedQuery,
    SearchFieldConfidence,
    SearchFilters,
    SearchParseLLMOutput,
)
from app.search.pii_scrub import scrub_query_pii

logger = get_logger(__name__)

_FILLER_WORDS: frozenset[str] = frozenset(
    {
        "a",
        "an",
        "and",
        "any",
        "are",
        "around",
        "at",
        "available",
        "based",
        "below",
        "best",
        "call",
        "compensation",
        "ctc",
        "do",
        "find",
        "for",
        "from",
        "get",
        "good",
        "greater",
        "hello",
        "hi",
        "hirings",
        "hiring",
        "i",
        "in",
        "india",
        "inr",
        "is",
        "it",
        "job",
        "jobs",
        "latest",
        "least",
        "like",
        "listed",
        "looking",
        "max",
        "me",
        "min",
        "minimum",
        "mo",
        "month",
        "monthly",
        "more",
        "my",
        "near",
        "need",
        "new",
        "of",
        "on",
        "only",
        "open",
        "opening",
        "openings",
        "opportunities",
        "opportunity",
        "or",
        "over",
        "pan",
        "pay",
        "paying",
        "per",
        "please",
        "pls",
        "pm",
        "position",
        "positions",
        "post",
        "posted",
        "postings",
        "role",
        "roles",
        "rs",
        "rupees",
        "salary",
        "search",
        "show",
        "starting",
        "stipend",
        "than",
        "that",
        "the",
        "to",
        "top",
        "under",
        "vacancies",
        "want",
        "with",
        "work",
        "year",
        "yr",
    }
)

_SAFE_ROLE_KEYWORDS: dict[str, str] = {
    "backend": "backend",
    "back-end": "backend",
    "back end": "backend",
    "frontend": "frontend",
    "front-end": "frontend",
    "front end": "frontend",
    "fullstack": "fullstack",
    "full-stack": "fullstack",
    "full stack": "fullstack",
    "devops": "devops",
    "sde": "sde",
    "swe": "swe",
    "sdet": "sdet",
    "devops/sre": "devops",
    "sre": "sre",
    "fintech": "fintech",
    "edtech": "edtech",
    "saas": "saas",
    "cloud": "cloud",
    "security": "security",
    "cybersecurity": "cybersecurity",
    "embedded": "embedded",
    "firmware": "firmware",
    "fresher": "fresher",
    "freshers": "fresher",
    "graduate": "graduate",
    "qa": "qa",
    "data science": "data science",
    "data scientist": "data science",
    "data analyst": "data analyst",
    "data engineer": "data engineer",
    "machine learning": "machine learning",
    "deep learning": "deep learning",
    "mobile": "mobile",
    "android": "android",
    "ios": "ios",
    "platform": "platform",
    "systems": "systems",
    "web": "web",
    "software": "software",
    "developer": "developer",
    "engineer": "engineer",
}

_INTERNSHIP_RE = re.compile(
    r"(?i)\b(?:internships?|interns?|summer\s+intern(?:ship)?s?|winter\s+intern(?:ship)?s?|co-?op|apprentices?)\b"
)
_JOB_RE = re.compile(
    r"(?i)\b(?:full[\s\-]?time|fulltime|fte|freshers?\s+jobs?|graduate\s+engineer|"
    r"sde[\s\-]?1|sde[\s\-]?i|associate\s+(?:software|engineer|developer)|"
    r"(?<!intern\s)\bjobs\b|\bjob\b)\b"
)
_REMOTE_TRUE_RE = re.compile(
    r"(?i)\b(?:remote|wfh|work[\s\-]+from[\s\-]+home|anywhere(?:\s+in\s+india)?|telecommute)\b"
)
_REMOTE_FALSE_RE = re.compile(
    r"(?i)\b(?:on[\s\-]?site|onsite|in[\s\-]?office|work[\s\-]+from[\s\-]+office|wfo)\b"
)
_STIPEND_K_LPA_RE = re.compile(
    r"(?i)(?:₹|rs\.?|inr|>=|>|\bat\s+least\b|\babove\b|\bover\b|\bmin(?:imum)?\b)?\s*"
    r"(\d+(?:\.\d+)?)\s*(k|lpa|lakhs?|lacs?)\b(?:\s*\+)?"
)
_STIPEND_RAW_RE = re.compile(
    r"(?i)(?:stipend|salary|ctc|pay|paying|above|over|min(?:imum)?|at\s+least|>=|>|₹|rs\.?|inr)"
    r"[\s:=-]*(?:₹|rs\.?|inr)?\s*(\d[\d,]{3,6})\b"
)
_CURRENCY_RAW_RE = re.compile(r"(?i)(?:₹|rs\.?|inr)\s*(\d[\d,]{3,6})\b")
_REDACTED_TAG_RE = re.compile(r"\[REDACTED_[A-Z_]+\]")

# Short-skill gating avoids false matches on English words ("for", "in", "go", "c", "r").
_SHORT_UPPER_CASE_SKILLS: frozenset[str] = frozenset({"c", "r", "go"})
_AMBIGUOUS_ALIAS_SKIP: frozenset[str] = frozenset({"sh", "c", "r", "go"})


@dataclass(frozen=True, slots=True)
class _CompiledTaxonomy:
    patterns: tuple[tuple[str, str, re.Pattern[str]], ...]
    canonical_by_lower: dict[str, str]
    alias_to_canonical: dict[str, str]


@lru_cache(maxsize=1)
def _compiled_taxonomy() -> _CompiledTaxonomy:
    entries = load_taxonomy_entries()
    term_pairs: list[tuple[str, str]] = []
    canonical_by_lower: dict[str, str] = {}
    alias_to_canonical: dict[str, str] = {}

    for entry in entries:
        canon = entry.canonical_name
        canon_low = canon.lower()
        canonical_by_lower[canon_low] = canon
        alias_to_canonical[canon_low] = canon
        term_pairs.append((canon, canon))
        for alias in entry.aliases:
            a_low = alias.lower().strip()
            if not a_low or a_low in _AMBIGUOUS_ALIAS_SKIP:
                continue
            alias_to_canonical.setdefault(a_low, canon)
            term_pairs.append((alias.strip(), canon))

    # Add explicit programming-context patterns for C / Go / R.
    term_pairs.extend(
        [
            ("c language", "C"),
            ("ansi c", "C"),
            ("golang", "Go"),
            ("r language", "R"),
            ("rstats", "R"),
        ]
    )

    # Sort longest surface term first so "Machine Learning" / "Next.js" match cleanly.
    deduped: list[tuple[str, str, re.Pattern[str]]] = []
    seen_surface: set[str] = set()
    for surface, canon in sorted(term_pairs, key=lambda pair: len(pair[0]), reverse=True):
        s_low = surface.lower()
        if s_low in seen_surface:
            continue
        seen_surface.add(s_low)
        escaped = re.escape(surface)
        if s_low in _SHORT_UPPER_CASE_SKILLS:
            # Only match standalone C / R / Go with programming cue or uppercase Go developer.
            if s_low == "go":
                pat = re.compile(
                    r"\bGo(?=\s+(?:developer|engineer|backend|intern|roles?|jobs?|lang))\b"
                )
            else:
                pat = re.compile(
                    rf"(?<![A-Za-z0-9_]){re.escape(canon)}(?![A-Za-z0-9_+.#])"
                    r"(?=\s*(?:developer|engineer|programming|lang|/c\+\+|,))"
                )
        elif re.fullmatch(r"[A-Za-z0-9 ]+", surface):
            pat = re.compile(rf"(?i)(?<![A-Za-z0-9]){escaped}(?![A-Za-z0-9])")
        else:
            # Symbols like C++, C#, Node.js, Next.js, .NET, Tailwind CSS
            pat = re.compile(rf"(?i)(?<![A-Za-z0-9]){escaped}(?![A-Za-z0-9])")
        deduped.append((surface, canon, pat))

    return _CompiledTaxonomy(
        patterns=tuple(deduped),
        canonical_by_lower=canonical_by_lower,
        alias_to_canonical=alias_to_canonical,
    )


@lru_cache(maxsize=1)
def _compiled_city_patterns() -> tuple[tuple[str, str, re.Pattern[str]], ...]:
    merged: dict[str, str] = {}
    for k, v in CITY_ALIASES.items():
        merged[k.lower()] = v
    for k, v in INDIAN_HUB_TO_CITY.items():
        merged.setdefault(k.lower(), v)
    patterns: list[tuple[str, str, re.Pattern[str]]] = []
    for surface, canon in sorted(merged.items(), key=lambda kv: len(kv[0]), reverse=True):
        pat = re.compile(rf"(?i)(?<![A-Za-z0-9]){re.escape(surface)}(?![A-Za-z0-9])")
        patterns.append((surface, canon, pat))
    return tuple(patterns)


@lru_cache(maxsize=1)
def _compiled_keyword_patterns() -> tuple[tuple[str, str, re.Pattern[str]], ...]:
    patterns: list[tuple[str, str, re.Pattern[str]]] = []
    for surface, norm in sorted(
        _SAFE_ROLE_KEYWORDS.items(), key=lambda kv: len(kv[0]), reverse=True
    ):
        pat = re.compile(rf"(?i)(?<![A-Za-z0-9]){re.escape(surface)}(?![A-Za-z0-9])")
        patterns.append((surface, norm, pat))
    return tuple(patterns)


def _overlaps(span: tuple[int, int], spans: list[tuple[int, int]]) -> bool:
    s0, e0 = span
    return any(s0 < e1 and s1 < e0 for s1, e1 in spans)


def _normalize_query_text(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def _canonicalize_skill_name(raw_skill: str) -> str:
    cleaned = re.sub(r"\s+", " ", (raw_skill or "").strip())
    if not cleaned:
        return ""
    tax = _compiled_taxonomy()
    return tax.alias_to_canonical.get(cleaned.lower(), cleaned[:60])


class _QueryParseCache:
    """Bounded in-memory TTL cache keyed by SHA-256 of normalized masked query."""

    def __init__(self, *, max_entries: int = 512) -> None:
        self._max_entries = max_entries
        self._store: OrderedDict[str, tuple[float, ParsedQuery]] = OrderedDict()

    def get(self, key: str, *, ttl_seconds: int) -> ParsedQuery | None:
        item = self._store.get(key)
        if item is None:
            return None
        ts, payload = item
        if (time.monotonic() - ts) > max(1, ttl_seconds):
            self._store.pop(key, None)
            return None
        self._store.move_to_end(key)
        return payload

    def set(self, key: str, value: ParsedQuery) -> None:
        self._store[key] = (time.monotonic(), value)
        self._store.move_to_end(key)
        while len(self._store) > self._max_entries:
            self._store.popitem(last=False)

    def clear(self) -> None:
        self._store.clear()


_DEFAULT_PARSE_CACHE = _QueryParseCache()


class _DailyQueryTokenCounter:
    """Process-local daily token budget tracker when DB budget hooks are absent."""

    def __init__(self) -> None:
        self._day_utc: str = ""
        self._used: int = 0

    def remaining(self, *, daily_cap: int) -> int:
        today = time.strftime("%Y-%m-%d", time.gmtime())
        if self._day_utc != today:
            self._day_utc = today
            self._used = 0
        return max(0, daily_cap - self._used)

    def consume(self, tokens: int, *, daily_cap: int) -> bool:
        if self.remaining(daily_cap=daily_cap) < tokens:
            return False
        self._used += max(0, tokens)
        return True

    def reset(self) -> None:
        self._day_utc = ""
        self._used = 0


_DEFAULT_TOKEN_COUNTER = _DailyQueryTokenCounter()

TokenChecker = Callable[[int], Awaitable[bool]]


class NLQueryParser:
    """Parse student natural-language queries deterministically with anonymous LLM fallback."""

    def __init__(
        self,
        settings: Settings,
        *,
        router: LLMRouter | None = None,
        cache: _QueryParseCache | None = None,
    ) -> None:
        self._settings = settings
        self._router = router
        self._cache = cache if cache is not None else _DEFAULT_PARSE_CACHE

    def parse_deterministic(self, raw_query: str) -> ParsedQuery:
        """Run deterministic extraction returning filters, confidences, and unresolved spans."""
        scrub = scrub_query_pii(raw_query)
        masked = scrub.masked_query
        norm_query = _normalize_query_text(_REDACTED_TAG_RE.sub("", masked))

        consumed_spans: list[tuple[int, int]] = []
        for tag_m in _REDACTED_TAG_RE.finditer(masked):
            consumed_spans.append((tag_m.start(), tag_m.end()))

        skill_hits: list[tuple[int, str]] = []
        seen_skills: set[str] = set()
        for _surface, canon, pat in _compiled_taxonomy().patterns:
            for match in pat.finditer(masked):
                span = (match.start(), match.end())
                if _overlaps(span, consumed_spans):
                    continue
                consumed_spans.append(span)
                if canon.lower() not in seen_skills:
                    seen_skills.add(canon.lower())
                    skill_hits.append((match.start(), canon))
        skills = [canon for _pos, canon in sorted(skill_hits, key=lambda x: x[0])]

        loc_hits: list[tuple[int, str]] = []
        seen_locs: set[str] = set()
        for _surface, canon, pat in _compiled_city_patterns():
            for match in pat.finditer(masked):
                span = (match.start(), match.end())
                if _overlaps(span, consumed_spans):
                    continue
                consumed_spans.append(span)
                if canon.lower() not in seen_locs:
                    seen_locs.add(canon.lower())
                    loc_hits.append((match.start(), canon))
        locations = [canon for _pos, canon in sorted(loc_hits, key=lambda x: x[0])]

        remote_only: bool | None = None
        for match in _REMOTE_TRUE_RE.finditer(masked):
            span = (match.start(), match.end())
            if not _overlaps(span, consumed_spans):
                consumed_spans.append(span)
                remote_only = True
        if remote_only is None:
            for match in _REMOTE_FALSE_RE.finditer(masked):
                span = (match.start(), match.end())
                if not _overlaps(span, consumed_spans):
                    consumed_spans.append(span)
                    remote_only = False

        opp_type: Literal["internship", "job"] | None = None
        intern_match = _INTERNSHIP_RE.search(masked)
        if intern_match and not _overlaps(
            (intern_match.start(), intern_match.end()), consumed_spans
        ):
            consumed_spans.append((intern_match.start(), intern_match.end()))
            opp_type = "internship"
        else:
            job_match = _JOB_RE.search(masked)
            if job_match and not _overlaps((job_match.start(), job_match.end()), consumed_spans):
                consumed_spans.append((job_match.start(), job_match.end()))
                opp_type = "job"

        min_stipend: int | None = None
        for match in _STIPEND_K_LPA_RE.finditer(masked):
            span = (match.start(), match.end())
            if _overlaps(span, consumed_spans):
                continue
            num = float(match.group(1))
            unit = match.group(2).lower()
            mult = 1_000 if unit == "k" else 100_000
            amt = int(round(num * mult))
            if amt > 0:
                min_stipend = max(min_stipend or 0, amt)
                consumed_spans.append(span)

        for pat in (_STIPEND_RAW_RE, _CURRENCY_RAW_RE):
            for match in pat.finditer(masked):
                span = (match.start(), match.end())
                if _overlaps(span, consumed_spans):
                    continue
                digits = match.group(1).replace(",", "")
                if digits.isdigit():
                    amt = int(digits)
                    if 500 <= amt <= 5_000_000:
                        min_stipend = max(min_stipend or 0, amt)
                        consumed_spans.append(span)

        keywords: list[str] = []
        seen_kw: set[str] = set()
        for _surface, norm_kw, pat in _compiled_keyword_patterns():
            for match in pat.finditer(masked):
                span = (match.start(), match.end())
                if _overlaps(span, consumed_spans):
                    continue
                consumed_spans.append(span)
                if norm_kw not in seen_kw:
                    seen_kw.add(norm_kw)
                    keywords.append(norm_kw)

        # Compute unresolved spans after removing matched spans & generic connector tokens.
        chars = list(masked)
        for s, e in consumed_spans:
            for idx in range(max(0, s), min(len(chars), e)):
                chars[idx] = " "
        leftover = "".join(chars)
        unresolved_tokens: list[str] = []
        for tok in re.findall(r"[A-Za-z0-9][A-Za-z0-9+.#/\-]*", leftover):
            low = tok.lower().strip(".,!?+-/")
            if not low or low in _FILLER_WORDS or low.isdigit():
                continue
            unresolved_tokens.append(tok.strip(".,!?"))

        unresolved_spans = [" ".join(unresolved_tokens)] if unresolved_tokens else []

        confidence = SearchFieldConfidence(
            skills=0.95 if skills else 0.0,
            locations=0.95 if locations else 0.0,
            opportunity_type=0.95 if opp_type is not None else 0.0,
            min_stipend_inr=0.92 if min_stipend is not None else 0.0,
            remote_only=0.95 if remote_only is not None else 0.0,
        )

        filters = SearchFilters(
            skills=skills,
            locations=locations,
            opportunity_type=opp_type,
            min_stipend_inr=min_stipend,
            remote_only=remote_only,
            keywords=keywords,
        )
        return ParsedQuery(
            raw_query=raw_query,
            masked_query=masked,
            normalized_query=norm_query,
            filters=filters,
            confidence=confidence,
            unresolved_spans=unresolved_spans,
            used_llm=False,
            cached=False,
            llm_fallback_failed=False,
            note=None,
            tokens_used=0,
        )

    async def parse(
        self,
        raw_query: str,
        *,
        allow_llm: bool = True,
        token_budget_check: TokenChecker | None = None,
    ) -> ParsedQuery:
        """Parse query deterministically first, calling anonymous LLM only for unresolved spans."""
        clipped = (raw_query or "").strip()[: self._settings.search_parse_max_query_chars]
        det = self.parse_deterministic(clipped)
        if not det.unresolved_spans or not allow_llm or self._router is None:
            return det

        cache_basis = _normalize_query_text(det.masked_query)
        cache_key = hashlib.sha256(cache_basis.encode("utf-8")).hexdigest()
        cached_val = self._cache.get(
            cache_key, ttl_seconds=self._settings.search_parse_cache_ttl_seconds
        )
        if cached_val is not None:
            return cached_val.model_copy(
                update={
                    "raw_query": clipped,
                    "masked_query": det.masked_query,
                    "cached": True,
                    "tokens_used": 0,
                }
            )

        est_tokens = 350
        cap = self._settings.search_parse_daily_llm_tokens
        if token_budget_check is not None:
            allowed_budget = await token_budget_check(est_tokens)
        else:
            allowed_budget = _DEFAULT_TOKEN_COUNTER.remaining(daily_cap=cap) >= est_tokens

        if not allowed_budget:
            unresolved_text = ", ".join(det.unresolved_spans)
            return det.model_copy(
                update={
                    "llm_fallback_failed": True,
                    "note": (
                        f"Daily query-parser LLM limit reached; showing deterministic filters. "
                        f"Unresolved terms ({unresolved_text}) kept as keywords."
                    ),
                    "filters": det.filters.model_copy(
                        update={
                            "keywords": list(
                                dict.fromkeys([*det.filters.keywords, *det.unresolved_spans])
                            )[:10]
                        }
                    ),
                }
            )

        # Strictly anonymous payload: ONLY scrubbed query inside <user_query>...</user_query>.
        user_payload = f"<user_query>{det.masked_query}</user_query>"
        ctx = LLMCallContext(
            privacy_ctx=QUERY_ANON_PRIVACY_CTX,
            purpose="nl_search_parse",
            prompt_version=SEARCH_PARSE_PROMPT_VERSION,
            model_tier="fast",
            max_output_tokens=280,
            estimated_reasoning_tokens=160,
            timeout_seconds=self._settings.search_parse_timeout_seconds,
            rate_limit_max_wait_seconds=1.5,
        )

        try:
            llm_res = await self._router.extract_structured(
                system_prompt=SEARCH_PARSE_SYSTEM_PROMPT,
                user_content=user_payload,
                schema=SearchParseLLMOutput,
                ctx=ctx,
            )
        except (LLMError, TimeoutError, ValueError, Exception) as exc:
            logger.warning(
                "Anonymous NL query LLM fallback failed; returning deterministic parse",
                extra={"extra_fields": {"error_type": type(exc).__name__}},
            )
            unresolved_text = ", ".join(det.unresolved_spans)
            return det.model_copy(
                update={
                    "llm_fallback_failed": True,
                    "note": (
                        f"Could not parse '{unresolved_text}' via assistant; "
                        "applied deterministic filters and added it to keywords."
                    ),
                    "filters": det.filters.model_copy(
                        update={
                            "keywords": list(
                                dict.fromkeys([*det.filters.keywords, *det.unresolved_spans])
                            )[:10]
                        }
                    ),
                }
            )

        tokens_used = llm_res.usage.input_tokens + llm_res.usage.output_tokens
        if token_budget_check is None:
            _DEFAULT_TOKEN_COUNTER.consume(tokens_used, daily_cap=cap)

        llm_out = llm_res.data
        merged_skills = list(det.filters.skills)
        seen_skills = {s.lower() for s in merged_skills}
        llm_added_skill = False
        for raw_s in llm_out.skills:
            canon = _canonicalize_skill_name(raw_s)
            if canon and canon.lower() not in seen_skills:
                seen_skills.add(canon.lower())
                merged_skills.append(canon)
                llm_added_skill = True

        merged_locs = list(det.filters.locations)
        seen_locs = {loc.lower() for loc in merged_locs}
        llm_added_loc = False
        for raw_loc in llm_out.locations:
            try:
                norm_loc = normalize_city_name(raw_loc)
            except ValueError:
                continue
            if norm_loc and norm_loc.lower() not in seen_locs:
                seen_locs.add(norm_loc.lower())
                merged_locs.append(norm_loc)
                llm_added_loc = True

        opp_type = det.filters.opportunity_type or llm_out.opportunity_type
        min_stipend = (
            det.filters.min_stipend_inr
            if det.filters.min_stipend_inr is not None
            else llm_out.min_stipend_inr
        )
        remote_only = (
            det.filters.remote_only if det.filters.remote_only is not None else llm_out.remote_only
        )
        merged_kw = list(
            dict.fromkeys(
                [
                    *det.filters.keywords,
                    *[k.strip().lower() for k in llm_out.keywords if k.strip()],
                ]
            )
        )[:10]

        merged_conf = SearchFieldConfidence(
            skills=(
                det.confidence.skills if det.filters.skills else (0.78 if llm_added_skill else 0.0)
            ),
            locations=det.confidence.locations
            if det.filters.locations
            else (0.78 if llm_added_loc else 0.0),
            opportunity_type=det.confidence.opportunity_type
            if det.filters.opportunity_type is not None
            else (0.78 if llm_out.opportunity_type is not None else 0.0),
            min_stipend_inr=det.confidence.min_stipend_inr
            if det.filters.min_stipend_inr is not None
            else (0.75 if llm_out.min_stipend_inr is not None else 0.0),
            remote_only=det.confidence.remote_only
            if det.filters.remote_only is not None
            else (0.78 if llm_out.remote_only is not None else 0.0),
        )

        # Only clear unresolved spans if LLM actually extracted new signal.
        made_progress = bool(
            llm_added_skill
            or llm_added_loc
            or (det.filters.opportunity_type is None and llm_out.opportunity_type is not None)
            or (det.filters.min_stipend_inr is None and llm_out.min_stipend_inr is not None)
            or (det.filters.remote_only is None and llm_out.remote_only is not None)
            or llm_out.keywords
        )
        final_res = ParsedQuery(
            raw_query=clipped,
            masked_query=det.masked_query,
            normalized_query=det.normalized_query,
            filters=SearchFilters(
                skills=merged_skills[:15],
                locations=merged_locs[:15],
                opportunity_type=opp_type,
                min_stipend_inr=min_stipend,
                remote_only=remote_only,
                keywords=merged_kw,
            ),
            confidence=merged_conf,
            unresolved_spans=[] if made_progress else det.unresolved_spans,
            used_llm=True,
            cached=False,
            llm_fallback_failed=False,
            note=None
            if made_progress
            else (
                f"Kept unresolved phrase(s) as search context: {', '.join(det.unresolved_spans)}."
            ),
            tokens_used=tokens_used,
        )
        self._cache.set(cache_key, final_res)
        return final_res


def get_default_query_parser(
    settings: Settings, *, router: LLMRouter | None = None
) -> NLQueryParser:
    """Construct NLQueryParser wired to the shared in-process TTL cache."""
    return NLQueryParser(settings=settings, router=router)

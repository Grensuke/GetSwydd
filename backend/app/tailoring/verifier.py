"""Deterministic verification firewall + independent claim audit (Method E)."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from app.tailoring.facts import ConfirmedFact
from app.tailoring.taxonomy import extract_taxonomy_skills

_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9_.])\d[\d,]*(?:\.\d+)?%?(?![A-Za-z0-9_])")
_PERCENT_RE = re.compile(r"\d+(?:\.\d+)?\s*%")
_YEAR_RE = re.compile(r"\b(?:19\d{2}|20\d{2})\b")
_ISO_DATE_RE = re.compile(
    r"\b(?:19|20)\d{2}[-/](?:0?[1-9]|1[0-2])(?:[-/](?:0?[1-9]|[12]\d|3[01]))?\b"
)
_MONTH_DATE_RE = re.compile(
    r"(?i)\b(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
    r"\s+(?:19|20)\d{2}\b"
)

_STRONG_CLAIM_VERB_FAMILIES: dict[str, tuple[str, ...]] = {
    "led": ("led", "lead", "leading", "leads"),
    "managed": ("managed", "manage", "managing", "manages", "management"),
    "architected": ("architected", "architect", "architecting", "architecture"),
    "owned": ("owned", "own", "owning", "owns", "ownership"),
    "spearheaded": ("spearheaded", "spearhead", "spearheading"),
    "pioneered": ("pioneered", "pioneer", "pioneering"),
    "directed": ("directed", "direct", "directing"),
    "orchestrated": ("orchestrated", "orchestrate", "orchestrating"),
}

_QUANTIFIED_IMPACT_RE = re.compile(
    r"(?i)\b(?:increased|reduced|improved|boosted|grew|accelerated|cut|decreased|lowered|raised)"
    r"(?:\s+[a-z-]+){0,4}\s+by\s+(\d+(?:\.\d+)?\s*%)"
)

_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)ignore\s+(?:all\s+)?previous\s+instructions"),
    re.compile(r"(?i)</?UNTRUSTED_JOB_POSTING>"),
    re.compile(r"(?i)\bsystem\s+prompt\b"),
)

# Common safe title-cased non-proper words that legitimately appear inside resume prose.
_SAFE_CAPITALIZED_WORDS: frozenset[str] = frozenset(
    {
        "technical",
        "relevant",
        "core",
        "highlights",
        "background",
        "skills",
        "confirmed",
        "summary",
        "experience",
        "projects",
        "education",
        "certifications",
        "achievements",
        "backend",
        "frontend",
        "fullstack",
        "full-stack",
        "software",
        "engineer",
        "engineering",
        "developer",
        "intern",
        "internship",
        "api",
        "apis",
        "rest",
        "restful",
        "sql",
        "nosql",
        "http",
        "https",
        "json",
        "jwt",
        "oauth",
        "html",
        "css",
        "ui",
        "ux",
        "ai",
        "ml",
        "llm",
        "llms",
        "ci",
        "cd",
        "cli",
        "sdk",
        "db",
        "cpu",
        "gpu",
        "ram",
        "b.tech",
        "m.tech",
        "b.e",
        "b.sc",
        "mca",
        "gpa",
        "cgpa",
        "grade",
        "tech",
        "data",
        "cloud",
        "system",
        "systems",
        "web",
        "mobile",
        "my",
        "i",
        "in",
        "at",
        "the",
        "this",
        "for",
        "with",
        "using",
        "built",
        "developed",
        "implemented",
        "designed",
        "created",
        "tested",
        "deployed",
        "integrated",
        "maintained",
        "worked",
        "supported",
        "focused",
        "academic",
        "foundation",
        "project",
        "application",
        "service",
        "services",
        "database",
        "databases",
        "pipeline",
        "pipelines",
        "server",
        "client",
        "india",
        "indian",
        "jan",
        "feb",
        "mar",
        "apr",
        "may",
        "jun",
        "jul",
        "aug",
        "sep",
        "sept",
        "oct",
        "nov",
        "dec",
    }
)

_CAPITALIZED_WORD_RE = re.compile(r"\b([A-Z][A-Za-z0-9.&+-]{1,30})\b")


@dataclass(frozen=True, slots=True)
class LineVerificationResult:
    """Deterministic verification verdict for one generated resume or cover-letter line."""

    passed: bool
    reason_codes: tuple[str, ...]
    reason_messages: tuple[str, ...]


def _normalize_number(token: str) -> str:
    return token.replace(",", "").replace(" ", "").rstrip("%").lower()


def _extract_numbers_and_years(text: str) -> tuple[set[str], set[str], set[str]]:
    percents = {_normalize_number(m.group(0)) for m in _PERCENT_RE.finditer(text)}
    years = {m.group(0) for m in _YEAR_RE.finditer(text)}
    nums = {_normalize_number(m.group(0)) for m in _NUMBER_RE.finditer(text)}
    return nums, percents, years


def _extract_dates(text: str) -> set[str]:
    found: set[str] = set()
    for m in _ISO_DATE_RE.finditer(text):
        found.add(m.group(0).replace("/", "-").lower())
    for m in _MONTH_DATE_RE.finditer(text):
        found.add(re.sub(r"\s+", " ", m.group(0)).strip().lower())
    return found


def _sentence_start_offsets(text: str) -> set[int]:
    starts: set[int] = {0}
    for m in re.finditer(r"(?:[.!?\n:]\s+|[-*•]\s+)", text):
        starts.add(m.end())
    return starts


def verify_line(
    *,
    section: str,
    text: str,
    fact_ids: Sequence[str],
    user_id: UUID,
    fact_map: dict[str, ConfirmedFact],
) -> LineVerificationResult:
    """Verify every citation, skill, number, year, date, proper name, and strong verb."""
    del section
    clean_text = re.sub(r"\s+", " ", text).strip()
    reasons: list[tuple[str, str]] = []

    if not clean_text:
        reasons.append(("EMPTY_LINE", "Generated line is empty."))
        return LineVerificationResult(
            passed=False,
            reason_codes=tuple(c for c, _ in reasons),
            reason_messages=tuple(m for _, m in reasons),
        )

    if any(p.search(clean_text) for p in _INJECTION_PATTERNS):
        reasons.append(("PROMPT_INJECTION_ARTIFACT", "Line contains prompt/instruction artifact."))

    if not fact_ids:
        reasons.append(("NO_FACT_CITATIONS", "Line does not cite any confirmed fact_ids."))
        return LineVerificationResult(
            passed=False,
            reason_codes=tuple(c for c, _ in reasons),
            reason_messages=tuple(m for _, m in reasons),
        )

    cited_facts: list[ConfirmedFact] = []
    for fid in fact_ids:
        fact = fact_map.get(fid)
        if fact is None:
            reasons.append(("FACT_NOT_FOUND", f"Cited fact_id '{fid}' does not exist in profile."))
            continue
        if fact.user_id != user_id:
            reasons.append(("FACT_WRONG_OWNER", f"Cited fact_id '{fid}' belongs to another user."))
            continue
        cited_facts.append(fact)

    if not cited_facts:
        return LineVerificationResult(
            passed=False,
            reason_codes=tuple(dict.fromkeys(c for c, _ in reasons)),
            reason_messages=tuple(dict.fromkeys(m for _, m in reasons)),
        )

    grounding = "\n".join(f"{f.grounding_text}\n{f.text}\n{f.evidence}" for f in cited_facts)
    grounding_lower = grounding.lower()

    # 1. Every taxonomy skill + alias in the line MUST exist in cited facts.
    line_skills = extract_taxonomy_skills(clean_text)
    cited_skill_set = {s.lower() for s in extract_taxonomy_skills(grounding)}
    for f in cited_facts:
        cited_skill_set.update(s.lower() for s in f.skills)
    for sk in line_skills:
        if sk.lower() not in cited_skill_set:
            reasons.append(
                ("UNSUPPORTED_SKILL", f"Skill '{sk}' is missing from cited confirmed facts.")
            )

    # 2. Numbers, percentages, years.
    line_nums, line_pcts, line_years = _extract_numbers_and_years(clean_text)
    fact_nums, fact_pcts, fact_years = _extract_numbers_and_years(grounding)

    for pct in sorted(line_pcts):
        if pct not in fact_pcts and pct not in fact_nums:
            reasons.append(
                ("UNSUPPORTED_PERCENTAGE", f"Percentage '{pct}%' is not present in cited facts.")
            )
    for yr in sorted(line_years):
        if yr not in fact_years and yr not in fact_nums:
            reasons.append(("UNSUPPORTED_YEAR", f"Year '{yr}' is not present in cited facts."))
    for num in sorted(line_nums):
        if num in line_pcts or num in line_years:
            continue
        if num not in fact_nums:
            reasons.append(("UNSUPPORTED_NUMBER", f"Number '{num}' is not present in cited facts."))

    # 3. Dates.
    line_dates = _extract_dates(clean_text)
    fact_dates = _extract_dates(grounding)
    for dt_tok in sorted(line_dates):
        if dt_tok not in fact_dates and dt_tok not in grounding_lower:
            reasons.append(("UNSUPPORTED_DATE", f"Date '{dt_tok}' is not present in cited facts."))

    # 4. Strong claim verbs + quantified impact claims ("increased by X%").
    for _family, forms in _STRONG_CLAIM_VERB_FAMILIES.items():
        line_hit = any(re.search(rf"(?i)\b{re.escape(v)}\b", clean_text) for v in forms)
        if line_hit:
            fact_hit = any(re.search(rf"(?i)\b{re.escape(v)}\b", grounding_lower) for v in forms)
            if not fact_hit:
                reasons.append(
                    (
                        "UNSUPPORTED_STRONG_CLAIM_VERB",
                        f"Strong claim verb '{forms[0]}' is unsupported by cited facts.",
                    )
                )

    for qm in _QUANTIFIED_IMPACT_RE.finditer(clean_text):
        pct_tok = _normalize_number(qm.group(1))
        if pct_tok not in fact_pcts:
            reasons.append(
                (
                    "UNSUPPORTED_STRONG_CLAIM_VERB",
                    "Quantified impact claim ('by X%') is not backed by cited facts.",
                )
            )

    # 5. Proper names check (organizations, products, institutions not in cited facts or skills).
    starts = _sentence_start_offsets(clean_text)
    cited_proper_lower = {
        w.lower() for m in _CAPITALIZED_WORD_RE.finditer(grounding) for w in [m.group(1)]
    }
    cited_skill_tokens_lower: set[str] = set()
    for sk in cited_skill_set:
        for part in re.findall(r"[A-Za-z0-9.+_-]+", sk):
            cited_skill_tokens_lower.add(part.lower())

    for pm in _CAPITALIZED_WORD_RE.finditer(clean_text):
        tok = pm.group(1)
        tok_low = tok.lower()
        if tok_low in _SAFE_CAPITALIZED_WORDS:
            continue
        if tok_low in cited_skill_tokens_lower:
            continue
        if tok_low in cited_proper_lower or re.search(rf"(?i)\b{re.escape(tok)}\b", grounding):
            continue
        # Allow sentence-start words unless all-caps acronym; mid-sentence proper names need facts.
        if pm.start() in starts and not tok.isupper():
            continue
        reasons.append(
            ("UNSUPPORTED_PROPER_NAME", f"Proper name '{tok}' is not present in cited facts.")
        )

    codes = tuple(dict.fromkeys(c for c, _ in reasons))
    messages = tuple(dict.fromkeys(m for _, m in reasons))
    return LineVerificationResult(
        passed=(len(codes) == 0), reason_codes=codes, reason_messages=messages
    )


def independent_profile_skill_audit(
    document_text: str,
    *,
    confirmed_profile_skills: frozenset[str] | set[str],
) -> list[str]:
    """Independent post-hoc scan finding any taxonomy skill absent from the confirmed profile.

    Used by tailor_eval.py and unit/integration tests so the verifier is never grading itself.
    """
    confirmed_low = {s.lower() for s in confirmed_profile_skills}
    found = extract_taxonomy_skills(document_text)
    return [sk for sk in found if sk.lower() not in confirmed_low]

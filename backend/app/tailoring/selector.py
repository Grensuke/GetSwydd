"""Deterministic job-to-fact selector & safe verbatim fallback builder (Method C)."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from app.tailoring.facts import AtomicFactSet, CandidateContact, ConfirmedFact
from app.tailoring.taxonomy import extract_taxonomy_skills, normalize_skill_token

_SECTION_ORDER: dict[str, int] = {
    "Skills": 0,
    "Summary": 1,
    "Experience": 2,
    "Projects": 3,
    "Education": 4,
    "Certifications": 5,
    "Achievements": 6,
}


@dataclass(frozen=True, slots=True)
class SelectedFactsPlan:
    """Subset of candidate confirmed facts relevant to a specific job opening."""

    selected_facts: tuple[ConfirmedFact, ...]
    matched_required_skills: tuple[str, ...]
    matched_preferred_skills: tuple[str, ...]
    job_keywords: tuple[str, ...]


def _role_tokens(title: str, description: str) -> set[str]:
    words = re.findall(r"[a-z0-9]{4,}", f"{title} {description[:800]}".lower())
    return set(words)


def select_facts_for_job(
    *,
    fact_set: AtomicFactSet,
    job_title: str,
    required_skills: Sequence[str],
    preferred_skills: Sequence[str],
    description_text: str,
    max_facts: int = 20,
) -> SelectedFactsPlan:
    """Deterministically rank and select confirmed facts aligned with job requirements."""
    req_norm = tuple(dict.fromkeys(normalize_skill_token(s) for s in required_skills if s.strip()))
    pref_norm = tuple(
        dict.fromkeys(
            normalize_skill_token(s)
            for s in preferred_skills
            if s.strip() and normalize_skill_token(s).lower() not in {r.lower() for r in req_norm}
        )
    )
    desc_skills = tuple(extract_taxonomy_skills(f"{job_title}\n{description_text[:2500]}"))

    req_low = {s.lower() for s in req_norm}
    pref_low = {s.lower() for s in pref_norm}
    desc_low = {s.lower() for s in desc_skills}
    title_toks = _role_tokens(job_title, description_text)

    scored: list[tuple[int, int, ConfirmedFact]] = []
    for idx, fact in enumerate(fact_set.facts):
        fact_sk_low = {s.lower() for s in fact.skills}
        req_hits = len(fact_sk_low & req_low)
        pref_hits = len(fact_sk_low & pref_low)
        desc_hits = len(fact_sk_low & desc_low)
        fact_toks = set(re.findall(r"[a-z0-9]{4,}", fact.text.lower()))
        lex_hits = min(4, len(fact_toks & title_toks))

        score = (req_hits * 10) + (pref_hits * 5) + (desc_hits * 3) + lex_hits
        if fact.category == "education":
            score += 2
        elif fact.category == "experience":
            score += 3
        elif fact.category == "project":
            score += 2
        elif fact.category == "summary":
            score += 1
        scored.append((score, -idx, fact))

    scored.sort(reverse=True)

    chosen: list[ConfirmedFact] = []
    seen_ids: set[str] = set()
    # Always prioritize matching confirmed skill facts + top experience/project/education facts.
    for _score, _neg_idx, fact in scored:
        if len(chosen) >= max_facts:
            break
        if fact.fact_id not in seen_ids:
            seen_ids.add(fact.fact_id)
            chosen.append(fact)

    matched_req = tuple(
        s for s in req_norm if s.lower() in {cs.lower() for cs in fact_set.confirmed_skills}
    )
    matched_pref = tuple(
        s for s in pref_norm if s.lower() in {cs.lower() for cs in fact_set.confirmed_skills}
    )
    combined_kws = tuple(dict.fromkeys([*req_norm, *pref_norm, *desc_skills]))
    return SelectedFactsPlan(
        selected_facts=tuple(chosen),
        matched_required_skills=matched_req,
        matched_preferred_skills=matched_pref,
        job_keywords=combined_kws,
    )


def build_verbatim_resume_lines(selected: SelectedFactsPlan) -> list[dict[str, object]]:
    """Build deterministic verbatim resume lines strictly from selected confirmed facts."""
    skill_facts = [f for f in selected.selected_facts if f.category == "skill"]
    lines: list[dict[str, object]] = []

    if skill_facts:
        skill_names = ", ".join(f.skills[0] for f in skill_facts if f.skills)
        if skill_names:
            lines.append(
                {
                    "section": "Skills",
                    "text": f"Technical Skills: {skill_names}",
                    "fact_ids": [f.fact_id for f in skill_facts],
                }
            )

    cat_to_section = {
        "summary": "Summary",
        "experience": "Experience",
        "project": "Projects",
        "education": "Education",
        "certification": "Certifications",
        "achievement": "Achievements",
    }
    for fact in selected.selected_facts:
        if fact.category == "skill":
            continue
        section = cat_to_section.get(fact.category, "Experience")
        lines.append(
            {
                "section": section,
                "text": fact.text,
                "fact_ids": [fact.fact_id],
            }
        )

    lines.sort(key=lambda row: _SECTION_ORDER.get(str(row["section"]), 99))
    return lines


def build_verbatim_cover_letter_body(selected: SelectedFactsPlan) -> list[dict[str, object]]:
    """Build deterministic body sentences grounded strictly in selected confirmed facts."""
    body: list[dict[str, object]] = []
    skill_facts = [f for f in selected.selected_facts if f.category == "skill"][:6]
    if skill_facts:
        names = ", ".join(f.skills[0] for f in skill_facts if f.skills)
        if names:
            body.append(
                {
                    "section": "Cover Letter",
                    "text": f"My confirmed technical background includes {names}.",
                    "fact_ids": [f.fact_id for f in skill_facts],
                }
            )

    for fact in selected.selected_facts:
        if fact.category in {"experience", "project"}:
            lowered_body = (
                fact.text[0].lower() + fact.text[1:]
                if len(fact.text) > 1 and not fact.text[:2].isupper()
                else fact.text
            )
            body.append(
                {
                    "section": "Cover Letter",
                    "text": f"In my prior work, {lowered_body}",
                    "fact_ids": [fact.fact_id],
                }
            )
            if len(body) >= 3:
                break

    edu_fact = next((f for f in selected.selected_facts if f.category == "education"), None)
    if edu_fact is not None:
        body.append(
            {
                "section": "Cover Letter",
                "text": f"My academic foundation covers {edu_fact.text}.",
                "fact_ids": [edu_fact.fact_id],
            }
        )
    return body


def render_cover_letter_framing(
    *,
    company: str,
    job_title: str,
    contact: CandidateContact,
) -> tuple[str, str]:
    """Deterministically generate code-inserted greeting & closing (never sent to LLM)."""
    safe_company = company.strip() or "Hiring"
    safe_title = job_title.strip() or "this role"
    greeting = (
        f"Dear {safe_company} Hiring Team,\n\n"
        f"I am writing to express my interest in the {safe_title} position at {safe_company}."
    )

    sig_parts = ["Sincerely,", contact.full_name]
    contact_line = " | ".join(p for p in (contact.email, contact.phone, contact.location) if p)
    if contact_line:
        sig_parts.append(contact_line)
    link_line = " | ".join(url for _, url in contact.links[:3])
    if link_line:
        sig_parts.append(link_line)
    closing = "\n".join(sig_parts)
    return greeting, closing

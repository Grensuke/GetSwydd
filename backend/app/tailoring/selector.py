"""Deterministic job-to-fact selector & safe verbatim/template builder (Method C)."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from app.tailoring.facts import (
    AtomicFactSet,
    CandidateContact,
    ConfirmedFact,
    strip_raw_tech_markers,
)
from app.tailoring.taxonomy import extract_taxonomy_skills, normalize_skill_token

_SECTION_ORDER: dict[str, int] = {
    "Summary": 0,
    "Skills": 1,
    "Experience": 2,
    "Projects": 3,
    "Education": 4,
    "Certifications": 5,
    "Achievements": 6,
}

_PAST_TO_FIRST_PERSON_PREFIX = (
    ("Designed and built ", "designed and built "),
    ("Designed ", "designed "),
    ("Built ", "built "),
    ("Developed ", "developed "),
    ("Implemented ", "implemented "),
    ("Created ", "created "),
    ("Automated ", "automated "),
    ("Wrote ", "wrote "),
    ("Trained ", "trained "),
    ("Configured ", "configured "),
    ("Containerized ", "containerized "),
    ("Provisioned ", "provisioned "),
    ("Integrated ", "integrated "),
    ("Engineered ", "engineered "),
    ("Constructed ", "constructed "),
)


@dataclass(frozen=True, slots=True)
class SelectedFactsPlan:
    """Subset of candidate confirmed facts relevant to a specific job opening."""

    selected_facts: tuple[ConfirmedFact, ...]
    llm_editable_facts: tuple[ConfirmedFact, ...]
    matched_required_skills: tuple[str, ...]
    matched_preferred_skills: tuple[str, ...]
    raw_required_skills: tuple[str, ...]
    raw_preferred_skills: tuple[str, ...]
    job_keywords: tuple[str, ...]


def _role_tokens(title: str, description: str) -> set[str]:
    words = re.findall(r"[a-z0-9]{4,}", f"{title} {description[:800]}".lower())
    return set(words)


def clean_cover_letter_clause(raw_text: str, project_or_role: str = "") -> str:
    """Extract one concise grammatical first-person clause from a bullet without raw dumps."""
    txt = strip_raw_tech_markers(re.sub(r"\s+", " ", raw_text or "").strip())
    if not txt:
        return ""

    # Strip leading "<ProjectName>, <appositive> - <verb>" or "<ProjectName> - <verb>".
    dash_split = re.split(r"\s+[-\u2013\u2014]\s+", txt, maxsplit=1)
    if len(dash_split) == 2:
        lhs, rhs = dash_split[0].strip(), dash_split[1].strip()
        if (project_or_role and project_or_role.lower() in lhs.lower()) or len(lhs) <= 75:
            txt = rhs

    if project_or_role:
        prefix_pat = rf"^{re.escape(project_or_role.strip())}\s*[:, -]\s*"
        txt = re.sub(prefix_pat, "", txt, flags=re.IGNORECASE).strip()

    # Keep only first crisp clause (split on sentence boundary or semicolon) capped cleanly.
    first_clause = re.split(r"[.;]", txt, maxsplit=1)[0].strip()
    if len(first_clause) > 125:
        comma_cut = first_clause[:125].rfind(",")
        if comma_cut >= 55:
            first_clause = first_clause[:comma_cut].strip()
        else:
            first_clause = first_clause[:125].rsplit(" ", 1)[0].strip()

    for orig, low in _PAST_TO_FIRST_PERSON_PREFIX:
        if first_clause.startswith(orig):
            first_clause = low + first_clause[len(orig) :]
            break
    else:
        if len(first_clause) > 1 and not first_clause[:2].isupper():
            first_clause = first_clause[0].lower() + first_clause[1:]

    return first_clause.rstrip(".,;: ")


def select_facts_for_job(
    *,
    fact_set: AtomicFactSet,
    job_title: str,
    required_skills: Sequence[str],
    preferred_skills: Sequence[str],
    description_text: str,
    max_facts: int = 24,
) -> SelectedFactsPlan:
    """Deterministically rank facts; keep ALL keyword-matching facts without dropping."""
    raw_req = tuple(
        dict.fromkeys(re.sub(r"\s+", " ", s.strip()) for s in required_skills if s.strip())
    )
    raw_req_low = {s.lower() for s in raw_req}
    raw_pref = tuple(
        dict.fromkeys(
            re.sub(r"\s+", " ", s.strip())
            for s in preferred_skills
            if s.strip() and re.sub(r"\s+", " ", s.strip()).lower() not in raw_req_low
        )
    )

    req_norm = tuple(dict.fromkeys(normalize_skill_token(s) for s in raw_req if s.strip()))
    pref_norm = tuple(
        dict.fromkeys(
            normalize_skill_token(s)
            for s in raw_pref
            if s.strip() and normalize_skill_token(s).lower() not in {r.lower() for r in req_norm}
        )
    )
    desc_skills = tuple(extract_taxonomy_skills(f"{job_title}\n{description_text[:2500]}"))

    req_low = {s.lower() for s in req_norm}
    pref_low = {s.lower() for s in pref_norm}
    desc_low = {s.lower() for s in desc_skills}
    title_toks = _role_tokens(job_title, description_text)

    scored: list[tuple[int, int, bool, ConfirmedFact]] = []
    for idx, fact in enumerate(fact_set.facts):
        fact_sk_low = {s.lower() for s in fact.skills}
        req_hits = len(fact_sk_low & req_low)
        pref_hits = len(fact_sk_low & pref_low)
        desc_hits = len(fact_sk_low & desc_low)
        fact_toks = set(re.findall(r"[a-z0-9]{4,}", fact.text.lower()))
        lex_hits = min(4, len(fact_toks & title_toks))

        has_kw_match = (req_hits + pref_hits + desc_hits) > 0
        score = (req_hits * 10) + (pref_hits * 5) + (desc_hits * 3) + lex_hits
        if fact.category == "experience":
            score += 3
        elif fact.category == "project":
            score += 2
        elif fact.category == "summary":
            score += 1
        scored.append((score, -idx, has_kw_match, fact))

    scored.sort(key=lambda row: (row[0], row[1]), reverse=True)

    # Invariant: NEVER drop a fact that matched any job keyword; fill up to max_facts after that.
    chosen: list[ConfirmedFact] = []
    seen_ids: set[str] = set()
    for _score, _neg_idx, has_kw_match, fact in scored:
        if has_kw_match and fact.fact_id not in seen_ids:
            seen_ids.add(fact.fact_id)
            chosen.append(fact)

    for _score, _neg_idx, _has_kw, fact in scored:
        if len(chosen) >= max_facts:
            break
        if fact.fact_id not in seen_ids:
            seen_ids.add(fact.fact_id)
            chosen.append(fact)

    llm_editable = tuple(f for f in chosen if f.category in {"experience", "project"})
    matched_req = tuple(
        s for s in req_norm if s.lower() in {cs.lower() for cs in fact_set.confirmed_skills}
    )
    matched_pref = tuple(
        s for s in pref_norm if s.lower() in {cs.lower() for cs in fact_set.confirmed_skills}
    )
    combined_kws = tuple(dict.fromkeys([*raw_req, *raw_pref, *req_norm, *pref_norm, *desc_skills]))
    return SelectedFactsPlan(
        selected_facts=tuple(chosen),
        llm_editable_facts=llm_editable,
        matched_required_skills=matched_req,
        matched_preferred_skills=matched_pref,
        raw_required_skills=raw_req,
        raw_preferred_skills=raw_pref,
        job_keywords=combined_kws,
    )


def build_verbatim_resume_lines(selected: SelectedFactsPlan) -> list[dict[str, object]]:
    """Build deterministic verbatim lines strictly from selected editable facts."""
    lines: list[dict[str, object]] = []
    cat_to_section = {
        "experience": "Experience",
        "project": "Projects",
    }
    for fact in selected.llm_editable_facts:
        section = cat_to_section.get(fact.category, "Experience")
        lines.append(
            {
                "section": section,
                "text": fact.text,
                "fact_ids": [fact.fact_id],
                "entry_key": fact.entry_key,
            }
        )
    lines.sort(key=lambda row: _SECTION_ORDER.get(str(row["section"]), 99))
    return lines


def build_verbatim_cover_letter_body(selected: SelectedFactsPlan) -> list[dict[str, object]]:
    """Build clean 2-paragraph templated cover-letter body from matched facts & short clauses."""
    body: list[dict[str, object]] = []
    work_facts = [f for f in selected.llm_editable_facts if f.category in {"experience", "project"}]

    # Paragraph 1: map 1-2 matched facts cleanly using project/role name + concise verb clause.
    p1_facts = work_facts[:2]
    for fact in p1_facts:
        clause = clean_cover_letter_clause(fact.text, fact.entry_title or "")
        if not clause:
            continue
        if fact.category == "experience" and fact.entry_title and fact.entry_org:
            sentence = f"During my {fact.entry_title} role at {fact.entry_org}, I {clause}."
        elif fact.entry_title:
            sentence = f"In my {fact.entry_title} project, I {clause}."
        else:
            sentence = f"Through hands-on development, I {clause}."
        body.append(
            {
                "section": "Cover Letter",
                "paragraph": 1,
                "text": sentence,
                "fact_ids": [fact.fact_id],
            }
        )

    # Paragraph 2: one complementary fact + verified education background.
    p2_fact = work_facts[2] if len(work_facts) > 2 else None
    if p2_fact is not None:
        clause2 = clean_cover_letter_clause(p2_fact.text, p2_fact.entry_title or "")
        if clause2:
            if p2_fact.entry_title:
                s2 = f"Additionally, through {p2_fact.entry_title}, I {clause2}."
            else:
                s2 = f"Additionally, I {clause2}."
            body.append(
                {
                    "section": "Cover Letter",
                    "paragraph": 2,
                    "text": s2,
                    "fact_ids": [p2_fact.fact_id],
                }
            )

    edu_fact = next((f for f in selected.selected_facts if f.category == "education"), None)
    if edu_fact is not None:
        body.append(
            {
                "section": "Cover Letter",
                "paragraph": 2,
                "text": f"My academic foundation includes {edu_fact.text}.",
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
    """Deterministically generate opening & closing (contact + employer inserted in code)."""
    safe_company = company.strip() or "Hiring"
    safe_title = job_title.strip() or "this role"
    greeting = (
        f"Dear {safe_company} Hiring Team,\n\n"
        f"I am applying for the {safe_title} position at {safe_company}."
    )

    sig_parts = ["Thank you for your time and consideration.", "", "Sincerely,", contact.full_name]
    contact_line = " | ".join(p for p in (contact.email, contact.phone, contact.location) if p)
    if contact_line:
        sig_parts.append(contact_line)
    link_line = " | ".join(url for _, url in contact.links[:3])
    if link_line:
        sig_parts.append(link_line)
    closing = "\n".join(sig_parts)
    return greeting, closing

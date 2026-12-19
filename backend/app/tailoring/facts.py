"""Atomic confirmed-fact extractor from user-confirmed profiles (Method A)."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from app.core.errors import ValidationDomainError
from app.db.models.profile import Profile, ProfileSkill
from app.schemas.profile import ResumeProfile
from app.tailoring.taxonomy import extract_taxonomy_skills, normalize_skill_token

_TECH_BRACKET_RE = re.compile(r"\s*\[Tech:\s*[^\]]+\]\s*:?", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class CandidateContact:
    """Candidate contact metadata kept strictly outside LLM prompts and inserted in code."""

    full_name: str
    email: str | None = None
    phone: str | None = None
    location: str | None = None
    links: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class ConfirmedFact:
    """Single atomic, user-confirmed resume fact with stable ID and stored evidence."""

    fact_id: str
    user_id: UUID
    category: str
    title: str
    text: str
    evidence: str
    skills: tuple[str, ...]
    grounding_text: str
    entry_key: str | None = None
    entry_title: str | None = None
    entry_org: str | None = None
    entry_date_span: str | None = None
    entry_tech: tuple[str, ...] = ()
    skill_display_name: str | None = None
    source_fact_ids: tuple[str, ...] = ()
    is_inferred: bool = False


@dataclass(frozen=True, slots=True)
class AtomicFactSet:
    """Complete confirmed-only atomic fact inventory for one user profile."""

    user_id: UUID
    profile_id: UUID
    profile_hash: str
    facts: tuple[ConfirmedFact, ...]
    fact_map: dict[str, ConfirmedFact]
    confirmed_skills: frozenset[str]
    contact: CandidateContact


def strip_raw_tech_markers(text: str) -> str:
    """Remove legacy '[Tech: ...]' inline brackets without altering surrounding content."""
    cleaned = _TECH_BRACKET_RE.sub(": ", text)
    return re.sub(r"\s+", " ", cleaned).strip(" :")


def _add_skills_from_items(raw_items: Sequence[str], target: set[str]) -> tuple[str, ...]:
    out: list[str] = []
    for raw in raw_items:
        norm = normalize_skill_token(raw)
        if norm:
            target.add(norm)
            if norm not in out:
                out.append(norm)
    return tuple(out)


def extract_confirmed_facts(
    *,
    profile: Profile,
    profile_skills: Sequence[ProfileSkill],
    fallback_full_name: str = "Candidate",
    fallback_email: str | None = None,
) -> AtomicFactSet:
    """Split a confirmed Profile + confirmed ProfileSkill rows into clean atomic facts."""
    if not profile.confirmed_by_user:
        raise ValidationDomainError(
            "Please review and confirm your profile before generating tailored documents.",
            code="TAILORING_REQUIRES_CONFIRMED_PROFILE",
        )

    parsed = ResumeProfile.model_validate(profile.profile_json)
    contact = CandidateContact(
        full_name=(parsed.contact.full_name or fallback_full_name or "Candidate").strip(),
        email=(parsed.contact.email or fallback_email or None),
        phone=parsed.contact.phone,
        location=parsed.contact.location,
        links=tuple(
            (str(k).strip(), str(v).strip())
            for k, v in (parsed.contact.links or {}).items()
            if str(v).strip()
        ),
    )

    facts: list[ConfirmedFact] = []
    confirmed_skills: set[str] = set()

    # 1. User-confirmed skills strictly (clean short IDs skill:0, skill:1, ...).
    seen_skill_keys: set[str] = set()
    skill_idx = 0
    for sk in profile_skills:
        if not sk.user_confirmed:
            continue
        raw_clean = re.sub(r"\s+", " ", sk.raw_name).strip()
        canon = normalize_skill_token(sk.normalized_name or raw_clean)
        if not canon:
            continue
        confirmed_skills.add(canon)
        key_low = canon.lower()
        if key_low in seen_skill_keys:
            continue
        seen_skill_keys.add(key_low)
        display_name = canon
        if raw_clean and raw_clean.lower() != canon.lower() and len(raw_clean) <= 18:
            display_name = f"{canon} ({raw_clean})" if raw_clean.isupper() else canon
        if sk.source == "inferred":
            ev = f"{sk.evidence or canon} [inferred concept]".strip()[:200]
        else:
            ev = (sk.evidence or f"Confirmed profile skill: {canon}")[:200]
        facts.append(
            ConfirmedFact(
                fact_id=f"skill:{skill_idx}",
                user_id=profile.user_id,
                category="skill",
                title=f"Skill: {canon}",
                text=canon,
                evidence=ev,
                skills=(canon,),
                grounding_text=f"{canon} {raw_clean} {ev}",
                skill_display_name=display_name,
                is_inferred=(sk.source == "inferred"),
            )
        )
        skill_idx += 1

    # 2. Confirmed experience bullets (structured title/org/dates + clean bullet text).
    for exp_idx, exp in enumerate(parsed.experience):
        date_span = " - ".join(part for part in (exp.start, exp.end) if part) or None
        exp_header = f"{exp.role} at {exp.company}" + (f" ({date_span})" if date_span else "")
        exp_tech = tuple(dict.fromkeys(t.strip() for t in exp.skills_used if t.strip()))
        exp_skills = set(_add_skills_from_items(exp.skills_used, confirmed_skills))
        if exp.summary:
            for b_idx, bullet in enumerate(exp.summary):
                clean_b = strip_raw_tech_markers(re.sub(r"\s+", " ", bullet).strip())
                if not clean_b:
                    continue
                detected = extract_taxonomy_skills(clean_b)
                confirmed_skills.update(detected)
                row_skills = tuple(dict.fromkeys([*detected, *sorted(exp_skills)]))
                facts.append(
                    ConfirmedFact(
                        fact_id=f"exp:{exp_idx}:{b_idx}",
                        user_id=profile.user_id,
                        category="experience",
                        title=exp_header,
                        text=clean_b,
                        evidence=clean_b[:200],
                        skills=row_skills,
                        grounding_text=f"{exp_header} {clean_b} {' '.join(exp_tech)}",
                        entry_key=f"exp:{exp_idx}",
                        entry_title=exp.role.strip(),
                        entry_org=exp.company.strip(),
                        entry_date_span=date_span,
                        entry_tech=exp_tech,
                    )
                )
        else:
            fallback_b = (
                f"Worked as {exp.role} at {exp.company} using {', '.join(exp_tech)}."
                if exp_tech
                else f"Worked as {exp.role} at {exp.company}."
            )
            facts.append(
                ConfirmedFact(
                    fact_id=f"exp:{exp_idx}:0",
                    user_id=profile.user_id,
                    category="experience",
                    title=exp_header,
                    text=fallback_b,
                    evidence=exp_header[:200],
                    skills=tuple(sorted(exp_skills)),
                    grounding_text=f"{exp_header} {' '.join(exp_tech)}",
                    entry_key=f"exp:{exp_idx}",
                    entry_title=exp.role.strip(),
                    entry_org=exp.company.strip(),
                    entry_date_span=date_span,
                    entry_tech=exp_tech,
                )
            )

    # 3. Confirmed projects (split project title + tech list + clean bullet descriptions!).
    for p_idx, proj in enumerate(parsed.projects):
        clean_desc = strip_raw_tech_markers(re.sub(r"\s+", " ", proj.description).strip())
        proj_tech = tuple(dict.fromkeys(t.strip() for t in proj.tech if t.strip()))
        tech_skills = _add_skills_from_items(proj_tech, confirmed_skills)
        desc_skills = extract_taxonomy_skills(f"{proj.name} {clean_desc}")
        confirmed_skills.update(desc_skills)
        all_proj_skills = tuple(dict.fromkeys([*tech_skills, *desc_skills]))
        text = clean_desc or (
            f"Built {proj.name} with {', '.join(proj_tech)}." if proj_tech else proj.name
        )
        ev = (clean_desc or text)[:200]
        facts.append(
            ConfirmedFact(
                fact_id=f"proj:{p_idx}",
                user_id=profile.user_id,
                category="project",
                title=proj.name.strip(),
                text=text,
                evidence=ev,
                skills=all_proj_skills,
                grounding_text=f"{proj.name} {clean_desc} {' '.join(proj_tech)}",
                entry_key=f"proj:{p_idx}",
                entry_title=proj.name.strip(),
                entry_org=(proj.links[0].strip() if proj.links else None),
                entry_tech=proj_tech,
            )
        )

    # 4. Education (copied verbatim in formatter/exporter without LLM).
    for edu_idx, edu in enumerate(parsed.education):
        parts = [
            p
            for p in (
                edu.degree,
                edu.field_of_study,
                edu.institution,
                (
                    f"{edu.start_year}-{edu.end_year}"
                    if edu.start_year and edu.end_year
                    else (str(edu.end_year) if edu.end_year else None)
                ),
                (f"Grade: {edu.grade}" if edu.grade else None),
            )
            if p
        ]
        edu_text = ", ".join(parts)
        if edu_text:
            facts.append(
                ConfirmedFact(
                    fact_id=f"edu:{edu_idx}",
                    user_id=profile.user_id,
                    category="education",
                    title=edu.institution.strip(),
                    text=edu_text,
                    evidence=edu_text[:200],
                    skills=tuple(extract_taxonomy_skills(edu_text)),
                    grounding_text=edu_text,
                    entry_key=f"edu:{edu_idx}",
                    entry_title=" — ".join(p for p in (edu.degree, edu.field_of_study) if p)
                    or edu.institution.strip(),
                    entry_org=edu.institution.strip(),
                    entry_date_span=(
                        f"{edu.start_year}-{edu.end_year}"
                        if edu.start_year and edu.end_year
                        else (str(edu.end_year) if edu.end_year else None)
                    ),
                    entry_tech=((f"Grade: {edu.grade}",) if edu.grade else ()),
                )
            )

    # 5. Certifications, achievements & optional summary.
    for c_idx, cert in enumerate(parsed.certifications):
        clean_c = re.sub(r"\s+", " ", cert).strip()
        if clean_c:
            c_skills = tuple(extract_taxonomy_skills(clean_c))
            confirmed_skills.update(c_skills)
            facts.append(
                ConfirmedFact(
                    fact_id=f"cert:{c_idx}",
                    user_id=profile.user_id,
                    category="certification",
                    title="Certification",
                    text=clean_c,
                    evidence=clean_c[:200],
                    skills=c_skills,
                    grounding_text=clean_c,
                )
            )

    for a_idx, ach in enumerate(parsed.achievements):
        clean_a = re.sub(r"\s+", " ", ach).strip()
        if clean_a:
            a_skills = tuple(extract_taxonomy_skills(clean_a))
            confirmed_skills.update(a_skills)
            facts.append(
                ConfirmedFact(
                    fact_id=f"ach:{a_idx}",
                    user_id=profile.user_id,
                    category="achievement",
                    title="Achievement",
                    text=clean_a,
                    evidence=clean_a[:200],
                    skills=a_skills,
                    grounding_text=clean_a,
                )
            )

    if parsed.summary:
        clean_sum = re.sub(r"\s+", " ", parsed.summary).strip()
        if clean_sum:
            s_skills = tuple(extract_taxonomy_skills(clean_sum))
            confirmed_skills.update(s_skills)
            facts.append(
                ConfirmedFact(
                    fact_id="summary:0",
                    user_id=profile.user_id,
                    category="summary",
                    title="Profile summary",
                    text=clean_sum,
                    evidence=clean_sum[:200],
                    skills=s_skills,
                    grounding_text=clean_sum,
                )
            )

    # Link inferred / bullet-backed skills to the bullet fact_ids they came from (3e).
    work_facts_all = [f for f in facts if f.category in {"experience", "project"}]
    enriched_facts: list[ConfirmedFact] = []
    for fact in facts:
        if fact.category == "skill":
            canon_low = fact.text.lower()
            backing_bullets = [
                wf
                for wf in work_facts_all
                if canon_low in {s.lower() for s in wf.skills}
                or canon_low in {s.lower() for s in extract_taxonomy_skills(wf.grounding_text)}
            ]
            if backing_bullets:
                b_fids = tuple(wf.fact_id for wf in backing_bullets)
                ev = fact.evidence
                if fact.is_inferred or not any(
                    re.search(rf"(?i)\b{re.escape(fact.text)}\b", wf.text) for wf in backing_bullets
                ):
                    first_b = backing_bullets[0]
                    ev = (
                        f"Inferred from bullet {first_b.fact_id}: {first_b.text[:120]}"
                        f" (prior evidence: {fact.evidence})"
                    )[:200]
                fact = ConfirmedFact(
                    fact_id=fact.fact_id,
                    user_id=fact.user_id,
                    category=fact.category,
                    title=fact.title,
                    text=fact.text,
                    evidence=ev,
                    skills=fact.skills,
                    grounding_text=fact.grounding_text,
                    entry_key=fact.entry_key,
                    entry_title=fact.entry_title,
                    entry_org=fact.entry_org,
                    entry_date_span=fact.entry_date_span,
                    entry_tech=fact.entry_tech,
                    skill_display_name=fact.skill_display_name,
                    source_fact_ids=b_fids,
                    is_inferred=fact.is_inferred or (ev.startswith("Inferred from bullet")),
                )
        enriched_facts.append(fact)

    fact_map = {fact.fact_id: fact for fact in enriched_facts}
    hash_payload = json.dumps(
        [
            {"id": f.fact_id, "cat": f.category, "text": f.text, "tech": list(f.entry_tech)}
            for f in enriched_facts
        ],
        sort_keys=True,
        ensure_ascii=True,
    )
    profile_hash = hashlib.sha256(hash_payload.encode("utf-8")).hexdigest()

    return AtomicFactSet(
        user_id=profile.user_id,
        profile_id=profile.id,
        profile_hash=profile_hash,
        facts=tuple(enriched_facts),
        fact_map=fact_map,
        confirmed_skills=frozenset(confirmed_skills),
        contact=contact,
    )


def build_raw_resume_baseline_text(
    *,
    resume_extracted_text: str | None,
    profile: Profile,
) -> str:
    """Fallback un-tailored text helper preserved for callers needing raw text."""
    if resume_extracted_text and resume_extracted_text.strip():
        return resume_extracted_text.strip()
    parsed = ResumeProfile.model_validate(profile.profile_json)
    chunks: list[str] = []
    if parsed.summary:
        chunks.append(parsed.summary)
    for exp in parsed.experience:
        chunks.append(f"{exp.role} {exp.company} " + " ".join(exp.summary))
    for proj in parsed.projects:
        chunks.append(f"{proj.name} {proj.description}")
    for edu in parsed.education:
        chunks.append(f"{edu.degree or ''} {edu.field_of_study or ''} {edu.institution}")
    return "\n".join(chunks).strip()


def compute_job_hash(
    *,
    title: str,
    required_skills: Sequence[str],
    preferred_skills: Sequence[str],
    description_text: str,
) -> str:
    """Stable SHA-256 cache key component for job requirements."""
    payload: dict[str, Any] = {
        "title": title.strip(),
        "req": sorted(normalize_skill_token(s) for s in required_skills if s.strip()),
        "pref": sorted(normalize_skill_token(s) for s in preferred_skills if s.strip()),
        "desc_hash": hashlib.sha256(description_text.encode("utf-8")).hexdigest()[:16],
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()

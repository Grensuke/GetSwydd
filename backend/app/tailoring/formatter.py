"""Single-column ATS resume structuring, Experience/Projects dedupe, and a/an grammar."""

from __future__ import annotations

import re
from collections.abc import Sequence

from rapidfuzz import fuzz

from app.schemas.tailoring import (
    StructuredEducationPublic,
    StructuredResumeEntryPublic,
    StructuredResumePublic,
    StructuredSkillGroupPublic,
    VerifiedTailoredLinePublic,
)
from app.tailoring.facts import AtomicFactSet, strip_raw_tech_markers
from app.tailoring.taxonomy import (
    CATEGORY_DISPLAY_ORDER,
    extract_taxonomy_skills,
    get_skill_category_label,
    normalize_skill_token,
)

# Words starting with consonant sound despite initial vowel letter ('a user', 'a unit', ...).
_A_NOT_AN_PREFIXES = (
    "user",
    "unit",
    "unif",
    "uniq",
    "univ",
    "url",
    "uri",
    "eu",
    "one-",
    "once",
)

# Words starting with vowel sound despite silent consonant or spoken acronym ('an hour', 'an ML').
_AN_ACRONYM_CHARS = frozenset("AEFHILMNORSX")
_AN_SILENT_H_WORDS = frozenset({"hour", "hours", "honest", "honor", "honour", "heir"})

_A_NOT_AN_ACRONYMS = frozenset({"UI", "URL", "URI", "UDP", "UX", "UID", "UUID", "UTF"})
_VOWEL_SOUND_CONSONANT_ACRONYMS_ALLOW = frozenset(
    {
        "REST",
        "SAAS",
        "LAMP",
        "MERN",
        "MEAN",
        "NEXT",
        "NEST",
        "NODE",
        "FAST",
        "RUST",
        "FLEX",
        "SPARK",
        "FLASK",
        "SCALA",
        "SWIFT",
        "REDIS",
    }
)
_ARTICLE_A_RE = re.compile(r"\b(a)\s+([A-Za-z][A-Za-z0-9-]*)\b", re.IGNORECASE)
_ARTICLE_AN_RE = re.compile(r"\b(an)\s+([bcdfghjklmnpqrstvwxyz][A-Za-z0-9-]*)\b", re.IGNORECASE)


def fix_article_grammar(text: str) -> str:
    """Fix deterministic English a/an agreement without touching code/URLs."""

    def _fix_a(match: re.Match[str]) -> str:
        art, word = match.group(1), match.group(2)
        low = word.lower()
        upper_root = word.split("-", 1)[0].rstrip("s")
        is_acronym = (len(word) >= 2 and word[:2].isupper()) or (len(word) == 1 and word.isupper())
        if word[0].lower() in "aeiou":
            if any(low.startswith(pref) for pref in _A_NOT_AN_PREFIXES) or (
                is_acronym and upper_root in _A_NOT_AN_ACRONYMS
            ):
                return f"{art} {word}"
            fixed = "An" if art[0].isupper() else "an"
            return f"{fixed} {word}"
        if (
            is_acronym
            and word[0] in _AN_ACRONYM_CHARS
            and upper_root not in _VOWEL_SOUND_CONSONANT_ACRONYMS_ALLOW
            and not any(ch.islower() for ch in word[:2])
        ):
            fixed = "An" if art[0].isupper() else "an"
            return f"{fixed} {word}"
        if low in _AN_SILENT_H_WORDS:
            fixed = "An" if art[0].isupper() else "an"
            return f"{fixed} {word}"
        return f"{art} {word}"

    def _fix_an(match: re.Match[str]) -> str:
        art, word = match.group(1), match.group(2)
        low = word.lower()
        if low in _AN_SILENT_H_WORDS:
            return f"{art} {word}"
        # Keep 'an' for consonant acronyms pronounced with a vowel sound ('an SQL', 'an ML').
        if (len(word) >= 2 and word[:2].isupper() or word.isupper()) and word[
            0
        ].upper() in _AN_ACRONYM_CHARS:
            return f"{art} {word}"
        fixed = "A" if art[0].isupper() else "a"
        return f"{fixed} {word}"

    step1 = _ARTICLE_A_RE.sub(_fix_a, text)
    return _ARTICLE_AN_RE.sub(_fix_an, step1)


def _norm_compare(value: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", " ", value.lower()).strip()


def _entries_duplicate(
    exp: StructuredResumeEntryPublic,
    proj: StructuredResumeEntryPublic,
) -> bool:
    exp_title = _norm_compare(exp.title_line.split("—", 1)[0])
    proj_title = _norm_compare(proj.title_line.split("(", 1)[0])
    if (
        exp_title
        and proj_title
        and (exp_title == proj_title or exp_title in proj_title or proj_title in exp_title)
    ):
        return True
    exp_body = _norm_compare(" ".join(b.text for b in exp.bullets))
    proj_body = _norm_compare(" ".join(b.text for b in proj.bullets))
    if not exp_body or not proj_body:
        return False
    if exp_body == proj_body:
        return True
    return float(fuzz.token_set_ratio(exp_body, proj_body)) >= 88.0


def dedupe_experience_and_projects(
    exp_entries: list[StructuredResumeEntryPublic],
    proj_entries: list[StructuredResumeEntryPublic],
) -> tuple[list[StructuredResumeEntryPublic], list[StructuredResumeEntryPublic]]:
    """Deduplicate identical/overlapping entries appearing in both Experience and Projects."""
    kept_proj: list[StructuredResumeEntryPublic] = []
    for proj in proj_entries:
        matched_exp = next((e for e in exp_entries if _entries_duplicate(e, proj)), None)
        if matched_exp is None:
            kept_proj.append(proj)
            continue
        # Merge any extra fact citations / tech keywords onto Experience cleanly.
        merged_fids = list(dict.fromkeys([*matched_exp.fact_ids, *proj.fact_ids]))
        matched_exp.fact_ids = merged_fids
        if proj.tech_line:
            existing_tech = (
                [t.strip() for t in matched_exp.tech_line.removeprefix("Tech:").split(",")]
                if matched_exp.tech_line
                else []
            )
            proj_tech = [t.strip() for t in proj.tech_line.removeprefix("Tech:").split(",")]
            combined = list(dict.fromkeys([t for t in [*existing_tech, *proj_tech] if t]))
            if combined:
                matched_exp.tech_line = f"Tech: {', '.join(combined)}"
    return exp_entries, kept_proj


def _extract_bullet_skills_for_entry(
    *,
    facts: Sequence[tuple[str, str, tuple[str, ...], tuple[str, ...]]],
) -> list[tuple[str, list[str]]]:
    """Return (skill_display, citing_fact_ids) grounded in skills or confirmed bullets."""
    # Preserve skill display -> ordered unique fact_ids
    skill_to_fids: dict[str, list[str]] = {}
    canon_seen_lower: dict[str, str] = {}

    def _register(display: str, fid: str, canon_override: str | None = None) -> None:
        canon_key = (canon_override or normalize_skill_token(display) or display).strip().lower()
        if not canon_key:
            return
        if canon_key not in canon_seen_lower:
            canon_seen_lower[canon_key] = display
            skill_to_fids[canon_key] = [fid]
        else:
            if fid not in skill_to_fids[canon_key]:
                skill_to_fids[canon_key].append(fid)

    for fid, raw_text, fact_skills, entry_tech in facts:
        for t in entry_tech:
            norm = normalize_skill_token(t)
            # Keep literal acronym like JWT or Groq API when explicit, mapped under canon_key.
            disp = (
                t.strip()
                if len(t.strip()) <= 16 and t.strip().upper() == t.strip()
                else (norm or t.strip())
            )
            _register(disp, fid, canon_override=norm or t)
        for sk in fact_skills:
            _register(sk, fid, canon_override=sk)
        for sk in extract_taxonomy_skills(raw_text):
            _register(sk, fid, canon_override=sk)

    return [(canon_seen_lower[k], fids) for k, fids in skill_to_fids.items()]


def build_skill_groups(
    *,
    fact_set: AtomicFactSet,
    cited_bullets: Sequence[VerifiedTailoredLinePublic],
    job_keywords: Sequence[str],
    include_bullet_derived_skills: bool,
) -> list[StructuredSkillGroupPublic]:
    """Build grouped Skills section from confirmed profile skills + cited confirmed bullets."""
    job_kw_low = {normalize_skill_token(k).lower() for k in job_keywords if k.strip()}

    # Always include verbatim confirmed profile skill:* facts.
    entries_source: list[tuple[str, str, tuple[str, ...], tuple[str, ...]]] = []
    for f in fact_set.facts:
        if f.category == "skill":
            disp = f.skill_display_name or f.text
            entries_source.append((f.fact_id, disp, f.skills, (disp,)))

    if include_bullet_derived_skills:
        cited_fids = {fid for b in cited_bullets for fid in b.fact_ids}
        for fid in sorted(cited_fids):
            bullet_fact = fact_set.fact_map.get(fid)
            if bullet_fact is None or bullet_fact.category not in {
                "experience",
                "project",
                "summary",
            }:
                continue
            entries_source.append(
                (bullet_fact.fact_id, bullet_fact.text, bullet_fact.skills, bullet_fact.entry_tech)
            )

    pairs = _extract_bullet_skills_for_entry(facts=entries_source)
    if not pairs:
        return []

    by_category: dict[str, list[tuple[str, list[str], bool]]] = {}
    categorized_count = 0
    for disp, fids in pairs:
        cat_label = get_skill_category_label(disp)
        if cat_label is None:
            cat_label = "Other"
        else:
            categorized_count += 1
        is_job_match = normalize_skill_token(disp).lower() in job_kw_low
        by_category.setdefault(cat_label, []).append((disp, fids, is_job_match))

    if categorized_count < 2 and len(by_category) <= 1:
        # Uncategorized fallback: one clean comma-separated row.
        ordered = sorted(
            pairs, key=lambda item: normalize_skill_token(item[0]).lower() not in job_kw_low
        )
        all_fids = list(dict.fromkeys(fid for _, fids in ordered for fid in fids))
        return [
            StructuredSkillGroupPublic(
                category_label="Skills",
                skills=[disp for disp, _ in ordered],
                fact_ids=all_fids,
            )
        ]

    # Order groups with job-matching skills first, then canonical taxonomy order.
    order_idx = {lbl: i for i, lbl in enumerate(CATEGORY_DISPLAY_ORDER)}
    sorted_groups = sorted(
        by_category.items(),
        key=lambda kv: (
            0 if any(m for _, _, m in kv[1]) else 1,
            order_idx.get(kv[0], 99),
        ),
    )

    out: list[StructuredSkillGroupPublic] = []
    for label, items in sorted_groups:
        items.sort(key=lambda row: 0 if row[2] else 1)
        group_fids = list(dict.fromkeys(fid for _, fids, _ in items for fid in fids))
        out.append(
            StructuredSkillGroupPublic(
                category_label=label,
                skills=[disp for disp, _, _ in items],
                fact_ids=group_fids,
            )
        )
    return out


def _group_entries_from_facts_and_lines(
    *,
    category: str,
    fact_set: AtomicFactSet,
    lines: Sequence[VerifiedTailoredLinePublic],
    job_keywords: Sequence[str],
    reorder_by_relevance: bool,
) -> list[StructuredResumeEntryPublic]:
    """Assemble clean Title + Tech + Bullets blocks for Experience or Projects."""
    job_kw_low = {normalize_skill_token(k).lower() for k in job_keywords if k.strip()}

    # Index generated lines per entry_key (based on cited fact_id -> fact.entry_key).
    bullets_by_entry: dict[str, list[VerifiedTailoredLinePublic]] = {}
    for ln in lines:
        ln_clean = VerifiedTailoredLinePublic(
            section=ln.section,
            text=fix_article_grammar(strip_raw_tech_markers(ln.text)),
            fact_ids=list(ln.fact_ids),
            line_origin=ln.line_origin,
            fallback_verbatim=ln.fallback_verbatim,
            entry_key=ln.entry_key,
            paragraph=ln.paragraph,
        )
        matched_entry_key = ln.entry_key
        if matched_entry_key is None:
            for fid in ln.fact_ids:
                f = fact_set.fact_map.get(fid)
                if f is not None and f.category == category and f.entry_key:
                    matched_entry_key = f.entry_key
                    break
        if matched_entry_key:
            bullets_by_entry.setdefault(matched_entry_key, []).append(ln_clean)

    # Preserve canonical entry inventory so NO matching entry is lost.
    entries_meta: dict[str, list[str]] = {}
    for f in fact_set.facts:
        if f.category == category and f.entry_key:
            entries_meta.setdefault(f.entry_key, []).append(f.fact_id)

    built: list[tuple[int, int, StructuredResumeEntryPublic]] = []
    for idx, (entry_key, entry_fids) in enumerate(entries_meta.items()):
        first_fact = fact_set.fact_map[entry_fids[0]]
        entry_bullets = bullets_by_entry.get(entry_key, [])
        # Keep any fact bullet missing from LLM output verbatim so zero matching facts drop.
        cited_in_entry = {fid for b in entry_bullets for fid in b.fact_ids}
        for fid in entry_fids:
            if fid not in cited_in_entry:
                orig = fact_set.fact_map[fid]
                entry_bullets.append(
                    VerifiedTailoredLinePublic(
                        section="Experience" if category == "experience" else "Projects",
                        text=fix_article_grammar(orig.text),
                        fact_ids=[fid],
                        line_origin="verbatim",
                        fallback_verbatim=True,
                        entry_key=entry_key,
                    )
                )

        if category == "experience":
            title_parts = [p for p in (first_fact.entry_title, first_fact.entry_org) if p]
            title_line = " — ".join(title_parts) if title_parts else first_fact.title
            if first_fact.entry_date_span:
                title_line = f"{title_line} ({first_fact.entry_date_span})"
        else:
            title_line = first_fact.entry_title or first_fact.title
            if first_fact.entry_org:
                title_line = f"{title_line} ({first_fact.entry_org})"

        tech_items = list(
            dict.fromkeys(
                t for fid in entry_fids for t in fact_set.fact_map[fid].entry_tech if t.strip()
            )
        )
        tech_line = f"Tech: {', '.join(tech_items)}" if tech_items else None
        all_entry_fids = list(
            dict.fromkeys([*entry_fids, *(fid for b in entry_bullets for fid in b.fact_ids)])
        )

        # Relevance score for job-first ordering.
        entry_sk_low = {sk.lower() for fid in entry_fids for sk in fact_set.fact_map[fid].skills}
        entry_sk_low.update(normalize_skill_token(t).lower() for t in tech_items)
        relevance = len(entry_sk_low & job_kw_low)
        built.append(
            (
                relevance,
                -idx,
                StructuredResumeEntryPublic(
                    entry_key=entry_key,
                    title_line=title_line,
                    tech_line=tech_line,
                    bullets=entry_bullets,
                    fact_ids=all_entry_fids,
                ),
            )
        )

    if reorder_by_relevance:
        built.sort(key=lambda row: (row[0], row[1]), reverse=True)
    return [row[2] for row in built]


def build_structured_resume(
    *,
    fact_set: AtomicFactSet,
    resume_lines: Sequence[VerifiedTailoredLinePublic],
    job_keywords: Sequence[str],
    include_bullet_derived_skills: bool = True,
    reorder_by_relevance: bool = True,
) -> StructuredResumePublic:
    """Assemble the complete deduplicated, single-column ATS StructuredResumePublic."""
    header_parts = [
        p
        for p in (
            fact_set.contact.email,
            fact_set.contact.phone,
            fact_set.contact.location,
        )
        if p
    ]
    link_parts = [url for _, url in fact_set.contact.links[:3]]
    contact_line = " | ".join([*header_parts, *link_parts])

    summary_lines = [
        VerifiedTailoredLinePublic(
            section="Summary",
            text=fix_article_grammar(ln.text),
            fact_ids=list(ln.fact_ids),
            line_origin=ln.line_origin,
            fallback_verbatim=ln.fallback_verbatim,
        )
        for ln in resume_lines
        if ln.section == "Summary"
    ]
    if not summary_lines and "summary:0" in fact_set.fact_map:
        sfact = fact_set.fact_map["summary:0"]
        summary_lines = [
            VerifiedTailoredLinePublic(
                section="Summary",
                text=fix_article_grammar(sfact.text),
                fact_ids=[sfact.fact_id],
                line_origin="verbatim",
                fallback_verbatim=True,
            )
        ]

    exp_lines = [ln for ln in resume_lines if ln.section == "Experience"]
    proj_lines = [ln for ln in resume_lines if ln.section == "Projects"]

    exp_entries = _group_entries_from_facts_and_lines(
        category="experience",
        fact_set=fact_set,
        lines=exp_lines,
        job_keywords=job_keywords,
        reorder_by_relevance=reorder_by_relevance,
    )
    proj_entries = _group_entries_from_facts_and_lines(
        category="project",
        fact_set=fact_set,
        lines=proj_lines,
        job_keywords=job_keywords,
        reorder_by_relevance=reorder_by_relevance,
    )
    exp_entries, proj_entries = dedupe_experience_and_projects(exp_entries, proj_entries)

    all_active_bullets = [
        *[b for e in exp_entries for b in e.bullets],
        *[b for p in proj_entries for b in p.bullets],
        *summary_lines,
    ]
    skill_groups = build_skill_groups(
        fact_set=fact_set,
        cited_bullets=all_active_bullets,
        job_keywords=job_keywords,
        include_bullet_derived_skills=include_bullet_derived_skills,
    )

    edu_entries = [
        StructuredEducationPublic(fact_id=f.fact_id, text=f.text)
        for f in fact_set.facts
        if f.category == "education"
    ]
    cert_lines = [
        VerifiedTailoredLinePublic(
            section="Certifications",
            text=f.text,
            fact_ids=[f.fact_id],
            line_origin="verbatim",
            fallback_verbatim=True,
        )
        for f in fact_set.facts
        if f.category == "certification"
    ]
    ach_lines = [
        VerifiedTailoredLinePublic(
            section="Achievements",
            text=f.text,
            fact_ids=[f.fact_id],
            line_origin="verbatim",
            fallback_verbatim=True,
        )
        for f in fact_set.facts
        if f.category == "achievement"
    ]

    return StructuredResumePublic(
        full_name=fact_set.contact.full_name,
        contact_line=contact_line,
        summary_lines=summary_lines,
        skill_groups=skill_groups,
        experience_entries=exp_entries,
        project_entries=proj_entries,
        education_entries=edu_entries,
        certification_lines=cert_lines,
        achievement_lines=ach_lines,
    )


def build_baseline_structured_resume(fact_set: AtomicFactSet) -> StructuredResumePublic:
    """Build untailored baseline StructuredResumePublic on the exact same ATS template."""
    baseline_lines: list[VerifiedTailoredLinePublic] = []
    for f in fact_set.facts:
        if f.category == "summary":
            baseline_lines.append(
                VerifiedTailoredLinePublic(
                    section="Summary",
                    text=f.text,
                    fact_ids=[f.fact_id],
                    line_origin="verbatim",
                    fallback_verbatim=True,
                )
            )
        elif f.category == "experience":
            baseline_lines.append(
                VerifiedTailoredLinePublic(
                    section="Experience",
                    text=f.text,
                    fact_ids=[f.fact_id],
                    line_origin="verbatim",
                    fallback_verbatim=True,
                    entry_key=f.entry_key,
                )
            )
        elif f.category == "project":
            baseline_lines.append(
                VerifiedTailoredLinePublic(
                    section="Projects",
                    text=f.text,
                    fact_ids=[f.fact_id],
                    line_origin="verbatim",
                    fallback_verbatim=True,
                    entry_key=f.entry_key,
                )
            )
    return build_structured_resume(
        fact_set=fact_set,
        resume_lines=baseline_lines,
        job_keywords=(),
        include_bullet_derived_skills=False,
        reorder_by_relevance=False,
    )


def render_structured_resume_text(structured: StructuredResumePublic) -> str:
    """Render single-column plain-text ATS resume."""
    chunks: list[str] = [structured.full_name]
    if structured.contact_line:
        chunks.append(structured.contact_line)

    if structured.summary_lines:
        chunks.append("\nSUMMARY")
        for ln in structured.summary_lines:
            chunks.append(ln.text)

    if structured.skill_groups:
        chunks.append("\nSKILLS")
        for grp in structured.skill_groups:
            if len(structured.skill_groups) == 1 and grp.category_label == "Skills":
                chunks.append(", ".join(grp.skills))
            else:
                chunks.append(f"{grp.category_label}: {', '.join(grp.skills)}")

    if structured.experience_entries:
        chunks.append("\nEXPERIENCE")
        for exp in structured.experience_entries:
            chunks.append(exp.title_line)
            if exp.tech_line:
                chunks.append(exp.tech_line)
            for b in exp.bullets:
                chunks.append(f"* {b.text}")

    if structured.project_entries:
        chunks.append("\nPROJECTS")
        for proj in structured.project_entries:
            chunks.append(proj.title_line)
            if proj.tech_line:
                chunks.append(proj.tech_line)
            for b in proj.bullets:
                chunks.append(f"* {b.text}")

    if structured.education_entries:
        chunks.append("\nEDUCATION")
        for edu in structured.education_entries:
            chunks.append(edu.text)

    if structured.certification_lines:
        chunks.append("\nCERTIFICATIONS")
        for c in structured.certification_lines:
            chunks.append(f"* {c.text}")

    if structured.achievement_lines:
        chunks.append("\nACHIEVEMENTS")
        for a in structured.achievement_lines:
            chunks.append(f"* {a.text}")

    return "\n".join(chunks).strip()


def render_structured_resume_markdown(structured: StructuredResumePublic) -> str:
    """Render single-column Markdown ATS resume matching the exact text/DOCX/PDF structure."""
    chunks: list[str] = [f"# {structured.full_name}"]
    if structured.contact_line:
        chunks.append(structured.contact_line)

    if structured.summary_lines:
        chunks.append("\n## Summary")
        for ln in structured.summary_lines:
            chunks.append(ln.text)

    if structured.skill_groups:
        chunks.append("\n## Skills")
        for grp in structured.skill_groups:
            if len(structured.skill_groups) == 1 and grp.category_label == "Skills":
                chunks.append(", ".join(grp.skills))
            else:
                chunks.append(f"- **{grp.category_label}:** {', '.join(grp.skills)}")

    if structured.experience_entries:
        chunks.append("\n## Experience")
        for exp in structured.experience_entries:
            chunks.append(f"### {exp.title_line}")
            if exp.tech_line:
                chunks.append(f"*{exp.tech_line}*")
            for b in exp.bullets:
                chunks.append(f"- {b.text}")

    if structured.project_entries:
        chunks.append("\n## Projects")
        for proj in structured.project_entries:
            chunks.append(f"### {proj.title_line}")
            if proj.tech_line:
                chunks.append(f"*{proj.tech_line}*")
            for b in proj.bullets:
                chunks.append(f"- {b.text}")

    if structured.education_entries:
        chunks.append("\n## Education")
        for edu in structured.education_entries:
            chunks.append(f"- {edu.text}")

    if structured.certification_lines:
        chunks.append("\n## Certifications")
        for c in structured.certification_lines:
            chunks.append(f"- {c.text}")

    if structured.achievement_lines:
        chunks.append("\n## Achievements")
        for a in structured.achievement_lines:
            chunks.append(f"- {a.text}")

    return "\n".join(chunks).strip()


def flatten_structured_resume_lines(
    structured: StructuredResumePublic,
) -> list[VerifiedTailoredLinePublic]:
    """Flatten StructuredResumePublic sections into ordered citation-backed lines."""
    lines: list[VerifiedTailoredLinePublic] = []
    lines.extend(structured.summary_lines)
    for grp in structured.skill_groups:
        txt = (
            ", ".join(grp.skills)
            if len(structured.skill_groups) == 1 and grp.category_label == "Skills"
            else f"{grp.category_label}: {', '.join(grp.skills)}"
        )
        lines.append(
            VerifiedTailoredLinePublic(
                section="Skills",
                text=txt,
                fact_ids=list(grp.fact_ids),
                line_origin="verbatim",
                fallback_verbatim=True,
            )
        )
    for exp in structured.experience_entries:
        lines.extend(exp.bullets)
    for proj in structured.project_entries:
        lines.extend(proj.bullets)
    for edu in structured.education_entries:
        lines.append(
            VerifiedTailoredLinePublic(
                section="Education",
                text=edu.text,
                fact_ids=[edu.fact_id],
                line_origin="verbatim",
                fallback_verbatim=True,
            )
        )
    lines.extend(structured.certification_lines)
    lines.extend(structured.achievement_lines)
    return lines

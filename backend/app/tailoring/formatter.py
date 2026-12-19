"""Single-column ATS resume structuring, cross-section dedupe, alignment, and grammar."""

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
from app.tailoring.facts import AtomicFactSet, ConfirmedFact, strip_raw_tech_markers
from app.tailoring.taxonomy import (
    CATEGORY_DISPLAY_ORDER,
    extract_taxonomy_skills,
    get_skill_category_label,
    is_soft_skill,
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

_OBJECTIVE_SENTENCE_RE = re.compile(
    r"(?i)^(?:seeking|looking\s+for|aspiring|objective\s*:|career\s+objective\s*:|"
    r"to\s+obtain|aiming\s+to|passionate\s+about\s+securing)\b"
)

_FILLER_DEDUPE_RE = re.compile(
    r"(?i)\b(?:certification|certificate|certified|completed|earned|awarded|course|training)\b"
)

# Common safe token alias rewrites when the job explicitly requests canonical terminology.
_ALIAS_PHRASE_REWRITES: dict[str, tuple[str, ...]] = {
    "postgresql": ("postgres", "psql"),
    "kubernetes": ("k8s",),
    "python": ("py", "python3"),
    "javascript": ("js",),
    "typescript": ("ts",),
    "scikit-learn": ("sklearn",),
    "react": ("reactjs", "react.js"),
    "next.js": ("nextjs",),
    "node.js": ("nodejs",),
    "express.js": ("express", "expressjs"),
    "tailwind css": ("tailwind", "tailwindcss"),
    "go": ("golang",),
}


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
        if (len(word) >= 2 and word[:2].isupper() or word.isupper()) and word[
            0
        ] in _AN_ACRONYM_CHARS:
            return f"{art} {word}"
        fixed = "A" if art[0].isupper() else "a"
        return f"{fixed} {word}"

    out = _ARTICLE_A_RE.sub(_fix_a, text)
    return _ARTICLE_AN_RE.sub(_fix_an, out)


def is_objective_statement(text: str) -> bool:
    """Return True if a summary sentence is an unrelated career objective snippet."""
    cleaned = re.sub(r"\s+", " ", text or "").strip()
    return bool(cleaned and _OBJECTIVE_SENTENCE_RE.match(cleaned))


def align_text_to_job_terminology(
    text: str,
    *,
    fact: ConfirmedFact | None,
    job_keywords: Sequence[str],
) -> str:
    """Phrase confirmed aliases using the job's exact requested keyword when backed by fact."""
    if not text.strip() or not job_keywords:
        return text
    fact_skills_low = {s.lower() for s in fact.skills} if fact is not None else set()
    updated = text
    for raw_kw in job_keywords:
        kw = raw_kw.strip()
        if not kw:
            continue
        kw_canon_low = normalize_skill_token(kw).lower()
        if fact_skills_low and kw_canon_low not in fact_skills_low:
            continue
        aliases = _ALIAS_PHRASE_REWRITES.get(kw_canon_low, ())
        left_kw = r"(?<![A-Za-z0-9_+#])" if kw.startswith(".") else r"(?<![A-Za-z0-9_+#.])"
        right_bound = r"(?![A-Za-z0-9_+#]|\.[A-Za-z0-9])"
        for alias in aliases:
            left_al = r"(?<![A-Za-z0-9_+#])" if alias.startswith(".") else r"(?<![A-Za-z0-9_+#.])"
            pat = re.compile(rf"(?i){left_al}{re.escape(alias)}{right_bound}")
            if pat.search(updated) and not re.search(
                rf"(?i){left_kw}{re.escape(kw)}{right_bound}",
                updated,
            ):
                updated = pat.sub(kw, updated, count=1)
    return updated


def _norm_for_dedupe(text: str, *, strip_cert_words: bool = False) -> str:
    clean = strip_raw_tech_markers(text).lower()
    if strip_cert_words:
        clean = _FILLER_DEDUPE_RE.sub(" ", clean)
    clean = re.sub(r"[^a-z0-9\s]+", " ", clean)
    return re.sub(r"\s+", " ", clean).strip()


def dedupe_experience_and_projects(
    exp_entries: list[StructuredResumeEntryPublic],
    proj_entries: list[StructuredResumeEntryPublic],
) -> tuple[list[StructuredResumeEntryPublic], list[StructuredResumeEntryPublic]]:
    """Drop Project entries duplicating an Experience entry."""
    if not exp_entries or not proj_entries:
        return exp_entries, proj_entries

    exp_sigs: list[str] = []
    for e in exp_entries:
        joined = " ".join(b.text for b in e.bullets)
        exp_sigs.append(_norm_for_dedupe(f"{e.title_line} {joined}"))

    kept_projs: list[StructuredResumeEntryPublic] = []
    for p in proj_entries:
        p_joined = " ".join(b.text for b in p.bullets)
        p_norm = _norm_for_dedupe(f"{p.title_line} {p_joined}")
        p_title_norm = _norm_for_dedupe(p.title_line.split("(", 1)[0])
        is_dup = False
        for e in exp_entries:
            e_title_norm = _norm_for_dedupe(e.title_line.split("—", 1)[0].split("(", 1)[0])
            if p_title_norm and e_title_norm and p_title_norm == e_title_norm:
                is_dup = True
                break
        if not is_dup and p_norm:
            for e_sig in exp_sigs:
                if fuzz.token_set_ratio(p_norm, e_sig) >= 85:
                    is_dup = True
                    break
        if not is_dup:
            kept_projs.append(p)
    return exp_entries, kept_projs


def _dedupe_certifications_and_achievements(
    cert_facts: Sequence[ConfirmedFact],
    ach_facts: Sequence[ConfirmedFact],
    other_bullets: Sequence[VerifiedTailoredLinePublic],
) -> tuple[list[VerifiedTailoredLinePublic], list[VerifiedTailoredLinePublic]]:
    """Keep distinct certifications and drop Achievements restating certs or work bullets (3c)."""
    cert_lines = [
        VerifiedTailoredLinePublic(
            section="Certifications",
            text=c.text,
            fact_ids=[c.fact_id],
            line_origin="verbatim",
            fallback_verbatim=True,
        )
        for c in cert_facts
    ]
    cert_norms = [_norm_for_dedupe(c.text, strip_cert_words=True) for c in cert_facts]
    bullet_norms = [_norm_for_dedupe(b.text) for b in other_bullets]

    kept_achs: list[VerifiedTailoredLinePublic] = []
    seen_ach_norms: list[str] = []
    for ach in ach_facts:
        ach_cert_norm = _norm_for_dedupe(ach.text, strip_cert_words=True)
        ach_norm = _norm_for_dedupe(ach.text)
        restates_cert = any(
            cn
            and ach_cert_norm
            and (
                cn in ach_cert_norm
                or ach_cert_norm in cn
                or fuzz.token_set_ratio(ach_cert_norm, cn) >= 82
            )
            for cn in cert_norms
        )
        restates_bullet = any(
            bn
            and ach_norm
            and (len(bn) >= 12 and (bn in ach_norm or fuzz.token_set_ratio(ach_norm, bn) >= 82))
            for bn in bullet_norms
        )
        restates_prior_ach = any(
            sn and ach_norm and fuzz.token_set_ratio(ach_norm, sn) >= 85 for sn in seen_ach_norms
        )
        if not restates_cert and not restates_bullet and not restates_prior_ach:
            seen_ach_norms.append(ach_norm)
            kept_achs.append(
                VerifiedTailoredLinePublic(
                    section="Achievements",
                    text=ach.text,
                    fact_ids=[ach.fact_id],
                    line_origin="verbatim",
                    fallback_verbatim=True,
                )
            )
    return cert_lines, kept_achs


def build_relevant_skills_group(
    *,
    fact_set: AtomicFactSet,
    raw_required_skills: Sequence[str],
    raw_preferred_skills: Sequence[str],
) -> StructuredSkillGroupPublic | None:
    """Build top 'Relevant skills for this role' from fact-supported matches (exact or alias)."""
    # Index canonical skill -> all supporting fact_ids (skill facts, inferred source bullets, work).
    canon_to_fids: dict[str, list[str]] = {}
    for fact in fact_set.facts:
        for sk in fact.skills:
            c_low = sk.lower()
            canon_to_fids.setdefault(c_low, [])
            if fact.fact_id not in canon_to_fids[c_low]:
                canon_to_fids[c_low].append(fact.fact_id)
        for sfid in fact.source_fact_ids:
            for sk in fact.skills:
                c_low = sk.lower()
                if sfid not in canon_to_fids[c_low]:
                    canon_to_fids[c_low].append(sfid)

    matched_terms: list[str] = []
    seen_terms_low: set[str] = set()
    all_fids: list[str] = []

    for raw_kw in [*raw_required_skills, *raw_preferred_skills]:
        kw = re.sub(r"\s+", " ", raw_kw.strip())
        if not kw or kw.lower() in seen_terms_low:
            continue
        kw_canon_low = normalize_skill_token(kw).lower()
        supporting = canon_to_fids.get(kw_canon_low) or canon_to_fids.get(kw.lower())
        if not supporting:
            continue
        seen_terms_low.add(kw.lower())
        matched_terms.append(kw)
        for fid in supporting:
            if fid not in all_fids:
                all_fids.append(fid)

    if not matched_terms:
        return None
    return StructuredSkillGroupPublic(
        category_label="Relevant skills for this role",
        skills=matched_terms,
        fact_ids=all_fids,
    )


def build_role_aligned_summary(
    *,
    fact_set: AtomicFactSet,
    job_keywords: Sequence[str],
    relevant_skills: StructuredSkillGroupPublic | None,
) -> list[VerifiedTailoredLinePublic]:
    """Rebuild factual role-aligned Summary dropping stored 'Seeking/Looking for' objectives."""
    edu_fact = next((f for f in fact_set.facts if f.category == "education"), None)
    work_facts = [f for f in fact_set.facts if f.category in {"experience", "project"}]
    job_kw_low = {normalize_skill_token(k).lower() for k in job_keywords if k.strip()}

    # If candidate already has a non-objective summary whose skills align with the role, use it.
    summary_fact = fact_set.fact_map.get("summary:0")
    if summary_fact is not None and not is_objective_statement(summary_fact.text):
        sum_skills = {s.lower() for s in summary_fact.skills}
        # Only reuse verbatim summary directly if no job mismatch or already matched.
        if not job_kw_low or (sum_skills & job_kw_low):
            aligned_sum = align_text_to_job_terminology(
                summary_fact.text,
                fact=summary_fact,
                job_keywords=job_keywords,
            )
            return [
                VerifiedTailoredLinePublic(
                    section="Summary",
                    text=fix_article_grammar(aligned_sum),
                    fact_ids=[summary_fact.fact_id],
                    line_origin="verbatim",
                    fallback_verbatim=True,
                )
            ]

    # Deterministic rebuild strictly from verified facts around the job (no objective text).
    clauses: list[str] = []
    fids: list[str] = []
    if edu_fact is not None:
        clauses.append(edu_fact.text)
        fids.append(edu_fact.fact_id)
    elif summary_fact is not None and not is_objective_statement(summary_fact.text):
        clauses.append(summary_fact.text.rstrip("."))
        fids.append(summary_fact.fact_id)

    matched_terms = relevant_skills.skills[:3] if relevant_skills is not None else []
    if matched_terms and relevant_skills is not None:
        for fid in relevant_skills.fact_ids:
            if fid not in fids:
                fids.append(fid)
        clauses.append(f"confirmed experience in {', '.join(matched_terms)}")
    else:
        # Poor-fit / zero-keyword-overlap fallback: state top confirmed factual background cleanly.
        top_skills = [
            f.skill_display_name or f.text for f in fact_set.facts if f.category == "skill"
        ][:3]
        top_skill_fids = [f.fact_id for f in fact_set.facts if f.category == "skill"][:3]
        if top_skills:
            for fid in top_skill_fids:
                if fid not in fids:
                    fids.append(fid)
            clauses.append(f"confirmed background in {', '.join(top_skills)}")

    if work_facts and len(fids) < 5:
        best_work = sorted(
            work_facts,
            key=lambda wf: len({s.lower() for s in wf.skills} & job_kw_low),
            reverse=True,
        )[0]
        if best_work.fact_id not in fids:
            fids.append(best_work.fact_id)
        if best_work.entry_title:
            clauses.append(f"applied work on {best_work.entry_title}")

    if not clauses or not fids:
        return []

    if len(clauses) == 1:
        summary_sentence = f"{clauses[0]}."
    elif len(clauses) == 2:
        summary_sentence = f"{clauses[0]} with {clauses[1]}."
    else:
        summary_sentence = f"{clauses[0]} with {clauses[1]} and {clauses[2]}."

    return [
        VerifiedTailoredLinePublic(
            section="Summary",
            text=fix_article_grammar(summary_sentence),
            fact_ids=fids,
            line_origin="rewritten",
            fallback_verbatim=False,
        )
    ]


def build_skill_groups(
    *,
    fact_set: AtomicFactSet,
    cited_bullets: Sequence[VerifiedTailoredLinePublic],
    job_keywords: Sequence[str],
    include_bullet_derived_skills: bool = True,
) -> list[StructuredSkillGroupPublic]:
    """Group explicit and bullet-derived confirmed skills (citing bullet & inferred fact_ids)."""
    job_kw_low = {normalize_skill_token(k).lower() for k in job_keywords if k.strip()}
    skill_facts_map: dict[str, list[str]] = {}
    display_map: dict[str, str] = {}

    for f in fact_set.facts:
        if f.category == "skill":
            canon = f.text
            c_low = canon.lower()
            skill_facts_map.setdefault(c_low, [])
            for fid in [f.fact_id, *f.source_fact_ids]:
                if fid not in skill_facts_map[c_low]:
                    skill_facts_map[c_low].append(fid)
            display_map.setdefault(c_low, f.skill_display_name or canon)

    if include_bullet_derived_skills:
        for bullet in cited_bullets:
            cited_fids = list(dict.fromkeys(bullet.fact_ids))
            if not cited_fids:
                continue
            found_here: list[str] = list(extract_taxonomy_skills(bullet.text))
            for fid in cited_fids:
                src = fact_set.fact_map.get(fid)
                if src is not None:
                    found_here.extend(src.skills)
                    for t in src.entry_tech:
                        norm_t = normalize_skill_token(t)
                        if norm_t:
                            found_here.append(norm_t)
            for sk in found_here:
                c_low = sk.lower()
                skill_facts_map.setdefault(c_low, [])
                for fid in cited_fids:
                    if fid not in skill_facts_map[c_low]:
                        skill_facts_map[c_low].append(fid)
                display_map.setdefault(c_low, sk)

    if not skill_facts_map:
        return []

    pairs: list[tuple[str, list[str]]] = [
        (display_map[c_low], fids) for c_low, fids in skill_facts_map.items() if fids
    ]

    by_category: dict[str, list[tuple[str, list[str], bool]]] = {}
    categorized_count = 0
    for disp, fids in pairs:
        if is_soft_skill(disp):
            cat_label = "Soft Skills"
        else:
            cat_label = get_skill_category_label(disp) or "Other"
        if cat_label != "Other":
            categorized_count += 1
        is_job_match = normalize_skill_token(disp).lower() in job_kw_low
        by_category.setdefault(cat_label, []).append((disp, fids, is_job_match))

    if categorized_count < 2 and len(by_category) <= 1:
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
    align_aliases: bool,
) -> list[StructuredResumeEntryPublic]:
    """Assemble clean Title + Tech + Skills-used + sorted Bullets for Experience or Projects."""
    job_kw_low = {normalize_skill_token(k).lower() for k in job_keywords if k.strip()}

    bullets_by_entry: dict[str, list[VerifiedTailoredLinePublic]] = {}
    for ln in lines:
        primary_fact = next(
            (fact_set.fact_map[fid] for fid in ln.fact_ids if fid in fact_set.fact_map),
            None,
        )
        text_out = fix_article_grammar(strip_raw_tech_markers(ln.text))
        if align_aliases:
            text_out = align_text_to_job_terminology(
                text_out,
                fact=primary_fact,
                job_keywords=job_keywords,
            )
        ln_clean = VerifiedTailoredLinePublic(
            section=ln.section,
            text=text_out,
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

    entries_meta: dict[str, list[str]] = {}
    for f in fact_set.facts:
        if f.category == category and f.entry_key:
            entries_meta.setdefault(f.entry_key, []).append(f.fact_id)

    built: list[tuple[int, int, StructuredResumeEntryPublic]] = []
    for idx, (entry_key, entry_fids) in enumerate(entries_meta.items()):
        first_fact = fact_set.fact_map[entry_fids[0]]
        entry_bullets = bullets_by_entry.get(entry_key, [])
        cited_in_entry = {fid for b in entry_bullets for fid in b.fact_ids}
        for fid in entry_fids:
            if fid not in cited_in_entry:
                orig = fact_set.fact_map[fid]
                text_out = fix_article_grammar(orig.text)
                if align_aliases:
                    text_out = align_text_to_job_terminology(
                        text_out,
                        fact=orig,
                        job_keywords=job_keywords,
                    )
                entry_bullets.append(
                    VerifiedTailoredLinePublic(
                        section="Experience" if category == "experience" else "Projects",
                        text=text_out,
                        fact_ids=[fid],
                        line_origin="verbatim",
                        fallback_verbatim=True,
                        entry_key=entry_key,
                    )
                )

        if reorder_by_relevance and len(entry_bullets) > 1:
            scored_bullets: list[tuple[int, int, VerifiedTailoredLinePublic]] = []
            for b_idx, b in enumerate(entry_bullets):
                b_skills = {s.lower() for s in extract_taxonomy_skills(b.text)}
                for bf_id in b.fact_ids:
                    bf = fact_set.fact_map.get(bf_id)
                    if bf is not None:
                        b_skills.update(s.lower() for s in bf.skills)
                scored_bullets.append((len(b_skills & job_kw_low), -b_idx, b))
            scored_bullets.sort(key=lambda row: (row[0], row[1]), reverse=True)
            entry_bullets = [row[2] for row in scored_bullets]

        if category == "experience":
            title_parts = [p for p in (first_fact.entry_title, first_fact.entry_org) if p]
            title_line = " — ".join(title_parts) if title_parts else first_fact.title
            if first_fact.entry_date_span:
                title_line = f"{title_line} ({first_fact.entry_date_span})"
        else:
            title_line = first_fact.entry_title or first_fact.title
            if first_fact.entry_org:
                title_line = f"{title_line} ({first_fact.entry_org})"

        raw_skills_items = list(
            dict.fromkeys(
                t for fid in entry_fids for t in fact_set.fact_map[fid].entry_tech if t.strip()
            )
        )
        # Split strictly into technical stack vs soft skills (3d).
        tech_items: list[str] = []
        soft_items: list[str] = []
        for item in raw_skills_items:
            if is_soft_skill(item):
                if item not in soft_items:
                    soft_items.append(item)
            else:
                norm_tech = normalize_skill_token(item) if align_aliases else item
                if norm_tech and norm_tech not in tech_items:
                    tech_items.append(norm_tech)

        tech_line = f"Tech: {', '.join(tech_items)}" if tech_items else None
        role_skills_line = f"Skills used: {', '.join(soft_items)}" if soft_items else None
        all_entry_fids = list(
            dict.fromkeys([*entry_fids, *(fid for b in entry_bullets for fid in b.fact_ids)])
        )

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
                    role_skills_line=role_skills_line,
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
    raw_required_skills: Sequence[str] = (),
    raw_preferred_skills: Sequence[str] = (),
    include_bullet_derived_skills: bool = True,
    reorder_by_relevance: bool = True,
    rebuild_role_summary: bool = True,
    align_aliases: bool = True,
) -> StructuredResumePublic:
    """Assemble deduplicated, single-column, fully traceable StructuredResumePublic."""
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

    relevant_skills = (
        build_relevant_skills_group(
            fact_set=fact_set,
            raw_required_skills=raw_required_skills,
            raw_preferred_skills=raw_preferred_skills,
        )
        if (raw_required_skills or raw_preferred_skills)
        else None
    )

    exp_lines = [ln for ln in resume_lines if ln.section == "Experience"]
    proj_lines = [ln for ln in resume_lines if ln.section == "Projects"]

    exp_entries = _group_entries_from_facts_and_lines(
        category="experience",
        fact_set=fact_set,
        lines=exp_lines,
        job_keywords=job_keywords,
        reorder_by_relevance=reorder_by_relevance,
        align_aliases=align_aliases,
    )
    proj_entries = _group_entries_from_facts_and_lines(
        category="project",
        fact_set=fact_set,
        lines=proj_lines,
        job_keywords=job_keywords,
        reorder_by_relevance=reorder_by_relevance,
        align_aliases=align_aliases,
    )
    exp_entries, proj_entries = dedupe_experience_and_projects(exp_entries, proj_entries)

    if rebuild_role_summary:
        summary_lines = build_role_aligned_summary(
            fact_set=fact_set,
            job_keywords=job_keywords,
            relevant_skills=relevant_skills,
        )
    else:
        raw_sum = fact_set.fact_map.get("summary:0")
        summary_lines = (
            [
                VerifiedTailoredLinePublic(
                    section="Summary",
                    text=fix_article_grammar(raw_sum.text),
                    fact_ids=[raw_sum.fact_id],
                    line_origin="verbatim",
                    fallback_verbatim=True,
                )
            ]
            if raw_sum is not None
            else []
        )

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
    cert_facts = [f for f in fact_set.facts if f.category == "certification"]
    ach_facts = [f for f in fact_set.facts if f.category == "achievement"]
    cert_lines, ach_lines = _dedupe_certifications_and_achievements(
        cert_facts, ach_facts, all_active_bullets
    )

    return StructuredResumePublic(
        full_name=fact_set.contact.full_name,
        contact_line=contact_line,
        contact_fact_ids=["contact:0"],
        relevant_skills=relevant_skills,
        summary_lines=summary_lines,
        skill_groups=skill_groups,
        experience_entries=exp_entries,
        project_entries=proj_entries,
        education_entries=edu_entries,
        certification_lines=cert_lines,
        achievement_lines=ach_lines,
    )


def build_baseline_structured_resume(fact_set: AtomicFactSet) -> StructuredResumePublic:
    """Build untailored baseline StructuredResumePublic (no alias normalization or role summary)."""
    baseline_lines: list[VerifiedTailoredLinePublic] = []
    for f in fact_set.facts:
        if f.category == "experience":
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
        rebuild_role_summary=False,
        align_aliases=False,
    )


def render_structured_resume_text(structured: StructuredResumePublic) -> str:
    """Render single-column plain-text ATS resume (Relevant skills right at top)."""
    chunks: list[str] = [structured.full_name]
    if structured.contact_line:
        chunks.append(structured.contact_line)

    if structured.relevant_skills and structured.relevant_skills.skills:
        chunks.append("\nRELEVANT SKILLS FOR THIS ROLE")
        chunks.append(", ".join(structured.relevant_skills.skills))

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
            if exp.role_skills_line:
                chunks.append(exp.role_skills_line)
            for b in exp.bullets:
                chunks.append(f"* {b.text}")

    if structured.project_entries:
        chunks.append("\nPROJECTS")
        for proj in structured.project_entries:
            chunks.append(proj.title_line)
            if proj.tech_line:
                chunks.append(proj.tech_line)
            if proj.role_skills_line:
                chunks.append(proj.role_skills_line)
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
    """Render single-column Markdown ATS resume matching exact text/DOCX/PDF structure."""
    chunks: list[str] = [f"# {structured.full_name}"]
    if structured.contact_line:
        chunks.append(structured.contact_line)

    if structured.relevant_skills and structured.relevant_skills.skills:
        chunks.append("\n## Relevant Skills for This Role")
        chunks.append(", ".join(structured.relevant_skills.skills))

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
            if exp.role_skills_line:
                chunks.append(f"*{exp.role_skills_line}*")
            for b in exp.bullets:
                chunks.append(f"- {b.text}")

    if structured.project_entries:
        chunks.append("\n## Projects")
        for proj in structured.project_entries:
            chunks.append(f"### {proj.title_line}")
            if proj.tech_line:
                chunks.append(f"*{proj.tech_line}*")
            if proj.role_skills_line:
                chunks.append(f"*{proj.role_skills_line}*")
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
    if structured.relevant_skills and structured.relevant_skills.skills:
        lines.append(
            VerifiedTailoredLinePublic(
                section="Relevant skills for this role",
                text=", ".join(structured.relevant_skills.skills),
                fact_ids=list(structured.relevant_skills.fact_ids),
                line_origin="verbatim",
                fallback_verbatim=True,
            )
        )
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

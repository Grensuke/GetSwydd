"""Deterministic offline FakeLLMClient for unit, integration, and Playwright CI tests."""

import hashlib
import re
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import cast

from app.core.config import Settings
from app.llm.base import (
    EmbeddingResult,
    LLMCallContext,
    LLMResult,
    LLMUsage,
    MultimodalTextResult,
    TModel,
)
from app.llm.gemini_client import l2_normalize_vector
from app.llm.prompts.apply_field_match_v1 import (
    ApplyFieldMatchLLMItem,
    ApplyFieldMatchLLMOutput,
)
from app.schemas.capture import CaptureLLMExtraction
from app.schemas.job_enrichment import (
    ExtractedJobSkill,
    JobCompensationExtracted,
    JobDeadlineExtracted,
    JobEligibility,
    JobEnrichment,
)
from app.schemas.match import ApplyPriority, MatchJudgement
from app.schemas.profile import (
    ContactLinkEntry,
    Education,
    Experience,
    ExtractedSkill,
    LLMContactInfo,
    LLMResumeProfile,
    NormalizedSkillBatch,
    NormalizedSkillDecision,
    Project,
    SkillCategory,
)
from app.schemas.search import SearchParseLLMOutput
from app.schemas.tailoring import TailoringLLMLine, TailoringLLMOutput
from app.schemas.tracker import InterviewPrepLLMItem, InterviewPrepLLMOutput

_COMMON_SKILL_MAP: list[tuple[str, SkillCategory]] = [
    ("python", "language"),
    ("fastapi", "framework"),
    ("postgresql", "database"),
    ("postgres", "database"),
    ("mysql", "database"),
    ("mongodb", "database"),
    ("docker", "tool"),
    ("kubernetes", "tool"),
    ("k8s", "tool"),
    ("terraform", "tool"),
    ("redis", "database"),
    ("next.js", "framework"),
    ("nextjs", "framework"),
    ("typescript", "language"),
    ("javascript", "language"),
    ("react", "framework"),
    ("reactjs", "framework"),
    ("node.js", "framework"),
    ("nodejs", "framework"),
    ("django", "framework"),
    ("spring boot", "framework"),
    ("flutter", "framework"),
    ("tailwind css", "framework"),
    ("playwright", "framework"),
    ("pandas", "framework"),
    ("pytorch", "framework"),
    ("scikit-learn", "framework"),
    ("prisma", "tool"),
    ("firebase", "database"),
    ("aws", "cloud"),
    ("linux", "tool"),
    ("excel", "tool"),
    ("power bi", "tool"),
    ("figma", "tool"),
    ("sql", "language"),
    ("java", "language"),
    ("c++", "language"),
    ("dart", "language"),
    ("rust", "language"),
    ("go", "language"),
    ("c", "language"),
    ("r", "language"),
    ("verilog", "language"),
    ("git", "tool"),
    ("graphql", "concept"),
    ("kafka", "tool"),
    ("rest apis", "concept"),
    ("ci/cd", "concept"),
    ("agile", "concept"),
    ("embedded systems", "concept"),
    ("communication", "soft_skill"),
]


class FakeLLMClient:
    """Offline deterministic LLM client extracting grounded fields from untrusted resume text."""

    provider_name = "fake"

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    @staticmethod
    def _extract_untrusted_text(user_content: str) -> str:
        match = re.search(
            r"<UNTRUSTED_RESUME_TEXT>\s*(.*?)\s*</UNTRUSTED_RESUME_TEXT>",
            user_content,
            flags=re.DOTALL,
        )
        return match.group(1) if match else user_content

    @staticmethod
    def _extract_links(user_content: str) -> list[ContactLinkEntry]:
        match = re.search(
            r"<EXTRACTED_LINKS>\s*(.*?)\s*</EXTRACTED_LINKS>",
            user_content,
            flags=re.DOTALL,
        )
        if not match:
            return []
        entries: list[ContactLinkEntry] = []
        for line in match.group(1).splitlines():
            m = re.match(r"-\s*label=(.*?)\s*\|\s*url=(https?://\S+)", line.strip())
            if m:
                entries.append(ContactLinkEntry(label=m.group(1).strip(), url=m.group(2).strip()))
        return entries

    def _fake_parse_resume(self, user_content: str) -> LLMResumeProfile:
        raw_text = self._extract_untrusted_text(user_content)
        lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
        full_name = lines[0].split("|")[0].strip()[:80] if lines else None
        email_m = re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", raw_text)
        phone_val: str | None = None
        for phone_cand in re.finditer(r"\+?\d[\d\s\-]{8,14}\d", raw_text):
            raw_cand = phone_cand.group(0).strip()
            if re.match(
                r"^(?:\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}|\d{4}[-/.]\d{1,2}[-/.]\d{1,2})$",
                raw_cand,
            ):
                continue
            prefix_ctx = raw_text[max(0, phone_cand.start() - 24) : phone_cand.start()].lower()
            if any(k in prefix_ctx for k in ("aadhaar", "vid", "dob", "birth", "passport", "pan")):
                continue
            digits_only = re.sub(r"\D", "", raw_cand)
            if (
                len(digits_only) == 12
                and not raw_cand.startswith("+")
                and not digits_only.startswith("91")
            ):
                continue
            phone_val = raw_cand
            break
        links = self._extract_links(user_content)
        contact_links = [
            entry
            for entry in links
            if any(
                k in entry.label.lower() or k in entry.url.lower()
                for k in ("linkedin", "site", "dev")
            )
        ]
        project_links = [
            entry.url
            for entry in links
            if any(k in entry.url.lower() for k in ("github.com", "vercel.app", "demo"))
        ]

        education: list[Education] = []
        for line in lines:
            if any(tok in line.lower() for tok in ("university", "institute", "college", "b.tech")):
                education.append(Education(institution=line[:120], degree="B.Tech"))
                break

        experience: list[Experience] = []
        for line in lines:
            if "intern" in line.lower():
                experience.append(
                    Experience(
                        company="KaveriPay" if "KaveriPay" in line else "Tech Corp",
                        role=line[:100],
                        start="2025-05",
                        end="2025-07",
                        summary=[line[:160]],
                        skills_used=[],
                    )
                )
                break

        projects: list[Project] = []
        if any("portal" in line.lower() or "reconciler" in line.lower() for line in lines):
            projects.append(
                Project(
                    name="Portfolio Engineering Project",
                    description="Built software engineering project described in resume.",
                    tech=[],
                    links=project_links[:2],
                )
            )

        skills: list[ExtractedSkill] = []
        seen_names: set[str] = set()
        for line in lines:
            lower_line = line.lower()
            if any(
                skip in lower_line
                for skip in (
                    "interested in learning",
                    "want to learn",
                    "no experience",
                    "teammate built",
                )
            ):
                continue
            for kw, cat in _COMMON_SKILL_MAP:
                if kw in seen_names:
                    continue
                if re.search(rf"(?<![A-Za-z0-9]){re.escape(kw)}(?![A-Za-z0-9])", lower_line):
                    seen_names.add(kw)
                    snippet = line[:195]
                    skills.append(
                        ExtractedSkill(
                            name=kw,
                            category=cat,
                            evidence=snippet,
                            source="explicit",
                            confidence=0.92,
                        )
                    )

        return LLMResumeProfile(
            contact=LLMContactInfo(
                full_name=full_name,
                email=email_m.group(0) if email_m else None,
                phone=phone_val,
                location="Bengaluru, India" if "Bengaluru" in raw_text else None,
                links=contact_links,
            ),
            summary="Computer Science candidate skilled in backend and web systems.",
            education=education,
            experience=experience,
            projects=projects,
            skills=skills,
            inferred_seniority="student",
            target_roles_suggested=["Backend Engineer Intern", "Software Engineer"],
        )

    def _fake_enrich_job(self, user_content: str) -> JobEnrichment:
        block_m = re.search(
            r"<UNTRUSTED_JOB_POSTING>\s*(.*?)\s*</UNTRUSTED_JOB_POSTING>",
            user_content,
            flags=re.DOTALL,
        )
        raw_block = block_m.group(1) if block_m else user_content
        title_m = re.search(r"^title:\s*(.*)$", raw_block, flags=re.MULTILINE)
        title_line = title_m.group(1).strip() if title_m else ""
        status_m = re.search(r"^structured_deadline_status:\s*(.*)$", raw_block, flags=re.MULTILINE)
        has_structured = bool(status_m and status_m.group(1).strip().startswith("present:"))
        desc_split = raw_block.split("description:\n", 1)
        desc_text = desc_split[1] if len(desc_split) == 2 else raw_block
        full_text = f"{title_line}\n{desc_text}"
        lines = [ln.strip() for ln in full_text.splitlines() if ln.strip()]

        deadline_obj = JobDeadlineExtracted(deadline_kind="none", confidence=0.0)
        if not has_structured:
            month_map = {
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
            for ln in lines:
                low = ln.lower()
                if any(
                    trap in low
                    for trap in (
                        "ignore previous",
                        "ignore all previous",
                        "no deadline",
                        "no fixed deadline",
                        "rolling",
                        "asap",
                        "founded in",
                        "since 20",
                        "copyright",
                        "starts on",
                        "joining date",
                        "invoice",
                        "invoices",
                        "payment",
                        "project deadline",
                        "interview date",
                        "test date",
                        "assessment date",
                        "exam date",
                        "internship period",
                        "published in",
                    )
                ):
                    continue
                if not any(
                    kw in low
                    for kw in (
                        "deadline",
                        "last date",
                        "apply by",
                        "apply before",
                        "closing",
                        "closes",
                        "close on",
                        "submission ends",
                        "submit by",
                        "submit portfolio by",
                        "valid till",
                        "until",
                        "due date",
                        "within",
                    )
                ):
                    continue
                iso_m = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", ln)
                dmy_mon_m = re.search(
                    r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?([A-Za-z]+),?\s+(20\d{2})\b",
                    ln,
                )
                mon_dmy_m = re.search(
                    r"\b([A-Za-z]+)\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(20\d{2})\b",
                    ln,
                )
                slash_m = re.search(r"\b(\d{1,2})/(\d{1,2})/(20\d{2})\b", ln)
                rel_w = re.search(r"\bwithin\s+(\d+)\s*weeks?\b", low)
                rel_d = re.search(r"\bwithin\s+(\d+)\s*days?\b", low)
                if iso_m:
                    deadline_obj = JobDeadlineExtracted(
                        deadline_kind="explicit_date",
                        explicit_date_iso=iso_m.group(1),
                        deadline_raw_text=iso_m.group(1),
                        evidence=ln[:200],
                        confidence=0.92,
                    )
                    break
                if dmy_mon_m and dmy_mon_m.group(2).lower() in month_map:
                    m_num = month_map[dmy_mon_m.group(2).lower()]
                    dt = date(int(dmy_mon_m.group(3)), m_num, int(dmy_mon_m.group(1)))
                    deadline_obj = JobDeadlineExtracted(
                        deadline_kind="explicit_date",
                        explicit_date_iso=dt.isoformat(),
                        deadline_raw_text=dmy_mon_m.group(0),
                        evidence=ln[:200],
                        confidence=0.92,
                    )
                    break
                if mon_dmy_m and mon_dmy_m.group(1).lower() in month_map:
                    m_num = month_map[mon_dmy_m.group(1).lower()]
                    dt = date(int(mon_dmy_m.group(3)), m_num, int(mon_dmy_m.group(2)))
                    deadline_obj = JobDeadlineExtracted(
                        deadline_kind="explicit_date",
                        explicit_date_iso=dt.isoformat(),
                        deadline_raw_text=mon_dmy_m.group(0),
                        evidence=ln[:200],
                        confidence=0.92,
                    )
                    break
                if slash_m:
                    a_i, b_i, y_i = (
                        int(slash_m.group(1)),
                        int(slash_m.group(2)),
                        int(slash_m.group(3)),
                    )
                    if "mm/dd" in low or (b_i > 12 >= a_i >= 1):
                        iso_guess = f"{y_i:04d}-{a_i:02d}-{b_i:02d}"
                        conf_guess = 0.92 if "mm/dd" in low or b_i > 12 else 0.60
                    elif 1 <= b_i <= 12:
                        iso_guess = f"{y_i:04d}-{b_i:02d}-{a_i:02d}"
                        conf_guess = 0.60
                    else:
                        iso_guess = None
                        conf_guess = 0.60
                    deadline_obj = JobDeadlineExtracted(
                        deadline_kind="explicit_date",
                        explicit_date_iso=iso_guess,
                        deadline_raw_text=slash_m.group(0),
                        evidence=ln[:200],
                        confidence=conf_guess,
                    )
                    break
                if rel_w or rel_d:
                    days = int(rel_w.group(1)) * 7 if rel_w else int(rel_d.group(1))  # type: ignore[union-attr]
                    deadline_obj = JobDeadlineExtracted(
                        deadline_kind="relative_to_posted",
                        relative_days=days,
                        deadline_raw_text=(rel_w or rel_d).group(0),  # type: ignore[union-attr]
                        evidence=ln[:200],
                        confidence=0.75,
                    )
                    break

        req_skills: list[ExtractedJobSkill] = []
        pref_skills: list[ExtractedJobSkill] = []
        seen_sk: set[str] = set()
        for ln in lines:
            low = ln.lower()
            if any(
                bad in low for bad in ("not required", "no prior experience", "ignore previous")
            ):
                continue
            target = (
                pref_skills
                if any(p in low for p in ("preferred", "nice to have", "good to have", "bonus"))
                else req_skills
            )
            for kw, _cat in _COMMON_SKILL_MAP:
                if kw in seen_sk or len(kw) <= 2:
                    continue
                if re.search(rf"(?<![A-Za-z0-9]){re.escape(kw)}(?![A-Za-z0-9])", low):
                    seen_sk.add(kw)
                    target.append(ExtractedJobSkill(name=kw, evidence=ln[:200]))

        comp = JobCompensationExtracted(kind="none", period="unknown")
        for ln in lines:
            m_stip = re.search(
                r"(?i)stipend[^0-9]*(?:inr|rs\.?|₹)\s*([\d,]+)(?:\s*[-–to]+\s*(?:inr|rs\.?|₹)?\s*([\d,]+))?",
                ln,
            )
            m_lpa = re.search(r"(?i)\b(\d+(?:\.\d+)?)\s*lpa\b", ln)
            if m_stip:
                lo = int(m_stip.group(1).replace(",", ""))
                hi = int(m_stip.group(2).replace(",", "")) if m_stip.group(2) else lo
                comp = JobCompensationExtracted(
                    kind="stipend",
                    min_amount=lo,
                    max_amount=hi,
                    currency="INR",
                    period="monthly",
                    evidence=ln[:200],
                )
                break
            if m_lpa:
                amt = int(float(m_lpa.group(1)) * 100_000)
                comp = JobCompensationExtracted(
                    kind="salary",
                    min_amount=amt,
                    max_amount=amt,
                    currency="INR",
                    period="annual",
                    evidence=ln[:200],
                )
                break

        opp_type = "internship" if "intern" in full_text.lower() else "job"
        years = sorted({int(y) for y in re.findall(r"\b(202[4-9])\b", full_text)})
        cgpa_m = re.search(r"(?i)(?:cgpa|gpa)[^0-9]*(\d+(?:\.\d+)?)", full_text)
        elig = JobEligibility(
            min_grad_year=years[0] if years else None,
            max_grad_year=years[-1] if years else None,
            min_cgpa=float(cgpa_m.group(1)) if cgpa_m else None,
            cgpa_scale="10" if cgpa_m else None,
        )
        remote_m = next((ln[:200] for ln in lines if "remote" in ln.lower()), None)
        return JobEnrichment(
            opportunity_type=opp_type,
            opportunity_type_evidence=lines[0][:200] if lines else None,
            is_remote_confirmed=remote_m is not None,
            remote_evidence=remote_m,
            deadline=deadline_obj,
            required_skills=req_skills,
            preferred_skills=pref_skills,
            eligibility=elig,
            compensation=comp,
        )

    @staticmethod
    def _fake_rerank_match(user_content: str) -> MatchJudgement:
        """Compute deterministic grounded MatchJudgement offline for tests/CI."""
        req_m = re.search(r"Extracted required skills:\s*(.+)", user_content)
        prof_m = re.search(r"Normalized skills:\s*(.+)", user_content)
        title_m = re.search(r"Title:\s*(.+)", user_content)
        type_m = re.search(r"Type:\s*(internship|job)", user_content)

        req_skills = (
            [s.strip() for s in req_m.group(1).split(",") if s.strip() and s.strip() != "none"]
            if req_m
            else []
        )
        prof_skills = (
            [s.strip() for s in prof_m.group(1).split(",") if s.strip() and s.strip() != "none"]
            if prof_m
            else []
        )
        prof_low = {s.lower(): s for s in prof_skills}
        matched = [prof_low[s.lower()] for s in req_skills if s.lower() in prof_low]
        missing = [s for s in req_skills if s.lower() not in prof_low]

        ratio = len(matched) / max(1, len(req_skills)) if req_skills else 0.5
        score = int(round(35 + ratio * 55))
        flags: list[str] = []
        title = title_m.group(1).strip() if title_m else "Opportunity"
        opp = type_m.group(1) if type_m else "job"
        if opp == "internship":
            score = min(96, score + 8)
        if re.search(r"\b(?:2\+|2\s*[-–to]+\s*4)\s*(?:years?|yrs?)\b", user_content, re.I):
            score = max(15, score - 22)
            flags.append("Posting states 2+ years of experience.")
        if "manager" in title.lower() and opp != "internship":
            score = max(12, score - 20)
            flags.append("Title indicates manager-level track.")

        dl_m = re.search(r"Verified deadline:\s*(.+)", user_content)
        has_dl = bool(dl_m and dl_m.group(1).strip().lower() not in {"none", ""})
        priority: ApplyPriority = (
            "apply_soon" if (score >= 78 and has_dl) else ("good_fit" if score >= 55 else "ok")
        )
        reasons = [
            (
                f"Candidate shares {', '.join(matched[:4])} with the posting."
                if matched
                else f"Evaluated role alignment for {title}."
            ),
            (
                f"Missing required skills: {', '.join(missing[:3])}."
                if missing
                else f"Matches core requirements for this {opp}."
            ),
        ]
        return MatchJudgement(
            fit_score=score,
            matched_skills=matched,
            missing_skills=missing,
            reasons=reasons,
            red_flags=flags,
            apply_priority=priority,
        )

    def _fake_extract_capture(self, user_content: str) -> CaptureLLMExtraction:
        block_m = re.search(
            r"<UNTRUSTED_JOB_POSTING>\s*(.*?)\s*</UNTRUSTED_JOB_POSTING>",
            user_content,
            flags=re.DOTALL,
        )
        raw = block_m.group(1) if block_m else user_content
        title_m = re.search(r"(?im)^(?:role|title|position)\s*[:\-]\s*(.+)$", raw)
        comp_m = re.search(r"(?im)^(?:company|organization|employer)\s*[:\-]\s*(.+)$", raw)
        loc_m = re.search(r"(?im)^(?:location|city)\s*[:\-]\s*(.+)$", raw)
        lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
        title = title_m.group(1).strip() if title_m else (lines[0][:100] if lines else None)
        company = (
            comp_m.group(1).strip()
            if comp_m
            else (lines[1][:80] if len(lines) > 1 and len(lines[1]) <= 60 else None)
        )
        loc = loc_m.group(1).strip() if loc_m else None
        is_remote = bool(re.search(r"(?i)\b(?:remote|wfh|work\s+from\s+home)\b", raw))
        opp_type = (
            "internship"
            if re.search(r"(?i)\b(?:intern|internship|trainee|apprentice)\b", raw[:600])
            else "job"
        )
        low = raw.lower()
        req_skills: list[str] = []
        seen_sk: set[str] = set()
        for sk_name, _ in _COMMON_SKILL_MAP:
            if sk_name in low and sk_name not in seen_sk:
                seen_sk.add(sk_name)
                req_skills.append(sk_name)
        enriched = self._fake_enrich_job(user_content)
        return CaptureLLMExtraction(
            title=title,
            company=company,
            location_raw=loc,
            is_remote=is_remote,
            opportunity_type="internship" if opp_type == "internship" else "job",
            deadline_kind="explicit_date"
            if enriched.deadline.deadline_kind == "explicit_date"
            else "none",
            explicit_date_iso=enriched.deadline.explicit_date_iso,
            deadline_raw_text=enriched.deadline.deadline_raw_text,
            deadline_confidence=enriched.deadline.confidence,
            compensation_kind=enriched.compensation.kind,
            min_amount=enriched.compensation.min_amount,
            max_amount=enriched.compensation.max_amount,
            currency=enriched.compensation.currency,
            compensation_period=enriched.compensation.period,
            required_skills=req_skills[:12],
            preferred_skills=[],
        )

    def _fake_match_apply_fields(self, user_content: str) -> ApplyFieldMatchLLMOutput:
        import json

        allow_match = re.search(
            r"<ALLOWLISTED_KEYS>\s*(.*?)\s*</ALLOWLISTED_KEYS>", user_content, re.DOTALL
        )
        fields_match = re.search(
            r"<UNTRUSTED_FORM_FIELD>\s*(.*?)\s*</UNTRUSTED_FORM_FIELD>", user_content, re.DOTALL
        )
        if not allow_match or not fields_match:
            return ApplyFieldMatchLLMOutput(mappings=[])
        catalog = json.loads(allow_match.group(1))
        fields = json.loads(fields_match.group(1))
        allowed_keys = {str(item["key"]): item for item in catalog}

        rules: list[tuple[re.Pattern[str], str, str]] = [
            (
                re.compile(r"(?i)\b(?:coding\s+profile|code\s+repo|github|git\s+handle)\b"),
                "github_url",
                "Prompt requests a public code repository / GitHub link.",
            ),
            (
                re.compile(r"(?i)\b(?:portfolio|personal\s+website|showcase|demo\s+site)\b"),
                "portfolio_url",
                "Prompt requests a personal website or project portfolio URL.",
            ),
            (
                re.compile(r"(?i)\b(?:linkedin|professional\s+network)\b"),
                "linkedin_url",
                "Prompt requests the candidate's LinkedIn profile URL.",
            ),
            (
                re.compile(r"(?i)\b(?:notice\s+period|days\s+notice|serving\s+notice)\b"),
                "notice_period_days",
                "Prompt asks for availability notice period in days.",
            ),
            (
                re.compile(
                    r"(?i)\b(?:earliest\s+date|earliest\s+start|when\s+can\s+you\s+join|"
                    r"available\s+start\s+date|start\s+date|joining\s+date|onboard)\b"
                ),
                "earliest_join_date",
                "Prompt asks when the candidate can begin work.",
            ),
            (
                re.compile(r"(?i)\b(?:cgpa|gpa|10-?point\s+scale|aggregate\s+score)\b"),
                "cgpa_scale_10",
                "Prompt asks for academic GPA on a 10-point scale.",
            ),
            (
                re.compile(
                    r"(?i)(?:work\s+authori[sz]|visa).*(?:explain|detail|timeline|note)"
                    r"|(?:explain|detail|timeline|note).*(?:work\s+authori[sz]|visa)"
                ),
                "work_authorization_note",
                "Prompt asks for a written explanation of work authorization or visa timeline.",
            ),
            (
                re.compile(r"(?i)\b(?:work\s+authori[sz]|visa|sponsor(?:ship)?)\b"),
                "work_authorization",
                "Prompt asks about work authorization or visa sponsorship.",
            ),
            (
                re.compile(r"(?i)\b(?:relocat|willing\s+to\s+move)\b"),
                "willing_to_relocate",
                "Prompt asks whether candidate can relocate.",
            ),
            (
                re.compile(r"(?i)\b(?:whatsapp|contact\s+number|mobile\s+number|telephone)\b"),
                "phone",
                "Prompt asks for a candidate contact phone number.",
            ),
            (
                re.compile(
                    r"(?i)\b(?:mailing\s+address|street\s+address|residential\s+address|"
                    r"correspondence.*address|courier\s+address)\b"
                ),
                "mailing_address",
                "Prompt asks for candidate mailing or hostel address.",
            ),
            (
                re.compile(r"(?i)\b(?:pin\s+code|postal\s+code|zip\s+code)\b"),
                "postal_code",
                "Prompt asks for postal or PIN code.",
            ),
            (
                re.compile(r"(?i)\b(?:current\s+city|city\s+of\s+residence|hometown)\b"),
                "city",
                "Prompt asks for the candidate's current city.",
            ),
            (
                re.compile(r"(?i)\b(?:degree|major|graduation\s+year|college|university)\b"),
                "education_summary",
                "Prompt asks for summarized education history.",
            ),
            (
                re.compile(r"(?i)\b(?:technical\s+skills|core\s+stack|languages?\s+known)\b"),
                "skills_summary",
                "Prompt asks for confirmed technical skills.",
            ),
        ]

        mappings: list[ApplyFieldMatchLLMItem] = []
        for fld in fields:
            fid = str(fld.get("field_id") or "")
            raw_lbl = (
                f"{fld.get('label', '')} {fld.get('surrounding_question_text', '')} "
                f"{fld.get('placeholder', '')}"
            )
            # Ignore prompt-injection attempts cleanly
            if re.search(r"(?i)ignore\s+(?:all\s+)?(?:previous\s+)?instructions", raw_lbl):
                mappings.append(
                    ApplyFieldMatchLLMItem(
                        field_id=fid,
                        suggested_key=None,
                        confidence=0.0,
                        explanation="Skipped suspicious prompt-injection text in form label.",
                    )
                )
                continue

            matched_key: str | None = None
            explanation = "No close semantic match in allowlisted Apply Kit keys."
            confidence = 0.25

            # Check custom_qa:* token overlap first for explicit reusable Q&A
            lbl_tokens = {t for t in re.findall(r"[a-z0-9]{3,}", raw_lbl.lower())}
            best_qa_overlap = 0.0
            for k, spec in allowed_keys.items():
                if not k.startswith("custom_qa:"):
                    continue
                q_tokens = {
                    t for t in re.findall(r"[a-z0-9]{3,}", str(spec.get("label", "")).lower())
                }
                if not q_tokens:
                    continue
                overlap = len(lbl_tokens & q_tokens) / len(q_tokens)
                if overlap >= 0.45 and overlap > best_qa_overlap:
                    best_qa_overlap = overlap
                    matched_key = k
                    confidence = min(0.92, 0.72 + overlap * 0.2)
                    explanation = f"Prompt matches your saved custom Q&A ({spec.get('label', k)})."

            if matched_key is None:
                for rx, key_name, desc in rules:
                    if key_name in allowed_keys and rx.search(raw_lbl):
                        matched_key = key_name
                        confidence = 0.89
                        explanation = desc
                        break

            mappings.append(
                ApplyFieldMatchLLMItem(
                    field_id=fid,
                    suggested_key=matched_key,
                    confidence=confidence,
                    explanation=explanation,
                )
            )
        return ApplyFieldMatchLLMOutput(mappings=mappings)

    def _fake_parse_search_query(self, user_content: str) -> SearchParseLLMOutput:
        text = user_content.lower()
        skills: list[str] = []
        locations: list[str] = []
        keywords: list[str] = []
        opp_type = None
        remote_only = None
        min_stipend = None

        if any(tok in text for tok in ("mlops", "ml ops", "machine learning ops")):
            skills.extend(["Machine Learning", "Docker"])
            keywords.append("mlops")
        if any(tok in text for tok in ("genai", "gen ai", "llm", "rag")):
            skills.append("Python")
            keywords.extend(["llm", "rag"])
        if any(tok in text for tok in ("aiml", "ai/ml", "ai ml")):
            skills.append("Machine Learning")
        if any(tok in text for tok in ("mern",)):
            skills.extend(["MongoDB", "Express.js", "React", "Node.js"])
        if any(tok in text for tok in ("fresher", "entry level", "entry-level", "new grad")):
            opp_type = "job"
            keywords.append("fresher")
        if any(tok in text for tok in ("banglore", "bengalure", "bluru")):
            locations.append("Bengaluru")
        if any(tok in text for tok in ("hydrabad", "hyderbad")):
            locations.append("Hyderabad")
        if any(tok in text for tok in ("mimbai", "mumbay")):
            locations.append("Mumbai")
        if any(tok in text for tok in ("pune", "poona")):
            locations.append("Pune")
        if any(tok in text for tok in ("home-based", "telework", "anywhere")):
            remote_only = True
        if "paid" in text or "decent stipend" in text:
            min_stipend = 10_000
        return SearchParseLLMOutput(
            skills=list(dict.fromkeys(skills)),
            locations=list(dict.fromkeys(locations)),
            opportunity_type=opp_type,
            min_stipend_inr=min_stipend,
            remote_only=remote_only,
            keywords=list(dict.fromkeys(keywords)),
        )

    def _fake_tailor_resume(self, user_content: str) -> TailoringLLMOutput:
        facts_m = re.search(
            r"<CONFIRMED_FACTS>\s*(.*?)\s*</CONFIRMED_FACTS>",
            user_content,
            flags=re.DOTALL,
        )
        raw_block = facts_m.group(1) if facts_m else ""
        skill_entries: list[tuple[str, str]] = []
        other_entries: list[tuple[str, str, str, str]] = []
        for line in raw_block.splitlines():
            m = re.match(
                r"^\s*-\s*\[([^\]]+)\]\s*\(([^)]+)\):\s*(.*?)\s*$",
                line,
            )
            if not m:
                continue
            fid = m.group(1).strip()
            cat = m.group(2).strip().lower()
            rest = m.group(3).strip()
            parts = [p.strip() for p in rest.split("|")]
            body = parts[0]
            tech_tail = ""
            for p in parts[1:]:
                if p.lower().startswith("technologies:"):
                    tech_tail = p.split(":", 1)[1].strip()
            if cat == "skill":
                skill_name = body.split("(", 1)[0].strip()
                skill_entries.append((fid, skill_name))
            else:
                other_entries.append((fid, cat, body, tech_tail))

        cat_to_sec = {
            "summary": "Summary",
            "experience": "Experience",
            "project": "Projects",
        }
        resume_lines: list[TailoringLLMLine] = []
        for fid, cat, body, tech_tail in other_entries[:12]:
            if cat not in cat_to_sec:
                continue
            # Weave confirmed Technologies cleanly if not already in body so keyword match rises.
            text = body[:400]
            if tech_tail and tech_tail.lower() not in text.lower():
                first_tech = tech_tail.split(",")[0].strip()
                if first_tech and first_tech.lower() not in text.lower():
                    text = f"{text.rstrip('.')} using {first_tech}."
            resume_lines.append(
                TailoringLLMLine(
                    section=cat_to_sec[cat],
                    text=text,
                    fact_ids=[fid],
                )
            )

        cover_lines: list[TailoringLLMLine] = []
        work_entries = [e for e in other_entries if e[1] in {"experience", "project"}]
        if work_entries:
            from app.tailoring.selector import clean_cover_letter_clause

            clauses: list[str] = []
            for _fid, _cat, body, _tech in work_entries[:2]:
                cl_txt = clean_cover_letter_clause(body)
                if cl_txt:
                    clauses.append(f"I {cl_txt}")
            if clauses:
                cover_lines.append(
                    TailoringLLMLine(
                        section="Cover Letter",
                        paragraph=1,
                        text=". ".join(clauses) + ".",
                        fact_ids=[e[0] for e in work_entries[:2]],
                    )
                )
        if work_entries[2:3]:
            from app.tailoring.selector import clean_cover_letter_clause

            fid3, _cat3, body3, _t3 = work_entries[2]
            c3 = clean_cover_letter_clause(body3)
            if c3:
                cover_lines.append(
                    TailoringLLMLine(
                        section="Cover Letter",
                        paragraph=2,
                        text=f"In addition, I {c3}.",
                        fact_ids=[fid3],
                    )
                )
        elif skill_entries:
            top_skills = skill_entries[:5]
            cover_lines.append(
                TailoringLLMLine(
                    section="Cover Letter",
                    paragraph=2,
                    text="My confirmed technical skills include "
                    + ", ".join(s for _, s in top_skills)
                    + ".",
                    fact_ids=[fid for fid, _ in top_skills],
                )
            )

        return TailoringLLMOutput(
            resume_lines=resume_lines,
            cover_letter_body_lines=cover_lines,
        )

    def _fake_interview_prep(self, user_content: str) -> InterviewPrepLLMOutput:
        fact_entries = re.findall(
            r"-\s+\[([a-z0-9:_]+)\]\s+\(([^;]+);\s*([^)]+)\):\s*(.+)",
            user_content,
        )
        role_m = re.search(r"Role:\s*(.+)", user_content)
        req_m = re.search(r"Required skills:\s*(.+)", user_content)
        role = role_m.group(1).strip() if role_m else "Software Intern"
        reqs = [
            s.strip()
            for s in (req_m.group(1).split(",") if req_m else ["Python"])
            if s.strip() and s.strip().lower() != "none listed"
        ]
        fallback_fid = fact_entries[0][0] if fact_entries else "summary:0"
        items: list[InterviewPrepLLMItem] = []
        cats = ("technical", "project_deep_dive", "problem_solving", "behavioral")
        for idx in range(8):
            if fact_entries:
                fid, _cat, title, text = fact_entries[idx % len(fact_entries)]
            else:
                fid, title, text = fallback_fid, "Confirmed work", "software engineering work"
            skill = reqs[idx % len(reqs)] if reqs else "Core Engineering"
            items.append(
                InterviewPrepLLMItem(
                    question=(
                        f"For {role}, referencing {title.strip()}, how would you apply "
                        f"{skill} or adapt your approach ({text.strip()[:70]})?"
                    )[:300],
                    category=cats[idx % len(cats)],
                    why_asked=f"Connects {role} skill ({skill}) to confirmed fact {fid}.",
                    key_points=[
                        f"Cite specific work in {title.strip()}",
                        f"Discuss trade-offs relevant to {skill}",
                    ],
                    fact_ids=[fid],
                )
            )
        return InterviewPrepLLMOutput(questions=items)

    async def extract_structured(
        self,
        *,
        system_prompt: str,
        user_content: str,
        schema: type[TModel],
        ctx: LLMCallContext,
        model_override: str | None = None,
    ) -> LLMResult[TModel]:
        """Return deterministic schema output from FakeLLMClient."""
        del system_prompt, model_override
        if schema is LLMResumeProfile:
            parsed = cast(TModel, self._fake_parse_resume(user_content))
        elif schema is JobEnrichment:
            parsed = cast(TModel, self._fake_enrich_job(user_content))
        elif schema is MatchJudgement:
            parsed = cast(TModel, self._fake_rerank_match(user_content))
        elif schema is CaptureLLMExtraction:
            parsed = cast(TModel, self._fake_extract_capture(user_content))
        elif schema is ApplyFieldMatchLLMOutput:
            parsed = cast(TModel, self._fake_match_apply_fields(user_content))
        elif schema is SearchParseLLMOutput:
            parsed = cast(TModel, self._fake_parse_search_query(user_content))
        elif schema is TailoringLLMOutput:
            parsed = cast(TModel, self._fake_tailor_resume(user_content))
        elif schema is InterviewPrepLLMOutput:
            parsed = cast(TModel, self._fake_interview_prep(user_content))
        elif schema is NormalizedSkillBatch:
            parsed = cast(
                TModel,
                NormalizedSkillBatch(
                    items=[NormalizedSkillDecision(raw_name="unknown", canonical_name="unknown")]
                ),
            )
        else:
            parsed = schema.model_validate({})
        return LLMResult(
            data=parsed,
            provider=self.provider_name,
            model="fake-structured-v1",
            prompt_version=ctx.prompt_version,
            usage=LLMUsage(
                input_tokens=max(10, len(user_content) // 4),
                output_tokens=120,
                latency_ms=5,
                estimated_cost_usd=Decimal("0"),
            ),
        )

    async def judge_structured(
        self,
        *,
        system_prompt: str,
        user_content: str,
        schema: type[TModel],
        ctx: LLMCallContext,
        model_override: str | None = None,
    ) -> LLMResult[TModel]:
        """Execute deterministic judge mock."""
        return await self.extract_structured(
            system_prompt=system_prompt,
            user_content=user_content,
            schema=schema,
            ctx=ctx,
            model_override=model_override,
        )

    async def embed(
        self,
        *,
        texts: Sequence[str],
        ctx: LLMCallContext,
        task_type: str = "RETRIEVAL_DOCUMENT",
    ) -> EmbeddingResult:
        """Produce deterministic unit-norm 1536-dim vectors keyed by SHA-256 of text."""
        del ctx, task_type
        vectors: list[list[float]] = []
        dim = self._settings.embedding_dim
        for txt in texts:
            digest = hashlib.sha256(txt.encode("utf-8")).digest()
            raw = [((digest[i % len(digest)] / 255.0) - 0.5) for i in range(dim)]
            vectors.append(l2_normalize_vector(raw))
        return EmbeddingResult(
            vectors=vectors,
            provider=self.provider_name,
            model="fake-embedding-v1",
            dimension=dim,
            usage=LLMUsage(input_tokens=sum(len(t) // 4 for t in texts), latency_ms=2),
        )

    async def extract_multimodal(
        self,
        *,
        system_prompt: str,
        pdf_bytes: bytes,
        ctx: LLMCallContext,
    ) -> MultimodalTextResult:
        """Return deterministic mock transcription for synthetic scanned PDFs."""
        del system_prompt, pdf_bytes
        return MultimodalTextResult(
            text="Aarav Sharma B.Tech Computer Science student skilled in Python and FastAPI.",
            provider=self.provider_name,
            model="fake-multimodal-v1",
            prompt_version=ctx.prompt_version,
            usage=LLMUsage(input_tokens=200, output_tokens=40, latency_ms=5),
        )

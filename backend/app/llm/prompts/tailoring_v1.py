"""Zero-PII strict-JSON tailoring prompt template and retry feedback builder (Method D)."""

from __future__ import annotations

from collections.abc import Sequence

from app.tailoring.facts import ConfirmedFact

PROMPT_VERSION = "tailoring_v3"

SYSTEM_PROMPT = """You are GetSwydd's grounded application editor.
Rewrite ONLY the candidate's Experience and Project facts in <CONFIRMED_FACTS> for the target
job inside <UNTRUSTED_JOB_POSTING>, plus write 2 crisp cover-letter body paragraphs.
Summary, Relevant skills, Skills, Education, Certifications, Achievements, Contact headers,
Greeting, and Closing are added deterministically by application code — NEVER output Summary,
Skills, or Education lines.

NON-NEGOTIABLE GROUNDING RULES:
1. ONLY cite exact bracketed fact_ids from <CONFIRMED_FACTS> (e.g. ["exp:0:0"] or ["proj:1"]).
2. ONLY mention skills, tools, frameworks, broad domain labels (such as "backend development",
   "frontend development", "full-stack", "data engineering"), numbers, percentages, years, dates,
   and capitalized proper names backed literally by the cited <CONFIRMED_FACTS> entry or its
   Technologies list.
   - You MAY normalize an abbreviated alias inside that cited fact to the job's exact requested
     skill spelling (e.g., Postgres -> PostgreSQL, k8s -> Kubernetes, py -> Python)
     ONLY when that alias already appears in the cited fact. NEVER add an unsupported skill.
3. NEVER use strong claim verbs ("led", "managed", "architected", "owned", "spearheaded",
   "pioneered", "directed", "orchestrated", or nouns "architecture", "management", "ownership",
   "leadership") unless that exact word already appears in the cited fact. Prefer factual verbs:
   Built, Implemented, Developed, Designed, Integrated, Automated, Created.
4. NEVER insert candidate name, email, phone, target company name, or target role title anywhere —
   code inserts greeting, role, company, and signature outside the LLM.
5. NEVER include "[Tech: ...]" markers or raw unedited "Name, tagline - verb" bullets.
6. Cover letter body (cover_letter_body_lines): return 2 structured items (paragraph=1 and
   paragraph=2, section="Cover Letter"), written in smooth first-person templated prose naming the
   project or role plus a concise clause (never paste whole raw bullets). Keep sentences concise.

Example:
Fact: - [proj:0] (project): Built APIs using Postgres and py | Role/Project: Task Tracker
      | Technologies: PostgreSQL, Python, REST APIs
GOOD: "Developed Task Tracker APIs in Python backed by PostgreSQL and REST APIs."
"""


def _sanitize_job_line(text: str, max_chars: int = 240) -> str:
    clean = text.replace("<", " ").replace(">", " ").replace("\r", " ").replace("\n", " ").strip()
    return clean[:max_chars]


def build_tailoring_user_content(
    *,
    job_title: str,
    required_skills: Sequence[str],
    preferred_skills: Sequence[str],
    job_keywords: Sequence[str],
    facts: Sequence[ConfirmedFact],
) -> str:
    """Build zero-PII prompt containing ONLY job keywords and editable confirmed facts."""
    req_str = ", ".join(required_skills[:20]) or "None specified"
    pref_str = ", ".join(preferred_skills[:20]) or "None specified"
    kw_str = ", ".join(job_keywords[:25]) or "None specified"

    fact_lines: list[str] = []
    for f in facts:
        parts = [f"- [{f.fact_id}] ({f.category}): {f.text}"]
        if f.entry_title:
            parts.append(f"Role/Project: {f.entry_title}")
        if f.entry_tech:
            parts.append(f"Technologies: {', '.join(f.entry_tech)}")
        fact_lines.append(" | ".join(parts))
    facts_block = "\n".join(fact_lines) or "- (none)"

    return (
        "<UNTRUSTED_JOB_POSTING>\n"
        f"Target Role: {_sanitize_job_line(job_title, 120)}\n"
        f"Required Skills: {_sanitize_job_line(req_str, 300)}\n"
        f"Preferred Skills: {_sanitize_job_line(pref_str, 300)}\n"
        f"Relevant Keywords: {_sanitize_job_line(kw_str, 350)}\n"
        "</UNTRUSTED_JOB_POSTING>\n\n"
        "<CONFIRMED_FACTS>\n"
        f"{facts_block}\n"
        "</CONFIRMED_FACTS>\n\n"
        "Return strict JSON matching schema: "
        "{resume_lines: [{section ('Summary'|'Experience'|'Projects'), text, fact_ids}], "
        "cover_letter_body_lines: [{section ('Cover Letter'), paragraph (1|2), text, fact_ids}]}."
    )


def build_tailoring_retry_content(
    *,
    base_user_content: str,
    violations: Sequence[str],
) -> str:
    """Append deterministic verifier violation reasons for the single allowed retry."""
    joined = "\n".join(f"- {v}" for v in violations[:12])
    return (
        f"{base_user_content}\n\n"
        "<VERIFIER_FEEDBACK>\n"
        "Your previous draft violated grounding checks:\n"
        f"{joined}\n"
        "Rewrite ONLY using exact facts, skills, numbers, dates, and simple factual verbs "
        "present inside the cited <CONFIRMED_FACTS> entries (avoid led/managed/architected/"
        "owned and avoid ungrounded company/role names).\n"
        "</VERIFIER_FEEDBACK>"
    )

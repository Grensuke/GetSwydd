"""Evaluation harness for HW-R2 grounded resume & cover letter tailoring (10 synthetic pairs).

Run in fake mode (CI):
    python -m evals.tailor_eval --mode fake
Run live against Groq ZDR:
    python -m evals.tailor_eval --mode live
"""

from __future__ import annotations

import argparse
import asyncio
import statistics
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from app.core.config import Settings, get_settings
from app.core.loop import selector_loop_factory
from app.db.models.profile import Profile, ProfileSkill
from app.llm.fake_client import FakeLLMClient
from app.llm.privacy import LLMPrivacyContext
from app.llm.router import LLMRouter
from app.tailoring.ats_score import compute_ats_score
from app.tailoring.facts import extract_confirmed_facts
from app.tailoring.generator import generate_grounded_tailoring
from app.tailoring.selector import select_facts_for_job
from app.tailoring.verifier import independent_profile_skill_audit

SYNTHETIC_EVAL_CTX = LLMPrivacyContext(
    is_real_user_data=False,
    is_owner_dev=False,
)


@dataclass(frozen=True, slots=True)
class TailorEvalCase:
    """One synthetic (confirmed profile + raw baseline resume, job posting) pair."""

    case_id: str
    job_title: str
    company: str
    required_skills: tuple[str, ...]
    preferred_skills: tuple[str, ...]
    job_description: str
    raw_resume_baseline: str
    confirmed_skills: tuple[tuple[str, str, str], ...]  # (canonical_name, category, evidence)
    experience_role: str
    experience_company: str
    experience_bullet: str
    project_name: str
    project_description: str
    project_tech: tuple[str, ...]
    degree: str
    institution: str


EVAL_CASES: tuple[TailorEvalCase, ...] = (
    TailorEvalCase(
        case_id="pair-01-backend-python",
        job_title="Backend Engineering Intern",
        company="NilaPay",
        required_skills=("Python", "FastAPI", "PostgreSQL"),
        preferred_skills=("Docker", "Redis"),
        job_description=(
            "Build async backend services in Python, FastAPI, and PostgreSQL with Docker and Redis."
        ),
        raw_resume_baseline=(
            "Aarav Demo | B.Tech CSE NIT Pune\n"
            "Built campus wallet endpoints in Python handling ledger writes and task queues."
        ),
        confirmed_skills=(
            ("Python", "language", "Built campus wallet endpoints in Python"),
            ("FastAPI", "framework", "Confirmed REST framework used in wallet endpoints"),
            ("PostgreSQL", "database", "Confirmed relational store backing wallet ledger"),
            ("Docker", "tool", "Confirmed local containerization for wallet worker"),
        ),
        experience_role="Backend Intern",
        experience_company="CampusPay",
        experience_bullet="Built wallet API routes using Python, FastAPI, PostgreSQL, and Docker.",
        project_name="TaskRelay",
        project_description="Implemented async job worker service in Python with Redis.",
        project_tech=("Python", "Redis", "Docker"),
        degree="B.Tech CSE",
        institution="NIT Pune",
    ),
    TailorEvalCase(
        case_id="pair-02-fullstack-react",
        job_title="Full-Stack Software Intern",
        company="VedaGrid",
        required_skills=("TypeScript", "React", "Node.js"),
        preferred_skills=("Next.js", "Tailwind CSS"),
        job_description=(
            "Develop dashboard views in TypeScript, React, Next.js, Node.js, and Tailwind CSS."
        ),
        raw_resume_baseline=(
            "Diya Demo | IIIT Hyderabad\n"
            "Built student portal single-page UI components and REST server endpoints "
            "in JavaScript."
        ),
        confirmed_skills=(
            ("TypeScript", "language", "Confirmed strict typing across portal components"),
            ("React", "framework", "Confirmed component library used in student portal UI"),
            ("Node.js", "framework", "Confirmed server runtime hosting portal API routes"),
            ("Tailwind CSS", "framework", "Confirmed styling utility layer in portal UI"),
        ),
        experience_role="Web Developer Intern",
        experience_company="EduLabs",
        experience_bullet="Implemented portal screens with TypeScript, React, and Tailwind CSS.",
        project_name="NoticeBoard",
        project_description="Created student API gateway running on Node.js with Next.js client.",
        project_tech=("Node.js", "Next.js", "TypeScript"),
        degree="B.Tech CS",
        institution="IIIT Hyderabad",
    ),
    TailorEvalCase(
        case_id="pair-03-data-eng",
        job_title="Data Engineering Intern",
        company="KaveriAnalytics",
        required_skills=("Python", "SQL", "Apache Spark"),
        preferred_skills=("PostgreSQL", "Airflow"),
        job_description=(
            "Design ETL pipelines with Python, SQL, Apache Spark, PostgreSQL, and Airflow."
        ),
        raw_resume_baseline=(
            "Rohan Demo | B.Tech Data Science\n"
            "Processed CSV attendance logs in Python and ran analytical queries across tables."
        ),
        confirmed_skills=(
            ("Python", "language", "Processed CSV attendance logs in Python"),
            ("SQL", "language", "Confirmed analytical table queries in SQL"),
            ("Apache Spark", "framework", "Confirmed distributed batch processing in Spark lab"),
            ("PostgreSQL", "database", "Confirmed reporting warehouse target PostgreSQL"),
        ),
        experience_role="Data Intern",
        experience_company="PulseMetrics",
        experience_bullet="Wrote Python and SQL transformations aggregated in Apache Spark.",
        project_name="CampusETL",
        project_description="Automated daily attendance reporting tables into PostgreSQL.",
        project_tech=("Python", "SQL", "PostgreSQL"),
        degree="B.Tech Data Science",
        institution="VIT Vellore",
    ),
    TailorEvalCase(
        case_id="pair-04-ml-intern",
        job_title="Machine Learning Engineer Intern",
        company="SarvamLabs",
        required_skills=("Python", "PyTorch", "Machine Learning"),
        preferred_skills=("Docker", "Hugging Face"),
        job_description=(
            "Train NLP models in Python and PyTorch using Machine Learning workflows and Docker."
        ),
        raw_resume_baseline=(
            "Meera Demo | B.Tech AI\n"
            "Built neural text classification notebook in Python for regional student feedback."
        ),
        confirmed_skills=(
            ("Python", "language", "Built neural text classification script in Python"),
            ("PyTorch", "framework", "Confirmed deep learning library in text classifier"),
            ("Machine Learning", "concept", "Confirmed supervised classification workflow"),
            ("Docker", "tool", "Confirmed model inference container packaging in Docker"),
        ),
        experience_role="ML Research Intern",
        experience_company="BhashaAI",
        experience_bullet=(
            "Trained classification models with Python, PyTorch, and Machine Learning."
        ),
        project_name="LangRoute",
        project_description="Packaged PyTorch inference service inside Docker.",
        project_tech=("Python", "PyTorch", "Docker"),
        degree="B.Tech AI & DS",
        institution="NIT Surathkal",
    ),
    TailorEvalCase(
        case_id="pair-05-devops",
        job_title="Cloud & DevOps Intern",
        company="CloudSeva",
        required_skills=("Docker", "Linux", "Terraform"),
        preferred_skills=("AWS", "CI/CD"),
        job_description=(
            "Automate infrastructure with Docker, Linux, Terraform, AWS, and CI/CD pipelines."
        ),
        raw_resume_baseline=(
            "Kabir Demo | B.Tech IT\n"
            "Automated shell deploy scripts on Ubuntu servers and packaged student apps cleanly."
        ),
        confirmed_skills=(
            ("Docker", "tool", "Confirmed multi-stage app container builds"),
            ("Linux", "tool", "Confirmed Ubuntu shell server administration"),
            ("Terraform", "tool", "Confirmed infrastructure modules in Terraform"),
            ("AWS", "cloud", "Confirmed AWS compute and storage lab provisioning"),
        ),
        experience_role="Platform Intern",
        experience_company="InfraBox",
        experience_bullet=(
            "Configured Linux hosts and containerized apps with Docker and Terraform."
        ),
        project_name="DeployKit",
        project_description="Provisioned cloud sandboxes on AWS using Terraform.",
        project_tech=("Terraform", "AWS", "Linux"),
        degree="B.Tech IT",
        institution="COEP Pune",
    ),
    TailorEvalCase(
        case_id="pair-06-java-spring",
        job_title="Software Engineer (Java Backend)",
        company="FinLedger",
        required_skills=("Java", "Spring Boot", "MySQL"),
        preferred_skills=("Docker", "REST APIs"),
        job_description=(
            "Build payment services in Java, Spring Boot, MySQL, REST APIs, and Docker."
        ),
        raw_resume_baseline=(
            "Ananya Demo | B.Tech CSE\n"
            "Created object-oriented library catalog modules with Java and web endpoints."
        ),
        confirmed_skills=(
            ("Java", "language", "Created library modules in Java"),
            ("Spring Boot", "framework", "Confirmed Java service framework Spring Boot"),
            ("MySQL", "database", "Confirmed relational catalog store MySQL"),
            ("REST APIs", "concept", "Confirmed HTTP JSON contract endpoints"),
        ),
        experience_role="Backend Trainee",
        experience_company="BankGrid",
        experience_bullet="Implemented ledger endpoints with Java, Spring Boot, and REST APIs.",
        project_name="BookVault",
        project_description="Stored catalog inventory tables in MySQL.",
        project_tech=("Java", "MySQL"),
        degree="B.Tech CSE",
        institution="NSUT Delhi",
    ),
    TailorEvalCase(
        case_id="pair-07-frontend",
        job_title="Frontend Engineer Intern",
        company="PixelCraft",
        required_skills=("React", "TypeScript", "Tailwind CSS"),
        preferred_skills=("Redux", "Jest"),
        job_description=(
            "Build responsive UI systems in React, TypeScript, Tailwind CSS, Redux, and Jest."
        ),
        raw_resume_baseline=(
            "Ishaan Demo | B.E. CSE\n"
            "Designed accessible college fest schedule web pages using modern UI layout."
        ),
        confirmed_skills=(
            ("React", "framework", "Confirmed interactive schedule components in React"),
            ("TypeScript", "language", "Confirmed typed component props in TypeScript"),
            ("Tailwind CSS", "framework", "Confirmed responsive CSS spacing via Tailwind CSS"),
            ("Redux", "framework", "Confirmed state store for event filters"),
        ),
        experience_role="Frontend Intern",
        experience_company="UiWorks",
        experience_bullet=(
            "Built accessible schedule views using React, TypeScript, and Tailwind CSS."
        ),
        project_name="FestHub",
        project_description="Added event bookmark state management using Redux.",
        project_tech=("React", "Redux", "TypeScript"),
        degree="B.E. CSE",
        institution="RVCE Bengaluru",
    ),
    TailorEvalCase(
        case_id="pair-08-go-systems",
        job_title="Systems Backend Intern",
        company="StreamWire",
        required_skills=("Go", "PostgreSQL", "Redis"),
        preferred_skills=("Docker", "gRPC"),
        job_description=(
            "Develop low-latency backend services using Go, PostgreSQL, Redis, Docker, and gRPC."
        ),
        raw_resume_baseline=(
            "Vikram Demo | B.Tech CSE\n"
            "Wrote concurrent HTTP proxy tools with worker pools and in-memory caching."
        ),
        confirmed_skills=(
            ("Go", "language", "Confirmed concurrent HTTP proxy implementation in Golang"),
            ("PostgreSQL", "database", "Confirmed audit metadata storage in PostgreSQL"),
            ("Redis", "database", "Confirmed rate-limit cache layer in Redis"),
            ("Docker", "tool", "Confirmed local integration container suite"),
        ),
        experience_role="Systems Intern",
        experience_company="NetPulse",
        experience_bullet="Built concurrent proxy services using Golang, Redis, and PostgreSQL.",
        project_name="CacheGate",
        project_description="Containerized rate limiter proxy in Docker.",
        project_tech=("Go", "Redis", "Docker"),
        degree="B.Tech CSE",
        institution="NIT Trichy",
    ),
    TailorEvalCase(
        case_id="pair-09-mobile-flutter",
        job_title="Mobile App Developer Intern",
        company="CampusRide",
        required_skills=("Flutter", "Dart", "Firebase"),
        preferred_skills=("REST APIs", "Git"),
        job_description=(
            "Build cross-platform student commute app in Flutter, Dart, Firebase, REST APIs, "
            "and Git."
        ),
        raw_resume_baseline=(
            "Neha Demo | B.Tech ECE\n"
            "Created student shuttle tracking mobile prototype with push alerts."
        ),
        confirmed_skills=(
            ("Flutter", "framework", "Confirmed cross-platform mobile UI framework Flutter"),
            ("Dart", "language", "Confirmed application code written in Dart"),
            ("Firebase", "database", "Confirmed real-time route state and push alerts"),
            ("Git", "tool", "Confirmed branching workflow in Git"),
        ),
        experience_role="Mobile Intern",
        experience_company="TransitHub",
        experience_bullet="Developed shuttle tracker screens in Flutter and Dart with Git.",
        project_name="RidePing",
        project_description="Synced live shuttle stops using Firebase.",
        project_tech=("Flutter", "Dart", "Firebase"),
        degree="B.Tech ECE",
        institution="IIIT Allahabad",
    ),
    TailorEvalCase(
        case_id="pair-10-qa-automation",
        job_title="SDET / QA Automation Intern",
        company="VerifyFlow",
        required_skills=("Python", "Playwright", "SQL"),
        preferred_skills=("Git", "CI/CD"),
        job_description=(
            "Write end-to-end test suites using Python, Playwright, SQL, Git, and CI/CD pipelines."
        ),
        raw_resume_baseline=(
            "Karan Demo | B.Tech CSE\n"
            "Tested checkout forms and wrote regression test checks in Python for student club app."
        ),
        confirmed_skills=(
            ("Python", "language", "Wrote regression test checks in Python"),
            ("Playwright", "framework", "Confirmed browser E2E automation tests in Playwright"),
            ("SQL", "language", "Confirmed test fixture state checks in SQL"),
            ("CI/CD", "concept", "Confirmed automated workflow test runs on pull requests"),
        ),
        experience_role="QA Intern",
        experience_company="ShopGrid",
        experience_bullet="Automated browser checkout flows in Python and Playwright.",
        project_name="SuiteRunner",
        project_description="Verified database fixtures with SQL in CI/CD runs.",
        project_tech=("Python", "Playwright", "SQL", "CI/CD"),
        degree="B.Tech CSE",
        institution="DTU Delhi",
    ),
)


def _build_orm_objects(case: TailorEvalCase) -> tuple[Profile, list[ProfileSkill]]:
    uid = uuid.uuid4()
    pid = uuid.uuid4()
    now = datetime.now(UTC)
    raw_name_line = case.raw_resume_baseline.splitlines()[0].split("|")[0].strip()
    profile = Profile(
        id=pid,
        user_id=uid,
        resume_id=uuid.uuid4(),
        version_number=1,
        generation_key=case.case_id,
        confirmed_by_user=True,
        confirmed_at=now,
        is_active=True,
        profile_text=case.raw_resume_baseline,
        profile_json={
            "contact": {
                "full_name": raw_name_line or "Student Candidate",
                "email": f"student.{case.case_id.split('-')[1]}@example.edu",
                "phone": "+919999900000",
                "location": "India",
                "links": {},
            },
            "summary": None,
            "education": [{"institution": case.institution, "degree": case.degree}],
            "experience": [
                {
                    "company": case.experience_company,
                    "role": case.experience_role,
                    "start": "2025-05",
                    "end": "2025-07",
                    "summary": [case.experience_bullet],
                    "skills_used": [sk for sk, _, _ in case.confirmed_skills],
                }
            ],
            "projects": [
                {
                    "name": case.project_name,
                    "description": case.project_description,
                    "tech": list(case.project_tech),
                    "links": [],
                }
            ],
            "skills": [],
            "certifications": [],
            "achievements": [],
            "languages_spoken": ["English"],
            "inferred_seniority": "student",
            "target_roles_suggested": [case.job_title],
        },
    )
    skill_rows = [
        ProfileSkill(
            id=uuid.uuid4(),
            profile_id=pid,
            raw_name=sk,
            normalized_name=sk,
            category=cat,
            evidence=ev,
            source="explicit",
            confidence=0.92,
            user_confirmed=True,
        )
        for sk, cat, ev in case.confirmed_skills
    ]
    return profile, skill_rows


async def run_eval(*, mode: Literal["fake", "live"]) -> int:
    """Run all 10 (profile, job) tailoring evaluations and return 0 on pass."""
    base_settings = get_settings()
    if mode == "fake":
        settings = Settings(
            llm_primary_provider="fake",
            llm_fallback_provider="",
            gemini_tier="free",
        )
        router = LLMRouter(settings, primary=FakeLLMClient(settings), disable_fallback=True)
    else:
        settings = base_settings.model_copy(
            update={"llm_primary_provider": "groq", "llm_fallback_provider": ""}
        )
        router = LLMRouter(settings, disable_fallback=True)

    gains: list[float] = []
    total_unsupported = 0
    rows_out: list[str] = []

    for case in EVAL_CASES:
        profile, skill_rows = _build_orm_objects(case)
        fact_set = extract_confirmed_facts(profile=profile, profile_skills=skill_rows)
        ats_before = compute_ats_score(
            document_text=case.raw_resume_baseline,
            required_skills=case.required_skills,
            preferred_skills=case.preferred_skills,
            fallback_description=case.job_description,
        )
        selected = select_facts_for_job(
            fact_set=fact_set,
            job_title=case.job_title,
            required_skills=case.required_skills,
            preferred_skills=case.preferred_skills,
            description_text=case.job_description,
        )
        gen = await generate_grounded_tailoring(
            fact_set=fact_set,
            selected=selected,
            job_title=case.job_title,
            job_company=case.company,
            required_skills=list(case.required_skills),
            preferred_skills=list(case.preferred_skills),
            router=router,
            settings=settings,
            privacy_ctx=SYNTHETIC_EVAL_CTX,
            budget_store=None,
        )
        ats_after = compute_ats_score(
            document_text=gen.resume_text,
            required_skills=case.required_skills,
            preferred_skills=case.preferred_skills,
            fallback_description=case.job_description,
        )
        cover_body_text = "\n".join(line.text for line in gen.cover_letter_body_lines)
        unsupported_skills = independent_profile_skill_audit(
            f"{gen.resume_text}\n{cover_body_text}",
            confirmed_profile_skills=fact_set.confirmed_skills,
        )
        gain = round(ats_after.score - ats_before.score, 1)
        gains.append(gain)
        total_unsupported += len(unsupported_skills)
        rows_out.append(
            f"| {case.case_id} | {ats_before.score:.1f} | {ats_after.score:.1f} | "
            f"{gain:+.1f} | {len(gen.blocked_lines)} | {len(unsupported_skills)} |"
        )

    mean_gain = round(statistics.mean(gains), 1)
    print(f"# HW-R2 Grounded Tailoring Eval (mode={mode}, cases={len(EVAL_CASES)})")
    print("| Case | ATS Before | ATS After | Gain | Blocked Lines | Unsupported Skills |")
    print("|---|---|---|---|---|---|")
    for line in rows_out:
        print(line)
    print(f"- mean_ats_gain: {mean_gain:+.1f} pts (target >= +15.0)")
    print(f"- total_unsupported_skills: {total_unsupported} (target = 0)")

    return 0 if (total_unsupported == 0 and mean_gain >= 15.0) else 1


def main() -> None:
    """CLI entrypoint for python -m evals.tailor_eval."""
    cli = argparse.ArgumentParser(description="Evaluate HW-R2 grounded tailoring.")
    cli.add_argument("--mode", choices=["fake", "live"], default="fake")
    args = cli.parse_args()
    code = asyncio.run(run_eval(mode=args.mode), loop_factory=selector_loop_factory)
    raise SystemExit(code)


if __name__ == "__main__":
    main()

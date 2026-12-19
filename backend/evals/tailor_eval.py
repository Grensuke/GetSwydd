"""Evaluation harness for HW-R2 grounded resume & cover letter tailoring (Round 3).

Evaluates:
- 10 reasonable-fit synthetic student pairs whose original resume uses different phrasing/aliases
- 3 already-covered pairs (100% literal match before & after)
- 3 poor-fit pairs (reported separately and truthfully)

Scores `before` on original resume text and `after` directly on extracted DOCX & PDF export text.

Run in fake mode (CI):
    python -m evals.tailor_eval --mode fake
Run live against Groq ZDR:
    python -m evals.tailor_eval --mode live
"""

from __future__ import annotations

import argparse
import asyncio
import io
import statistics
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

import docx
import pdfplumber
from app.core.config import Settings, get_settings
from app.core.loop import selector_loop_factory
from app.db.models.profile import Profile, ProfileSkill
from app.llm.fake_client import FakeLLMClient
from app.llm.privacy import LLMPrivacyContext
from app.llm.router import LLMRouter
from app.tailoring.ats_score import compute_ats_score
from app.tailoring.exporter import render_tailored_resume_docx, render_tailored_resume_pdf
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
    """One synthetic (original resume text + confirmed profile, job posting) pair."""

    case_id: str
    fit_group: Literal["reasonable", "already_covered", "poor"]
    student_name: str
    job_title: str
    company: str
    required_skills: tuple[str, ...]
    preferred_skills: tuple[str, ...]
    job_description: str
    original_resume_text: str
    baseline_summary: str
    confirmed_skills: tuple[tuple[str, str, str], ...]
    experience_role: str
    experience_company: str
    experience_bullet: str
    project_name: str
    project_description: str
    project_tech: tuple[str, ...]
    degree: str
    institution: str
    extra_exp_skills: tuple[str, ...] = ()
    certifications: tuple[str, ...] = ()
    achievements: tuple[str, ...] = ()


REASONABLE_FIT_CASES: tuple[TailorEvalCase, ...] = (
    TailorEvalCase(
        case_id="pair-01-backend-aliases",
        fit_group="reasonable",
        student_name="Aarav Demo",
        job_title="Backend Engineering Intern",
        company="NilaPay",
        required_skills=("Python", "FastAPI", "PostgreSQL"),
        preferred_skills=("Docker", "Redis"),
        job_description=(
            "Build async backend services in Python, FastAPI, and PostgreSQL with Docker and Redis."
        ),
        original_resume_text=(
            "Aarav Demo | B.Tech CSE NIT Pune\n"
            "Seeking a backend software internship.\n"
            "Skills: py, psql\n"
            "Built campus wallet endpoints in py backed by Postgres handling ledger writes."
        ),
        baseline_summary="Seeking a backend software internship.",
        confirmed_skills=(
            ("Python", "language", "py wallet endpoints"),
            ("FastAPI", "framework", "Confirmed FastAPI HTTP handlers"),
            ("PostgreSQL", "database", "Postgres relational store"),
            ("Docker", "tool", "Confirmed local containerization"),
        ),
        experience_role="Backend Intern",
        experience_company="CampusPay",
        experience_bullet="Built wallet API routes using py, FastAPI, and Postgres.",
        project_name="TaskRelay",
        project_description="Implemented async worker pipeline in Python with Redis and Docker.",
        project_tech=("Python", "Redis", "Docker"),
        degree="B.Tech CSE",
        institution="NIT Pune",
    ),
    TailorEvalCase(
        case_id="pair-02-fullstack-aliases",
        fit_group="reasonable",
        student_name="Diya Demo",
        job_title="Full-Stack Software Intern",
        company="VedaGrid",
        required_skills=("TypeScript", "React", "Node.js"),
        preferred_skills=("Next.js", "Tailwind CSS"),
        job_description=(
            "Develop dashboard views in TypeScript, React, Next.js, Node.js, and Tailwind CSS."
        ),
        original_resume_text=(
            "Diya Demo | IIIT Hyderabad\n"
            "Built student portal screens with reactjs and tailwind styling plus nodejs server."
        ),
        baseline_summary="Undergraduate developer building web portals.",
        confirmed_skills=(
            ("TypeScript", "language", "Typed React components"),
            ("React", "framework", "reactjs portal UI"),
            ("Node.js", "framework", "nodejs API routes"),
            ("Tailwind CSS", "framework", "tailwind UI utility layer"),
        ),
        experience_role="Web Developer Intern",
        experience_company="EduLabs",
        experience_bullet="Implemented portal screens with ts, reactjs, and tailwind.",
        project_name="NoticeBoard",
        project_description="Created student gateway running on nodejs with nextjs client.",
        project_tech=("Node.js", "Next.js", "TypeScript"),
        degree="B.Tech CS",
        institution="IIIT Hyderabad",
    ),
    TailorEvalCase(
        case_id="pair-03-data-eng-aliases",
        fit_group="reasonable",
        student_name="Rohan Demo",
        job_title="Data Engineering Intern",
        company="KaveriAnalytics",
        required_skills=("Python", "SQL", "Apache Spark"),
        preferred_skills=("PostgreSQL", "Airflow"),
        job_description=(
            "Design ETL pipelines with Python, SQL, Apache Spark, PostgreSQL, and Airflow."
        ),
        original_resume_text=(
            "Rohan Demo | B.Tech Data Science\n"
            "Processed CSV attendance logs in py and ran relational queries stored in Postgres."
        ),
        baseline_summary="B.Tech Data Science student working on batch CSV reports.",
        confirmed_skills=(
            ("Python", "language", "Processed logs in py"),
            ("SQL", "language", "Relational query aggregations"),
            ("Apache Spark", "framework", "Distributed Spark jobs"),
            ("PostgreSQL", "database", "Postgres warehouse target"),
        ),
        experience_role="Data Intern",
        experience_company="PulseMetrics",
        experience_bullet="Wrote py and SQL transformations aggregated in Apache Spark.",
        project_name="CampusETL",
        project_description="Automated daily attendance reporting tables into Postgres.",
        project_tech=("Python", "SQL", "PostgreSQL"),
        degree="B.Tech Data Science",
        institution="VIT Vellore",
    ),
    TailorEvalCase(
        case_id="pair-04-ml-intern-aliases",
        fit_group="reasonable",
        student_name="Meera Demo",
        job_title="Machine Learning Engineer Intern",
        company="SarvamLabs",
        required_skills=("Python", "PyTorch", "Machine Learning"),
        preferred_skills=("Docker", "Scikit-learn"),
        job_description=(
            "Train NLP models in Python, PyTorch, and Scikit-learn for Machine Learning apps."
        ),
        original_resume_text=(
            "Meera Demo | B.Tech AI\nBuilt neural text classifier with py and sklearn notebooks."
        ),
        baseline_summary="B.Tech AI student exploring NLP models.",
        confirmed_skills=(
            ("Python", "language", "Built classifier scripts in py"),
            ("PyTorch", "framework", "Deep learning training loop"),
            ("Machine Learning", "concept", "Supervised classification workflow"),
            ("Scikit-learn", "framework", "sklearn preprocessing pipeline"),
        ),
        experience_role="ML Research Intern",
        experience_company="BhashaAI",
        experience_bullet="Trained classification models with py, PyTorch, and sklearn.",
        project_name="LangRoute",
        project_description="Packaged inference worker inside Docker.",
        project_tech=("Python", "PyTorch", "Docker"),
        degree="B.Tech AI & DS",
        institution="NIT Surathkal",
    ),
    TailorEvalCase(
        case_id="pair-05-devops-aliases",
        fit_group="reasonable",
        student_name="Kabir Demo",
        job_title="Cloud & DevOps Intern",
        company="CloudSeva",
        required_skills=("Docker", "Linux", "Kubernetes"),
        preferred_skills=("AWS", "Terraform"),
        job_description=("Automate clusters with Docker, Linux, Kubernetes, AWS, and Terraform."),
        original_resume_text=(
            "Kabir Demo | B.Tech IT\n"
            "Managed ubuntu server deploys and k8s container pods in student lab."
        ),
        baseline_summary="B.Tech IT student focused on server automation.",
        confirmed_skills=(
            ("Docker", "tool", "Multi-stage container builds"),
            ("Linux", "tool", "Ubuntu shell administration"),
            ("Kubernetes", "tool", "k8s pod orchestration"),
            ("AWS", "cloud", "AWS lab provisioning"),
            ("Terraform", "tool", "Terraform sandbox modules"),
        ),
        experience_role="Platform Intern",
        experience_company="InfraBox",
        experience_bullet="Configured Linux hosts and deployed workloads on k8s with Docker.",
        project_name="DeployKit",
        project_description="Provisioned AWS sandboxes using Terraform.",
        project_tech=("Terraform", "AWS", "Linux"),
        degree="B.Tech IT",
        institution="COEP Pune",
    ),
    TailorEvalCase(
        case_id="pair-06-security-procon",
        fit_group="reasonable",
        student_name="Tara Demo",
        job_title="Backend Security Intern",
        company="VaultMesh",
        required_skills=("Cryptography", "Node.js", "REST APIs"),
        preferred_skills=("MongoDB", "Express.js"),
        job_description=(
            "Build secure backend REST APIs in Node.js, Express.js, MongoDB with Cryptography."
        ),
        original_resume_text=(
            "Tara Demo | B.Tech CSE\n"
            "Procon, open-source collaboration platform - implemented data encryption using nodejs."
        ),
        baseline_summary="Looking for a product role.",
        confirmed_skills=(
            ("Cryptography", "concept", "data encryption"),
            ("Node.js", "framework", "nodejs service"),
            ("REST APIs", "concept", "HTTP endpoints"),
            ("MongoDB", "database", "document persistence"),
        ),
        experience_role="Security Trainee",
        experience_company="SecureGrid",
        experience_bullet="Implemented data encryption across Express endpoints backed by MongoDB.",
        project_name="Procon",
        project_description=(
            "Procon, open-source collaboration platform - designed and built workspace "
            "using nodejs and MongoDB."
        ),
        project_tech=("Node.js", "Express", "MongoDB"),
        degree="B.Tech CSE",
        institution="NSUT Delhi",
    ),
    TailorEvalCase(
        case_id="pair-07-frontend-pm-pivot",
        fit_group="reasonable",
        student_name="Ishaan Demo",
        job_title="Frontend Engineer Intern",
        company="PixelCraft",
        required_skills=("React", "TypeScript", "Tailwind CSS"),
        preferred_skills=("JavaScript", "Redux"),
        job_description=(
            "Build responsive UI systems in React, TypeScript, Tailwind CSS, JavaScript, and Redux."
        ),
        original_resume_text=(
            "Ishaan Demo | B.E. CSE\n"
            "Seeking a product management internship.\n"
            "Designed schedule web views using reactjs, js, and tailwind."
        ),
        baseline_summary="Seeking a product management internship.",
        confirmed_skills=(
            ("React", "framework", "reactjs schedule views"),
            ("TypeScript", "language", "ts props"),
            ("Tailwind CSS", "framework", "tailwind spacing"),
            ("JavaScript", "language", "js handlers"),
            ("Redux", "framework", "state store"),
        ),
        experience_role="Frontend Intern",
        experience_company="UiWorks",
        experience_bullet="Built schedule UI components with reactjs, TypeScript, and tailwind.",
        project_name="FestHub",
        project_description="Added event bookmark store with Redux and js.",
        project_tech=("React", "Redux", "TypeScript", "Leadership"),
        degree="B.E. CSE",
        institution="RVCE Bengaluru",
        certifications=("AWS Certified Cloud Practitioner",),
        achievements=("Completed AWS Certified Cloud Practitioner certification",),
    ),
    TailorEvalCase(
        case_id="pair-08-go-systems-aliases",
        fit_group="reasonable",
        student_name="Vikram Demo",
        job_title="Systems Backend Intern",
        company="StreamWire",
        required_skills=("Go", "PostgreSQL", "Redis"),
        preferred_skills=("Docker", "Linux"),
        job_description=(
            "Develop low-latency backend services using Go, PostgreSQL, Redis, Docker, and Linux."
        ),
        original_resume_text=(
            "Vikram Demo | B.Tech CSE\n"
            "Wrote concurrent HTTP proxy tools in golang backed by postgres and in-memory cache."
        ),
        baseline_summary="B.Tech CSE student focused on concurrent network utilities.",
        confirmed_skills=(
            ("Go", "language", "golang concurrent proxy"),
            ("PostgreSQL", "database", "postgres storage"),
            ("Redis", "database", "Redis cache"),
            ("Docker", "tool", "container suite"),
        ),
        experience_role="Systems Intern",
        experience_company="NetPulse",
        experience_bullet="Built concurrent proxy services using golang, Redis, and postgres.",
        project_name="CacheGate",
        project_description="Containerized rate limiter on Linux in Docker.",
        project_tech=("Go", "Redis", "Docker", "Linux"),
        degree="B.Tech CSE",
        institution="NIT Trichy",
    ),
    TailorEvalCase(
        case_id="pair-09-java-spring-aliases",
        fit_group="reasonable",
        student_name="Neha Demo",
        job_title="Software Engineer (Java Backend)",
        company="FinLedger",
        required_skills=("Java", "Spring Boot", "MySQL"),
        preferred_skills=("Docker", "REST APIs"),
        job_description=(
            "Build payment services in Java, Spring Boot, MySQL, REST APIs, and Docker."
        ),
        original_resume_text=(
            "Neha Demo | B.Tech CSE\n"
            "Built object-oriented catalog endpoints in core Java with SQL database tables."
        ),
        baseline_summary="CSE student building Java web applications.",
        confirmed_skills=(
            ("Java", "language", "core Java modules"),
            ("Spring Boot", "framework", "Spring Boot controllers"),
            ("MySQL", "database", "MySQL catalog tables"),
            ("REST APIs", "concept", "HTTP endpoints"),
        ),
        experience_role="Backend Trainee",
        experience_company="BankGrid",
        experience_bullet="Implemented ledger endpoints with Java, Spring Boot, and REST APIs.",
        project_name="BookVault",
        project_description="Stored catalog inventory tables in MySQL.",
        project_tech=("Java", "MySQL", "Docker"),
        degree="B.Tech CSE",
        institution="IIIT Allahabad",
    ),
    TailorEvalCase(
        case_id="pair-10-qa-automation-aliases",
        fit_group="reasonable",
        student_name="Karan Demo",
        job_title="SDET / QA Automation Intern",
        company="VerifyFlow",
        required_skills=("Python", "Playwright", "SQL"),
        preferred_skills=("Git", "CI/CD"),
        job_description=(
            "Write E2E test suites using Python, Playwright, SQL, Git, and CI/CD pipelines."
        ),
        original_resume_text=(
            "Karan Demo | B.Tech CSE\n"
            "Automated checkout verification checks in py and tested queries against relational DB."
        ),
        baseline_summary="B.Tech CSE student focused on test automation.",
        confirmed_skills=(
            ("Python", "language", "py test scripts"),
            ("Playwright", "framework", "E2E Playwright checks"),
            ("SQL", "language", "SQL fixture checks"),
            ("CI/CD", "concept", "PR workflow automation"),
        ),
        experience_role="QA Intern",
        experience_company="ShopGrid",
        experience_bullet="Automated browser checkout flows in py and Playwright.",
        project_name="SuiteRunner",
        project_description="Verified database fixtures with SQL and Git in CI/CD runs.",
        project_tech=("Python", "Playwright", "SQL", "Git", "CI/CD"),
        degree="B.Tech CSE",
        institution="DTU Delhi",
    ),
)

ALREADY_COVERED_CASES: tuple[TailorEvalCase, ...] = (
    TailorEvalCase(
        case_id="covered-01-python-api",
        fit_group="already_covered",
        student_name="Arjun Synth",
        job_title="Backend Python Intern",
        company="StackPulse",
        required_skills=("Python", "FastAPI", "PostgreSQL"),
        preferred_skills=("Docker",),
        job_description="Python, FastAPI, PostgreSQL, Docker.",
        original_resume_text=(
            "Arjun Synth | B.Tech CSE\n"
            "Skills: Python, FastAPI, PostgreSQL, Docker\n"
            "Built Python services with FastAPI, PostgreSQL, and Docker."
        ),
        baseline_summary="CSE student building Python backend services.",
        confirmed_skills=(
            ("Python", "language", "Python"),
            ("FastAPI", "framework", "FastAPI"),
            ("PostgreSQL", "database", "PostgreSQL"),
            ("Docker", "tool", "Docker"),
        ),
        experience_role="Backend Intern",
        experience_company="StackPulse",
        experience_bullet="Built APIs with Python, FastAPI, PostgreSQL, and Docker.",
        project_name="CoreAPI",
        project_description="Containerized Python FastAPI endpoints on PostgreSQL.",
        project_tech=("Python", "FastAPI", "PostgreSQL", "Docker"),
        degree="B.Tech CSE",
        institution="NIT Demo",
    ),
    TailorEvalCase(
        case_id="covered-02-react-ui",
        fit_group="already_covered",
        student_name="Riya Synth",
        job_title="Frontend Intern",
        company="CraftUI",
        required_skills=("React", "TypeScript"),
        preferred_skills=("Tailwind CSS",),
        job_description="React, TypeScript, Tailwind CSS.",
        original_resume_text=(
            "Riya Synth | B.Tech CSE\nBuilt components in React, TypeScript, and Tailwind CSS."
        ),
        baseline_summary="Frontend developer building accessible React views.",
        confirmed_skills=(
            ("React", "framework", "React"),
            ("TypeScript", "language", "TypeScript"),
            ("Tailwind CSS", "framework", "Tailwind CSS"),
        ),
        experience_role="UI Intern",
        experience_company="CraftUI",
        experience_bullet="Developed views using React, TypeScript, and Tailwind CSS.",
        project_name="PortalUI",
        project_description="Built React and TypeScript interface with Tailwind CSS.",
        project_tech=("React", "TypeScript", "Tailwind CSS"),
        degree="B.Tech CSE",
        institution="IIIT Demo",
    ),
    TailorEvalCase(
        case_id="covered-03-ml-sql",
        fit_group="already_covered",
        student_name="Siddharth Synth",
        job_title="Data Intern",
        company="MetricLab",
        required_skills=("Python", "SQL", "Pandas"),
        preferred_skills=(),
        job_description="Python, SQL, Pandas.",
        original_resume_text="Siddharth Synth | Built ETL workflows in Python, SQL, and Pandas.",
        baseline_summary="Analytics student building data workflows in Python and SQL.",
        confirmed_skills=(
            ("Python", "language", "Python"),
            ("SQL", "language", "SQL"),
            ("Pandas", "framework", "Pandas"),
        ),
        experience_role="Data Intern",
        experience_company="MetricLab",
        experience_bullet="Built ETL scripts with Python, SQL, and Pandas.",
        project_name="DataSync",
        project_description="Cleaned analytics logs using Python, SQL, and Pandas.",
        project_tech=("Python", "SQL", "Pandas"),
        degree="B.Tech CSE",
        institution="VIT Demo",
    ),
)

POOR_FIT_CASES: tuple[TailorEvalCase, ...] = (
    TailorEvalCase(
        case_id="poor-01-hevodata-sde",
        fit_group="poor",
        student_name="Devak Synth",
        job_title="Associate Software Development Engineer (SDE) Intern",
        company="Hevodata",
        required_skills=(
            "REST APIs",
            "Technical Writing",
            "Object-Oriented Programming",
            "Data Engineering",
            "Java",
            "TypeScript",
            "Python",
            "Data Structures & Algorithms",
            "JSON",
            "Concurrency & Multithreading",
        ),
        preferred_skills=(),
        job_description=(
            "Associate SDE Intern working on Java, TypeScript, Python, DSA, OOP, JSON, REST APIs, "
            "and Concurrency."
        ),
        original_resume_text=(
            "Devak Synth | B.Tech CSE\n"
            "Skills: Competitive Programming, Pandas, scikit-learn, Vite\n"
            "Built CampusLabs REST APIs using Node.js and Express with MongoDB and JWT.\n"
            "Built StudyBuddy using Python and Groq API with JSON storage."
        ),
        baseline_summary="B.Tech CSE student building React and Python web projects.",
        confirmed_skills=(
            ("Competitive Programming", "concept", "Competitive Programming"),
            ("Pandas", "framework", "Pandas"),
            ("scikit-learn", "framework", "scikit-learn"),
            ("Vite", "tool", "Vite"),
        ),
        experience_role="Student Developer",
        experience_company="CampusLabs",
        experience_bullet="Built CampusLabs REST APIs using Node.js and Express with MongoDB.",
        project_name="StudyBuddy AI",
        project_description=(
            "Built assistant using Python and Groq API with JSON storage, plus React+Vite UI."
        ),
        project_tech=(
            "Python",
            "Groq API",
            "JSON",
            "React",
            "Vite",
            "Node.js",
            "Express",
            "MongoDB",
        ),
        extra_exp_skills=("REST APIs", "Node.js", "Express", "MongoDB", "JWT"),
        degree="B.Tech CSE",
        institution="IIIT Demo",
    ),
    TailorEvalCase(
        case_id="poor-02-rust-embedded",
        fit_group="poor",
        student_name="Sanya Synth",
        job_title="Embedded Firmware Intern",
        company="SiliconEdge",
        required_skills=("Rust", "C", "C++", "Linux", "Kubernetes"),
        preferred_skills=("Docker",),
        job_description="Write low-level embedded firmware in Rust, C, and C++ on Linux targets.",
        original_resume_text=(
            "Sanya Synth | B.Tech CSE\nBuilt campus club website in React and Tailwind CSS."
        ),
        baseline_summary="Undergraduate building frontend dashboards.",
        confirmed_skills=(
            ("React", "framework", "Event dashboard in React"),
            ("Tailwind CSS", "framework", "Styling via Tailwind CSS"),
        ),
        experience_role="UI Intern",
        experience_company="WebClub",
        experience_bullet="Created campus club event website in React and Tailwind CSS.",
        project_name="ClubShowcase",
        project_description="Built responsive gallery layout with Tailwind CSS.",
        project_tech=("React", "Tailwind CSS"),
        degree="B.Tech CSE",
        institution="NIT Demo",
    ),
    TailorEvalCase(
        case_id="poor-03-ios-swift",
        fit_group="poor",
        student_name="Pranav Synth",
        job_title="iOS Native Engineer Intern",
        company="MobileWave",
        required_skills=("Swift", "iOS", "Kotlin", "REST APIs"),
        preferred_skills=("GraphQL",),
        job_description="Build native iOS applications in Swift and GraphQL APIs.",
        original_resume_text=(
            "Pranav Synth | B.Tech CSE\n"
            "Wrote data cleanup scripts in Python with Pandas and scikit-learn."
        ),
        baseline_summary="Data science undergraduate focused on batch ETL scripts.",
        confirmed_skills=(
            ("Python", "language", "Data cleanup scripts in Python"),
            ("Pandas", "framework", "Tabular processing in Pandas"),
            ("scikit-learn", "framework", "Tabular regressor in scikit-learn"),
        ),
        experience_role="Analytics Intern",
        experience_company="WeatherLab",
        experience_bullet="Wrote Python data cleanup scripts with Pandas.",
        project_name="RainForecast",
        project_description="Trained scikit-learn tabular regressor on weather data.",
        project_tech=("Python", "scikit-learn"),
        degree="B.Tech CSE",
        institution="IIIT Demo",
    ),
)


def _safe_eval_email(student_name: str) -> str:
    slug = "".join(ch for ch in student_name.lower().split()[0] if ch.isalnum()) or "demo"
    return f"{slug}@example.edu"


def _build_orm_objects(case: TailorEvalCase) -> tuple[Profile, list[ProfileSkill]]:
    uid = uuid.uuid4()
    pid = uuid.uuid4()
    now = datetime.now(UTC)
    exp_skills = list(
        dict.fromkeys([*(sk for sk, _, _ in case.confirmed_skills), *case.extra_exp_skills])
    )
    profile = Profile(
        id=pid,
        user_id=uid,
        resume_id=uuid.uuid4(),
        version_number=1,
        generation_key=case.case_id,
        confirmed_by_user=True,
        confirmed_at=now,
        is_active=True,
        profile_text=case.original_resume_text,
        profile_json={
            "contact": {
                "full_name": case.student_name,
                "email": _safe_eval_email(case.student_name),
                "phone": "+919999900000",
                "location": "India",
                "links": {},
            },
            "summary": case.baseline_summary,
            "education": [{"institution": case.institution, "degree": case.degree}],
            "experience": [
                {
                    "company": case.experience_company,
                    "role": case.experience_role,
                    "start": "2025-05",
                    "end": "2025-07",
                    "summary": [case.experience_bullet],
                    "skills_used": exp_skills,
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
            "certifications": list(case.certifications),
            "achievements": list(case.achievements),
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


def _extract_docx_and_pdf_text(
    structured: object,
) -> tuple[str, str]:
    from app.schemas.tailoring import StructuredResumePublic

    sr = structured if isinstance(structured, StructuredResumePublic) else None
    assert sr is not None
    docx_bytes = render_tailored_resume_docx(sr)
    pdf_bytes = render_tailored_resume_pdf(sr)
    docx_txt = "\n".join(p.text for p in docx.Document(io.BytesIO(docx_bytes)).paragraphs)
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        pdf_txt = "\n".join((page.extract_text() or "") for page in pdf.pages)
    return docx_txt, pdf_txt


async def _evaluate_group(
    cases: tuple[TailorEvalCase, ...],
    *,
    router: LLMRouter,
    settings: Settings,
) -> tuple[list[str], list[float], list[float], list[float], int]:
    lit_gains: list[float] = []
    alias_gains: list[float] = []
    fail_rates: list[float] = []
    total_unsupported = 0
    rows_out: list[str] = []

    for case in cases:
        profile, skill_rows = _build_orm_objects(case)
        fact_set = extract_confirmed_facts(profile=profile, profile_skills=skill_rows)
        ats_before = compute_ats_score(
            document_text=case.original_resume_text,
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
            job_description_text=case.job_description,
            original_resume_text=case.original_resume_text,
            router=router,
            settings=settings,
            privacy_ctx=SYNTHETIC_EVAL_CTX,
            budget_store=None,
        )

        docx_txt, pdf_txt = _extract_docx_and_pdf_text(gen.structured_resume)
        ats_after_pdf = compute_ats_score(
            document_text=pdf_txt,
            required_skills=case.required_skills,
            preferred_skills=case.preferred_skills,
            fallback_description=case.job_description,
        )
        ats_after_docx = compute_ats_score(
            document_text=docx_txt,
            required_skills=case.required_skills,
            preferred_skills=case.preferred_skills,
            fallback_description=case.job_description,
        )
        del ats_after_docx

        for b in gen.blocked_lines:
            if b.original_text in docx_txt or b.original_text in pdf_txt:
                raise AssertionError(f"Blocked line leaked into export for {case.case_id}")

        cover_body_text = "\n".join(line.text for line in gen.cover_letter_body_lines)
        unsupported_skills = independent_profile_skill_audit(
            f"{pdf_txt}\n{docx_txt}\n{cover_body_text}",
            confirmed_profile_skills=fact_set.confirmed_skills,
        )
        lit_gain = round(ats_after_pdf.score - ats_before.score, 1)
        alias_gain = round(ats_after_pdf.alias_score - ats_before.alias_score, 1)
        lit_gains.append(lit_gain)
        alias_gains.append(alias_gain)
        fail_rates.append(gen.first_pass_failure_rate)
        total_unsupported += len(unsupported_skills)
        newly_str = ", ".join(gen.newly_matched_keywords) or "-"
        rows_out.append(
            f"| {case.case_id} | {ats_before.matched_count}/{ats_before.total_count} "
            f"({ats_before.score:.1f}%) | "
            f"{ats_after_pdf.matched_count}/{ats_after_pdf.total_count} "
            f"({ats_after_pdf.score:.1f}%) | {lit_gain:+.1f} | "
            f"{ats_before.alias_score:.1f}%->{ats_after_pdf.alias_score:.1f}% | "
            f"{newly_str} | {gen.first_pass_failure_rate * 100:.1f}% | "
            f"{len(gen.blocked_lines)} | {len(unsupported_skills)} |"
        )

    return rows_out, lit_gains, alias_gains, fail_rates, total_unsupported


async def run_eval(*, mode: Literal["fake", "live"]) -> int:
    """Run reasonable-fit (10), already-covered (3), and poor-fit (3) evaluations."""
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

    r_rows, r_lit, r_alias, r_rates, r_unsup = await _evaluate_group(
        REASONABLE_FIT_CASES, router=router, settings=settings
    )
    c_rows, c_lit, c_alias, c_rates, c_unsup = await _evaluate_group(
        ALREADY_COVERED_CASES, router=router, settings=settings
    )
    p_rows, p_lit, p_alias, p_rates, p_unsup = await _evaluate_group(
        POOR_FIT_CASES, router=router, settings=settings
    )

    mean_lit_gain = round(statistics.mean(r_lit), 1)
    min_lit_gain = min(r_lit)
    min_alias_gain = min(r_alias)
    mean_fp_fail = round(statistics.mean(r_rates) * 100.0, 1)

    header = (
        "| Case | Literal Before | Literal After | Lit Gain | Alias Before->After | "
        "Newly Matched | 1st-Pass Fail | Blocked | Unsupported |\n"
        "|---|---|---|---|---|---|---|---|---|"
    )

    print(f"# HW-R2 Reasonable-Fit Eval (mode={mode}, cases={len(REASONABLE_FIT_CASES)})")
    print(header)
    for row in r_rows:
        print(row)
    print(f"- mean_literal_gain: {mean_lit_gain:+.1f} pts (target >= +15.0)")
    print(f"- min_literal_gain: {min_lit_gain:+.1f} pts (target >= +0.0)")
    print(f"- min_alias_gain: {min_alias_gain:+.1f} pts (target >= +0.0)")
    print(f"- mean_first_pass_failure_rate: {mean_fp_fail:.1f}% (target < 20.0%)")
    print(f"- total_unsupported_skills: {r_unsup} (target = 0)\n")

    print(f"# HW-R2 Already-Covered Eval (mode={mode}, cases={len(ALREADY_COVERED_CASES)})")
    print(header)
    for row in c_rows:
        print(row)
    print(
        f"- min_literal_gain: {min(c_lit):+.1f} pts | min_alias_gain: {min(c_alias):+.1f} | "
        f"unsupported: {c_unsup}\n"
    )

    print(f"# HW-R2 Poor-Fit Eval (mode={mode}, cases={len(POOR_FIT_CASES)})")
    print(header)
    for row in p_rows:
        print(row)
    print(
        f"- min_literal_gain: {min(p_lit):+.1f} pts | min_alias_gain: {min(p_alias):+.1f} | "
        f"1st_pass_fail: {statistics.mean(p_rates) * 100.0:.1f}% | unsupported: {p_unsup}"
    )

    total_unsup = r_unsup + c_unsup + p_unsup
    passed = (
        total_unsup == 0
        and mean_lit_gain >= 15.0
        and min_lit_gain >= 0.0
        and min_alias_gain >= 0.0
        and min(c_lit) >= 0.0
        and min(p_lit) >= 0.0
        and (mean_fp_fail < 20.0 if mode == "live" else True)
    )
    return 0 if passed else 1


def main() -> None:
    """CLI entrypoint for python -m evals.tailor_eval."""
    cli = argparse.ArgumentParser(description="Evaluate HW-R2 grounded tailoring.")
    cli.add_argument("--mode", choices=["fake", "live"], default="fake")
    args = cli.parse_args()
    code = asyncio.run(run_eval(mode=args.mode), loop_factory=selector_loop_factory)
    raise SystemExit(code)


if __name__ == "__main__":
    main()

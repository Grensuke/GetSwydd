"""Evaluation harness for HW-R2 grounded resume & cover letter tailoring.

Evaluates 10 reasonable-fit synthetic student pairs plus 3 honest poor-fit pairs.
Scores `after` directly on extracted text from exported DOCX and PDF binaries.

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
from app.schemas.tailoring import (
    StructuredEducationPublic,
    StructuredResumeEntryPublic,
    StructuredResumePublic,
    StructuredSkillGroupPublic,
    VerifiedTailoredLinePublic,
)
from app.tailoring.ats_score import compute_ats_score
from app.tailoring.exporter import render_tailored_resume_docx, render_tailored_resume_pdf
from app.tailoring.facts import AtomicFactSet, extract_confirmed_facts
from app.tailoring.generator import generate_grounded_tailoring
from app.tailoring.selector import select_facts_for_job
from app.tailoring.verifier import independent_profile_skill_audit

SYNTHETIC_EVAL_CTX = LLMPrivacyContext(
    is_real_user_data=False,
    is_owner_dev=False,
)


@dataclass(frozen=True, slots=True)
class TailorEvalCase:
    """One realistic synthetic (baseline resume + confirmed profile, job posting) pair."""

    case_id: str
    fit_group: Literal["reasonable", "poor"]
    student_name: str
    job_title: str
    company: str
    required_skills: tuple[str, ...]
    preferred_skills: tuple[str, ...]
    job_description: str
    baseline_summary: str
    baseline_skills: tuple[str, ...]
    baseline_exp_bullet: str
    baseline_proj_bullet: str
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


REASONABLE_FIT_CASES: tuple[TailorEvalCase, ...] = (
    TailorEvalCase(
        case_id="pair-01-backend-python",
        fit_group="reasonable",
        student_name="Aarav Demo",
        job_title="Backend Engineering Intern",
        company="NilaPay",
        required_skills=("Python", "FastAPI", "PostgreSQL"),
        preferred_skills=("Docker", "Redis"),
        job_description=(
            "Build async backend services in Python, FastAPI, and PostgreSQL with Docker and Redis."
        ),
        baseline_summary="Computer Science student building web APIs.",
        baseline_skills=("Python",),
        baseline_exp_bullet="Built campus wallet endpoints in Python handling ledger writes.",
        baseline_proj_bullet="Created background worker script in Python.",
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
        fit_group="reasonable",
        student_name="Diya Demo",
        job_title="Full-Stack Software Intern",
        company="VedaGrid",
        required_skills=("TypeScript", "React", "Node.js"),
        preferred_skills=("Next.js", "Tailwind CSS"),
        job_description=(
            "Develop dashboard views in TypeScript, React, Next.js, Node.js, and Tailwind CSS."
        ),
        baseline_summary="Undergraduate developer interested in web portals.",
        baseline_skills=("JavaScript",),
        baseline_exp_bullet="Built student portal screens and HTTP server handlers.",
        baseline_proj_bullet="Created notice board web page for campus announcements.",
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
        fit_group="reasonable",
        student_name="Rohan Demo",
        job_title="Data Engineering Intern",
        company="KaveriAnalytics",
        required_skills=("Python", "SQL", "Apache Spark"),
        preferred_skills=("PostgreSQL", "Airflow"),
        job_description=(
            "Design ETL pipelines with Python, SQL, Apache Spark, PostgreSQL, and Airflow."
        ),
        baseline_summary="B.Tech Data Science student working on CSV reports.",
        baseline_skills=("Python",),
        baseline_exp_bullet="Processed CSV attendance logs and generated weekly spreadsheets.",
        baseline_proj_bullet="Automated daily club attendance export scripts.",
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
        fit_group="reasonable",
        student_name="Meera Demo",
        job_title="Machine Learning Engineer Intern",
        company="SarvamLabs",
        required_skills=("Python", "PyTorch", "Machine Learning"),
        preferred_skills=("Docker", "Hugging Face"),
        job_description=(
            "Train NLP models in Python and PyTorch using Machine Learning workflows and Docker."
        ),
        baseline_summary="B.Tech AI student exploring text experiments.",
        baseline_skills=("Python",),
        baseline_exp_bullet="Built text classification notebook for regional student feedback.",
        baseline_proj_bullet="Served local text classification helper script.",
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
        fit_group="reasonable",
        student_name="Kabir Demo",
        job_title="Cloud & DevOps Intern",
        company="CloudSeva",
        required_skills=("Docker", "Linux", "Terraform"),
        preferred_skills=("AWS", "CI/CD"),
        job_description=(
            "Automate infrastructure with Docker, Linux, Terraform, AWS, and CI/CD pipelines."
        ),
        baseline_summary="B.Tech IT undergraduate interested in deployment automation.",
        baseline_skills=("Linux",),
        baseline_exp_bullet="Configured Ubuntu hosts and shell deploy helpers.",
        baseline_proj_bullet="Created cloud sandbox setup scripts for student club.",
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
        fit_group="reasonable",
        student_name="Ananya Demo",
        job_title="Software Engineer (Java Backend)",
        company="FinLedger",
        required_skills=("Java", "Spring Boot", "MySQL"),
        preferred_skills=("Docker", "REST APIs"),
        job_description=(
            "Build payment services in Java, Spring Boot, MySQL, REST APIs, and Docker."
        ),
        baseline_summary="Computer Science student practicing object-oriented services.",
        baseline_skills=("Java",),
        baseline_exp_bullet="Implemented ledger HTTP endpoints in Java.",
        baseline_proj_bullet="Stored library catalog records in relational tables.",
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
        fit_group="reasonable",
        student_name="Ishaan Demo",
        job_title="Frontend Engineer Intern",
        company="PixelCraft",
        required_skills=("React", "TypeScript", "Tailwind CSS"),
        preferred_skills=("Redux", "Jest"),
        job_description=(
            "Build responsive UI systems in React, TypeScript, Tailwind CSS, Redux, and Jest."
        ),
        baseline_summary="CSE undergraduate building web interfaces.",
        baseline_skills=("HTML", "CSS"),
        baseline_exp_bullet="Built accessible college schedule screens.",
        baseline_proj_bullet="Added event bookmark filters in web UI.",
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
        fit_group="reasonable",
        student_name="Vikram Demo",
        job_title="Systems Backend Intern",
        company="StreamWire",
        required_skills=("Go", "PostgreSQL", "Redis"),
        preferred_skills=("Docker", "gRPC"),
        job_description=(
            "Develop low-latency backend services using Go, PostgreSQL, Redis, Docker, and gRPC."
        ),
        baseline_summary="B.Tech CSE student focused on concurrent network utilities.",
        baseline_skills=("Go",),
        baseline_exp_bullet="Built concurrent HTTP proxy workers with Go.",
        baseline_proj_bullet="Wrote rate-limiter proxy for local developer testing.",
        confirmed_skills=(
            ("Go", "language", "Confirmed concurrent HTTP proxy implementation in Go"),
            ("PostgreSQL", "database", "Confirmed audit metadata storage in PostgreSQL"),
            ("Redis", "database", "Confirmed rate-limit cache layer in Redis"),
            ("Docker", "tool", "Confirmed local integration container suite"),
        ),
        experience_role="Systems Intern",
        experience_company="NetPulse",
        experience_bullet="Built concurrent proxy services using Go, Redis, and PostgreSQL.",
        project_name="CacheGate",
        project_description="Containerized rate limiter proxy in Docker.",
        project_tech=("Go", "Redis", "Docker"),
        degree="B.Tech CSE",
        institution="NIT Trichy",
    ),
    TailorEvalCase(
        case_id="pair-09-mobile-flutter",
        fit_group="reasonable",
        student_name="Neha Demo",
        job_title="Mobile App Developer Intern",
        company="CampusRide",
        required_skills=("Flutter", "Dart", "Firebase"),
        preferred_skills=("REST APIs", "Git"),
        job_description=(
            "Build cross-platform student commute app in Flutter, Dart, Firebase, REST APIs, "
            "and Git."
        ),
        baseline_summary="ECE undergraduate building student mobile utilities.",
        baseline_skills=("Git",),
        baseline_exp_bullet="Developed student shuttle tracker screens and push alerts.",
        baseline_proj_bullet="Synced live shuttle stops across campus routes.",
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
        fit_group="reasonable",
        student_name="Karan Demo",
        job_title="SDET / QA Automation Intern",
        company="VerifyFlow",
        required_skills=("Python", "Playwright", "SQL"),
        preferred_skills=("Git", "CI/CD"),
        job_description=(
            "Write end-to-end test suites using Python, Playwright, SQL, Git, and CI/CD pipelines."
        ),
        baseline_summary="B.Tech CSE student focused on automated software verification.",
        baseline_skills=("Python",),
        baseline_exp_bullet="Tested checkout forms and wrote regression test checks in Python.",
        baseline_proj_bullet="Automated test suite verification for club release builds.",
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
        baseline_summary="B.Tech CSE student building React and Python web projects.",
        baseline_skills=("Competitive Programming", "Pandas", "scikit-learn", "Vite"),
        baseline_exp_bullet="Built CampusLabs REST APIs using Node.js and Express with MongoDB.",
        baseline_proj_bullet=(
            "Built StudyBuddy assistant using Python and Groq API with JSON storage."
        ),
        confirmed_skills=(
            ("Competitive Programming", "concept", "Competitive Programming problems"),
            ("Pandas", "framework", "Data manipulation in Pandas"),
            ("scikit-learn", "framework", "Classification models with scikit-learn"),
            ("Vite", "tool", "Frontend builds using Vite"),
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
        baseline_summary="Undergraduate building frontend dashboards.",
        baseline_skills=("React", "Tailwind CSS"),
        baseline_exp_bullet="Created campus club event website in React and Tailwind CSS.",
        baseline_proj_bullet="Built portfolio gallery layout with responsive Tailwind CSS cards.",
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
        baseline_summary="Data science undergraduate focused on batch ETL scripts.",
        baseline_skills=("Python", "Pandas"),
        baseline_exp_bullet="Wrote Python data cleanup scripts with Pandas.",
        baseline_proj_bullet="Trained scikit-learn tabular regressor on weather data.",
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
        profile_text=f"{case.baseline_summary} {' '.join(case.baseline_skills)}",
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


def _render_baseline_exported_text(case: TailorEvalCase) -> str:
    """Export the untailored baseline resume through the same PDF renderer and extract text."""
    baseline = StructuredResumePublic(
        full_name=case.student_name,
        contact_line=f"{_safe_eval_email(case.student_name)} | India",
        summary_lines=[
            VerifiedTailoredLinePublic(
                section="Summary",
                text=case.baseline_summary,
                fact_ids=["summary:0"],
                line_origin="verbatim",
                fallback_verbatim=True,
            )
        ],
        skill_groups=[
            StructuredSkillGroupPublic(
                category_label="Skills",
                skills=list(case.baseline_skills),
                fact_ids=[f"skill:{i}" for i in range(len(case.baseline_skills))],
            )
        ],
        experience_entries=[
            StructuredResumeEntryPublic(
                entry_key="exp:0",
                title_line=(
                    f"{case.experience_role} — {case.experience_company} (2025-05 - 2025-07)"
                ),
                tech_line=None,
                bullets=[
                    VerifiedTailoredLinePublic(
                        section="Experience",
                        text=case.baseline_exp_bullet,
                        fact_ids=["exp:0:0"],
                        line_origin="verbatim",
                        fallback_verbatim=True,
                    )
                ],
                fact_ids=["exp:0:0"],
            )
        ],
        project_entries=[
            StructuredResumeEntryPublic(
                entry_key="proj:0",
                title_line=case.project_name,
                tech_line=None,
                bullets=[
                    VerifiedTailoredLinePublic(
                        section="Projects",
                        text=case.baseline_proj_bullet,
                        fact_ids=["proj:0"],
                        line_origin="verbatim",
                        fallback_verbatim=True,
                    )
                ],
                fact_ids=["proj:0"],
            )
        ],
        education_entries=[
            StructuredEducationPublic(
                fact_id="edu:0",
                text=f"{case.degree}, {case.institution}",
            )
        ],
    )
    pdf_bytes = render_tailored_resume_pdf(baseline)
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        return "\n".join((p.extract_text() or "") for p in pdf.pages)


def _extract_docx_and_pdf_text(structured: StructuredResumePublic) -> tuple[str, str]:
    docx_bytes = render_tailored_resume_docx(structured)
    pdf_bytes = render_tailored_resume_pdf(structured)
    docx_txt = "\n".join(p.text for p in docx.Document(io.BytesIO(docx_bytes)).paragraphs)
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        pdf_txt = "\n".join((page.extract_text() or "") for page in pdf.pages)
    return docx_txt, pdf_txt


async def _evaluate_group(
    cases: tuple[TailorEvalCase, ...],
    *,
    router: LLMRouter,
    settings: Settings,
) -> tuple[list[str], list[float], list[float], int]:
    gains: list[float] = []
    fail_rates: list[float] = []
    total_unsupported = 0
    rows_out: list[str] = []

    for case in cases:
        profile, skill_rows = _build_orm_objects(case)
        fact_set = extract_confirmed_facts(profile=profile, profile_skills=skill_rows)

        # For reasonable fit: baseline = untailored exported resume PDF.
        # For poor fit: compare full profile baseline vs tailored export directly.
        if case.fit_group == "reasonable":
            baseline_export_txt = _render_baseline_exported_text(case)
            ats_before = compute_ats_score(
                document_text=baseline_export_txt,
                required_skills=case.required_skills,
                preferred_skills=case.preferred_skills,
                fallback_description=case.job_description,
            )
        else:
            ats_before_doc = compute_ats_score(
                document_text=render_tailored_resume_pdf_text_from_baseline(fact_set),
                required_skills=case.required_skills,
                preferred_skills=case.preferred_skills,
                fallback_description=case.job_description,
            )
            ats_before = ats_before_doc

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
            router=router,
            settings=settings,
            privacy_ctx=SYNTHETIC_EVAL_CTX,
            budget_store=None,
        )

        docx_txt, pdf_txt = _extract_docx_and_pdf_text(gen.structured_resume)
        ats_after_docx = compute_ats_score(
            document_text=docx_txt,
            required_skills=case.required_skills,
            preferred_skills=case.preferred_skills,
            fallback_description=case.job_description,
        )
        ats_after_pdf = compute_ats_score(
            document_text=pdf_txt,
            required_skills=case.required_skills,
            preferred_skills=case.preferred_skills,
            fallback_description=case.job_description,
        )

        for b in gen.blocked_lines:
            if b.original_text in docx_txt or b.original_text in pdf_txt:
                raise AssertionError(f"Blocked line leaked into export for {case.case_id}")

        cover_body_text = "\n".join(line.text for line in gen.cover_letter_body_lines)
        unsupported_skills = independent_profile_skill_audit(
            f"{pdf_txt}\n{docx_txt}\n{cover_body_text}",
            confirmed_profile_skills=fact_set.confirmed_skills,
        )
        gain_pdf = round(ats_after_pdf.score - ats_before.score, 1)
        gains.append(gain_pdf)
        fail_rates.append(gen.first_pass_failure_rate)
        total_unsupported += len(unsupported_skills)
        rows_out.append(
            f"| {case.case_id} | {ats_before.score:.1f}% | {ats_after_pdf.score:.1f}% | "
            f"{ats_after_docx.score:.1f}% | {gain_pdf:+.1f} | "
            f"{gen.first_pass_failure_rate * 100:.1f}% | {len(gen.blocked_lines)} | "
            f"{len(unsupported_skills)} | {gen.no_improvement_possible} |"
        )

    return rows_out, gains, fail_rates, total_unsupported


def render_tailored_resume_pdf_text_from_baseline(fact_set: AtomicFactSet) -> str:
    """Extract PDF text from the candidate's full untailored baseline profile."""
    from app.tailoring.formatter import build_baseline_structured_resume

    pdf_bytes = render_tailored_resume_pdf(build_baseline_structured_resume(fact_set))
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        return "\n".join((p.extract_text() or "") for p in pdf.pages)


async def run_eval(*, mode: Literal["fake", "live"]) -> int:
    """Run reasonable-fit (10) and poor-fit (3) evaluations and return 0 on pass."""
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

    r_rows, r_gains, r_rates, r_unsup = await _evaluate_group(
        REASONABLE_FIT_CASES, router=router, settings=settings
    )
    p_rows, p_gains, p_rates, p_unsup = await _evaluate_group(
        POOR_FIT_CASES, router=router, settings=settings
    )

    mean_gain = round(statistics.mean(r_gains), 1)
    min_gain = min(r_gains)
    mean_fp_fail = round(statistics.mean(r_rates) * 100.0, 1)

    header = (
        "| Case | Before (PDF) | After (PDF) | After (DOCX) | Gain (pts) | "
        "1st-Pass Fail | Blocked | Unsupported | No-Improv Flag |\n"
        "|---|---|---|---|---|---|---|---|---|"
    )

    print(f"# HW-R2 Reasonable-Fit Eval (mode={mode}, cases={len(REASONABLE_FIT_CASES)})")
    print(header)
    for row in r_rows:
        print(row)
    print(f"- mean_ats_gain: {mean_gain:+.1f} pts (target >= +15.0)")
    print(f"- min_ats_gain: {min_gain:+.1f} pts (target >= +0.0)")
    print(f"- mean_first_pass_failure_rate: {mean_fp_fail:.1f}% (target < 20.0%)")
    print(f"- total_unsupported_skills: {r_unsup} (target = 0)\n")

    print(f"# HW-R2 Poor-Fit Eval (mode={mode}, cases={len(POOR_FIT_CASES)})")
    print(header)
    for row in p_rows:
        print(row)
    print(f"- min_ats_gain: {min(p_gains):+.1f} pts (target >= +0.0)")
    print(f"- mean_first_pass_failure_rate: {statistics.mean(p_rates) * 100.0:.1f}%")
    print(f"- total_unsupported_skills: {p_unsup} (target = 0)")

    passed = (
        r_unsup == 0
        and p_unsup == 0
        and mean_gain >= 15.0
        and min_gain >= 0.0
        and min(p_gains) >= 0.0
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
